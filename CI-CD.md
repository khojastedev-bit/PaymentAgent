# PaymentAgent service pipelines

Each of the 13 application services has an independent GitHub Actions workflow named after its project. Entry points are stored in `.github/workflows/<service>.yml`, with shared steps in `_service-pipeline.yml`. A service change runs that service's pipeline. Changes to shared CI settings, the root Compose file, or logging templates trigger the affected service pipelines.

This phase builds and tests images, publishes them where enabled, and configures environments. Application deployment is deferred: no SSH, Kubernetes, or server deployment command runs, and the output manifest explicitly records `deployed: false`.

## Environments

| GitHub environment | `DOTNET_ENVIRONMENT` | Trigger | Publish to GHCR |
| --- | --- | --- | --- |
| `local` | `Local` | Pull request, or manual dispatch from any branch | No; build and test only |
| `develop` | `Development` | Push to `develop`, or manual dispatch from `main` or `develop` | Yes |
| `stage` | `Staging` | Push to `main`, or manual dispatch from `main` | Yes |
| `Preproduction` | `Preproduction` | Manual dispatch from `main` only | Yes |
| `Production` | `Production` | Manual dispatch from `main` only | Yes |

In Actions, `local` means validation without publication; a GitHub runner does not deploy to a developer's workstation. No additional source branches were created during setup. The `develop` environment can also be selected by dispatching a workflow from `main`.

GitHub environments use the exact case-sensitive names shown above. Each defines the non-secret variable `DOTNET_ENVIRONMENT`. Branch restrictions are enforced both by GitHub environment settings and by the CI script. Preproduction and Production require an explicit manual dispatch. Reviewers and infrastructure permissions will need to be configured for the actual deployment team and destination when application deployment is introduced; there are currently no deployment credentials.

GitHub may show environment-associated runs in its Deployments section. These workflows produce images and do not connect to an application runtime environment.

## Per-service pipeline

1. Validate the service, environment, source branch, event type, and consistency between the GitHub environment variable and `ci/environments.json`.
2. Test the publishing policy and verify that observability templates are synchronized.
3. Restore and build in Release mode using the .NET 10 SDK family.
4. Build the service's standalone Dockerfile, recording the commit SHA in the service version and OCI labels.
5. Start that image without external networking and check readiness, JSON/ECS logs, service identity, environment, version, and graceful shutdown.
6. For HTTP services, verify exactly one completion event for 200 and 404 responses. For adapters and BankIntegration, verify a single event containing the exception when a dependency is unavailable. For the Worker, verify that its shutdown event is flushed.
7. After successful checks, publish the same tested image to GHCR and record its digest in the manifest.

Pull request and local validation jobs have only `contents: read`. The `packages: write` permission is granted to publication jobs. Workflows use neither `pull_request_target`, a stored personal access token, nor server credentials. GHCR authentication uses the run's short-lived `GITHUB_TOKEN`. Actions are pinned to full commit SHAs, with Dependabot configured to propose updates.

Each publication uses a unique tag:

```text
ghcr.io/khojastedev-bit/paymentagent/public-api:sha-<commit>-<run-id>-<attempt>
```

The small `image.json` artifact records the service, environment, commit, workflow run, and an `immutable_reference` in `image@sha256:...` format. That digest can identify the image when deployment is implemented. Pipelines do not produce a floating `latest` tag or a shared environment tag. Environment settings are applied when the container runs rather than being baked into the image.

## Manual execution

Open **Actions → project name → Run workflow** in the repository, select a branch, and choose one of the five environments. Preproduction and Production require `main`. The run's Summary and artifact contain the result and image reference.

For example, a change under `services/PublicApi/` pushed to `main` runs only the PublicApi pipeline for stage. A pull request with the same change builds and tests PublicApi without publishing an image.

## Local environment configuration

Files at `environments/<environment>/.env.example` contain public environment settings only. The root and standalone Compose files set both `DOTNET_ENVIRONMENT` and `ASPNETCORE_ENVIRONMENT` from the same value. The local default is `Local`.

```powershell
docker compose --env-file environments/local/.env.example config --quiet
docker compose --env-file environments/local/.env.example up --build -d --wait --wait-timeout 600
```

Inspect stage configuration without deploying:

```powershell
docker compose --env-file environments/stage/.env.example config
```

Real deployment secrets must come from a secret store or GitHub Environment Secrets. Example files contain no secrets. The existing Elastic configuration remains a local development setup and is not deployed to production by these workflows.

## Maintenance and inspection

`ci/services.json` contains the service catalog, and `ci/environments.json` defines environment policies. Adding a service requires both a catalog entry and an independent workflow. CI rejects a catalog that does not match the executable projects in the repository.

```powershell
python scripts/ci-policy-smoke.py
python scripts/configure-github-environments.py --check
```

The second script uses an existing Git Credential Manager credential or the `GH_TOKEN`/`GITHUB_TOKEN` environment variable. It does not print tokens or write them to files. Create or synchronize this repository's GitHub environments with:

```powershell
python scripts/configure-github-environments.py --apply
```

On a network that requires a proxy, pass `--proxy http://<host>:<port>`. Company proxy URLs are not embedded in GitHub workflows; hosted runners use their own network configuration.

## Validation record

The following checks passed on 2026-12-07 before the pipeline code was pushed:

| Check | Result |
| --- | --- |
| `actionlint` 1.7.12 | All 13 entry-point workflows and the shared workflow passed |
| `python scripts/ci-policy-smoke.py` | Passed PR isolation, branch restrictions, manual dispatch requirements, and inconsistent environment variable rejection |
| `docker compose config` | Root and all 13 standalone Compose files passed |
| Compose environment settings | Both .NET variables checked for all 13 services in all five environments |
| Docker builds with the service version set to the commit SHA | All 13 images built successfully |
| Real image execution | All 13 services passed in Staging; PublicApi also passed in the other four environments, including JSON/ECS, version, request logging, and shutdown checks |
| GitHub environment API setup | All five environments, variables, and branch policies configured; variable values read back successfully |

After commit `386bde6` was pushed, all 13 service workflows also completed successfully on GitHub and published their images. A separate PublicApi manual run for `local` passed with registry login and image publication skipped. These are recorded results for that revision; inspect [GitHub Actions](https://github.com/khojastedev-bit/PaymentAgent/actions) for the status of subsequent changes.
