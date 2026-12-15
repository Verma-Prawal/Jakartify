# Monitoring with Prometheus and Grafana

Jakartify exposes Prometheus metrics at `GET /metrics`. The Docker Compose stack runs the app, Prometheus and Grafana, with a pre-built dashboard.

```bash
docker compose up --build -d      # or: make up
```

| Service | URL | Notes |
|---|---|---|
| Jakartify UI + API | http://localhost:8000 | Metrics at http://localhost:8000/metrics |
| Grafana | http://localhost:3000 | Opens the **Jakartify - Migration Pipeline** dashboard. Anonymous read-only access; log in as `admin` / `admin` (or `GRAFANA_ADMIN_PASSWORD`) to edit |
| Prometheus | http://localhost:9090 | Targets: `/targets`, alert rules: `/alerts` |

Prometheus and Grafana bind to `127.0.0.1` only. Run a few migrations from the UI (the bundled samples in rules mode are free and fast) and the dashboard fills in within about 10 seconds.

## Architecture

```mermaid
flowchart LR
    U[Browser] --> APP
    subgraph compose [docker compose]
        APP["app: FastAPI + LangGraph agents<br/>GET /metrics"]
        PROM[(Prometheus<br/>scrape every 5s<br/>alert rules)]
        GRAF[Grafana<br/>provisioned datasource + dashboard]
    end
    PROM -- scrape --> APP
    GRAF -- PromQL --> PROM
```

Everything is provisioned from files in `monitoring/`, so a fresh machine gets the same dashboards with no clicking:

```
monitoring/
  prometheus/prometheus.yml                     scrape config
  prometheus/alerts.yml                         alert rules
  grafana/provisioning/datasources/*.yml        Prometheus datasource
  grafana/provisioning/dashboards/*.yml         dashboard provider
  grafana/dashboards/jakartify.json            the dashboard
```

## Metrics

All metric names start with `jakartify_`. Labels use small fixed sets (provider, agent, stage, status, route template), so cardinality does not grow with the number of jobs. HTTP metrics use the route template (`/api/jobs/{job_id}`), never the raw path.

| Metric | Type | Labels | What it answers |
|---|---|---|---|
| `http_requests_total` | counter | method, route, status | Traffic and error rate per endpoint |
| `http_request_duration_seconds` | histogram | method, route | API latency (p50/p95) |
| `http_requests_in_flight` | gauge | | Concurrent requests |
| `jobs_submitted_total` | counter | provider, source_kind | Demand by provider and source (upload, sample, git) |
| `jobs_finished_total` | counter | provider, status, outcome | Success / partial / failed / unverified / crashed |
| `jobs_queued`, `jobs_running`, `worker_threads` | gauge | | Saturation: is it time to scale out? |
| `job_duration_seconds` | histogram | provider, outcome | End-to-end migration time |
| `agent_stage_duration_seconds` | histogram | stage | Time in each LangGraph node (analyze, plan, translate, verify, repair ...) |
| `agent_stage_errors_total` | counter | stage | Nodes that raised |
| `llm_calls_total` | counter | provider, agent, result | LLM calls per agent, and failures |
| `llm_tokens_total` | counter | provider, agent, direction | Token spend (input/output), the main cost driver |
| `llm_call_duration_seconds` | histogram | provider, agent | Provider latency including retries |
| `sandbox_runs_total` | counter | sandbox, status | Build results: passed, compile_failed, tests_failed, error |
| `sandbox_run_duration_seconds` | histogram | sandbox | Maven build-and-test time |
| `repair_attempts` | histogram | provider | Repair rounds per job |
| `legacy_findings_before_total` / `_after_total` | counter | provider | Modernization: share of Java 8 patterns removed |
| `files_changed_total` | counter | provider, by | Files changed by rules vs LLM vs repair |
| `original_test_classes_total` | counter | provider, result | Behaviour preserved: original test classes passing after migration |
| `build_info` | info | version, sandbox | Which version is running |

## Dashboard

Rows on the **Jakartify - Migration Pipeline** dashboard (filter by provider at the top):

1. **Overview**: API up, jobs running and queued, success rate, legacy findings removed, tokens, original tests passing, average repair rounds, p95 job and API latency
2. **HTTP API**: requests per route, p50/p95 latency, responses by status, in-flight requests
3. **Migration jobs**: outcomes over time, queue vs worker threads, job duration, submissions by provider and source
4. **Agent pipeline**: average and p95 time per agent stage, sandbox results and build time, files changed by rules/LLM/repair, stage errors
5. **LLM usage and cost**: tokens per minute, calls per agent, latency per agent, tokens by agent

## Alerts

`monitoring/prometheus/alerts.yml` defines:

| Alert | Fires when |
|---|---|
| `JakartifyDown` | Prometheus cannot scrape the app for 1 minute |
| `JakartifyHighErrorRate` | More than 5% of requests return 5xx for 5 minutes |
| `JakartifySlowApi` | API p95 latency above 1 s for 10 minutes |
| `JakartifyJobsFailing` | More than half of at least 4 jobs failed in 30 minutes |
| `JakartifyQueueBacklog` | Queued jobs stay above twice the worker threads for 10 minutes |
| `JakartifyLlmErrors` | More than 5 failed LLM calls in 15 minutes |

The alerts are visible at http://localhost:9090/alerts. To get notifications, add an Alertmanager service and an `alerting:` block to `prometheus.yml`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `METRICS_ENABLED` | `true` | Set `false` to remove the `/metrics` endpoint |
| `APP_PORT` / `GRAFANA_PORT` / `PROMETHEUS_PORT` | `8000` / `3000` / `9090` | Host ports in Compose |
| `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` | `admin` / `admin` | Grafana admin login. Change before exposing Grafana anywhere |

On a public deployment, `/metrics` is readable by anyone who can reach the app. It holds counts and timings only (no job IDs, file names or keys), but you can set `METRICS_ENABLED=false` or block `/metrics` at your proxy and scrape over a private network.

## Useful commands

```bash
make up          # build and start everything
make ps          # service status and health
make logs        # follow app logs
make metrics     # print the app's raw metrics
make down        # stop (volumes keep job history, Maven cache, Prometheus data, Grafana state)
docker compose down -v   # stop and delete all data
curl -X POST http://localhost:9090/-/reload   # reload Prometheus after editing its config
```
