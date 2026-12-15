"""Runs one migration end to end: graph execution + packaging of the result."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from .agents import Deps, EmitFn, MigrationAgents, MigrationOptions
from .config import Settings
from .graph import build_graph
from .llm.factory import make_llm
from .sandbox import Sandbox, make_sandbox


def run_migration(
    source_dir: Path,
    output_dir: Path,
    options: MigrationOptions,
    settings: Settings,
    emit: EmitFn | None = None,
    sandbox: Sandbox | None = None,
    llm=None,
) -> dict[str, Any]:
    """Migrate `source_dir` into `output_dir` and return the report.

    `sandbox` and `llm` can be injected (tests, benchmark); otherwise they come from settings/options.
    """
    emit = emit or (lambda stage, level, msg: print(f"[{level}] {stage}: {msg}"))
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)

    deps = Deps(
        settings=settings,
        sandbox=sandbox or make_sandbox(settings.sandbox, settings),
        llm=llm if llm is not None else make_llm(options.provider, settings),
        options=options,
        emit=emit,
    )
    agents = MigrationAgents(deps)
    graph = build_graph(agents)
    final = graph.invoke(
        {
            "source_dir": str(source_dir),
            "output_dir": str(output_dir),
            "attempts": 0,
            "started_at": time.monotonic(),
        },
        config={"recursion_limit": 12 + 2 * max(options.max_repairs, 0) + 4},
    )
    report = final["report"]
    report["file_log"] = final.get("file_log", {})
    report["plan"] = final.get("plan", {})
    (output_dir / "MIGRATION_REPORT.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    shutil.rmtree(output_dir / "target", ignore_errors=True)  # never ship build artifacts
    return report
