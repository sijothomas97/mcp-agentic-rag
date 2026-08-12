"""Shared fixtures: force offline mode and provide source factories."""

from __future__ import annotations

from typing import Any

import pytest

from mcp_rag import agents, llm


@pytest.fixture(autouse=True)
def offline_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force the deterministic stub paths — no LLM, no TCP probes."""
    llm.get_chat_model.cache_clear()
    monkeypatch.setattr(llm, "_host_reachable", lambda *a, **k: False)
    monkeypatch.setattr(agents, "get_chat_model", lambda: None)
    yield
    llm.get_chat_model.cache_clear()


def make_source(score: float = 0.9, content: str = "Some content.", **metadata: Any) -> dict:
    return {
        "document_id": "doc-1",
        "content": content,
        "score": score,
        "metadata": metadata or {"title": "Doc One"},
    }


@pytest.fixture
def good_source() -> dict:
    return make_source(score=0.9)


@pytest.fixture
def weak_source() -> dict:
    return make_source(score=0.1)
