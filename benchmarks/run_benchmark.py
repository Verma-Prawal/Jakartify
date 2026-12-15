"""Run Jakartify over a set of repositories and compare providers.

    python benchmarks/run_benchmark.py                      # uses benchmarks/repos.yaml
    python benchmarks/run_benchmark.py --providers rules    # offline baseline only
    python benchmarks/run_benchmark.py --sandbox none       # skip builds (pipeline smoke run)

Writes benchmarks/results/<timestamp>.json and a Markdown table next to it.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jakartify.agents import MigrationOptions  # noqa: E402
from jakartify.config import get_settings  # noqa: E402
from jakartify.ingest import clone_repo, copy_sample  # noqa: E402
from jakartify.pipeline import run_migration  # noqa: E402


def fetch(entry: dict, dest: Path, settings) -> Path:
    if "sample" in entry:
        return copy_sample(entry["sample"], dest, settings)
    if "git" in entry:
        return clone_repo(entry["git"], dest, settings, entry.get("ref"))
    raise ValueError(f"Repo entry {entry.get('name')} needs 'sample' or 'git'")


def summarize(results: list[dict]) -> dict:
    by_provider: dict[str, list[dict]] = {}
    for r in results:
        by_provider.setdefault(r["provider"], []).append(r)
    summary = {}
    for provider, rows in by_provider.items():
        ok = [r for r in rows if "error" not in r]
        verified = [r for r in ok if r["build_status"] != "skipped"]
        summary[provider] = {
            "repos": len(rows),
            "errors": len(rows) - len(ok),
            "compile_rate": _pct(sum(r["compiled"] for r in verified), len(verified)),
            "all_original_tests_pass_rate": _pct(
                sum(r["original_pass_rate"] == 1.0 for r in verified), len(verified)
            ),
            "mean_legacy_findings_removed_pct": round(sum(r["removed_pct"] for r in ok) / len(ok), 1)
            if ok
            else None,
            "total_llm_calls": sum(r["llm_calls"] for r in ok),
            "total_tokens": sum(r["tokens"] for r in ok),
        }
    return summary


def _pct(n: int, d: int) -> float | None:
    return round(100 * n / d, 1) if d else None


def _fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v}%"


def to_markdown(results: list[dict], summary: dict) -> str:
    lines = [
        "| Repo | Provider | Build | Tests passed | Original test classes passing | Legacy findings (before -> after) | LLM calls | Time (s) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        if "error" in r:
            lines.append(f"| {r['repo']} | {r['provider']} | ERROR: {r['error'][:60]} | | | | | |")
            continue
        orig = (
            "n/a"
            if r["original_pass_rate"] is None
            else f"{r['original_classes_passing']}/{r['original_classes']}"
        )
        lines.append(
            f"| {r['repo']} | {r['provider']} | {r['build_status']} | {r['tests_passed']}/{r['tests_run']} | {orig} "
            f"| {r['findings_before']} -> {r['findings_after']} ({r['removed_pct']}%) | {r['llm_calls']} | {r['duration_s']} |"
        )
    lines += [
        "",
        "| Provider | Compile rate | All original tests pass | Mean legacy findings removed | LLM calls | Tokens |",
        "|---|---|---|---|---|---|",
    ]
    for p, s in summary.items():
        lines.append(
            f"| {p} | {_fmt(s['compile_rate'])} | {_fmt(s['all_original_tests_pass_rate'])} | {_fmt(s['mean_legacy_findings_removed_pct'])} "
            f"| {s['total_llm_calls']} | {s['total_tokens']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "benchmarks" / "repos.yaml")
    ap.add_argument("--providers", nargs="*")
    ap.add_argument("--sandbox", choices=["docker", "local", "none"])
    ap.add_argument("--only", nargs="*", help="repo names to include")
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    settings = get_settings()
    if args.sandbox:
        settings = replace(settings, sandbox=args.sandbox)
    providers = args.providers or cfg.get("providers", ["rules"])
    repos = [r for r in cfg["repos"] if not args.only or r["name"] in args.only]

    results: list[dict] = []
    work = Path(tempfile.mkdtemp(prefix="jakartify-bench-"))
    try:
        for entry in repos:
            src = fetch(entry, work / "src" / entry["name"], settings)
            for provider in providers:
                print(f"== {entry['name']} / {provider}", flush=True)
                out = work / "out" / provider / entry["name"]
                opts = MigrationOptions(provider=provider, max_repairs=cfg.get("max_repairs", 3))
                try:
                    rep = run_migration(
                        src,
                        out,
                        opts,
                        settings,
                        emit=lambda stage, level, msg: print(f"   [{level}] {stage}: {msg}"),
                    )
                except Exception as exc:  # keep going; one bad repo should not sink the run
                    results.append(
                        {"repo": entry["name"], "provider": provider, "error": f"{type(exc).__name__}: {exc}"}
                    )
                    continue
                b, o, m, u = rep["build"], rep["original_tests"], rep["modernization"], rep["llm_usage"]
                results.append(
                    {
                        "repo": entry["name"],
                        "provider": provider,
                        "build_status": b["status"],
                        "compiled": bool(b["compiled"]),
                        "tests_run": b["tests_run"],
                        "tests_passed": b["tests_passed"],
                        "original_classes": o["classes"],
                        "original_classes_passing": o["classes_passing"],
                        "original_pass_rate": o["pass_rate"],
                        "findings_before": m["total_before"],
                        "findings_after": m["total_after"],
                        "removed_pct": m["removed_pct"],
                        "llm_calls": u["calls"],
                        "tokens": u["input_tokens"] + u["output_tokens"],
                        "repair_attempts": rep["repair_attempts"],
                        "duration_s": rep["duration_s"],
                    }
                )
    finally:
        shutil.rmtree(work, ignore_errors=True)

    summary = summarize(results)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "benchmarks" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stamp}.json").write_text(
        json.dumps({"results": results, "summary": summary}, indent=2), encoding="utf-8"
    )
    md = to_markdown(results, summary)
    (out_dir / f"{stamp}.md").write_text(md, encoding="utf-8")
    print("\n" + md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
