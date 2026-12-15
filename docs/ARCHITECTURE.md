# Architecture

## Components

```mermaid
flowchart TB
    subgraph Client
        UI["web/ (HTML + JS, polls the API)"]
        CLI["python -m jakartify (CLI)"]
        BENCH["benchmarks/run_benchmark.py"]
    end
    subgraph Server["FastAPI process"]
        APP["api/app.py: validation, auth, endpoints"]
        RUN["api/runner.py: ThreadPoolExecutor"]
        STORE["api/store.py: SQLite (WAL)"]
    end
    subgraph Core["jakartify core (no web dependencies)"]
        ING["ingest.py"]
        PIPE["pipeline.py"]
        GRAPH["graph.py (LangGraph)"]
        AG["agents.py"]
        AN["analyzer.py + java_syntax.py"]
        RU["rules.py"]
        SC["scaffold.py"]
        SB["sandbox.py"]
        LLM["llm/ (provider-neutral)"]
    end
    UI --> APP
    APP --> STORE
    APP --> RUN --> ING
    RUN --> PIPE
    CLI --> PIPE
    BENCH --> PIPE
    PIPE --> GRAPH --> AG
    AG --> AN & RU & SC & SB & LLM
    SB --> DOCKER[("Docker: maven:3.9-eclipse-temurin-21")]
    LLM --> PROVIDERS[("Anthropic / OpenAI / Ollama / vLLM")]
```

The core package does not depend on the web layer. The CLI, the API and the benchmark all call the same `run_migration()` function, so what the benchmark measures is exactly what users get.

## Agent graph

Generated from the running code with `python -m jakartify graph`:

```mermaid
graph TD;
    __start__([start]) --> analyze;
    analyze --> plan;
    plan --> scaffold;
    scaffold --> translate;
    translate --> write_tests;
    write_tests --> verify;
    verify -.->|compile_failed / tests_failed and budget left| repair;
    verify -.->|passed / skipped / error / budget spent / stuck| report;
    repair --> verify;
    report --> __end__([end]);
```

### Routing after `verify`

| Build status | LLM configured? | Attempts < max? | Next |
|---|---|---|---|
| `passed` / `skipped` | any | any | report |
| `error` (timeout, Docker missing) | any | any | report (an LLM cannot fix infrastructure) |
| `compile_failed` / `tests_failed` | no (rules-only) | any | report |
| `compile_failed` / `tests_failed` | yes | yes, and the last repair changed something | repair |
| `compile_failed` / `tests_failed` | yes | no, or repair was stuck | report |

## Job sequence

```mermaid
sequenceDiagram
    participant U as Browser
    participant A as FastAPI
    participant DB as SQLite
    participant W as Worker thread
    participant G as LangGraph agents
    participant L as LLM
    participant S as Docker sandbox

    U->>A: POST /api/jobs (zip | sample | git_url, provider)
    A->>A: validate (one source, provider configured, size, URL allowlist)
    A->>DB: insert job (queued)
    A->>W: submit
    A-->>U: 202 {id}
    W->>DB: status = running
    W->>W: ingest (safe unzip / copy / shallow clone)
    W->>G: run_migration()
    G->>G: analyze (tree-sitter, patterns, dependency order)
    G->>L: plan (JSON, validated)
    G->>G: scaffold
    loop each file in dependency order
        G->>G: apply rules
        opt needs judgement work
            G->>L: translate (file + migrated dependencies)
            G->>G: check invariants, retry once with feedback
        end
    end
    G->>L: write tests for untested classes
    loop until passed or budget spent
        G->>S: phase 1: resolve dependencies + compile (network on)
        G->>S: phase 2: mvn -o test (network none)
        S-->>G: compiler output + Surefire XML
        opt failed
            G->>L: repair targeted files
        end
    end
    G-->>W: report
    W->>DB: file changes, report, status = completed
    loop every 1.5 s while running
        U->>A: GET /api/jobs/{id} + /events?after=n
    end
    U->>A: GET /api/jobs/{id}/diff?path=..., /download
```

## State passed between agents

`MigrationState` (a `TypedDict` in `agents.py`) is the single object that flows through the graph:

| Key | Written by | Meaning |
|---|---|---|
| `analysis` | analyze | inventory, findings, dependency edges, order |
| `original` | analyze | original source of every Java file (never modified) |
| `files` | translate, write_tests, repair | current source of every Java file |
| `plan` | plan | validated `MigrationPlan` |
| `file_log` | all | per-file status (`migrated`, `fallback`, `repaired`, `quarantined`...), rules applied, LLM used, notes |
| `generated_tests` / `quarantined_tests` | write_tests, repair | paths of model-written tests |
| `verify`, `history` | verify | latest `VerifyResult` and one row per attempt |
| `attempts`, `repair_counts`, `stuck` | repair | loop control |
| `report` | report | final metrics |

## Trust boundary: checking LLM output

Every LLM reply is treated as untrusted input (`check_invariants` in `agents.py`):

1. Extract the fenced code block (`extract_code`) or the JSON (`extract_json` + Pydantic).
2. Parse with tree-sitter. Any syntax error rejects the reply.
3. The package must be unchanged and every original top-level type must still exist.
4. For original test files: the count of `@Test` methods and the count of assertion calls must not decrease.
5. Generated tests must declare the requested class name, use the class-under-test's package, and must not use `@SpringBootTest`.
6. On rejection: one retry with the reason as feedback, then fall back to the rules output and record the reason in the file log.

The planner can never add or drop files: its plan is merged into the rule-based plan, and unknown paths are ignored and reported.

## Sandbox

| Mode | Where Maven runs | Network during tests | Use |
|---|---|---|---|
| `docker` | throwaway `maven:3.9-eclipse-temurin-21` container, shared `~/.m2` volume | **none** (phase 2) | local development, benchmark |
| `local` | `mvn` on the host or inside the app container | host network | single-container deployment, CI |
| `none` | nowhere | n/a | offline demo, unit tests |

Docker flags: `--memory 1g --cpus 2 --pids-limit 512 --cap-drop ALL --security-opt no-new-privileges --network none`. Each phase has a timeout (default 600 s). `target/` is deleted before each run so stale Surefire reports cannot give a false pass. If an offline test run is missing a plugin artifact, it is retried once with network and a warning is logged.

When the app itself runs in Docker and talks to the host's Docker daemon, set `SANDBOX_HOST_DATA_DIR` so that bind-mount paths are translated to host paths.

## Data model

```mermaid
erDiagram
    JOBS ||--o{ JOB_EVENTS : emits
    JOBS ||--o{ FILE_CHANGES : produces
    JOBS {
        text id PK "UUID"
        text status "queued | running | completed | failed"
        text source_kind "upload | sample | git"
        text source_name
        text provider "rules | anthropic | openai"
        text options "JSON: max_repairs, generate_tests, ..."
        text created_at
        text updated_at
        text error "user-facing message"
        text report "JSON: final metrics"
    }
    JOB_EVENTS {
        int id PK "autoincrement, used as the polling cursor"
        text job_id FK
        text ts
        text stage "ingest | analyze | plan | ... | report | error"
        text level "info | warn | error"
        text message
    }
    FILE_CHANGES {
        text job_id PK, FK
        text path PK "relative, POSIX"
        text kind "main | test | generated_test"
        text status "unchanged | migrated | fallback | repaired | added | quarantined"
        int llm_used
        text rules "JSON list"
        text notes "JSON list"
    }
```

Source code is kept on disk, not in the database: `data/jobs/<id>/{source, output, migrated.zip}`. The diff endpoint reads both trees. When the server starts, jobs left `queued` or `running` are marked failed so the UI never shows a job that will never finish.

## Error handling

| Failure | Behaviour |
|---|---|
| Bad upload (not a zip, unsafe path, too big, no `pom.xml`) | 422/413 at submit, or job `failed` with a clear message |
| Provider without an API key | 422 at submit: "Provider 'anthropic' is not configured" |
| LLM timeout / 5xx / rate limit | SDK retries plus our own backoff (3 attempts). Auth and bad-request errors are not retried. The file falls back to the rules output |
| Invalid LLM output | One retry with feedback, then fallback (see the trust boundary above) |
| Build timeout / Docker missing | `verify` returns `error`, repair is skipped, report says so |
| Unexpected exception | Logged server-side with a trace. The job shows only `Internal error: <Type>` |
| Server restart mid-job | Job marked failed on next start |
