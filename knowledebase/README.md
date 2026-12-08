# PaymentAgent C4 catalog

Interactive architecture documentation powered by the NuGet .NET tool `ServiceCatalog`, pinned to version `1.1.0` in the repository tool manifest. Requires the .NET 10 SDK and ASP.NET Core runtime. The catalog describes the implementation reviewed on December 8, 2026, at commit `f5c2da7`; update it alongside architecture changes.

## Open and validate

Run from the repository root:

```powershell
dotnet tool restore
dotnet service-catalog check --config knowledebase/configs
dotnet service-catalog --config knowledebase/configs --port 5085
```

The last command starts the local viewer/editor at `http://127.0.0.1:5085` and opens a browser. Add `--no-browser` to suppress opening the browser. Stop the viewer with Ctrl+C. Selecting a node or relationship shows its details; use the Component selector to inspect a particular application container. Editor changes are saved to the JSON files and should be reviewed as repository changes.

This tool documents the whole repository. It runs independently of the `services/Knowledebase` HTTP scaffold; that service currently implements only `/healthz`. No application service needs a package reference or a running Docker stack to view the catalog.

## Four levels

| View | Scope |
| --- | --- |
| Context | An engineer/operator uses the current diagnostic, scaffold UI, and log inspection capabilities. The system boundary includes the local simulators and observability stack. No real bank integration is implemented. |
| Container | All 14 independently built application services, their four implemented bank HTTP calls, the log pipeline, and the optional `infra` profile. |
| Component | One runtime component per application service, matching its current small implementation. The bank runtime components contain both endpoint registration and their HTTP clients. No unimplemented application, persistence, or messaging layers are invented. |
| Code | Implemented bank HTTP flows connect `CorrelationHandler.SendAsync` in the caller to the generated `Program` class containing the receiving Minimal API routes. `Program` has an empty method list because the routes are top-level lambdas, not named controller methods. Component details also list real observability and Worker methods. |

ServiceCatalog derives the Context, Component dependencies, and Code links from the Container relationships. Component internals deliberately use one aggregate per service: the viewer infers internal edges when multiple components are supplied, which would imply structure absent from these scaffolds.

## Current behavior and boundaries

- `BankIntegration` calls `BankA.Acl` or `BankB.Acl` with a four-second timeout. Each adapter calls only its matching simulator with a two-second timeout. Requests carry `X-Correlation-ID`; upstream failures are mapped to a sanitized HTTP 503 response. There is no retry or failover.
- The remaining business services are scaffolds. `PublicApi` does not call `OrderManagement`, and `OrderManagement` does not call `BankIntegration`. Payment processing, authentication, notification delivery, and scheduled jobs are planned capabilities, so they have no runtime relationships in these diagrams.
- All 14 application processes emit ECS JSON through Serilog Async/Console. Docker captures stdout; Filebeat reads the container files and sends application events to Elasticsearch. Kibana queries Elasticsearch; setup and retention processes manage the logging indices.
- PostgreSQL, Redis, and Kafka are available only with the optional Compose `infra` profile. They are intentionally isolated: no application database, cache integration, Kafka topic, producer, or consumer is implemented. Dashed placeholder nodes denote this optional, unintegrated infrastructure, not a confirmed running deployment.
- The catalog describes the development Compose topology, not an assertion that containers are currently running. Production endpoints and a production application deployment are not configured here. Compose startup dependencies are not modeled as HTTP calls.
- `Common` is an independent executable service, not a shared library. Observability source is copied into each service using `scripts/sync-observability.ps1`, preserving independent builds.

## Local access

Only these application/operator interfaces are published by the root Compose file:

| Interface | Local address |
| --- | --- |
| PublicApi liveness | `http://127.0.0.1:5000/healthz` |
| AdminWeb scaffold | `http://127.0.0.1:5001/` |
| Kibana | `http://127.0.0.1:5601/` |

Bank diagnostics require access inside the Compose network, for example:

```powershell
docker compose exec bank-integration curl --fail --silent http://127.0.0.1:8080/internal/banks/bank-a/status
docker compose exec bank-integration curl --fail --silent http://127.0.0.1:8080/internal/banks/bank-b/status
```

All application web containers listen internally on port 8080. `JobsAndReporting` has no HTTP server. Actual addresses are kept in this guide and Compose; catalog JSON omits addresses because ServiceCatalog's validator rejects URL and port literals as secret-like values.

## Source of truth

| Evidence | Documented facts |
| --- | --- |
| [`ci/services.json`](../ci/services.json) | Service IDs, executable paths, and HTTP/Worker classification |
| [`compose.yaml`](../compose.yaml) | Container boundaries, bank addresses, published ports, log shipping, optional infrastructure |
| [`BankIntegration/Program.cs`](../services/BankIntegration/Program.cs) | Configured bank selection, four-second timeout, common status contract |
| [`BankA.Acl/Program.cs`](../services/banks/BankA.Acl/Program.cs), [`BankB.Acl/Program.cs`](../services/banks/BankB.Acl/Program.cs) | Two-second simulator calls and bank-specific response translation |
| [`BankA.Simulator/Program.cs`](../services/banks/BankA.Simulator/Program.cs), [`BankB.Simulator/Program.cs`](../services/banks/BankB.Simulator/Program.cs) | Constant diagnostic responses |
| [`AdminWeb/Program.cs`](../services/AdminWeb/Program.cs), [`JobsAndReporting/Worker.cs`](../services/JobsAndReporting/Worker.cs), [`Knowledebase/Program.cs`](../services/Knowledebase/Program.cs) | SSR scaffold, idle Worker lifecycle, knowledge service liveness |
| [`observability/dotnet`](../observability/dotnet), [`observability/filebeat/filebeat.yml`](../observability/filebeat/filebeat.yml) | Request middleware, correlation propagation, ECS console output, collection filters |
| [`observability/elasticsearch/setup.sh`](../observability/elasticsearch/setup.sh), [`observability/retention/cleanup.mjs`](../observability/retention/cleanup.mjs) | Index setup and retention cleanup |

## Maintain the catalog

Keep container IDs aligned with `ci/services.json`. Add real calls only after their implementation exists; describe proposed responsibilities explicitly as planned. Update the component/code class lists when introducing named handlers or separating runtime components. Keep optional infrastructure disconnected until a service actually uses it.

View topology lives in `configs/appspec.context.json`, `appspec.containers.json`, `appspec.components.json`, and `appspec.code.json`. Descriptions, relationship evidence, styling, and validation rules live in their corresponding shared files. The rules require all 14 services and keep the unused infrastructure disconnected. Run `check` after every edit.

Service versions remain governed by [`VERSIONING.md`](../VERSIONING.md). This catalog does not generate or override service release versions.
