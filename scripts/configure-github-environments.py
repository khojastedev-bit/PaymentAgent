import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent.parent


def token():
    configured = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if configured:
        return configured
    environment = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    result = subprocess.run(["git", "credential", "fill"], cwd=ROOT,
                            input="protocol=https\nhost=github.com\n\n", capture_output=True,
                            text=True, timeout=30, env=environment)
    credentials = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if result.returncode or not credentials.get("password"):
        raise RuntimeError("GitHub authentication is required; sign in with Git Credential Manager")
    return credentials["password"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", default="khojastedev-bit/PaymentAgent")
    parser.add_argument("--proxy")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    options = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", options.repository):
        parser.error("Invalid GitHub repository")
    authorization = token()
    opener = build_opener(ProxyHandler({"https": options.proxy})) if options.proxy else build_opener()
    base = "https://api.github.com/repos/" + options.repository

    def api(method, path="", body=None, missing=False):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + authorization,
            "User-Agent": "PaymentAgent-environment-setup",
            "X-GitHub-Api-Version": "2022-11-28"
        }
        payload = None if body is None else json.dumps(body).encode()
        if payload is not None:
            headers["Content-Type"] = "application/json"
        try:
            with opener.open(Request(base + path, data=payload, headers=headers, method=method), timeout=30) as response:
                content = response.read()
                return json.loads(content) if content else None
        except HTTPError as error:
            if missing and error.code == 404:
                return None
            raise RuntimeError(f"GitHub {method} {path or '/repository'} failed with HTTP {error.code}") from None

    repository = api("GET")
    if repository["full_name"].lower() != options.repository.lower():
        raise RuntimeError("The authenticated repository does not match the requested destination")
    current = api("GET", "/environments?per_page=100")
    print(json.dumps({"repository": repository["full_name"], "private": repository["private"],
                      "permissions": repository.get("permissions"),
                      "environments": [item["name"] for item in current["environments"]]}), flush=True)
    if options.check:
        return
    environments = json.loads((ROOT / "ci/environments.json").read_text())
    for name, configuration in environments.items():
        path = "/environments/" + quote(name, safe="")
        branches = configuration["branches"]
        policy = {"protected_branches": False, "custom_branch_policies": True} if branches else None
        api("PUT", path, {"deployment_branch_policy": policy})
        if branches:
            current_policies = api("GET", path + "/deployment-branch-policies?per_page=100")["branch_policies"]
            # Migrate the earlier main/develop publication policy to develop-only builds.
            if name == "develop" and branches == ["develop"]:
                for item in current_policies:
                    if item["name"] == "main" and item["type"] == "branch":
                        api("DELETE", path + "/deployment-branch-policies/" + str(item["id"]))
                current_policies = api("GET", path + "/deployment-branch-policies?per_page=100")["branch_policies"]
            unexpected = [item["name"] for item in current_policies
                          if item["name"] not in branches or item["type"] != "branch"]
            if unexpected:
                raise RuntimeError(f"Unexpected existing branch policies for {name}; review them before changing access")
            known = {item["name"] for item in current_policies}
            for branch in branches:
                if branch not in known:
                    api("POST", path + "/deployment-branch-policies", {"name": branch, "type": "branch"})
        variable = path + "/variables/DOTNET_ENVIRONMENT"
        body = {"name": "DOTNET_ENVIRONMENT", "value": configuration["dotnet_environment"]}
        if api("GET", variable, missing=True) is None:
            api("POST", path + "/variables", body)
        else:
            api("PATCH", variable, body)
        actual = api("GET", variable)
        if actual["value"] != configuration["dotnet_environment"]:
            raise RuntimeError("Environment variable verification failed")
        print(json.dumps({"environment": name, "dotnet_environment": actual["value"],
                          "branches": branches, "status": "configured"}), flush=True)


if __name__ == "__main__":
    main()
