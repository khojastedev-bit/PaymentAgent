# PaymentAgent

PaymentAgent is a microservices foundation for international companies that want to integrate payment services into their operations in Iran. The target architecture gives integration teams a consistent entry point while isolating each bank's interface behind its own adapter.

The current repository is a development scaffold: 13 independently buildable .NET 10 LTS services, read-only bank diagnostics, structured logging, and service-specific image pipelines. Payment processing, withdrawals, transfers, callbacks, balance queries, order processing, business routing, failover, settlement, authentication, and token issuance are planned work and are not implemented in this release. The included bank simulators provide diagnostic responses rather than access to real banking systems.

Documentation is maintained in English for international integration, engineering, and operations teams.

## Documentation

| Guide | Audience and scope |
| --- | --- |
| [README.md](README.md) | Product context, service boundaries, local setup, and diagnostic contracts |
| [C4 catalog](knowledebase/README.md) | Interactive Context, Container, Component, and Code views using ServiceCatalog |
| [OBSERVABILITY.md](OBSERVABILITY.md) | Request logging, exception handling, correlation, Elasticsearch, Filebeat, and Kibana |
| [CI-CD.md](CI-CD.md) | Independent GitHub Actions pipelines, five environments, image publication, and validation |

All 13 application services use Serilog with only the Async and Console sinks to emit ECS-compatible JSON. The root Compose stack also runs Elasticsearch, Kibana, and Filebeat.

Each service has its own GitHub Actions workflow supporting `local`, `develop`, `stage`, `Preproduction`, and `Production`. Pipelines build and test container images and publish them to GitHub Container Registry (GHCR) where enabled. Application deployment is deferred. The default local Compose environment is `Local`.

## Service structure and responsibilities

Each service directory contains one `.slnx` solution and exactly one executable project. There is no repository-wide solution, `ProjectReference`, or shared contracts package. Docker uses the `10.0-noble` image tag, which receives maintenance updates within the .NET 10.0 family.

| Directory under `services/` | Current responsibility |
| --- | --- |
| `PublicApi` | Public-facing Minimal API scaffold; liveness endpoint only |
| `AdminWeb` | Server-rendered Blazor Web App showing the service name and scaffold status |
| `OrderManagement` | Order management scaffold; liveness only |
| `PolicyManagement` | Policy management scaffold; liveness only |
| `Common` | Independent service for future general capabilities; liveness only, not a shared library |
| `Notification` | Notification scaffold; liveness only |
| `IdentityProvider` | Identity service placeholder; liveness only |
| `JobsAndReporting` | Generic Host Worker; logs startup and shutdown, with no HTTP server or scheduled jobs |
| `BankIntegration` | Maps configured bank codes to adapters and returns a consistent diagnostic status |
| `banks/BankA.Acl` | Translates bank A's status contract into the common adapter contract |
| `banks/BankB.Acl` | Translates bank B's status contract into the common adapter contract |
| `banks/BankA.Simulator` | Independent simulator with bank A's diagnostic contract |
| `banks/BankB.Simulator` | Independent simulator with bank B's diagnostic contract |

Here, ACL means anti-corruption layer: an adapter that keeps a bank-specific contract outside the rest of the application.

Each directory includes `<Service>.slnx`, `<Service>.csproj`, `Program.cs`, `Dockerfile`, `.dockerignore`, and `compose.yaml`. All build inputs are contained in that directory, allowing it to be copied and built independently. The Worker also includes `Worker.cs`; AdminWeb includes `Components/`.

```mermaid
flowchart LR
    PublicApi -. "Planned" .-> OrderManagement
    OrderManagement -. "Planned" .-> BankIntegration
    BankIntegration --> A[BankA.Acl]
    BankIntegration --> B[BankB.Acl]
    A --> SA[BankA.Simulator]
    B --> SB[BankB.Simulator]
```

Solid lines represent implemented diagnostic HTTP calls. Dashed lines represent the intended application flow. OrderManagement currently calls no other service; the intended design routes its bank interactions through BankIntegration.

## Run the complete development stack

Requirements: Docker with Linux containers and Docker Compose. Local .NET builds also require .NET SDK 10. The Docker smoke scripts support Windows PowerShell 5.1 or PowerShell 7. Fresh builds require network access to container registries, NuGet, and the HTTPS Ubuntu package repositories used to install curl.

From the repository root:

```powershell
docker compose config --quiet
docker compose --profile infra config --quiet
docker compose up --build -d --wait --wait-timeout 600
docker compose ps
```

Only these endpoints are published to the host by the root Compose file:

| Service | Host URL |
| --- | --- |
| PublicApi | http://127.0.0.1:5000/healthz |
| AdminWeb | http://127.0.0.1:5001/ and http://127.0.0.1:5001/healthz |
| Kibana | http://127.0.0.1:5601/ |

All application web containers listen internally on port `8080`. Internal services, adapters, simulators, Elasticsearch, and optional infrastructure have no published host ports. The Worker has no HTTP server or port. Compose provides service DNS names such as `bank-a-acl` and `bank-a-simulator`; the configuration uses neither fixed IP addresses nor `container_name`.

All application containers run as a non-root user. Web Dockerfiles install curl and define a real `/healthz` health check. This endpoint checks process liveness without contacting dependencies. Compose waits for health checks rather than using a fixed startup delay. Process state is used for the Worker.

```powershell
docker compose logs jobs-and-reporting
docker compose stop jobs-and-reporting
docker compose logs jobs-and-reporting
docker compose up -d jobs-and-reporting
docker compose down
```

During shutdown, Generic Host signals cancellation to the Worker, which records a graceful shutdown message.

## Run a service independently

Each service's solution and Compose file work from its own directory without the repository root. For example:

```powershell
cd services/PublicApi
dotnet build PublicApi.slnx -c Release
docker compose config --quiet
docker compose up --build -d --wait
docker compose port public-api 8080
docker compose exec -T public-api curl --fail http://127.0.0.1:8080/healthz
docker compose down
```

Standalone web Compose files publish a random port on `127.0.0.1` to avoid conflicting with the root stack. Use `docker compose port <service> 8080` to find the assigned port. The standalone Worker publishes no port.

```powershell
cd services/banks/BankA.Acl
docker compose up --build -d --wait
docker compose exec -T bank-a-acl curl --fail http://127.0.0.1:8080/healthz
docker compose exec -T bank-a-acl curl --include http://127.0.0.1:8080/internal/status
docker compose down
```

A standalone Compose file starts only its own service. An adapter therefore starts without its simulator: `/healthz` returns 200, while `/internal/status` returns 503. Standalone BankIntegration similarly returns 503 for a configured bank when its adapter is unavailable. Use the root Compose file to run both complete diagnostic chains.

## Diagnostic HTTP contracts

| Service | GET request | Successful response |
| --- | --- | --- |
| All APIs and AdminWeb | `/healthz` | `200 {"status":"healthy"}` |
| BankA.Simulator | `/mock/status` | `200 {"code":"00"}` |
| BankB.Simulator | `/mock/status` | `200 {"available":true}` |
| BankA.Acl | `/internal/status` | `200 {"bankCode":"bank-a","status":"available"}` |
| BankB.Acl | `/internal/status` | `200 {"bankCode":"bank-b","status":"available"}` |
| BankIntegration | `/internal/banks/bank-a/status` | The common adapter contract for bank A |
| BankIntegration | `/internal/banks/bank-b/status` | The common adapter contract for bank B |

An unknown bank code returns `404 {"error":"Unknown bank."}`. An unavailable dependency, timeout, unsuccessful upstream HTTP response, invalid JSON, missing field, or invalid contract becomes `503 {"error":"Dependency unavailable."}`. Responses do not expose internal addresses or exception details.

BankIntegration also validates the returned bank code and accepts only `available` or `unavailable`. Bank A's adapter accepts only status code `00`; for bank B, the boolean value `false` is a valid `unavailable` status. The simulators always return the fixed responses shown above. These are diagnostic contracts, not financial transaction results.

Calls use `IHttpClientFactory`: adapters have a two-second timeout, and BankIntegration has a four-second timeout. Retries, circuit breakers, and redirect following are not enabled. A bank code selects a configured mapping; request input cannot supply a destination URL or hostname. Banks are called independently, so failure of one bank does not affect the other bank or process liveness.

| Service | IConfiguration key | Environment variable | Root Compose value |
| --- | --- | --- | --- |
| BankIntegration | `Banks:bank-a` | `Banks__bank-a` | `http://bank-a-acl:8080/` |
| BankIntegration | `Banks:bank-b` | `Banks__bank-b` | `http://bank-b-acl:8080/` |
| BankA.Acl | `Simulator:BaseUrl` | `Simulator__BaseUrl` | `http://bank-a-simulator:8080/` |
| BankB.Acl | `Simulator:BaseUrl` | `Simulator__BaseUrl` | `http://bank-b-simulator:8080/` |

Development defaults live in each relevant service's `appsettings.json`; environment variables override them. Another bank mapping can be supplied using a variable such as `Banks__bank-c`.

## Optional infrastructure

```powershell
Copy-Item .env.example .env
docker compose --profile infra up --build -d --wait --wait-timeout 600
docker compose --profile infra ps
docker compose --profile infra down
```

The `.env` file is optional. The Compose default for `POSTGRES_PASSWORD` is explicitly for local development and must not be used in production. Redis 8.2.1 with AOF, single-node Kafka 4.0.0 in KRaft mode, and PostgreSQL 17.6 run only with the `infra` profile. Each has a health check and its own named volume, with no host port.

Application services have no startup dependency or application connection to these components. No application database, schema, migration, or topic is created. PostgreSQL's default database belongs only to the development infrastructure. `docker compose down` preserves volume data.

## Repeatable validation

From the repository root, after building and starting the stack:

```powershell
powershell -NoProfile -File scripts/smoke.ps1
powershell -NoProfile -File scripts/standalone-smoke.ps1
```

`smoke.ps1` checks Compose readiness, host access, Worker process state, and published-port restrictions. It sends bank requests from the Compose network with `docker compose exec`: bank A and bank B return 200 with the correct bank code, and an unknown bank returns 404. It then temporarily stops bank A's simulator. Bank A must return 503 while bank B still returns 200 and both BankIntegration and the adapter remain live. A `finally` block restores the simulator even if an assertion fails, and the script verifies recovery.

`standalone-smoke.ps1` builds and starts PublicApi and BankA.Acl from their own directories under separate test project names. It checks both liveness endpoints and the adapter's 503 response without its simulator, then removes the test containers.

Validate every standalone Compose file and build every solution locally:

```powershell
Get-ChildItem services -Recurse -Filter compose.yaml | ForEach-Object {
    docker compose -f $_.FullName config --quiet
    if ($LASTEXITCODE -ne 0) { throw "Invalid Compose: $($_.FullName)" }
}
Get-ChildItem services -Recurse -Filter *.slnx | ForEach-Object {
    dotnet build $_.FullName -c Release --nologo
    if ($LASTEXITCODE -ne 0) { throw "Build failed: $($_.FullName)" }
}
python scripts/local-smoke.py
```

`local-smoke.py` requires only the Python 3 standard library. It starts Release binaries with real HTTP on available local ports and checks web-service liveness, the Blazor page, the Worker, both bank chains, 404 handling, and bank A failure and recovery. Test upstreams exercise malformed JSON, incomplete or incorrect contracts, unsuccessful HTTP responses, and timeouts for each adapter and BankIntegration, while checking bank B's independence and process liveness. Test processes stop on completion.

These local checks complement Docker network tests. No separate test project is added to the service solutions.

## Initial scaffold validation record

The following checks ran on 2026-12-06 using local SDK `10.0.404` and Docker Desktop with Linux containers. This record predates the Elastic integration. Logging and pipeline validation records are documented in [OBSERVABILITY.md](OBSERVABILITY.md) and [CI-CD.md](CI-CD.md).

| Check | Result |
| --- | --- |
| `dotnet build <service>.slnx -c Release` for all 13 solutions | Passed with zero errors and warnings |
| `docker compose config --quiet` for the root and all 13 standalone files | Passed |
| `docker compose --profile infra config --quiet` | Passed |
| `docker compose up --build -d --wait --wait-timeout 180` | Passed; 12 healthy HTTP services and a running Worker |
| `powershell -NoProfile -File scripts/smoke.ps1` | Passed; host ports, both banks, 404, bank A failure, bank B independence, liveness, and recovery |
| `powershell -NoProfile -File scripts/standalone-smoke.ps1` | Passed; independent PublicApi and BankA.Acl, including 503 without a simulator |
| `python scripts/local-smoke.py` | Passed; all services and JSON, contract, HTTP, and timeout failure cases |
| `docker compose stop jobs-and-reporting` and log inspection | Passed; `stopped gracefully` was recorded and the Worker restarted |

During initial validation, NuGet downloads on the host timed out. The Worker was restored from Microsoft's public feed with the following command, after which its local build passed. Final Docker builds succeeded using the default NuGet source:

```powershell
dotnet restore services/JobsAndReporting/JobsAndReporting.slnx --source https://pkgs.dev.azure.com/dnceng/public/_packaging/dotnet-public/nuget/v3/index.json --disable-parallel --nologo -v minimal
```

An initial curl download from an HTTP Ubuntu repository returned 503. The Dockerfiles were changed to HTTPS repositories, and the complete build then passed. At the end of that validation, bank A's simulator had been restored, standalone test containers had been removed, and all 13 root application containers were running. PublicApi was available on port 5000 and AdminWeb on port 5001.

The optional `infra` services were validated only with `compose config`; Redis, Kafka, and PostgreSQL runtime health was not tested. Fresh builds still require access to registries, HTTPS Ubuntu repositories, and NuGet.

## Add another bank and continue development

1. Create independent `services/banks/BankC.Simulator` and `services/banks/BankC.Acl` directories with the same solution, Dockerfile, and standalone Compose structure.
2. Translate bank C's own diagnostic contract inside its adapter into the common status contract.
3. Add both services to the root Compose file and set `Simulator__BaseUrl` to the simulator's DNS name.
4. Map `Banks__bank-c` in BankIntegration to the new adapter's DNS name. BankIntegration continues to call adapters rather than simulators directly.
5. Extend smoke tests with bank C status, failure, and independence checks, and update the service-count assertion in `smoke.ps1`. Register the service in `ci/services.json` and add its independent workflow as described in [CI-CD.md](CI-CD.md). OrderManagement does not need to change.

Future work includes internet payment gateway (IPG) integration, bank-specific payment capabilities, service-owned databases, a data warehouse, HybridCache, and identity provider design. Domain models, EF Core, repositories, CQRS, MediatR, Kafka producers and consumers, and job scheduling are outside the current scaffold. The repository contains no real bank data, identifiers, or credentials. Internal diagnostic endpoints currently have no authentication and are intended for the local development Compose network.
