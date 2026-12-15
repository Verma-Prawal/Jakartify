"""Command line entry point.

python -m jakartify.cli migrate samples/bank-ledger --provider rules --sandbox none
python -m jakartify.cli analyze samples/bank-ledger
python -m jakartify.cli graph
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from .agents import MigrationOptions
from .analyzer import analyze_project
from .config import get_settings
from .ingest import IngestError
from .llm.base import LLMError
from .llm.factory import PROVIDERS, ProviderNotConfigured


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="jakartify", description="Migrate Java 8 Maven projects to Spring Boot 3."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("migrate", help="migrate a project directory")
    m.add_argument("source", type=Path)
    m.add_argument("--out", type=Path, default=None, help="output directory (default: out/<name>)")
    m.add_argument("--provider", choices=PROVIDERS, default=None)
    m.add_argument("--sandbox", choices=["docker", "local", "none"], default=None)
    m.add_argument("--max-repairs", type=_repairs, default=3, help="repair rounds, 0-5 (default 3)")
    m.add_argument("--no-generated-tests", action="store_true")

    a = sub.add_parser("analyze", help="print the static analysis of a project")
    a.add_argument("source", type=Path)

    sub.add_parser("graph", help="print the agent graph as Mermaid")

    args = parser.parse_args(argv)
    settings = get_settings()

    if args.cmd == "graph":
        from .graph import mermaid

        print(mermaid())
        return 0

    if not args.source.is_dir():
        return _fail(f"{args.source} is not a directory")
    if not (args.source / "pom.xml").exists():
        return _fail(f"{args.source} has no pom.xml (only Maven projects are supported)")

    if args.cmd == "analyze":
        print(json.dumps(analyze_project(args.source).to_dict(), indent=2))
        return 0

    from .pipeline import run_migration

    if args.sandbox:
        settings = replace(settings, sandbox=args.sandbox)
    options = MigrationOptions(
        provider=args.provider or settings.default_provider,
        max_repairs=args.max_repairs,
        generate_tests=not args.no_generated_tests,
    )
    out = args.out or Path("out") / args.source.resolve().name
    try:
        report = run_migration(args.source.resolve(), out.resolve(), options, settings)
    except (ProviderNotConfigured, LLMError, IngestError, ValueError) as exc:
        # Expected failures (missing API key, provider outage, bad config) get a message, not a traceback.
        return _fail(str(exc))
    summary = {
        k: report[k]
        for k in ("outcome", "provider", "build", "original_tests", "modernization", "files", "llm_usage")
    }
    summary["build"] = {k: v for k, v in summary["build"].items() if k != "log_tail"}
    print(json.dumps(summary, indent=2))
    print(f"\nMigrated project written to {out}")
    return 0 if report["outcome"] in ("success", "unverified") else 1


def _repairs(value: str) -> int:
    n = int(value)
    if not 0 <= n <= 5:
        raise argparse.ArgumentTypeError("must be between 0 and 5")
    return n


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
