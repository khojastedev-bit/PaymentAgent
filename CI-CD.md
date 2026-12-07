# PaymentAgent service pipelines

Each of the 13 services has an independent GitHub Actions workflow. Shared steps live in `_service-pipeline.yml`. See [VERSIONING.md](VERSIONING.md) for commit counting, immutable tags and promotion instructions.

| Environment | .NET environment | Operation |
| --- | --- | --- |
| local | Local | PR, main push or manual validation; no publication |
| develop | Development | Develop push or dispatch: build, test, publish, tag |
| stage | Staging | Manual dispatch on main: test the selected release digest |
| Preproduction | Preproduction | Manual dispatch on main after stage approval |
| Production | Production | Manual dispatch on main after Preproduction approval |

Select the same `<service>/vX.Y.Z` release tag for all promotion steps. Promotion does not rebuild. Every target environment runs image smoke checks including JSON log version, source SHA, request uniqueness, exception logging and graceful shutdown. Application deployment remains deferred; manifests explicitly record `deployed: false`.

GitHub environment variables and `ci/environments.json` must agree. Local/PR jobs have read-only repository permission. Publication jobs have `contents: write` for immutable annotated tags and `packages: write` for GHCR uploads. Authentication uses the short-lived GitHub token. Actions are pinned to commit hashes.

Upload tags include semantic version and workflow run/attempt; annotated Git release tags are the authoritative digest mapping. Each successful build or promotion uploads an `image.json` artifact (90-day retention). Git tags retain the release identity independently of artifact expiration. No floating latest tag is used.

## Pull requests and ownership

After the versioning bootstrap, submit feature-branch PRs to `develop`; promote reviewed source changes through a PR from `develop` to `main`. Both branches require the commit-policy check, an up-to-date branch, resolved conversations and a code-owner approval. `.github/CODEOWNERS` designates `@khojastedev-bit`. Stale approvals are dismissed on new commits; force pushes, branch deletion and administrator bypass are disabled.

GitHub does not let a PR author approve their own PR. PRs authenticated as `khojastedev-bit` therefore need a separate contributor/bot identity for authorship if that same owner must be the approver. A different commit author string alone does not change PR ownership.

## Local configuration

`environments/<environment>/.env.example` contains public settings only. Both .NET environment variables are set together by Compose.

```powershell
docker compose --env-file environments/local/.env.example config --quiet
docker compose --env-file environments/local/.env.example up --build -d --wait --wait-timeout 600
python scripts/test_release.py
python scripts/ci-policy-smoke.py
python scripts/configure-github-environments.py --check
```

Synchronize remote environments with `python scripts/configure-github-environments.py --apply`. On a corporate network, add `--proxy http://<host>:<port>`. Credentials come from Git Credential Manager or GH_TOKEN/GITHUB_TOKEN and are never printed.

Actual deployment secrets, server destinations and production reviewers must be configured before deployment is introduced. The existing Elastic Compose configuration remains a local development setup.
