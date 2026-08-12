"""Typed SSE event stream for a research run.

Wraps :func:`mcp_rag.graph.astream_research_events` (raw LangGraph
``astream_events``) and turns it into a small, stable set of typed JSON
events suitable for a chat UI: step lifecycle, sub-queries issued, critic
verdicts, sources retrieved, and a final result/error. This is the contract
the FastAPI SSE gateway serializes over the wire, kept independent of
LangGraph's internal event shape so the wire format doesn't churn when
LangGraph does.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Literal, TypedDict

import structlog

from .graph import NODE_NAMES, astream_research_events

logger = structlog.get_logger(__name__)

EventType = Literal[
    "step_started",
    "step_finished",
    "sub_query",
    "critique",
    "sources",
    "result",
    "error",
]


class StreamEvent(TypedDict):
    """A single typed event in the research SSE stream."""

    type: EventType
    task_id: str
    seq: int
    data: dict[str, Any]


def _node_output(event: dict[str, Any]) -> dict[str, Any]:
    output = event.get("data", {}).get("output")
    return output if isinstance(output, dict) else {}


async def stream_typed_events(question: str, task_id: str) -> AsyncIterator[StreamEvent]:
    """Run the research graph on ``question`` and yield typed :class:`StreamEvent` dicts.

    Emits, per node ``researcher | critic | synthesizer``:
      - ``step_started`` when the node begins.
      - ``sub_query`` (researcher only) with the query just issued.
      - ``sources`` (researcher only) with the sources retrieved so far.
      - ``critique`` (critic only) with the verdict text and ``needs_more``.
      - ``step_finished`` when the node completes, with its raw output.
    Then a single terminal ``result`` event with the full research payload, or
    an ``error`` event if the graph run itself raises.
    """
    seq = 0

    def emit(event_type: EventType, data: dict[str, Any]) -> StreamEvent:
        nonlocal seq
        seq += 1
        return {"type": event_type, "task_id": task_id, "seq": seq, "data": data}

    final_state: dict[str, Any] = {}
    try:
        async for raw in astream_research_events(question):
            name = raw.get("name")
            if name not in NODE_NAMES:
                continue

            kind = raw.get("event")
            if kind == "on_chain_start":
                yield emit("step_started", {"step": name})
            elif kind == "on_chain_end":
                output = _node_output(raw)
                final_state.update(output)

                if name == "researcher":
                    sub_queries = output.get("sub_queries") or []
                    if sub_queries:
                        yield emit(
                            "sub_query",
                            {"query": sub_queries[-1], "index": len(sub_queries)},
                        )
                    yield emit(
                        "sources",
                        {
                            "sources": output.get("sources") or [],
                            "low_confidence": output.get("low_confidence", False),
                            "error": output.get("error"),
                        },
                    )
                elif name == "critic":
                    critiques = output.get("critiques") or []
                    yield emit(
                        "critique",
                        {
                            "critique": critiques[-1] if critiques else "",
                            "needs_more": output.get("needs_more", False),
                            "loop": output.get("loop_count", 0),
                        },
                    )

                yield emit("step_finished", {"step": name, "output": output})
    except Exception as exc:  # pragma: no cover - defensive; graph nodes don't raise today
        logger.warning("stream_research_failed", task_id=task_id, error=str(exc))
        yield emit("error", {"message": str(exc)})
        return

    critiques = final_state.get("critiques") or []
    result = {
        "answer": final_state.get("answer", ""),
        "sources": final_state.get("sources") or [],
        "critique": critiques[-1] if critiques else "",
        "critiques": critiques,
        "steps": final_state.get("steps") or [],
        "loops": final_state.get("loop_count", 0),
        "sub_queries": final_state.get("sub_queries") or [],
        "error": final_state.get("error"),
    }
    yield emit("result", result)
