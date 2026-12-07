import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent


def check(event, branch, environment, expected, configured=None):
    variables = dict(os.environ, GITHUB_EVENT_NAME=event, GITHUB_REF="refs/heads/" + branch,
                     GITHUB_SHA="a" * 40, GITHUB_REPOSITORY="khojastedev-bit/PaymentAgent",
                     GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1")
    variables.pop("GITHUB_OUTPUT", None)
    variables.pop("CONFIGURED_DOTNET_ENVIRONMENT", None)
    if configured is not None:
        variables["CONFIGURED_DOTNET_ENVIRONMENT"] = configured
    result = subprocess.run([sys.executable, str(ROOT / "scripts/ci-service.py"), "settings",
                             "--service", "public-api", "--environment", environment],
                            capture_output=True, text=True, env=variables, timeout=15)
    if (result.returncode == 0) != expected:
        raise AssertionError((event, branch, environment, result.stdout, result.stderr))
    if expected:
        document = json.loads(result.stdout)
        if document["publish"] != str(environment != "local").lower():
            raise AssertionError("Unexpected publishing policy")


def main():
    check("pull_request", "feature/test", "local", True)
    check("pull_request", "main", "stage", False)
    check("pull_request", "main", "Production", False)
    check("pull_request_target", "main", "stage", False)
    check("push", "develop", "develop", True)
    check("push", "main", "stage", False)
    check("push", "feature/test", "stage", False)
    check("push", "develop", "stage", False)
    check("push", "main", "Preproduction", False)
    check("push", "main", "Production", False)
    check("workflow_dispatch", "feature/test", "local", True)
    for environment in ["develop", "stage", "Preproduction", "Production"]:
        check("workflow_dispatch", "main", environment, environment != "develop")
        check("workflow_dispatch", "feature/test", environment, False)
    check("workflow_dispatch", "develop", "develop", True)
    check("workflow_dispatch", "develop", "Production", False)
    check("workflow_dispatch", "main", "Production", False, configured="Development")
    print("PASS CI publishing policy: PR isolation, branch restrictions, manual promotion and environment consistency")


if __name__ == "__main__":
    main()
