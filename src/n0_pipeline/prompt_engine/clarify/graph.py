"""Assemble the clarification StateGraph.

    analyze ─(gate)─▶ plan_questions ─▶ ask ─(interrupt)─▶ merge ─▶ END
        └──────────────────────────────────────────────────────▶ END  (no questions)

The graph is compiled with a checkpointer so ``ask``'s ``interrupt()`` can persist
the paused state between the question-asking call and the answer-resuming call.
"""

from __future__ import annotations

from typing import Any

from n0_pipeline.prompt_engine.clarify import nodes
from n0_pipeline.prompt_engine.clarify.state import ClarifyState


def build_graph(checkpointer: Any):
    """Build + compile the graph. Imports langgraph lazily (optional dependency)."""
    from langgraph.graph import END, StateGraph

    g = StateGraph(ClarifyState)
    g.add_node("analyze", nodes.analyze)
    g.add_node("plan_questions", nodes.plan_questions)
    g.add_node("ask", nodes.ask)
    g.add_node("merge", nodes.merge)

    g.set_entry_point("analyze")
    g.add_conditional_edges(
        "analyze", nodes.gate, {"plan": "plan_questions", "end": END}
    )
    g.add_edge("plan_questions", "ask")
    g.add_edge("ask", "merge")
    g.add_edge("merge", END)

    return g.compile(checkpointer=checkpointer)
