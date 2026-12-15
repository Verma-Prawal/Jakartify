#!/usr/bin/env bash
# Creates the repository as a series of small, meaningful commits under YOUR git identity
# (git config user.name / user.email), in the order the project is layered.
# Run once from the repository root, on a fresh checkout that has no .git yet:
#
#   bash scripts/init_git_history.sh
#   git remote add origin git@github.com:<you>/jakartify.git && git push -u origin main
#
# Read each commit's files before pushing: you will be asked about any of them in the video.
set -euo pipefail

if [ -d .git ]; then
  echo "A .git directory already exists; aborting so existing history is not touched." >&2
  exit 1
fi
if [ -f .env ]; then
  echo "Note: .env exists and is git-ignored; it will not be committed."
fi

git init -q -b main

commit() {
  local msg="$1"; shift
  git add -- "$@"
  if [ -n "${CO_AUTHOR:-}" ]; then
    git commit -q -m "$msg" -m "$CO_AUTHOR"   # optional trailer, e.g. CO_AUTHOR="Co-Authored-By: Name <email>"
  else
    git commit -q -m "$msg"
  fi
  echo "  $(git log -1 --format='%h %s')"
}

# Layered so that every commit imports and its tests pass on their own.
commit "chore: project skeleton, dependencies and settings" \
  pyproject.toml requirements.txt requirements-dev.txt .gitignore .gitattributes .env.example \
  jakartify/__init__.py jakartify/config.py
commit "feat(samples): add three legacy Java 8 Maven projects with JUnit 4 tests" samples
commit "feat(analyzer): tree-sitter outline, legacy pattern detection and migration order" \
  jakartify/models.py jakartify/java_syntax.py jakartify/analyzer.py
commit "feat(rules): deterministic javax->jakarta, JUnit 4->5, boxed constructors, StringBuffer" jakartify/rules.py
commit "feat(scaffold): generate Spring Boot 3 pom and application entry point" jakartify/scaffold.py
commit "feat(llm): provider-neutral client with retries for Anthropic and OpenAI-compatible servers" jakartify/llm
commit "feat(sandbox): two-phase Docker Maven runner with compiler and Surefire parsing" jakartify/sandbox.py
commit "feat(metrics): Prometheus instruments for jobs, agent stages, LLM calls and sandbox runs" jakartify/metrics.py
commit "feat(agents): LangGraph pipeline with planner, translator, test writer, verifier and repair loop" \
  jakartify/prompts.py jakartify/agents.py jakartify/graph.py jakartify/pipeline.py
commit "feat(cli): migrate, analyze and graph commands with clear errors and exit codes" \
  jakartify/cli.py jakartify/__main__.py jakartify/ingest.py
commit "test: rules, analyzer, scaffold, sandbox, LLM providers, agent loop and CLI" \
  tests/__init__.py tests/conftest.py tests/fixtures tests/test_rules.py tests/test_analyzer.py \
  tests/test_scaffold.py tests/test_sandbox_parsing.py tests/test_sandbox_runners.py tests/test_agents.py \
  tests/test_llm_utils.py tests/test_providers.py tests/test_ingest.py tests/test_cli.py
commit "feat(api): FastAPI endpoints, SQLite job store, background runner and /metrics" jakartify/api
commit "feat(web): migration UI with live agent log, metrics and per-file diffs" web
commit "test(api): end-to-end jobs, validation, limits, traversal, auth, metrics and error handling" \
  tests/test_api.py tests/test_config_and_errors.py
commit "feat(bench): benchmark harness comparing providers against a rules-only baseline" benchmarks
commit "feat(monitoring): Prometheus scrape config, alert rules and provisioned Grafana dashboard" monitoring
commit "build: Dockerfile, compose stack with monitoring, Makefile and CI with coverage gate" \
  Dockerfile docker-compose.yml .dockerignore Makefile .github
commit "docs: README, architecture, API, model evaluation, monitoring, deploy guide and demo script" \
  README.md docs scripts

if [ -n "$(git status --porcelain)" ]; then
  echo "Files not yet committed (review them):"
  git status --short
fi
echo "Done: $(git rev-list --count HEAD) commits."
