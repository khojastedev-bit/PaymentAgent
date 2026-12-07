import argparse
import json
from pathlib import Path
import subprocess
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parent.parent


def compose(*arguments, payload=None):
    result = subprocess.run(["docker", "compose", *arguments], cwd=ROOT, input=payload,
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if result.returncode:
        raise RuntimeError(f"docker compose {' '.join(arguments[:4])}: {result.stderr[-3000:]}")
    return result.stdout


def elastic(path, body=None):
    arguments = ["exec", "-T", "elasticsearch", "curl", "--fail", "--silent", "--show-error",
                 "--max-time", "15", "http://127.0.0.1:9200" + path]
    if body is not None:
        arguments += ["-H", "Content-Type: application/json", "--data-binary", "@-"]
    return json.loads(compose(*arguments, payload=None if body is None else json.dumps(body)))


def send(path, correlation, expected):
    output = compose("exec", "-T", "bank-integration", "curl", "--silent", "--show-error",
                     "--max-time", "10", "--write-out", "\\n%{http_code}",
                     "-H", "X-Correlation-ID: " + correlation, "http://bank-integration:8080" + path)
    body, status = output.rsplit("\n", 1)
    assert int(status) == expected, output
    return json.loads(body)


def documents(correlation, count):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        result = elastic("/paymentagent-logs-*/_search", {
            "size": 100,
            "query": {"term": {"labels.CorrelationId": correlation}}
        })
        hits = result["hits"]["hits"]
        if len(hits) >= count:
            assert len(hits) == count, (correlation, len(hits), count)
            assert all(hit["_id"] == hit["_source"]["event"]["id"] for hit in hits)
            return [hit["_source"] for hit in hits]
        threading.Event().wait(0.5)
    raise AssertionError(f"Filebeat did not deliver {count} events for {correlation}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-start", action="store_true", help="Check an already running Compose stack")
    options = parser.parse_args()
    if not options.no_start:
        compose("up", "--build", "-d", "--wait", "--wait-timeout", "600")
    compose("exec", "-T", "filebeat", "filebeat", "-e", "test", "config", "--strict.perms=false",
            "--path.data", "/tmp/filebeat-config-check")
    compose("exec", "-T", "filebeat", "filebeat", "-e", "test", "output", "--strict.perms=false",
            "--path.data", "/tmp/filebeat-output-check")
    compose("exec", "-T", "kibana", "/usr/share/kibana/node/glibc-217/bin/node", "/usr/share/kibana/setup.mjs")
    assert "paymentagent-logs" in elastic("/_ilm/policy/paymentagent-logs")
    print("PASS Filebeat configuration/output, ILM policy and Kibana data view", flush=True)

    correlation = uuid.uuid4().hex
    assert send("/internal/banks/bank-a/status", correlation, 200)["bankCode"] == "bank-a"
    events = documents(correlation, 3)
    assert {event["service"]["name"] for event in events} == {"BankIntegration", "BankA.Acl", "BankA.Simulator"}
    assert len({event["trace"]["id"] for event in events}) == 1
    assert all("error" not in event for event in events)
    assert all(isinstance(event["event"]["duration"], int) for event in events)
    print("PASS stdout -> Docker json-file -> Filebeat -> Elasticsearch: three correlated events", flush=True)

    correlation = uuid.uuid4().hex
    assert send("/internal/banks/unknown/status", correlation, 404)["error"] == "Unknown bank."
    assert "error" not in documents(correlation, 1)[0]
    try:
        compose("stop", "bank-a-simulator")
        correlation = uuid.uuid4().hex
        send("/internal/banks/bank-a/status", correlation, 503)
        events = documents(correlation, 2)
        assert {event["service"]["name"] for event in events} == {"BankIntegration", "BankA.Acl"}
        assert all(event["error"]["stack_trace"] and event["error"]["type"] for event in events)
        assert all(event["http"]["response"]["status_code"] == 503 for event in events)
        correlation = uuid.uuid4().hex
        assert send("/internal/banks/bank-b/status", correlation, 200)["bankCode"] == "bank-b"
        assert all("error" not in event for event in documents(correlation, 3))
    finally:
        compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "60", "bank-a-simulator")
    print("PASS exactly one exception event per failing service, bank B remains healthy", flush=True)

    configuration = json.loads(compose("config", "--format", "json"))
    applications = [name for name, service in configuration["services"].items() if "build" in service]
    for service in applications:
        if service == "jobs-and-reporting":
            continue
        correlation = uuid.uuid4().hex
        compose("exec", "-T", "bank-integration", "curl", "--fail", "--silent", "--show-error",
                "-H", "X-Correlation-ID: " + correlation, f"http://{service}:8080/healthz")
        assert len(documents(correlation, 1)) == 1

    result = elastic("/paymentagent-logs-*/_search", {
        "size": 0,
        "query": {"term": {"event.dataset": "paymentagent.application"}},
        "aggs": {"services": {"terms": {"field": "service.name", "size": 30}}}
    })
    assert len(result["aggregations"]["services"]["buckets"]) == 13, result
    print("PASS JSON logs from all 13 application services are searchable in Elasticsearch", flush=True)


if __name__ == "__main__":
    main()
