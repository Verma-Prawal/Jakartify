"""LangGraph wiring for the migration agents."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from .agents import MigrationAgents, MigrationState
from .metrics import timed_node


def build_graph(agents: MigrationAgents):
    g = StateGraph(MigrationState)
    g.add_node("analyze", timed_node("analyze", agents.analyze))
    g.add_node("plan", timed_node("plan", agents.plan))
    g.add_node("scaffold", timed_node("scaffold", agents.scaffold))
    g.add_node("translate", timed_node("translate", agents.translate))
    g.add_node("write_tests", timed_node("write_tests", agents.write_tests))
    g.add_node("verify", timed_node("verify", agents.verify))
    g.add_node("repair", timed_node("repair", agents.repair))
    g.add_node("report", timed_node("report", agents.report))

    g.add_edge(START, "analyze")
    g.add_edge("analyze", "plan")
    g.add_edge("plan", "scaffold")
    g.add_edge("scaffold", "translate")
    g.add_edge("translate", "write_tests")
    g.add_edge("write_tests", "verify")
    g.add_conditional_edges("verify", agents.route_after_verify, {"repair": "repair", "report": "report"})
    g.add_edge("repair", "verify")
    g.add_edge("report", END)
    return g.compile()


def mermaid() -> str:
    """Graph diagram for docs, generated from the same wiring the app runs."""
    from .agents import Deps, MigrationOptions
    from .config import Settings
    from .sandbox import NoSandbox

    agents = MigrationAgents(Deps(Settings(), NoSandbox(), None, MigrationOptions(), lambda *a: None))
    return build_graph(agents).get_graph().draw_mermaid()
