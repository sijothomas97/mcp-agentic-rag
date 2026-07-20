"""The three agent roles: Researcher, Critic, Synthesizer.

Each role has an LLM path (used when :func:`llm.get_chat_model` returns a model)
and a deterministic OFFLINE stub path. The stubs are the real workhorse in this
offline environment and always produce a usable result from backend-retrieved
context.
"""

from __future__ import annotations

from typing import Any

import structlog

from . import rag_client
from .config import settings
from .llm import get_chat_model

logger = structlog.get_logger(__name__)

# Extractive snippet length for stub answers.
STUB_SNIPPET_LEN = 320
# Sources scoring below this are treated as weak by the offline critic.
WEAK_SCORE_THRESHOLD = 0.35


def source_title(source: dict[str, Any]) -> str:
    """Best-effort human-readable title for a backend source dict."""
    metadata = source.get("metadata") or {}
    return (
        metadata.get("title")
        or metadata.get("filename")
        or metadata.get("source")
        or source.get("document_id")
        or "unknown"
    )


def _top_score(sources: list[dict[str, Any]]) -> float:
    scores = [s.get("score", 0.0) or 0.0 for s in sources]
    return max(scores) if scores else 0.0


# --------------------------------------------------------------------------- #
# RESEARCHER
# --------------------------------------------------------------------------- #
async def research_node(sub_query: str, limit: int = 10) -> dict[str, Any]:
    """Retrieve context for ``sub_query`` from the RAG backend.

    This is the REAL data path. Returns a dict with ``sources``, the backend
    ``answer`` (if any), ``low_confidence`` and an optional ``error``.
    """
    result = await rag_client.query_rag(sub_query, limit=limit)
    sources = result.get("sources") or []
    logger.info(
        "researcher_retrieved",
        sub_query=sub_query,
        n_sources=len(sources),
        error=result.get("error"),
    )
    return {
        "sources": sources,
        "backend_answer": result.get("answer") or "",
        "low_confidence": bool(result.get("low_confidence", False)),
        "error": result.get("error"),
    }


# --------------------------------------------------------------------------- #
# CRITIC
# --------------------------------------------------------------------------- #
def _critique_stub(
    question: str, sources: list[dict[str, Any]], low_confidence: bool
) -> tuple[str, bool]:
    """Deterministic critique based on presence/scores/low_confidence."""
    if not sources:
        return ("No sources were retrieved; the context is insufficient.", True)

    top = _top_score(sources)
    if low_confidence:
        return (
            f"Backend flagged low confidence (top score {top:.2f}); "
            "context may be weak or off-topic.",
            True,
        )
    if top < WEAK_SCORE_THRESHOLD:
        return (
            f"Top source score {top:.2f} is below threshold "
            f"{WEAK_SCORE_THRESHOLD}; retrieval looks weak.",
            True,
        )
    return (
        f"Retrieved {len(sources)} source(s) with top score {top:.2f}; "
        "context appears sufficient.",
        False,
    )


async def _critique_llm(
    model: Any, question: str, sources: list[dict[str, Any]]
) -> tuple[str, bool] | None:
    """Real LLM critique. Returns None on any failure so caller can fall back."""
    try:
        from langchain_core.messages import HumanMessage, SystemMessage

        context = "\n\n".join(
            f"[{source_title(s)}] {(s.get('content') or '')[:500]}" for s in sources[:5]
        )
        system = SystemMessage(
            content=(
                "You are a research critic. Assess whether the provided context "
                "is sufficient and relevant to answer the question. Reply with a "
                "one-line critique, then on a new line exactly 'NEEDS_MORE: yes' "
                "or 'NEEDS_MORE: no'."
            )
        )
        human = HumanMessage(
            content=f"Question: {question}\n\nContext:\n{context or '(none)'}"
        )
        response = await model.ainvoke([system, human])
        text = getattr(response, "content", str(response)).strip()
        needs_more = "needs_more: yes" in text.lower()
        critique = text.splitlines()[0].strip() if text else "LLM critique unavailable."
        return (critique, needs_more)
    except Exception as exc:  # noqa: BLE001 - fall back to stub
        logger.debug("critic_llm_failed", error=str(exc))
        return None


async def critique(
    question: str, sources: list[dict[str, Any]], low_confidence: bool
) -> tuple[str, bool]:
    """Return ``(critique_text, needs_more)`` for the retrieved context."""
    model = get_chat_model()
    if model is not None and sources:
        llm_result = await _critique_llm(model, question, sources)
        if llm_result is not None:
            return llm_result
    return _critique_stub(question, sources, low_confidence)


def broaden_query(question: str, previous: list[str]) -> str:
    """Produce a broadened / rephrased sub-query for another research loop."""
    # Deterministic broadening: strip trailing punctuation, prepend an
    # overview framing, and avoid repeating an identical previous query.
    base = question.strip().rstrip("?.!")
    candidate = f"overview and key facts about {base}"
    if candidate in previous:
        candidate = f"background, definition and context of {base}"
    return candidate


# --------------------------------------------------------------------------- #
# SYNTHESIZER
# --------------------------------------------------------------------------- #
def _synthesize_stub(
    question: str, sources: list[dict[str, Any]], backend_answer: str
) -> str:
    """Deterministic templated answer with [Source: title] citations."""
    if backend_answer.strip():
        return backend_answer.strip()

    if not sources:
        return f"No relevant information was found for: {question}"

    parts = ["Based on the retrieved context:"]
    for source in sources[:3]:
        content = (source.get("content") or "").strip()
        if not content:
            continue
        snippet = content[:STUB_SNIPPET_LEN]
        if len(content) > STUB_SNIPPET_LEN:
            snippet = snippet.rstrip() + "..."
        parts.append(f'"{snippet}" [Source: {source_title(source)}]')

    if len(parts) == 1:
        return f"No relevant information was found for: {question}"
    return "\n\n".join(parts)


async def _synthesize_llm(
    model: Any, question: str, sources: list[dict[str, Any]]
) -> str | None:
    """Real LLM synthesis. Returns None on failure so caller can fall back."""
    try:
        from langchain_core.messages import HumanMessage, SystemMessage

        context = "\n\n".join(
            f"[Source: {source_title(s)}]\n{(s.get('content') or '')[:800]}"
            for s in sources[:5]
        )
        system = SystemMessage(
            content=(
                "You are a research synthesizer. Answer the question using ONLY "
                "the provided context. Cite sources inline as [Source: title]. "
                "If the context is insufficient, say so."
            )
        )
        human = HumanMessage(
            content=f"Question: {question}\n\nContext:\n{context or '(none)'}"
        )
        response = await model.ainvoke([system, human])
        text = getattr(response, "content", str(response)).strip()
        return text or None
    except Exception as exc:  # noqa: BLE001 - fall back to stub
        logger.debug("synthesizer_llm_failed", error=str(exc))
        return None


async def synthesize(
    question: str, sources: list[dict[str, Any]], backend_answer: str
) -> str:
    """Compose the final answer from the retrieved sources."""
    model = get_chat_model()
    if model is not None and sources:
        llm_answer = await _synthesize_llm(model, question, sources)
        if llm_answer is not None:
            return llm_answer
    return _synthesize_stub(question, sources, backend_answer)


__all__ = [
    "research_node",
    "critique",
    "broaden_query",
    "synthesize",
    "source_title",
    "settings",
]
