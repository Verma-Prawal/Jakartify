# Requirements and how each is checked

Written in the Must / Should / Could format, with an acceptance check for each item and the automated test that proves it.

## Must

| # | Requirement | How it's checked | Automated test |
|---|---|---|---|
| M1 | Accept a legacy Maven project as a zip upload, a bundled sample, or a public Git URL, and reject anything else with a clear message | Submitting with no source shows *"Please provide exactly one source: a .zip upload, a sample, or a Git URL."*; an `http://` or non-GitHub/GitLab URL is refused | `test_api.py::test_validation_errors`, `test_ingest.py::test_git_url_allowlist` |
| M2 | Analyze the project: list files, detect Java 8 legacy patterns, order files so dependencies migrate first | `analyze` on bank-ledger finds 9 files, 3 tests, and puts `Transaction` before `Account` before `LedgerService`, with tests last | `test_analyzer.py` |
| M3 | Migrate to Spring Boot 3 / Java 21: jakarta namespace, JUnit 5, Spring Boot parent pom, application entry point | Migrated tests import `org.junit.jupiter`; pom has `spring-boot-starter-parent` 3.x and no `junit:junit` / `javax.*` | `test_rules.py::test_junit4_to_junit5_full`, `test_scaffold.py`, CI `samples-migrated` |
| M4 | Multi-agent pipeline (analyze, plan, translate, write tests, verify, repair) with LLM-backed judgement work | A failing build triggers the repair agent; after a fix the build passes and the report shows `repair_attempts = 1` | `test_agents.py::test_translate_repair_then_success` |
| M5 | Verify by compiling and running tests in an isolated sandbox | Report shows build status, tests run/passed, compile errors; Docker phase 2 runs with `--network none` | `test_sandbox_parsing.py`, CI `samples-migrated` (real Maven) |
| M6 | Report: compile status, original tests passing, legacy patterns before/after, cost | `GET /api/jobs/{id}` returns `build`, `original_tests`, `modernization`, `llm_usage` | `test_api.py::test_sample_job_end_to_end` |

## Should

| # | Requirement | How it's checked | Automated test |
|---|---|---|---|
| S1 | Never accept an LLM output that breaks the code or weakens tests | An output that changes the package, drops a test method or removes assertions is rejected and the file falls back to the rules output | `test_agents.py::test_llm_output_that_breaks_invariants_is_rejected`, `::test_check_invariants` |
| S2 | Generated tests must not force wrong behaviour | A generated test that still fails after one repair is quarantined and production code is untouched | `test_agents.py::test_failing_generated_test_is_quarantined_not_forced` |
| S3 | Bounded cost and latency | With `max_repairs = 2` and a build that never passes, exactly 3 verifications run | `test_agents.py::test_repair_budget_is_respected` |
| S4 | Web UI with live progress, per-file diffs and download | Stage tracker and agent log update while running; clicking a file shows the diff; download returns a zip containing `pom.xml` and `MIGRATION_REPORT.json` | `test_api.py::test_sample_job_end_to_end`, manual demo |
| S5 | Works offline without any API key | `provider=rules` completes and reports legacy findings removed | `test_agents.py::test_rules_only_never_attempts_repair`, `test_api.py`, `test_cli.py` |
| S6 | Safe handling of untrusted input | Zip-slip, symlinks and zip bombs rejected; diff path traversal returns 404; API key enforced when configured | `test_ingest.py`, `test_api.py::test_not_found_and_traversal`, `::test_api_key_protects_paid_providers` |
| S7 | Robust to model and infrastructure failures | Invalid planner output falls back to the rule-based plan; provider outages are retried with backoff, bad keys are not; build timeouts and missing tools are reported, not crashed on; unexpected errors return a generic message | `test_agents.py::test_invalid_planner_output_falls_back_to_rule_based_plan`, `test_providers.py`, `test_sandbox_runners.py`, `test_config_and_errors.py` |

## Could

| # | Requirement | How it's checked |
|---|---|---|
| C1 | Benchmark across repositories and providers | `python benchmarks/run_benchmark.py` writes a JSON + Markdown table with compile rate, original-test pass rate and legacy findings removed |
| C2 | Local open models | `OPENAI_BASE_URL=http://localhost:11434/v1` with an Ollama model shows "OpenAI / OpenAI-compatible" as available |
| C3 | Deployable as one container | `docker compose up` serves the UI on :8000 and migrates samples with `SANDBOX=local` |
| C4 | Documentation | README with setup, usage, testing, decisions and AI usage; architecture, ER and sequence diagrams; API reference; model approach and evaluation (`docs/MODEL_AND_EVALUATION.md`); monitoring guide |
| C5 | Observability | `docker compose up` starts Prometheus and Grafana; `/metrics` reports jobs, agent stages, LLM usage and quality (`test_api.py::test_metrics_endpoint_reports_jobs_and_routes`) |
