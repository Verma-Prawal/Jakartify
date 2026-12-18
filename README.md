# Jakartify

**A multi-agent pipeline that migrates legacy Java 8 Maven projects to Spring Boot 3 on Java 21, and proves each migration by running the project's own tests in a sandbox.**

**Contents:** [Problem](#the-problem) · [Features](#features) · [Running the application](#running-the-application) · [Using the app](#using-the-app) · [Architecture](#architecture) · [Model approach and evaluation](#model-approach-and-evaluation) · [Testing](#testing) · [Configuration](#configuration) · [Security](#security) · [Future scope](#future-scope-scalability-and-production-readiness)

---

## The problem

Enterprises have large amounts of Java 8 code on `javax.*`, JUnit 4, `java.util.Date`, raw JDBC and servlets. Moving to Spring Boot 3 is mostly mechanical work plus some judgement calls, and it is risky because nobody can prove the migrated code behaves the same.

Jakartify splits the work:

- **Deterministic rules** handle everything mechanical. They are cheap, reproducible and never hallucinate.
- **LLM agents** handle the judgement work, such as Date to java.time, Hashtable to HashMap, JDBC to JdbcTemplate, and servlets to controllers.
- **A build sandbox** compiles the result and runs the original tests. Build failures go back to a repair agent until the build is green or the repair budget is spent.

The output is a migrated project plus a report: does it compile, do the original tests pass, how many legacy patterns are left, and what it cost in LLM calls.

## Features

- Upload a `.zip`, give a public GitHub/GitLab URL, or pick a bundled legacy sample
- Static analysis with tree-sitter: inventory, 12 categories of legacy patterns, dependency graph, migration order
- LangGraph pipeline: `analyze → plan → scaffold → translate → write_tests → verify ⇄ repair → report`
- Rule engine for javax→jakarta, JUnit 4→5 (including `@Test(expected)`→`assertThrows` and moving the assertion message argument), boxed constructors, and StringBuffer
- Every LLM output is checked: valid syntax, same package, same type names, and **no test methods or assertions dropped**
- Generates JUnit 5 tests for classes that had none. A generated test that keeps failing is removed; production code is never bent to fit it
- Docker sandbox: dependencies are resolved with network on, then tests run with `--network none`, CPU/memory/pid limits and all capabilities dropped
- Works with Anthropic Claude, OpenAI, or any OpenAI-compatible server (Ollama or vLLM running Qwen or Llama), or **offline in rules-only mode**
- Web UI with dark/light themes: live agent stepper and log, outcome banner and KPI gauges, before/after charts per legacy pattern, a syntax-highlighted split/unified diff viewer, shareable job links and a zip download
- Benchmark harness that compares providers across repositories, with a rules-only baseline as the control group
- 99 automated tests with 95% coverage, run offline in seconds
- One-command Docker Compose stack with **Prometheus metrics and a provisioned Grafana dashboard**: API latency, job throughput, per-agent stage timings, LLM token spend, sandbox results and migration quality

## Documentation Links

- 📄 **Frontend:** [Frontend Documentation](https://docs.google.com/document/d/1qWBJ-y5woEBm2Jp18dh_fLxHaAiZIUEBaFb_y5U54jo/edit?tab=t.0)
- ⚙️ **Backend:** [Backend API Documentation](https://docs.google.com/document/d/1x30ZgsW7jEvhOEGYIZ7097_Ar-AH8J1eWLRAgY_Hre4/edit?tab=t.0)
- 🗺️ **System Diagrams:** [Architecture & Flow Diagrams](https://docs.google.com/document/d/1sF8XlajeM1Dazs8FQVHxZ8gTkEpgGb8W8D7Zoy0vWO8/edit?tab=t.0)

## Running the application

Pick **one** of the options below. Option A is the fastest way to see everything working.

| Option | You need | You get |
|---|---|---|
| A. Docker Compose | Docker Desktop (or Docker Engine + Compose) | App, Prometheus and Grafana, with Java 21 and Maven inside the container. Nothing else to install |
| B. Local Python | Python 3.11+. For build verification: Docker, *or* JDK 21 + Maven | App and CLI on your machine, with the strict Docker sandbox |
| C. Local open model | Option B + [Ollama](https://ollama.com) | LLM migrations with no API cost |

An API key is **optional**. Without one the app runs in the free, offline **rules-only** mode. With `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` set, the LLM agents are enabled as well.

### Option A: Docker Compose (recommended)

```bash
git clone <your-repo-url> jakartify && cd jakartify
cp .env.example .env            # optional: add ANTHROPIC_API_KEY or OPENAI_API_KEY
docker compose up --build -d    # or: make up
```

The first build takes a few minutes (it downloads Java, Maven and Spring Boot dependencies once). Then open:

| Service | URL |
|---|---|
| Jakartify web UI + API | http://localhost:8000 |
| Interactive API docs (OpenAPI) | http://localhost:8000/docs |
| Grafana dashboard | http://localhost:3000 (read-only without login; `admin` / `admin` to edit) |
| Prometheus | http://localhost:9090 |

Check it is healthy with `docker compose ps` (the app shows `healthy`) or `curl http://localhost:8000/api/health`. Stop with `docker compose down`; job history and caches are kept in Docker volumes. Inside the container Maven runs directly (`SANDBOX=local`), and the container is the isolation boundary.

### Option B: Local Python

macOS / Linux:

```bash
git clone <your-repo-url> jakartify && cd jakartify
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # optional: add an API key; set SANDBOX (see below)
uvicorn jakartify.api.app:app --reload     # http://localhost:8000
```

Windows (PowerShell):

```powershell
git clone <your-repo-url> jakartify; cd jakartify
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
uvicorn jakartify.api.app:app --reload
```

Choose how migrated projects are verified with `SANDBOX` in `.env`:

| `SANDBOX` | Needs | Behaviour |
|---|---|---|
| `docker` (default) | Docker running | Each build runs in a fresh `maven:3.9-eclipse-temurin-21` container; tests run with **no network** and resource limits |
| `local` | JDK 21 + Maven on `PATH` | Runs `mvn test` on your machine |
| `none` | nothing | Skips the build; reports are marked `unverified`. Good for a quick look |

### Option C: Local open model (no API cost)

```bash
ollama pull qwen2.5-coder:14b
OPENAI_BASE_URL=http://localhost:11434/v1 OPENAI_MODEL=qwen2.5-coder:14b uvicorn jakartify.api.app:app
```

The **OpenAI / OpenAI-compatible** translator then appears as available in the UI.

## Using the app

### Web UI (http://localhost:8000)

The UI is a single page with a dark and a light theme (toggle in the top bar), works on phones, and runs under a strict Content-Security-Policy with no external assets. The landing page shows live stats and the agent pipeline; **Try a sample migration** starts a run in one click.

1. **Pick a source** in *New migration* (exactly one):
   - **Sample**: one of three bundled legacy Java 8 projects, shown as cards with the legacy patterns each one contains. Start with `bank-ledger`.
   - **Upload**: drag a zipped Maven project (with `pom.xml`, at most 20 MB) onto the drop zone, or click to browse.
   - **Git**: a public `https://github.com/<owner>/<repo>` or `https://gitlab.com/...` URL. It is checked as you type.
2. **Pick a translator**: *Rules only* (free, offline, instant) or an LLM provider. Providers without a configured key are shown as *not configured* and cannot be picked.
3. **Advanced options** (collapsed): *Repair attempts* (0–5, default 3) bounds the verify → repair loop. *Generate tests* adds JUnit 5 tests for classes that had none. If the server sets `APP_API_KEY`, an API key field appears.
4. Press **Start migration** (or <kbd>Ctrl</kbd>+<kbd>Enter</kbd>). While the job runs:
   - the **stepper** shows analyze → plan → scaffold → translate → write tests → verify ⇄ repair → report, with the active agent pulsing and warnings marked
   - a live line shows the latest agent message and the elapsed time
   - the **Agent log** tab streams every event, filterable by level (all / warnings / errors)
5. **Overview tab**, when it finishes:
   - an **outcome banner** explains the result: `success` (compiles and all original tests pass), `partial` (compiles, some tests fail), `failed` (does not compile), `unverified` (no sandbox) or `error`
   - **KPI cards**: legacy patterns removed and original tests passing (ring gauges), files changed split into rules / LLM / repaired, time, LLM calls and tokens
   - **Legacy patterns by category**: before vs after bars for each pattern type
   - **Verification attempts**: each build and repair round with its result, and **LLM calls by agent**
6. **Files & diffs tab**: filter files (*Changed*, *LLM*, *Needs review*, *All*) or search them (<kbd>/</kbd>), then read a syntax-highlighted diff with line numbers in **Split** or **Unified** view. The notes above the diff say which rules were applied and why a file was repaired or fell back.
7. **Build output tab**: compiler errors and failing tests, plus the Maven log tail with a copy button.
8. **Download project** gets a zip with the Spring Boot 3 project and `MIGRATION_REPORT.json`. **Run again** repeats a sample run with the same settings, and the link button copies a shareable URL (`/#/jobs/<id>/<tab>`).
9. **Migrations** on the left lists earlier runs with their outcome; search it and click one to reopen its report.

A good first run: `bank-ledger` with *Rules only*, then the same sample with an LLM provider, and compare the legacy findings removed.

### Command line

```bash
python -m jakartify analyze samples/inventory-service                              # analysis only, prints JSON
python -m jakartify migrate samples/bank-ledger --provider rules --sandbox none   # offline, seconds
python -m jakartify migrate samples/bank-ledger --provider anthropic --sandbox docker --max-repairs 3
python -m jakartify migrate path/to/your-project --out out/your-project
python -m jakartify graph                                                          # agent graph as Mermaid
```

`migrate` streams progress, prints a JSON summary and writes the project to `out/<name>/`. Exit codes: `0` success or unverified, `1` the migrated build failed, `2` invalid input or configuration (for example a missing API key), with a one-line error instead of a traceback.

### REST API

```bash
curl -X POST localhost:8000/api/jobs -F sample=bank-ledger -F provider=rules     # -> {"id": "...", "status": "queued"}
curl localhost:8000/api/jobs/<id>                       # status and full report
curl "localhost:8000/api/jobs/<id>/events?after=0"      # agent log (poll with the last event id)
curl localhost:8000/api/jobs/<id>/files                 # per-file results
curl "localhost:8000/api/jobs/<id>/diff?path=src/main/java/com/acme/ledger/Account.java"
curl -OJ localhost:8000/api/jobs/<id>/download          # migrated project zip
```

All endpoints, fields and error codes: [docs/API.md](docs/API.md) or http://localhost:8000/docs. Errors always look like `{"detail": "<message>"}`.

### Monitoring

With Docker Compose, open Grafana at http://localhost:3000 and run a few migrations. The **Jakartify - Migration Pipeline** dashboard shows API traffic and latency, job outcomes and queue depth, time per agent stage, LLM tokens per agent, sandbox results and migration quality. Details and alert rules: [docs/MONITORING.md](docs/MONITORING.md).

## Architecture

### Today

```mermaid
flowchart LR
    UI[Web UI] -->|REST| API[FastAPI]
    API --> Store[(SQLite: jobs, events, file changes)]
    API --> Runner[Job runner thread pool]
    Runner --> Ingest[Ingest: zip / sample / git]
    Runner --> Graph
    subgraph Graph [LangGraph agent pipeline]
        A[analyze] --> P[plan] --> S[scaffold] --> T[translate] --> W[write_tests] --> V[verify]
        V -- build failed and budget left --> R[repair] --> V
        V -- passed / budget spent --> RP[report]
    end
    T & P & W & R -.-> LLM[LLM provider: Claude / OpenAI / Ollama]
    V --> SB[Sandbox: Docker mvn test, no network]
    subgraph Obs [Monitoring - docker compose]
        PROM[(Prometheus + alert rules)] --> GRAF[Grafana dashboard]
    end
    PROM -->|scrape /metrics every 5s| API
```

Everything above runs with one command, `docker compose up --build -d`. The API process exposes Prometheus metrics for HTTP traffic, the job queue, every agent stage, LLM tokens and the sandbox, and Grafana loads a ready-made dashboard ([docs/MONITORING.md](docs/MONITORING.md)).

### Target architecture (future scope)

How Jakartify scales from one container to a horizontally scaled service. Green boxes exist today; dashed amber boxes are planned. Each step is explained in [Future scope](#future-scope-scalability-and-production-readiness).

```mermaid
flowchart LR
    USERS["Browser / CLI / CI"] --> LB["Load balancer: Nginx or Traefik<br/>TLS, edge rate limiting"]
    LOCUST["Locust load tests<br/>fake LLM, no token cost"] -.-> LB
    LB --> API["FastAPI replicas<br/>stateless"]
    API -->|"live agent log over SSE"| USERS
    API --> PG[("PostgreSQL<br/>jobs, events, file changes")]
    API --> S3[("S3 / MinIO<br/>uploads, outputs, zips")]
    API -->|enqueue job| REDIS[("Redis<br/>job queue, rate limits, pub/sub events")]
    REDIS --> WORKERS
    subgraph WORKERS ["Worker pool: Celery or Arq"]
        PIPE["LangGraph agent pipeline<br/>parallel translation of independent files"]
    end
    PIPE --> PG
    PIPE --> S3
    PIPE --> GW["LLM gateway<br/>provider fallback, circuit breaker, per-job cost cap"]
    GW <--> CACHE[("Redis LLM cache<br/>prompt version + model + file hash")]
    GW --> LLM["Claude / OpenAI / Ollama"]
    PIPE --> SBX["Sandbox: one Kubernetes Job per build<br/>gVisor or Firecracker isolation"]
    subgraph OBS ["Observability"]
        PROM[("Prometheus")] --> GRAF["Grafana<br/>dashboards and SLOs"]
        PROM --> AM["Alertmanager<br/>Slack / PagerDuty"]
        OTEL["OpenTelemetry<br/>Tempo traces, Loki logs"] --> GRAF
    end
    API -.->|metrics| PROM
    PIPE -.->|metrics| PROM
    API -.->|traces, logs| OTEL
    PIPE -.->|traces, logs| OTEL
    PROM -.->|jakartify_jobs_queued| KEDA["KEDA autoscaler<br/>on Kubernetes + Helm"]
    KEDA -.->|scale workers| WORKERS

    classDef now fill:#e8f5e9,stroke:#2e7d32,color:#1b5e20
    classDef next fill:#fff8e1,stroke:#f9a825,stroke-dasharray:5 5,color:#5d4037
    class USERS,API,PIPE,LLM,PROM,GRAF now
    class LB,LOCUST,PG,S3,REDIS,GW,CACHE,SBX,AM,OTEL,KEDA next
```

| Agent | Uses an LLM? | What it does |
|---|---|---|
| **analyze** | no | Parses every file with tree-sitter, finds legacy patterns, builds the dependency graph and a topological migration order (main before tests) |
| **plan** | yes, with fallback | Decides which files need judgement work. Its JSON is validated with Pydantic; invalid output falls back to the rule-based plan, and invented paths are dropped |
| **scaffold** | no | Copies resources, adds a `@SpringBootApplication` entry point if missing |
| **translate** | yes, per file | Applies rules first, then the LLM only for files that need it, in dependency order, with already-migrated dependencies as context |
| **write_tests** | yes | Writes JUnit 5 tests for untested classes, riskiest first, with a fixed maximum per job |
| **verify** | no | Generates the Spring Boot 3 `pom.xml` from a template, then runs `mvn test` in the sandbox and parses compiler output and Surefire XML |
| **repair** | yes | Sends errors back with focused context. Original tests count as the specification, so it fixes production code. A generated test gets one fix, then is removed |
| **report** | no | Reports compile status, original-test pass rate, legacy findings before and after, files touched, tokens and duration |

More detail, including the sequence diagram, state model and ER diagram, is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Key decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| **Rules before LLM** | Most of a Java 8 to Boot 3 migration is mechanical. Rules are free, deterministic and testable, and cut the tokens sent to the LLM | Rules have to be written and maintained per pattern |
| **Build file from a template, not from the LLM** | One wrong Maven coordinate fails every module. Spring Boot's dependency management makes a template reliable | Unusual dependencies are copied over and may need manual version bumps |
| **Original tests are the specification** | Any migration can be made "green" by editing tests. The repair agent may only change production code for a failing original test, and a check rejects outputs that drop tests or assertions | Real bugs found by original tests need a human when the agent cannot fix them |
| **Generated tests are advisory** | Model-written tests can encode wrong expectations. They get one repair and are then removed, never forcing production changes | Less extra coverage when the model writes bad tests |
| **Two-phase Docker sandbox** | Model-written code never runs with network access. Phase 1 only resolves dependencies and compiles | Two container starts per verification (around 5–10 s overhead) |
| **Sequential, dependency-ordered translation** | Each file sees the *migrated* API of what it depends on, so signature changes (Date to LocalDate) carry through | Slower than translating files in parallel. Independent files could be parallelised (roadmap) |
| **Bounded repair loop** (default 3) | Cost and latency stay predictable. Failures are reported honestly rather than retried forever | Some fixable projects stop as "partial" |
| **tree-sitter instead of a Java 8 parser** | Migrated code may use records, `var` and switch expressions, which Java-8-only parsers reject | Syntax check only, not type checking. The compiler in the sandbox is the real check |
| **SQLite + thread pool** | One deployable unit, no external services | Single node. Switching to Postgres plus a queue only touches `api/store.py` and `api/runner.py` |

## Model approach and evaluation

Full write-up: **[docs/MODEL_AND_EVALUATION.md](docs/MODEL_AND_EVALUATION.md)**.

**No model is trained or fine-tuned, on purpose.** Jakartify uses pre-trained LLMs (Claude, OpenAI, or an open model such as Qwen2.5-Coder via Ollama) only for judgement work, inside a loop that checks every output and then proves the result with the compiler and the project's own tests. There is no dataset of *verified* Java 8 → Spring Boot 3 migrations to train on, and a fine-tuned model could not be evaluated honestly without one. The pipeline produces exactly that dataset as a by-product (each successful job is a verified before/after pair), which makes LoRA fine-tuning of an open code model the natural next step ([details](docs/MODEL_AND_EVALUATION.md#6-error-analysis-and-improvement-loop)).

| Aspect | How it is handled |
|---|---|
| Where models are used | Planner, translator, test writer and repair agent only. Analysis, mechanical rewrites, the build file and verification are deterministic |
| Configuration | Temperature 0 where supported, bounded tokens, 3 retries with backoff, at most 60 LLM files, 5 generated tests and 0–5 repairs per job |
| Prompts | Versioned in one file (`jakartify/prompts.py`, `PROMPT_VERSION`); every report records the version used |
| Guardrails | Each reply must parse, keep its package and types, and never drop test methods or assertions; JSON is schema-validated. Otherwise: one retry, then fall back to the rules output |
| Offline evaluation | Scripted LLM and sandbox test the repair loop, budgets, rejection and fallbacks on every commit |
| Benchmark | `benchmarks/run_benchmark.py` runs the real pipeline per provider and reports compile rate, original-test pass rate, legacy findings removed, repair rounds, tokens and time |
| Baseline | The `rules` provider (no model) is the control group. An LLM must remove more legacy patterns *without* lowering the test pass rate |
| Production | The same quality metrics per provider in Grafana (see [Monitoring](docs/MONITORING.md)) |

### Results

Rules-only baseline on the bundled samples, reproducible offline with `python benchmarks/run_benchmark.py --providers rules --sandbox none`:

| Sample | Legacy findings before → after | Removed | Original tests on Spring Boot 3 / Java 21 |
|---|---|---|---|
| bank-ledger | 35 → 20 | 42.9% | 14/14 pass |
| inventory-service | 28 → 15 | 46.4% | 5/5 pass (+ H2 repository test in CI) |
| order-routing | 18 → 4 | 77.8% | 9/9 pass |
| **Mean** | | **55.7%** | |

What the rules leave behind is the judgement work (Date/Calendar, Vector/Hashtable, raw JDBC, servlets, anonymous classes, `finalize()`), which is what the LLM agents are measured on:

```bash
python benchmarks/run_benchmark.py --providers rules anthropic --sandbox docker
```

> **LLM results:** run the command above with an API key and Docker, then paste the table from `benchmarks/results/<timestamp>.md` here.

## Configuration

All settings are environment variables. See [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | unset | Enables that translator in the UI and API |
| `ANTHROPIC_MODEL` / `OPENAI_MODEL` | `claude-sonnet-5-5` / `gpt-4o` | Model used by all agents |
| `OPENAI_BASE_URL` | unset | Any OpenAI-compatible server (Ollama, vLLM) |
| `SANDBOX` | `docker` | `docker`, `local` (mvn on this machine) or `none` |
| `SPRING_BOOT_VERSION` | `3.5.0` | Target Spring Boot parent version |
| `MAX_REPAIRS` | `3` | Upper bound on repair rounds |
| `METRICS_ENABLED` | `true` | Serve Prometheus metrics at `/metrics` |
| `APP_API_KEY` | unset | If set, jobs that use an LLM provider need header `X-API-Key`. The free rules baseline stays open, so a public demo cannot spend your LLM budget |

## Project structure

```
jakartify/
  analyzer.py      static analysis, legacy-pattern detection, dependency graph, migration order
  rules.py         deterministic rewrites (jakarta, JUnit 4→5, boxed constructors, StringBuffer)
  agents.py        the LangGraph nodes and the output checks
  graph.py         graph wiring (python -m jakartify graph prints it as Mermaid)
  prompts.py       all prompts, versioned in one place
  scaffold.py      Spring Boot 3 pom.xml and Application class
  sandbox.py       Docker / local Maven runners, compiler and Surefire parsing
  metrics.py       Prometheus metrics (HTTP, jobs, agent stages, LLM, sandbox, quality)
  ingest.py        safe zip extraction, sample copy, git clone allowlist
  llm/             provider-neutral client, Anthropic, OpenAI-compatible, usage metering
  api/             FastAPI app, SQLite store, background runner, response schemas
web/               static UI (HTML/CSS/JS, no build step, CSP-friendly)
samples/           three legacy Java 8 projects with JUnit 4 tests
benchmarks/        benchmark harness and repo list
monitoring/        Prometheus config + alert rules, Grafana datasource and dashboard
tests/             99 pytest tests, 95% coverage (see Testing)
docs/              architecture, API, requirements, model approach and evaluation, monitoring, deploy, demo script
```

The core package (`jakartify/`, without `api/`) has no web dependencies: the CLI, the API and the benchmark all call the same `run_migration()`. Dependencies point one way (`api` → `pipeline` → `agents` → `analyzer` / `rules` / `sandbox` / `llm`), and external systems (LLM providers, Maven, Docker, git) sit behind small interfaces that tests replace with fakes.

## Testing

**99 automated tests, 95% line coverage, run offline in about 5 seconds.** No API key, Docker or Maven is needed: the LLM and the build sandbox are replaced with scripted fakes where needed, and everything else runs for real (tree-sitter parsing, rule rewrites, the LangGraph pipeline, FastAPI, SQLite, zip handling).

```bash
pytest                                   # all tests
pytest --cov --cov-report=term           # with coverage (fails below 90%)
pytest --cov --cov-report=html           # browsable report in htmlcov/index.html  (or: make coverage)
make lint                                # ruff lint + format check
```

### What is tested

| Test module | Tests | What it covers |
|---|---|---|
| `test_api.py` | 21 | Real end-to-end jobs through the API (sample and zip upload), validation errors, upload size limit, path traversal on the diff endpoint, API-key protection, restart recovery, a crashing job failing safely, Prometheus metrics |
| `test_ingest.py` | 10 | Zip-slip, absolute paths, symlinks and zip bombs rejected; nested project roots; Git URL allowlist; sample names |
| `test_config_and_errors.py` | 9 | Invalid settings fail fast; `git clone` failure, timeout and missing git; injection-safe clone arguments; the API's catch-all 500 returns JSON with no internals |
| `test_providers.py` | 9 | Anthropic and OpenAI adapters map text and token usage; transient errors retried with exponential backoff; auth and programming errors not retried; provider factory and key checks |
| `test_agents.py` | 8 | The agent loop with a scripted LLM: translate → fail → repair → pass; repair budget; invalid LLM output rejected; failing generated test quarantined; invalid planner output falls back; planner cannot invent files |
| `test_sandbox_runners.py` | 8 | Docker isolation flags (`--network none` for tests, `--cap-drop ALL`, limits); two-phase run; compile failure stops early; timeouts; offline-miss retry; missing Maven |
| `test_cli.py` | 7 | `analyze`, `migrate` and `graph` commands; clear errors and exit codes for missing `pom.xml`, missing API key and out-of-range options |
| `test_analyzer.py` | 6 | Legacy-pattern detection, dependency graph, migration order with cycles |
| `test_rules.py` | 6 | Each rewrite rule, idempotence, braces inside strings and comments |
| `test_scaffold.py` | 6 | Generated Spring Boot 3 `pom.xml` and application class |
| `test_llm_utils.py` | 5 | Extracting code and JSON from model replies |
| `test_sandbox_parsing.py` | 4 | Maven compiler output and Surefire XML parsing (real fixtures) |

### Coverage

| Module | Coverage | | Module | Coverage |
|---|---|---|---|---|
| `api/store.py`, `api/schemas.py` | 100% | | `api/app.py`, `api/runner.py`, `cli.py` | 97% |
| `llm/` (base, factory, providers) | 100% | | `analyzer.py`, `sandbox.py`, `pipeline.py` | 96% |
| `config.py`, `graph.py`, `models.py`, `prompts.py` | 100% | | `ingest.py`, `scaffold.py` | 93% |
| `java_syntax.py` | 98% | | `agents.py` | 92% |
| | | | `metrics.py` | 91% |
| | | | `rules.py` | 89% |
| **Total** | **95%** (1,921 statements) | | | |

CI fails if total coverage drops below 90%. The coverage report is uploaded as a build artifact.

### Continuous Integration

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request:

| Job | What it proves |
|---|---|
| Lint and unit tests | `ruff` lint and format, all 99 tests, coverage of at least 90% |
| Samples are green on Java 8 | The legacy samples really pass their own tests before migration |
| Rules-only migration builds on Spring Boot 3 / Java 21 | Each sample is migrated and `mvn test` passes on the target platform |
| Docker image, compose stack and monitoring config | The image builds, the stack starts, and the API, `/metrics`, Prometheus and Grafana respond |

## Security

- Zip uploads are checked for path traversal, symlinks, entry count and unpacked size. Uploads are limited to 20 MB.
- Git sources are limited to `https://github.com` and `https://gitlab.com`, shallow-cloned with prompts disabled, and `.git` is removed.
- Generated code runs only in the sandbox. In Docker mode, tests run without network, with limits on CPU, memory and processes, all capabilities dropped and `no-new-privileges` set.
- API keys come only from environment variables. They are never logged or stored, and `.env` is git-ignored.
- Optional `APP_API_KEY` for LLM-backed jobs, compared in constant time.
- The diff endpoint only serves paths recorded for the job. Job IDs are UUIDs.
- The UI builds all content with `textContent` (no `innerHTML`) and is served with a strict Content-Security-Policy, `X-Frame-Options: DENY` and `nosniff`.
- Inputs are validated on both the client and the server, with clear error messages.

## Limitations and roadmap

- Maven single-module projects only. Gradle and multi-module builds are next.
- Java only. A COBOL to Java front end would reuse the same plan/translate/verify loop.
- Translation is sequential. Independent files could be translated in parallel.
- No semantic diffing yet. Behaviour equivalence relies on the project's tests, so weakly tested projects get weaker guarantees (which is why the test-writer agent exists).
- `war` packaging becomes an executable Spring Boot jar.
- Single node: SQLite, an in-process thread pool and local disk. The plan to scale out is below.

## Future scope: scalability and production readiness

The [target architecture](#target-architecture-future-scope) diagram shows where each item fits. The metrics that are already in place give a baseline, so every change can be measured before and after.

| # | Idea | Why it matters for Jakartify | How it is measured |
|---|---|---|---|
| 1 | **Redis + worker queue** (Celery or Arq) | Jobs run on a thread pool inside the API process, so a long Maven build competes with web requests and a restart loses queued jobs. A Redis queue separates the API from the workers, and both scale on their own | `jakartify_jobs_queued`, job p95 duration, API p95 latency while jobs run |
| 2 | **Redis LLM response cache** | Re-running a migration (or a benchmark) sends the same file with the same prompt again. Keying on prompt version + model + file hash makes repeat runs almost free | Cache hit rate, `jakartify_llm_tokens_total` before and after |
| 3 | **Live updates over SSE with Redis pub/sub** | The UI polls `/events` every 1.5 s per open tab. Pushing events cuts request volume and latency | `jakartify_http_requests_total` on `/events` |
| 4 | **PostgreSQL + S3/MinIO** | SQLite and the local `/data` folder tie the app to one machine. Moving state out makes API replicas stateless. Only `api/store.py` and `api/runner.py` change | Replicas can be added and removed with no lost jobs |
| 5 | **Load balancer** (Nginx or Traefik) | Spreads traffic over API replicas, ends TLS and rate-limits at the edge before requests reach paid LLM jobs | Request rate and 5xx rate per replica |
| 6 | **Locust load tests** | Simulated users browse samples, submit rules-only jobs and poll for results, with a fake LLM so tests cost nothing. Grafana shows where the system saturates | p95 latency and queue depth at 50 / 200 / 500 users |