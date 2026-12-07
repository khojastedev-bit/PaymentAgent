import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parent.parent
SERVICES = {item["id"]: item for item in json.loads((ROOT / "ci/services.json").read_text())}
ENVIRONMENTS = json.loads((ROOT / "ci/environments.json").read_text())


def docker(*arguments, check=True):
    result = subprocess.run(["docker", *arguments], capture_output=True, text=True,
                            encoding="utf-8", errors="strict", timeout=90)
    if check and result.returncode:
        raise RuntimeError(f"docker {arguments[0]} failed: {result.stderr[-2000:]}")
    return result


def field(document, path):
    if path in document:
        return document[path]
    head, separator, tail = path.partition(".")
    if separator and isinstance(document.get(head), dict):
        return field(document[head], tail)
    return None


def events(container):
    result = docker("logs", container)
    return [json.loads(line) for line in (result.stdout + result.stderr).splitlines() if line.strip()]


def settings(options):
    service = SERVICES[options.service]
    environment = ENVIRONMENTS[options.environment]
    actual_projects = {path.relative_to(ROOT).as_posix() for path in (ROOT / "services").rglob("*.csproj")}
    catalog_projects = {item["path"] + "/" + item["project"] + ".csproj" for item in SERVICES.values()}
    if actual_projects != catalog_projects:
        raise ValueError("The service catalog does not match the executable projects")
    configured = os.environ.get("CONFIGURED_DOTNET_ENVIRONMENT")
    if configured and configured != environment["dotnet_environment"]:
        raise ValueError("GitHub environment configuration differs from ci/environments.json")
    event = os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch")
    reference = os.environ.get("GITHUB_REF", "")
    publish = environment["publish"]
    if event == "pull_request" and options.environment != "local":
        raise ValueError("Pull requests must use the local validation environment")
    if publish:
        if event not in {"push", "workflow_dispatch"}:
            raise ValueError("This event cannot publish images")
        if reference not in {"refs/heads/" + branch for branch in environment["branches"]}:
            raise ValueError("This branch cannot publish images for the selected environment")
        if environment["manual_only"] and event != "workflow_dispatch":
            raise ValueError("This environment requires an explicit workflow dispatch")
    revision = os.environ.get("GITHUB_SHA", "")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("A full Git commit SHA is required")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("A valid GitHub repository is required")
    if not run_id.isdecimal() or not attempt.isdecimal():
        raise ValueError("A GitHub run ID and attempt are required")
    output = {
        "context": service["path"],
        "project_file": service["path"] + "/" + service["project"] + ".csproj",
        "local_image": "paymentagent-ci/" + options.service + ":" + revision,
        "published_image": f"ghcr.io/{repository.lower()}/{options.service}:sha-{revision}-{run_id}-{attempt}",
        "dotnet_environment": environment["dotnet_environment"],
        "publish": str(publish).lower()
    }
    if os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as target:
            target.writelines(f"{key}={value}\n" for key, value in output.items())
    print(json.dumps(output))


def request(container, path, expected):
    correlation = uuid.uuid4().hex
    response = docker("exec", container, "curl", "--silent", "--show-error", "--max-time", "10",
                      "--write-out", "\\n%{http_code}", "-H", "X-Correlation-ID: " + correlation,
                      "http://127.0.0.1:8080" + path).stdout
    if int(response.rsplit("\n", 1)[1]) != expected:
        raise AssertionError(f"Unexpected status for {path}: {response}")
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        matches = [event for event in events(container) if field(event, "labels.CorrelationId") == correlation]
        if matches:
            if len(matches) != 1:
                raise AssertionError("A request produced duplicate log events")
            event = matches[0]
            if field(event, "http.response.status_code") != expected:
                raise AssertionError("The logged HTTP status is incorrect")
            if field(event, "event.action") != "http.request.completed":
                raise AssertionError("The request completion event is missing")
            if expected == 503:
                if not field(event, "error.stack_trace") or not field(event, "error.type"):
                    raise AssertionError("The exception is missing from the completion event")
            elif field(event, "error") is not None:
                raise AssertionError("A request without an exception contains an error field")
            return
        time.sleep(0.1)
    raise AssertionError("The request completion event was not flushed")


def smoke(options):
    service = SERVICES[options.service]
    environment = ENVIRONMENTS[options.environment]["dotnet_environment"]
    container = "paymentagent-ci-" + options.service + "-" + uuid.uuid4().hex[:12]
    try:
        docker("run", "--detach", "--init", "--network", "none", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges:true", "--name", container,
               "--env", "DOTNET_ENVIRONMENT=" + environment,
               "--env", "Service__Version=9.9.9-invalid-override",
               "--env", "ASPNETCORE_ENVIRONMENT=" + environment, options.image)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            state = json.loads(docker("inspect", container).stdout)[0]["State"]
            if not state["Running"]:
                raise AssertionError("The service exited during startup")
            ready = state.get("Health", {}).get("Status") == "healthy" if service["http"] else bool(events(container))
            if ready:
                break
            time.sleep(0.25)
        else:
            raise AssertionError("The service did not become ready")
        if service["http"]:
            request(container, "/healthz", 200)
            request(container, "/__pipeline_not_found__", 404)
            if options.service in {"bank-a-acl", "bank-b-acl"}:
                request(container, "/internal/status", 503)
            elif options.service == "bank-integration":
                request(container, "/internal/banks/bank-a/status", 503)
        docker("stop", "--time", "20", container)
        state = json.loads(docker("inspect", container).stdout)[0]["State"]
        if state["ExitCode"] != 0:
            raise AssertionError("The service did not stop gracefully")
        documents = events(container)
        if not documents:
            raise AssertionError("The service produced no JSON logs")
        for event in documents:
            expected = {
                "service.name": service["project"],
                "service.environment": environment,
                "service.version": options.version,
                "labels.ServiceRevision": options.revision,
                "event.dataset": "paymentagent.application"
            }
            for path, value in expected.items():
                if field(event, path) != value:
                    raise AssertionError(f"Unexpected {path}: {field(event, path)!r}")
        if not service["http"] and not any("stopped gracefully" in event.get("message", "") for event in documents):
            raise AssertionError("The Worker did not flush its shutdown event")
        print(f"PASS {options.service}: startup, JSON/ECS, environment, version, request uniqueness and shutdown")
    finally:
        docker("rm", "--force", container, check=False)


def record(options):
    published = os.environ.get("PUBLISH_IMAGE") == "true"
    image = os.environ["PUBLISHED_IMAGE"] if published else options.image
    inspection = json.loads(docker("image", "inspect", image).stdout)[0]
    digest_reference = None
    if published:
        repository = image.rsplit(":", 1)[0]
        digest_reference = next((value for value in inspection["RepoDigests"]
                                 if value.startswith(repository + "@sha256:")), None)
        if digest_reference is None:
            raise AssertionError("The published image digest is missing")
    document = {
        "service": options.service,
        "environment": options.environment,
        "dotnet_environment": ENVIRONMENTS[options.environment]["dotnet_environment"],
        "revision": os.environ["GITHUB_SHA"],
        "image": image,
        "image_id": inspection["Id"],
        "immutable_reference": digest_reference,
        "published": published,
        "deployed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "workflow_run": f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    }
    target = ROOT / "artifacts/ci" / options.service / options.environment / "image.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
            summary.write(f"### {options.service} / {options.environment}\n\n")
            summary.write(f"- Image: `{digest_reference or image}`\n- Application deployment: deferred\n")
    print(json.dumps(document))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["settings", "smoke", "record"])
    parser.add_argument("--service", required=True, choices=SERVICES)
    parser.add_argument("--environment", required=True, choices=ENVIRONMENTS)
    parser.add_argument("--image")
    parser.add_argument("--revision")
    parser.add_argument("--version")
    options = parser.parse_args()
    if options.command in {"smoke", "record"} and not options.image:
        parser.error("--image is required")
    if options.command == "smoke" and (not options.revision or not options.version):
        parser.error("--revision and --version are required")
    {"settings": settings, "smoke": smoke, "record": record}[options.command](options)


if __name__ == "__main__":
    main()
