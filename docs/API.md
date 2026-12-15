# API reference

Base URL: `http://localhost:8000`. Interactive OpenAPI docs: `/docs`. All responses are JSON unless noted. Errors look like `{"detail": "<message>"}`.

## `GET /api/health`
```json
{"status": "ok", "version": "0.1.0", "sandbox": "docker"}
```

## `GET /api/samples`
Bundled legacy projects.
```json
[{"name": "bank-ledger", "description": "Bank ledger: java.util.Date, Vector/Hashtable/Enumeration, ..."}]
```

## `GET /api/providers`
Which translators are usable on this server (based on configured keys).
```json
[{"id": "rules", "label": "Rules only (offline baseline)", "available": true},
 {"id": "anthropic", "label": "Anthropic Claude", "available": true},
 {"id": "openai", "label": "OpenAI / OpenAI-compatible (Ollama, vLLM)", "available": false}]
```

## `POST /api/jobs`
Starts a migration. `multipart/form-data`. Provide **exactly one** of `file`, `sample`, `git_url`.

| Field | Type | Default | Notes |
|---|---|---|---|
| `file` | file | | `.zip` of a Maven project, at most `MAX_UPLOAD_MB` (20) |
| `sample` | string | | a name from `/api/samples` |
| `git_url` | string | | `https://github.com/<owner>/<repo>` or `https://gitlab.com/...` |
| `provider` | string | `rules` | `rules`, `anthropic`, `openai` |
| `max_repairs` | int | `3` | 0–5 |
| `generate_tests` | bool | `true` | write tests for untested classes |

Header `X-API-Key` is required for `anthropic` / `openai` jobs if the server sets `APP_API_KEY`. `rules` jobs never need it.

```bash
curl -X POST localhost:8000/api/jobs -F sample=bank-ledger -F provider=anthropic
curl -X POST localhost:8000/api/jobs -F file=@my-project.zip -F provider=rules
```
`202 Accepted`
```json
{"id": "3b61d05c-f33c-4bf2-84b2-84d0b7f96cf6", "status": "queued"}
```

| Status | When |
|---|---|
| 401 | `APP_API_KEY` set, an LLM provider requested, and the header is missing or wrong |
| 413 | upload too large |
| 422 | zero or several sources, unknown sample, URL not allowed, unknown or unconfigured provider, `max_repairs` out of range, non-zip file |

## `GET /api/jobs?limit=30`
Most recent first.
```json
[{"id": "...", "status": "completed", "source_kind": "sample", "source_name": "bank-ledger",
  "provider": "anthropic", "created_at": "...", "updated_at": "...", "error": null, "outcome": "success"}]
```

## `GET /api/jobs/{id}`
The job plus the full report once it has completed.
```json
{
  "id": "...", "status": "completed", "outcome": "success", "options": {"provider": "anthropic", "max_repairs": 3, ...},
  "report": {
    "outcome": "success",
    "provider": "anthropic:claude-sonnet-5-5",
    "build": {"status": "passed", "compiled": true, "tests_run": 16, "tests_passed": 16, "failed_tests": [], "compile_errors": [], "log_tail": "..."},
    "original_tests": {"classes": 3, "methods": 14, "classes_passing": 3, "pass_rate": 1.0},
    "modernization": {"total_before": 35, "total_after": 2, "removed_pct": 94.3, "findings_before": {...}, "findings_after": {...}},
    "files": {"total": 9, "changed_by_rules": 6, "changed_by_llm": 5, "fallbacks": 0, "repaired": 1},
    "generated_tests": {"kept": 2, "quarantined": 0},
    "repair_attempts": 1,
    "history": [{"attempt": 0, "status": "compile_failed", ...}, {"attempt": 1, "status": "passed", ...}],
    "llm_usage": {"calls": 9, "input_tokens": 41000, "output_tokens": 12000, "by_agent": {"planner": 1, "translator": 5, ...}},
    "duration_s": 94.2
  }
}
```
(The numbers above show the format only.)

`outcome` is one of: `success` (build and tests green), `partial` (compiles, some tests fail), `failed` (does not compile), `error` (infrastructure problem), `unverified` (sandbox disabled).

## `GET /api/jobs/{id}/events?after=<event id>`
Incremental agent log. The UI polls with the last seen `id`.
```json
[{"id": 12, "ts": "2026-12-13T08:20:01+00:00", "stage": "translate", "level": "info", "message": "[4/9] src/main/java/.../Account.java: translating with LLM"}]
```

## `GET /api/jobs/{id}/files`
```json
[{"path": "src/main/java/com/acme/ledger/Account.java", "kind": "main", "status": "migrated",
  "llm_used": true, "rules": ["boxed_constructor_to_valueOf"], "notes": []}]
```

## `GET /api/jobs/{id}/diff?path=<path>`
Only paths listed by `/files` are served (anything else returns 404, which blocks path traversal).
```json
{"path": "...", "original": "...", "migrated": "...", "diff": "--- before/...\n+++ after/...\n@@ ..."}
```

## `GET /api/jobs/{id}/download`
`application/zip` of the migrated project, including `MIGRATION_REPORT.json`. Returns `409` until the job completes.
