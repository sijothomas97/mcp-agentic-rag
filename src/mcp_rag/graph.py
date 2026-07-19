"""LangGraph multi-agent research workflow.

Flow:  researcher -> critic -> (loop back to researcher | synthesizer) -> END

The critic can request more research, but the loop is strictly bounded by
``settings.max_research_loops`` via ``loop_count`` in the state, so the graph
always terminates.
"""

from __future__ import annotations

from typing import Any, TypedDict

import structlog
from langgraph.graph import END, START, StateGraph

from . import agents
from .config import settings

logger = structlog.get_logger(__name__)


class ResearchState(TypedDict, total=False):
    """Typed state threaded through the graph."""

    question: str            # the original user question
    sub_queries: list[str]   # every query actually issued to the backend
    sources: list[dict[str, Any]]  # best set of retrieved sources so far
    backend_answer: str      # backend-provided answer for the latest retrieval
    critiques: list[str]     # one critique string per loop
    needs_more: bool         # critic's latest verdict
    low_confidence: bool     # backend low-confidence flag for latest retrieval
    loop_count: int          # number of research loops completed
    error: str | None        # last backend error, if any
    answer: str              # final synthesized answer
    steps: list[str]         # human-readable trace of what happened


# --------------------------------------------------------------------------- #
# Nodes
# --------------------------------------------------------------------------- #
async def researcher(state: ResearchState) -> ResearchState:
    sub_queries = list(state.get("sub_queries") or [])
    critiques = state.get("critiques") or []

    if not sub_queries:
        sub_query = state["question"]
    else:
        # A loop-back: broaden/rephrase for another attempt.
        sub_query = agents.broaden_query(state["question"], sub_queries)

    result = await agents.research_node(sub_query)
    sub_queries.append(sub_query)

    steps = list(state.get("steps") or [])
    steps.append(f"researcher: retrieved {len(result['sources'])} source(s) for '{sub_query}'")

    # Keep the best retrieval (prefer the one with more sources / higher top score).
    prev_sources = state.get("sources") or []
    new_sources = result["sources"]
    keep_new = len(new_sources) >= len(prev_sources)

    return {
        "sub_queries": sub_queries,
        "sources": new_sources if keep_new else prev_sources,
        "backend_answer": result["backend_answer"] if keep_new else state.get("backend_answer", ""),
        "low_confidence": result["low_confidence"],
        "error": result["error"],
        "steps": steps,
        "critiques": critiques,
    }


async def critic(state: ResearchState) -> ResearchState:
    text, needs_more = await agents.critique(
        state["question"],
        state.get("sources") or [],
        state.get("low_confidence", False),
    )
    critiques = list(state.get("critiques") or [])
    critiques.append(text)

    loop_count = state.get("loop_count", 0)
    steps = list(state.get("steps") or [])
    steps.append(f"critic: {text} (needs_more={needs_more})")

    return {
        "critiques": critiques,
        "needs_more": needs_more,
        "loop_count": loop_count + 1,
        "steps": steps,
    }


async def synthesizer(state: ResearchState) -> ResearchState:
    answer = await agents.synthesize(
        state["question"],
        state.get("sources") or [],
        state.get("backend_answer", ""),
    )
    steps = list(state.get("steps") or [])
    steps.append("synthesizer: composed final answer")
    return {"answer": answer, "steps": steps}


def _route_after_critic(state: ResearchState) -> str:
    """Loop back only if the critic wants more AND we are under the cap."""
    if state.get("needs_more") and state.get("loop_count", 0) <= settings.max_research_loops:
        return "researcher"
    return "synthesizer"


# --------------------------------------------------------------------------- #
# Graph
# --------------------------------------------------------------------------- #
def build_graph():
    """Build and compile the research StateGraph."""
    workflow = StateGraph(ResearchState)
    workflow.add_node("researcher", researcher)
    workflow.add_node("critic", critic)
    workflow.add_node("synthesizer", synthesizer)

    workflow.add_edge(START, "researcher")
    workflow.add_edge("researcher", "critic")
    workflow.add_conditional_edges(
        "critic",
        _route_after_critic,
        {"researcher": "researcher", "synthesizer": "synthesizer"},
    )
    workflow.add_edge("synthesizer", END)

    return workflow.compile()


# Compile once at import (pure, no network).
_GRAPH = build_graph()


async def run_research(question: str) -> dict[str, Any]:
    """Run the full multi-agent research workflow for ``question``.

    Returns ``{answer, sources, critique, steps, loops, error}``. Always returns
    a real answer built from backend-retrieved context, even with no LLM. If the
    backend is unreachable, ``error`` is set and the answer reflects that.
    """
    initial: ResearchState = {
        "question": question,
        "sub_queries": [],
        "sources": [],
        "critiques": [],
        "loop_count": 0,
        "steps": [],
    }
    final: ResearchState = await _GRAPH.ainvoke(initial)

    critiques = final.get("critiques") or []
    return {
        "answer": final.get("answer", ""),
        "sources": final.get("sources") or [],
        "critique": critiques[-1] if critiques else "",
        "critiques": critiques,
        "steps": final.get("steps") or [],
        "loops": final.get("loop_count", 0),
        "sub_queries": final.get("sub_queries") or [],
        "error": final.get("error"),
    }
