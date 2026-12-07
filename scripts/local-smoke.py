import contextlib
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent.parent
HTTP = build_opener(ProxyHandler({}))
SERVICES = [
    "PublicApi", "AdminWeb", "OrderManagement", "PolicyManagement", "Common",
    "Notification", "IdentityProvider", "JobsAndReporting", "BankIntegration",
    "banks/BankA.Acl", "banks/BankB.Acl", "banks/BankA.Simulator", "banks/BankB.Simulator",
]


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def request(address, path):
    try:
        with HTTP.open(address + path, timeout=8) as response:
            return response.status, response.read().decode("utf-8")
    except HTTPError as error:
        return error.code, error.read().decode("utf-8")


def check(address, path, expected, bank=None):
    status, body = request(address, path)
    assert status == expected, (path, expected, status, body)
    if bank:
        assert json.loads(body) == {"bankCode": bank, "status": "available"}, body
    if expected == 503:
        assert json.loads(body) == {"error": "Dependency unavailable."}, body
    print(f"PASS {path} -> {status}", flush=True)
    return body


def wait_ready(address, process):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Service exited with {process.returncode}")
        try:
            if request(address, "/healthz")[0] == 200:
                return
        except (URLError, TimeoutError, OSError):
            pass
        threading.Event().wait(0.1)
    raise TimeoutError(f"Liveness deadline exceeded for {address}")


class Processes:
    def __init__(self, logs):
        self.logs = Path(logs)
        self.running = {}
        self.handles = []

    def start(self, folder, address=None, **settings):
        name = Path(folder).name
        service = ROOT / "services" / folder
        assembly = service / "bin" / "Release" / "net10.0" / f"{name}.dll"
        if not assembly.is_file():
            raise FileNotFoundError(f"Build {service / (name + '.slnx')} first")
        environment = os.environ.copy()
        environment.update(settings)
        environment["DOTNET_ENVIRONMENT"] = "Production"
        environment["NO_PROXY"] = "127.0.0.1,localhost"
        environment["no_proxy"] = "127.0.0.1,localhost"
        if address:
            environment["ASPNETCORE_URLS"] = address
        log = open(self.logs / f"{name}-{len(self.handles)}.log", "w", encoding="utf-8")
        self.handles.append(log)
        process = subprocess.Popen(
            ["dotnet", str(assembly)], cwd=service, env=environment,
            stdout=log, stderr=subprocess.STDOUT,
        )
        self.running[folder] = process
        if address:
            wait_ready(address, process)
        return process

    def stop(self, folder):
        process = self.running.pop(folder, None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def close(self):
        for folder in list(self.running):
            self.stop(folder)
        for handle in self.handles:
            handle.close()


class StubHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, payload, delay = self.server.fixture
        if delay:
            time.sleep(delay)
        with contextlib.suppress(ConnectionError):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

    def log_message(self, *_arguments):
        pass


@contextlib.contextmanager
def stub_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    server.daemon_threads = True
    server.fixture = (200, b"{}", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main():
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="local-smoke-", dir=artifacts) as logs:
        processes = Processes(logs)
        try:
            addresses = {
                folder: f"http://127.0.0.1:{free_port()}"
                for folder in SERVICES if folder != "JobsAndReporting"
            }
            for folder in SERVICES:
                settings = {}
                if folder == "BankIntegration":
                    settings = {
                        "Banks__bank-a": addresses["banks/BankA.Acl"],
                        "Banks__bank-b": addresses["banks/BankB.Acl"],
                    }
                elif folder.endswith(".Acl"):
                    settings = {"Simulator__BaseUrl": addresses[folder.replace(".Acl", ".Simulator")]}
                processes.start(folder, addresses.get(folder), **settings)
            for folder, address in addresses.items():
                check(address, "/healthz", 200)
            assert processes.running["JobsAndReporting"].poll() is None
            assert "AdminWeb" in check(addresses["AdminWeb"], "/", 200)
            assert "اسکلت توسعه" in request(addresses["AdminWeb"], "/")[1]
            assert json.loads(check(addresses["banks/BankA.Simulator"], "/mock/status", 200)) == {"code": "00"}
            assert json.loads(check(addresses["banks/BankB.Simulator"], "/mock/status", 200)) == {"available": True}
            integration = addresses["BankIntegration"]
            for bank in ("bank-a", "bank-b"):
                check(integration, f"/internal/banks/{bank}/status", 200, bank)
            check(integration, "/internal/banks/unknown/status", 404)
            try:
                processes.stop("banks/BankA.Simulator")
                check(integration, "/internal/banks/bank-a/status", 503)
                check(integration, "/internal/banks/bank-b/status", 200, "bank-b")
                check(integration, "/healthz", 200)
                check(addresses["banks/BankA.Acl"], "/healthz", 200)
            finally:
                processes.start("banks/BankA.Simulator", addresses["banks/BankA.Simulator"])
            check(integration, "/internal/banks/bank-a/status", 200, "bank-a")

            with stub_server() as (server, upstream):
                for bank in ("A", "B"):
                    folder = f"banks/Bank{bank}.Acl"
                    processes.stop(folder)
                    address = addresses[folder]
                    processes.start(folder, address, Simulator__BaseUrl=upstream)
                    for status, payload, delay in (
                        (200, b"invalid-json", 0),
                        (200, b"{}", 0),
                        (200, b"null", 0),
                        (200, b'{"code":123,"available":"wrong"}', 0),
                        (502, b"{}", 0),
                        (200, b'{"code":"00","available":true}', 3),
                    ):
                        server.fixture = (status, payload, delay)
                        check(address, "/internal/status", 503)
                        check(address, "/healthz", 200)
                    server.fixture = (200, b'{"code":"00","available":true}', 0)
                    check(address, "/internal/status", 200, f"bank-{bank.lower()}")
                    processes.stop(folder)
                    processes.start(folder, address, Simulator__BaseUrl=addresses[folder.replace('.Acl', '.Simulator')])

                processes.stop("BankIntegration")
                processes.start(
                    "BankIntegration", integration,
                    **{"Banks__bank-a": upstream, "Banks__bank-b": addresses["banks/BankB.Acl"]},
                )
                for status, payload, delay in (
                    (200, b"not-json", 0),
                    (200, b"{}", 0),
                    (200, b"null", 0),
                    (200, b'{"bankCode":"bank-b","status":"available"}', 0),
                    (200, b'{"bankCode":"bank-a","status":"invalid"}', 0),
                    (503, b"{}", 0),
                    (200, b'{"bankCode":"bank-a","status":"available"}', 5),
                ):
                    server.fixture = (status, payload, delay)
                    check(integration, "/internal/banks/bank-a/status", 503)
                    check(integration, "/internal/banks/bank-b/status", 200, "bank-b")
                    check(integration, "/healthz", 200)
                server.fixture = (200, b'{"bankCode":"bank-a","status":"available"}', 0)
                check(integration, "/internal/banks/bank-a/status", 200, "bank-a")
            print("All local HTTP smoke checks passed (Docker networking is checked separately).", flush=True)
            print("Worker process check passed.", flush=True)
        except BaseException:
            for logfile in Path(logs).glob("*.log"):
                print(f"--- {logfile.name} ---\n{logfile.read_text(encoding='utf-8', errors='replace')[-4000:]}")
            raise
        finally:
            processes.close()


if __name__ == "__main__":
    main()
