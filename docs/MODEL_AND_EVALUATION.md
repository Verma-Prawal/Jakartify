# Model approach and evaluation

This document explains which models Jakartify uses, why it does **not** train or fine-tune a model, how model output is controlled, and how the system is evaluated, offline, in CI and in production.

## 1. Approach: a pre-trained LLM inside a verified loop, not a trained model

Jakartify uses pre-trained LLMs (Anthropic Claude, OpenAI, or an open model such as Qwen2.5-Coder served by Ollama or vLLM) for the judgement parts of a migration. It does not train or fine-tune its own model. That was a deliberate decision:

| Option | Considered because | Why it was not chosen (yet) |
|---|---|---|
| Train a model from scratch | Full control | Needs millions of paired Java 8 → Spring Boot 3 examples and large compute. Not justified for this problem |
| Fine-tune an open code model (LoRA on Qwen2.5-Coder) | Lower cost per call, can run on-premises | No labelled dataset of *verified* migrations exists yet. Fine-tuning without one cannot be evaluated honestly. The pipeline below collects that dataset as a by-product (see §6) |
| **Pre-trained LLM + deterministic rules + build verification** (chosen) | Strong code models already know Java and Spring well. The real risk is *unverified* output, not model knowledge | Each call costs tokens, which is why rules run first and the repair loop is bounded |

The core idea: **the model does not need to be right every time, because every output is checked and the final result is proven by compiling the project and running its own tests.** Model quality then shows up as measurable numbers (compile rate, test pass rate, repairs needed), which is what the evaluation below measures.

## 2. Where models are used, and where they are not

| Stage | Model? | Why |
|---|---|---|
| analyze | No: tree-sitter parser | Inventory, 12 legacy-pattern categories and dependency order must be exact and reproducible |
| rules | No: deterministic rewrites | `javax`→`jakarta`, JUnit 4→5, boxed constructors, `StringBuffer`. Free, testable, never hallucinates. Cuts the tokens sent to the model |
| plan | Yes (planner) | Decides which files need judgement work. Output is JSON validated by Pydantic |
| translate | Yes (translator), only for files that need it | Date/Calendar → `java.time`, Vector/Hashtable → collections, JDBC → `JdbcTemplate`, servlets → `@RestController` |
| write_tests | Yes (test writer) | Adds JUnit 5 tests for classes that had none (up to 5 per job) |
| verify | No: Maven in a sandbox | The compiler and the project's tests are the ground truth |
| repair | Yes (repair) | Gets compiler and test errors back, fixes production code |
| scaffold / pom | No: template | One wrong Maven coordinate breaks the whole build, so the model never writes it |

## 3. Model configuration

| Setting | Value | Reason |
|---|---|---|
| Providers | `anthropic` (default model `claude-sonnet-5-5`), `openai` (`gpt-4o`), any OpenAI-compatible server | Provider-neutral interface (`jakartify/llm/base.py`); switch with an environment variable |
| Temperature | `0` for OpenAI-compatible models; the Anthropic default (current SDKs reject the parameter) | Reproducibility. Output is validated either way |
| Max tokens | 8000 per file, 6000 for the plan | A whole file fits in one reply |
| Retries | 3 attempts with exponential backoff (1 s, 2 s); auth/bad-request errors are not retried | `jakartify/llm/providers.py`, tested in `tests/test_providers.py` |
| Cost ceiling | At most 60 files sent to the LLM per job, 5 generated tests, 0–5 repair rounds (default 3) | Predictable cost and latency |
| Prompt versioning | All prompts live in `jakartify/prompts.py` with `PROMPT_VERSION` (currently `2026-12-13.1`) | Every report records which prompt version produced it, so results stay comparable over time |

### Prompt design

Each agent has one system prompt with hard rules, and a user prompt with exactly the context it needs:

- **Translator:** return the *complete* file in one code block; keep package and type names; preserve behaviour; for tests, keep every test method and assertion. It receives the already-migrated files this file depends on, so a signature change (for example `Date` → `LocalDate`) carries through to the callers.
- **Repair:** *the original tests are the specification.* When an original test fails, fix production code, never the expected values.
- **Test writer:** plain, deterministic JUnit 5 unit tests only: no `@SpringBootTest`, network, files or sleeps.
- **Planner:** plan only judgement work (mechanical changes are already done) and reply with JSON matching a schema.

## 4. Guardrails: model output is untrusted input

Every reply passes `check_invariants` (`jakartify/agents.py`) before it is used:

1. Extract the code block or JSON. JSON must validate against the Pydantic schema.
2. Parse with tree-sitter. Any syntax error rejects the reply.
3. The package must not change, and every original top-level type must still exist.
4. For test files, the number of `@Test` methods and assertion calls must not go down.
5. Generated tests must use the requested class name and package, and must not use `@SpringBootTest`.
6. On rejection: one retry with the reason as feedback, then fall back to the rules-only output and record why in the report.

The planner cannot add or drop files: its plan is merged into the rule-based plan and invented paths are ignored. A generated test that still fails after one repair is quarantined (removed); production code is never changed to satisfy a test the model invented.

## 5. Evaluation

Evaluation happens at three levels, from fast and deterministic to slow and realistic.

### 5.1 Offline: the agent logic with a scripted model (every commit)

`tests/test_agents.py` replaces the LLM and the sandbox with scripted fakes, so the *control logic around the model* is tested deterministically, in seconds and for free:

| Behaviour | Test |
|---|---|
| A failing build triggers repair, and the build then passes | `test_translate_repair_then_success` |
| Output that drops a test, changes the package or breaks syntax is rejected and falls back | `test_llm_output_that_breaks_invariants_is_rejected`, `test_check_invariants` |
| The repair budget is never exceeded | `test_repair_budget_is_respected` |
| A failing generated test is quarantined, not forced | `test_failing_generated_test_is_quarantined_not_forced` |
| Invalid planner output falls back to the rule-based plan; the planner cannot invent files | `test_invalid_planner_output_falls_back_to_rule_based_plan`, `test_planner_cannot_invent_files` |
| Transient provider errors are retried, permanent ones are not | `tests/test_providers.py` |

### 5.2 Benchmark: end-to-end quality per provider (`benchmarks/run_benchmark.py`)

The benchmark runs the real pipeline over the repositories in `benchmarks/repos.yaml` for each provider and writes a JSON file plus a Markdown table to `benchmarks/results/`.

**Dataset.** Three bundled Java 8 Maven projects with passing JUnit 4 suites, chosen to cover all 12 legacy-pattern categories:

| Project | Java files (tests) | Legacy findings | What it exercises |
|---|---|---|---|
| bank-ledger | 9 (3) | 35 | Date/Calendar, Hashtable/Enumeration, JUnit 4 `expected`, anonymous classes |
| inventory-service | 6 (2) | 28 | Raw JDBC, `HttpServlet`, `javax`, `StringBuffer` |
| order-routing | 7 (2) | 18 | Vector, `finalize()`, boxed constructors, resources |

External repositories can be added, pinned to a commit (instructions are in `repos.yaml`). Each must be green on Java 8 first, or its result means nothing.

**Metrics.**

| Metric | Definition | Why it matters |
|---|---|---|
| Compile rate | Migrated projects that compile on Spring Boot 3 / Java 21 | Minimum bar |
| All-original-tests pass rate | Projects where every original test class is green after migration | **Primary metric: behaviour preserved** |
| Original test classes passing | Per project | Partial credit |
| Legacy findings removed | `(before − after) / before`, using the same detector as the analyzer | How modern the result is |
| Repair rounds | Verify → repair iterations used | First-try quality of the model |
| LLM calls and tokens | From the usage meter | Cost |
| Duration | Wall-clock time per job | Latency |

**Baseline.** The `rules` provider is the control group: the same pipeline with no model. Any LLM provider has to beat it on legacy findings removed *without* lowering the test pass rate.

**Results (rules-only baseline, reproducible offline):**

```bash
python benchmarks/run_benchmark.py --providers rules --sandbox none
```

| Repo | Legacy findings before → after | Removed | LLM calls |
|---|---|---|---|
| bank-ledger | 35 → 20 | 42.9% | 0 |
| inventory-service | 28 → 15 | 46.4% | 0 |
| order-routing | 18 → 4 | 77.8% | 0 |
| **Mean** | | **55.7%** | 0 |

With a real Maven build on Java 21 (CI job `samples-migrated`), the rules-only migrations are expected to compile and pass their original tests (14/14, 5/5 and 9/9 test methods, as recorded in the README). Re-check this on your own CI run before quoting it.

What remains after the rules is exactly the judgement work: Date/Calendar, Vector/Hashtable, raw JDBC, servlets, anonymous classes, `finalize()`. That is the part the LLM agents are measured on:

```bash
# needs ANTHROPIC_API_KEY (or OPENAI_API_KEY) in .env, and Docker for the isolated sandbox
python benchmarks/run_benchmark.py --providers rules anthropic --sandbox docker
```

> **LLM results:** run the command above and paste the generated table from `benchmarks/results/<timestamp>.md` here. No LLM numbers are shown until they come from a real run.

### 5.3 CI: real compilers, real tests (every push)

`.github/workflows/ci.yml` proves the evaluation data and the output:

1. `samples-original`: each sample passes its own tests on **Java 8**, so the baseline is valid.
2. `samples-migrated`: each sample is migrated (rules) and `mvn test` passes on **Spring Boot 3 / Java 21**.
3. `python`: lint and 99 tests with a coverage gate of 90% (currently 95%).
4. `docker`: the image builds, the Compose stack starts, and the API, metrics, Prometheus and Grafana answer.

### 5.4 Production: online evaluation with Prometheus and Grafana

The same quality metrics are tracked live per provider (`docs/MONITORING.md`): success rate, original test classes passing, legacy findings removed, repair rounds, LLM tokens and latency per agent, and rejected outputs (`fallback` file status). A drop after a model or prompt change shows up on the dashboard, and `PROMPT_VERSION` in each report says which prompt produced which result.

## 6. Error analysis and improvement loop

Each report (`MIGRATION_REPORT.json`) keeps what is needed to analyse failures:

- per-file status (`migrated`, `fallback`, `repaired`, `quarantined`) and the rejection reason for every fallback
- compile errors and failing tests with messages, for every verify attempt (`history`)
- the plan, tokens per agent and prompt version

The improvement loop is: run the benchmark → group failures by cause (rejected output, compile error type, failing test) → change a rule or prompt, bump `PROMPT_VERSION` → re-run the benchmark and compare.

**Path to fine-tuning (future scope).** Every successful job produces a verified training pair: (legacy file, migrated file that compiles and passes the original tests). Collected across many repositories, these pairs form a dataset to LoRA-fine-tune an open code model (for example Qwen2.5-Coder). That model would then be evaluated with the same benchmark on held-out repositories, against the same rules baseline and API models. Only verified pairs would be used, so the model learns from proven migrations, not from its own unverified guesses.

## 7. Known limitations

- Three bundled projects are a small benchmark. Results show the method works; they are not a statistically strong comparison between models. Add pinned external repositories for that.
- Behaviour equivalence is only as strong as the project's tests. Weakly tested projects get weaker guarantees, which is why the test-writer agent exists.
- LLM output is not fully deterministic, even at temperature 0. Benchmark each provider several times before comparing small differences.
