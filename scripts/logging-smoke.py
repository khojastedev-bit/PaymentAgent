import contextlib
from http.client import IncompleteRead, RemoteDisconnected
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request
import uuid

SCRIPT_ROOT = Path(__file__).resolve().parent
specification = importlib.util.spec_from_file_location("local_smoke", SCRIPT_ROOT / "local-smoke.py")
smoke = importlib.util.module_from_spec(specification)
specification.loader.exec_module(smoke)
ROOT = smoke.ROOT


def field(document, path):
    if path in document:
        return document[path]
    head, separator, tail = path.partition(".")
    if separator and isinstance(document.get(head), dict):
        return field(document[head], tail)
    return None


def read_events(logs):
    events = []
    for logfile in Path(logs).glob("*.log"):
        for line in logfile.read_text(encoding="utf-8", errors="strict").splitlines():
            if line.strip():
                events.append(json.loads(line))
    return events


def await_events(logs, correlation, expected):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        events = [event for event in read_events(logs) if field(event, "labels.CorrelationId") == correlation]
        if len(events) >= expected:
            assert len(events) == expected, (correlation, len(events), expected)
            return events
        threading.Event().wait(0.05)
    raise AssertionError(f"Expected {expected} events for {correlation}")


def send(address, path, correlation, trace=None, secret=None):
    headers = {"X-Correlation-ID": correlation}
    if trace:
        headers["traceparent"] = f"00-{trace}-{uuid.uuid4().hex[:16]}-01"
    if secret:
        headers.update({"Authorization": f"Bearer {secret}", "Cookie": f"session={secret}"})
    try:
        with smoke.HTTP.open(Request(address + path, headers=headers), timeout=10) as response:
            return response.status, response.read().decode(), response.headers
    except HTTPError as error:
        return error.code, error.read().decode(), error.headers


def validate(event, service, status, exception=False):
    assert field(event, "event.action") == "http.request.completed", event
    assert field(event, "service.name") == service, event
    assert field(event, "service.environment") == "Production", event
    assert field(event, "service.version") == "0.1.0", event
    assert field(event, "host.name"), event
    assert field(event, "process.pid"), event
    assert field(event, "process.thread.id"), event
    assert len(field(event, "trace.id")) == 32, event
    assert len(field(event, "span.id")) == 16, event
    assert field(event, "http.request.id"), event
    assert field(event, "http.response.status_code") == status, event
    assert field(event, "event.duration") >= 0, event
    assert field(event, "event.id"), event
    if exception:
        assert field(event, "error.type"), event
        assert field(event, "error.message"), event
        assert field(event, "error.stack_trace"), event
    else:
        assert field(event, "error") is None, event


def main():
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="logging-smoke-", dir=artifacts) as temporary:
        logs = Path(temporary) / "logs"
        logs.mkdir()
        processes = smoke.Processes(logs)
        try:
            addresses = {folder: f"http://127.0.0.1:{smoke.free_port()}"
                         for folder in smoke.SERVICES if folder != "JobsAndReporting"}
            for folder in smoke.SERVICES:
                settings = {}
                if folder == "BankIntegration":
                    settings = {"Banks__bank-a": addresses["banks/BankA.Acl"],
                                "Banks__bank-b": addresses["banks/BankB.Acl"]}
                elif folder.endswith(".Acl"):
                    settings = {"Simulator__BaseUrl": addresses[folder.replace(".Acl", ".Simulator")]}
                processes.start(folder, addresses.get(folder), **settings)

            for folder, address in addresses.items():
                correlation = uuid.uuid4().hex
                status, _body, headers = send(address, "/healthz", correlation)
                assert status == 200 and headers["X-Correlation-ID"] == correlation
                validate(await_events(logs, correlation, 1)[0], Path(folder).name, 200)
            print("PASS one JSON/ECS event per request in all 12 HTTP services", flush=True)

            correlation, trace = uuid.uuid4().hex, uuid.uuid4().hex
            status, _body, _headers = send(addresses["BankIntegration"], "/internal/banks/bank-a/status", correlation, trace)
            assert status == 200
            events = await_events(logs, correlation, 3)
            assert {field(event, "service.name") for event in events} == {"BankIntegration", "BankA.Acl", "BankA.Simulator"}
            assert {field(event, "trace.id") for event in events} == {trace}
            assert len({field(event, "span.id") for event in events}) == 3
            for event in events:
                validate(event, field(event, "service.name"), 200)
            print("PASS correlation and W3C trace propagation across all three hops", flush=True)

            correlation = uuid.uuid4().hex
            secret = "DO_NOT_LOG_" + uuid.uuid4().hex
            assert send(addresses["BankIntegration"], "/internal/banks/bank-b/status?token=" + secret,
                        correlation, secret=secret)[0] == 200
            events = await_events(logs, correlation, 3)
            assert secret not in json.dumps(events)
            assert all(field(event, "user") is None for event in events)
            print("PASS request headers, query strings and user identity are excluded", flush=True)

            correlation = uuid.uuid4().hex
            assert send(addresses["BankIntegration"], "/internal/banks/unknown/status", correlation)[0] == 404
            validate(await_events(logs, correlation, 1)[0], "BankIntegration", 404)

            try:
                processes.stop("banks/BankA.Simulator")
                correlation = uuid.uuid4().hex
                status, body, _headers = send(addresses["BankIntegration"], "/internal/banks/bank-a/status", correlation)
                assert status == 503 and json.loads(body) == {"error": "Dependency unavailable."}
                events = await_events(logs, correlation, 2)
                assert {field(event, "service.name") for event in events} == {"BankIntegration", "BankA.Acl"}
                for event in events:
                    validate(event, field(event, "service.name"), 503, exception=True)
                assert "HttpRequestException" in json.dumps(events)
            finally:
                processes.start("banks/BankA.Simulator", addresses["banks/BankA.Simulator"])
            print("PASS one exception event per service on dependency failure", flush=True)

            probe = Path(temporary) / "probe"
            shutil.copytree(ROOT / "services" / "PublicApi", probe,
                            ignore=shutil.ignore_patterns("bin", "obj"))
            program = probe / "Program.cs"
            content = program.read_text(encoding="utf-8")
            anchor = '    app.MapGet("/healthz", () => Results.Ok(new { status = "healthy" }));'
            assert anchor in content
            content = content.replace(anchor, anchor + '\n    app.MapGet("/__probe/throw", (Func<IResult>)(() => throw new InvalidOperationException("logging probe failure")));')
            content = content.replace(anchor, anchor + '\n    app.MapGet("/__probe/started", async (HttpContext context) => { await context.Response.WriteAsync("partial"); await context.Response.Body.FlushAsync(); throw new InvalidOperationException("after headers"); });')
            program.write_text(content, encoding="utf-8")
            subprocess.run(["dotnet", "build", str(probe / "PublicApi.csproj"), "-c", "Release",
                            "--nologo", "-v", "quiet"], check=True, capture_output=True, text=True)
            address = f"http://127.0.0.1:{smoke.free_port()}"
            environment = os.environ.copy()
            environment.update({"ASPNETCORE_URLS": address, "DOTNET_ENVIRONMENT": "Production",
                                "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
            handle = open(logs / "probe.log", "w", encoding="utf-8")
            processes.handles.append(handle)
            process = subprocess.Popen(["dotnet", str(probe / "bin/Release/net10.0/PublicApi.dll")],
                                       cwd=probe, env=environment, stdout=handle, stderr=subprocess.STDOUT)
            processes.running["probe"] = process
            smoke.wait_ready(address, process)
            correlation = uuid.uuid4().hex
            status, body, _headers = send(address, "/__probe/throw", correlation)
            assert status == 500 and json.loads(body) == {"error": "An unexpected error occurred."}
            event = await_events(logs, correlation, 1)[0]
            validate(event, "PublicApi", 500, exception=True)
            assert field(event, "error.type") == "System.InvalidOperationException"
            assert "logging probe failure" not in body
            print("PASS unhandled exception middleware: one event, full exception, safe 500", flush=True)

            correlation = uuid.uuid4().hex
            with contextlib.suppress(IncompleteRead, RemoteDisconnected, URLError, ConnectionError):
                send(address, "/__probe/started", correlation)
            event = await_events(logs, correlation, 1)[0]
            validate(event, "PublicApi", 200, exception=True)
            assert field(event, "labels.ResponseAborted") == "true", event
            assert field(event, "log.level") == "Error", event
            print("PASS exception after response headers: one error event and an aborted response", flush=True)

            events = read_events(logs)
            identifiers = [field(event, "event.id") for event in events]
            assert len(identifiers) == len(set(identifiers))
            assert all(field(event, "event.dataset") == "paymentagent.application" for event in events)
            assert any(field(event, "service.name") == "JobsAndReporting" for event in events)
            print("PASS all stdout lines are JSON, all event IDs are unique, Worker uses the same format", flush=True)
        except BaseException:
            for logfile in logs.glob("*.log"):
                print(f"{logfile.name}: {logfile.read_text(encoding='utf-8', errors='replace')[-1200:]}")
            raise
        finally:
            processes.close()


if __name__ == "__main__":
    main()
