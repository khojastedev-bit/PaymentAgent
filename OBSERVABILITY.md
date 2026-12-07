# PaymentAgent logging and observability

All 13 application services, including the Worker, use only two Serilog sinks: Console writing to stdout and the Async wrapper. Applications use neither a file sink nor a direct Serilog connection to Elasticsearch. The official `Elastic.CommonSchema.Serilog` formatter writes each event as a single line of JSON compatible with Elastic Common Schema (ECS). Stack trace newlines are escaped inside the JSON string.

## Log pipeline

```mermaid
flowchart LR
    Services["13 .NET services"] --> Async["Serilog Async → Console"]
    Async --> Docker["Docker json-file + rotation"]
    Docker --> Filebeat["Filebeat filestream → container → ndjson"]
    Filebeat --> ES["Elasticsearch: paymentagent-logs"]
    ES --> Kibana["Kibana Discover"]
```

Elasticsearch, Kibana, and Filebeat all use the pinned version `9.2.2`. After Elasticsearch becomes healthy, the one-shot `observability-setup` service creates the lifecycle policy, index template, and write alias, then exits with code zero. Filebeat starts after this setup completes successfully.

Application startup does not depend on Elastic. An Elastic outage does not stop bank diagnostics or process liveness; Filebeat handles delivery retries. Each standalone Compose file starts only its own service, whose stdout still uses JSON. Central collection is available with the root Compose stack.

## Log retention and temporary archival

The `log-retention` Compose service removes application events whose `@timestamp` is older than `LOG_RETENTION_SECONDS` (default **900 seconds / 15 minutes**). It runs immediately on startup and then waits `LOG_CLEANUP_INTERVAL_SECONDS` (default **30 seconds**) between completed passes. Event timestamps, including delayed Filebeat deliveries, determine expiration. This is periodic cleanup, not an exact expiry deadline: expired events can remain until the next successful pass, and longer during outages. Elasticsearch reclaims disk space later through segment merging.

Set these values in the root `.env` or the environment file passed to Compose:

```dotenv
LOG_RETENTION_SECONDS=900
LOG_CLEANUP_INTERVAL_SECONDS=30
```

To change retention and apply it to the running stack:

```powershell
docker compose up -d observability-setup log-retention
docker compose logs --tail 10 log-retention
```

ILM uses the same retention duration after rollover to remove old indices; the worker enforces event-level expiration in the active index too. Cleanup targets only `paymentagent-logs-*`, never Kibana system indices. Failures are logged as JSON, retried on the next pass, and reflected in container health.

**Archival currently means permanent deletion, with no recoverable archive.** `shortcut:` comments in `observability/retention/cleanup.mjs` and `observability/elasticsearch/setup.sh` track the debt: replace deletion with durable, verified export before deleting, and update both the worker and ILM together.

This policy covers the central Elasticsearch/Kibana store. Docker stdout files still use size-based rotation and Filebeat has a bounded disk queue; these transport buffers do not have a 15-minute time-to-live and are not truncated by the worker. Strict expiry of every local copy requires a separate transport/storage policy.

## Start the stack and inspect logs

From the repository root:

```powershell
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 600
docker compose exec -T kibana /usr/share/kibana/node/glibc-217/bin/node /usr/share/kibana/setup.mjs
```

Open `http://127.0.0.1:5601/app/discover`. The idempotent setup script creates and selects the **PaymentAgent logs** data view with index pattern `paymentagent-logs-*` and time field `@timestamp`.

Example Discover filters:

```text
service.name : "BankIntegration"
event.action : "http.request.completed"
http.response.status_code >= 500
error.type : *
trace.id : "<trace-id>"
labels.CorrelationId : "<correlation-id>"
```

Inspect a service's stdout directly or check Filebeat:

```powershell
docker compose logs --tail 10 --no-log-prefix bank-integration
docker compose exec -T filebeat filebeat -e test config --strict.perms=false --path.data /tmp/filebeat-config-check
docker compose exec -T filebeat filebeat -e test output --strict.perms=false --path.data /tmp/filebeat-output-check
```

Elasticsearch has no published host port. Run diagnostic requests inside the Compose network:

```powershell
docker compose exec -T elasticsearch curl --fail --silent http://127.0.0.1:9200/_cluster/health
docker compose exec -T elasticsearch curl --fail --silent http://127.0.0.1:9200/paymentagent-logs-*/_count
```

## One completion event per request

`ExceptionLoggingMiddleware` is the first explicitly registered application middleware. It combines exception handling with request completion logging. Its `finally` block emits exactly one `event.action=http.request.completed` event for every incoming request that reaches the pipeline, including `/healthz` requests and 404 responses.

- Successful responses and error responses without an exception omit the `error` field entirely.
- A handled dependency exception produces the same single completion event with the original exception and inner exception chain in its stack trace. The client receives a generic 503 response.
- An unexpected exception produces the same single event and a generic 500 response. Exception details remain in the log.
- If response headers have already been sent, the connection is aborted. The single event includes `ResponseAborted=true`, the exception, and the status actually sent.
- Client cancellation is logged as cancellation. If the response has not started, diagnostic status 499 is used.

Successful requests use Information, 4xx responses and cancellations use Warning, and server failures use Error. Worker lifecycle, startup, and other events outside request handling remain separate. The single-event contract applies to each request completion within each service.

The applications do not use `UseSerilogRequestLogging` or separate endpoint catch-block loggers. Default HttpClient logging is disabled with `RemoveAllLoggers`. Instead of emitting additional events, `CorrelationHandler` attaches outgoing-call summaries to `metadata.Dependencies` in the incoming request's completion event: configured destination hostname, method, status, time until response headers, and transport exception type when present. Each event includes at most 16 dependency summaries.

A successful request across three services creates three events, one per service. They share `trace.id` and the correlation ID, with a different `span.id` for each service. Compare failures by trace; events from different services are not duplicate completion logs within one service.

## Enrichment and sensitive data

Events include the following fields:

| Context | Fields |
| --- | --- |
| UTC timestamps | `@timestamp` and `event.created` |
| Service identity and version | `service.name`, `service.version`, `service.type` |
| Environment and instance | `service.environment` and `service.node.name` |
| Host and operating system | `host.name`, `host.os.*`, `host.architecture` |
| Producing process and thread | `process.pid`, `process.name`, `process.thread.*` |
| Structured context | `log.logger`, message template, and `LogContext` |
| Distributed tracing | `trace.id` and `span.id` |
| Request identity and correlation | `http.request.id` and `labels.CorrelationId` |
| HTTP and duration | `http.request.method`, `http.response.status_code`, `url.path`, `event.duration` |
| Event identity and outcome | `event.outcome`, `event.action`, `event.id`, `event.dataset` |
| Exception, when present | `error.type`, `error.message`, `error.stack_trace` |

Trace, span, and thread information is captured when the event is created rather than on the Async sink's background formatting thread. ECS `event.duration` is measured in nanoseconds. The compiled semantic version is recorded in `service.version`; the source commit is recorded separately in `labels.ServiceRevision`. Runtime configuration cannot override this identity. See [VERSIONING.md](VERSIONING.md).

An incoming `X-Correlation-ID` is accepted only when it has exactly one non-empty value of at most 64 characters, using ASCII letters, digits, or `-_.`. Otherwise, a new identifier is generated. The identifier is included in the response and forwarded by outgoing HttpClient calls. ASP.NET Core and HttpClient also propagate the standard W3C `traceparent` header.

Request and response bodies, Authorization, cookies, query strings, IP addresses, and user identity are not logged automatically. `url.path` contains the route template or `[unmatched]`; route parameter values are excluded. Arbitrary `Exception.Data` values are not destructured. Exception messages can still contain sensitive information introduced by application code: do not put secrets or bank data into exception messages.

## Buffering, durability, and duplicate prevention

The Async sink uses a bounded queue of 10,000 events with `blockWhenFull=true`. A full queue blocks the producer instead of silently dropping events. Graceful shutdown uses `CloseAndFlushAsync` to drain the queue. The in-memory queue does not survive a hard crash or forced termination.

Every application service explicitly uses Docker's `json-file` logging driver, even when Docker Desktop defaults to `local`. Each file is limited to 10 MB, with up to five files per service. Filebeat uses filestream and fingerprint identity to read current and rotated files, removes the Docker wrapper, and expands the inner JSON with `expand_keys`. Applications do not write log files themselves.

Filebeat forwards only events with `event.dataset=paymentagent.application`, preventing its own logs and Elasticsearch logs from being collected into a feedback loop. No Docker socket is mounted. Container logs are mounted read-only. Filebeat runs as UID zero to read root-owned container logs, with all capabilities dropped, a read-only filesystem, and `no-new-privileges`. `--strict.perms=false` accommodates the Windows configuration bind mount.

Filebeat's registry and disk queue persist in a dedicated named volume. The disk queue is limited to 512 MB. The application's unique `event.id` is copied to `@metadata._id`, so retrying an event does not create another document in the same index.

This is not an end-to-end exactly-once guarantee. A prolonged Elasticsearch outage can fill buffers and allow unread files to rotate out before collection, causing data loss. A retry after rollover may also create a document with the same ID in a different index. Retention and buffer capacity need to match the actual log volume.

## Elasticsearch lifecycle and storage

`observability/elasticsearch/setup.sh` creates an index lifecycle management (ILM) policy that rolls over after one day or when a primary shard reaches 1 GB, with index deletion after the configured retention duration following rollover. The periodic retention worker separately expires individual events, including those in the active index. The write alias is `paymentagent-logs`. Local single-node development uses one shard and zero replicas.

The index template defines types for timestamps, durations, status codes, and other core ECS fields. `labels` and `metadata` use `flattened`, and the total field limit is 1,000 to constrain mapping growth. Filebeat's automatic template and ILM setup are disabled so it uses the configured alias instead of creating its default data stream.

Elasticsearch, Kibana, and Filebeat each have a dedicated named volume. `docker compose down` preserves these volumes.

This Compose setup is for local development. Kibana is published only on loopback, Elasticsearch has no host port, and Elasticsearch security is disabled. Deployment outside local development requires TLS, authentication, a restricted Filebeat API key, Kibana access controls, and appropriate retention settings.

## Tests and maintenance

```powershell
python scripts/logging-smoke.py
python scripts/observability-smoke.py
```

The first test starts Release binaries and checks one event per request for every HTTP service, JSON/ECS formatting, omitted exception fields on success, exception details on failure, 404 handling, three-service trace and correlation propagation, and exclusion of sensitive request data. For unhandled 500 responses and exceptions after headers, it creates a temporary PublicApi copy under `artifacts/` and adds test endpoints only to that copy. The application services contain no test-only failure endpoints.

The second test starts the full Compose stack, checks Filebeat configuration and output, and creates the Kibana data view. It verifies real indexed logs from all 13 application services, one event per request in each service, exceptions when bank A fails, and continued bank B availability. To check a stack that is already running:

```powershell
python scripts/observability-smoke.py --no-start
```

Canonical logging sources live under `observability/dotnet/`. Identical copies are maintained in each service's `Observability/` directory to preserve standalone build contexts. There is no shared project or `ProjectReference`. After changing a template:

```powershell
powershell -NoProfile -File scripts/sync-observability.ps1
powershell -NoProfile -File scripts/sync-observability.ps1 -Check
```

The bank smoke test, `scripts/smoke.ps1`, starts only application services and preserves their independence from Elastic availability. The observability smoke test validates the collection pipeline.

## Validation record

The following checks passed on 2026-12-07 using .NET SDK 10 and Docker Desktop with Linux containers:

| Check | Result |
| --- | --- |
| Release build of all 13 solutions and Docker builds of all 13 application images | Passed; .NET builds had zero errors and warnings |
| Root Compose, 13 standalone Compose files, and the `infra` profile | Valid configurations |
| `python scripts/local-smoke.py` | Passed bank diagnostics, invalid contracts, and timeout cases |
| `python scripts/logging-smoke.py` | Passed request uniqueness, ECS, correlation, privacy, 500 responses, and exceptions after headers |
| `scripts/smoke.ps1` and `scripts/standalone-smoke.ps1` | Passed integrated and independent execution, bank A failure and recovery, and bank B independence |
| Graceful Worker shutdown | Passed JSON shutdown logging and Async queue flush |
| `scripts/sync-observability.ps1 -Check` and dependency inspection | Sources synchronized; Console and Async were the only sinks |
| Parsing a real Docker log sample with Filebeat 9.2.2 | Passed container parsing, JSON expansion, dataset filtering, and event ID transfer |
| `docker compose up -d --no-build --wait --wait-timeout 600` | Passed; 12 healthy web services, healthy Elasticsearch/Kibana/Filebeat, a running Worker, and setup exit code zero |
| `python scripts/observability-smoke.py --no-start` | Passed Filebeat configuration/output, ILM, data view setup, three correlated trace events, one exception event per failing service, and searchable logs from all 13 services |

Actual Elasticsearch document IDs matched `event.id`. Responses without exceptions omitted `error`; dependency failures were stored with `error.type` and a stack trace. Bank A's simulator was restored after testing, and the complete stack remained running.

The official Kibana 9.2.2 image uses `/usr/share/kibana/node/glibc-217/bin/node`; both the health check and setup command use this path. Filebeat's output check took approximately 16 seconds in this environment. Its health-check timeout is 45 seconds, and test commands use separate temporary data paths.

Kibana was validated through its health API and data view creation. Visual inspection of Discover in the internal browser timed out. Optional Redis, Kafka, and PostgreSQL services were validated only as Compose configuration and were not started during these checks.

## Git and GitHub

The local branch is `main`, with this configured remote:

```text
https://github.com/khojastedev-bit/PaymentAgent.git
```

Remote read access was verified with `git ls-remote origin`. Git ignores `.env` files, keys, logs, build output, and `artifacts/`. Project settings contain no credentials or tokens. The initial observability implementation was recorded in local commit `2e9ad6a`. The repository and its five-environment service pipelines were subsequently published in commit `386bde6`; see [CI-CD.md](CI-CD.md).

```powershell
git status --short
git log -1 --oneline
git remote -v
```
