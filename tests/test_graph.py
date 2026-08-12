"""Graph routing tests: single-pass, bounded retry loop, and error propagation."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import make_source
from mcp_rag import agents
from mcp_rag.graph import _route_after_critic, run_research


def fake_retrieval(
    sources: list[dict[str, Any]],
    answer: str = "",
    low_confidence: bool = False,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "sources": sources,
        "backend_answer": answer,
        "low_confidence": low_confidence,
        "error": error,
    }


class TestRouting:
    def test_satisfied_critic_goes_to_synthesizer(self) -> None:
        state = {"needs_more": False, "loop_count": 1}
        assert _route_after_critic(state) == "synthesizer"

    def test_unsatisfied_critic_loops_back_under_cap(self) -> None:
        state = {"needs_more": True, "loop_count": 1}
        assert _route_after_critic(state) == "researcher"

    def test_unsatisfied_critic_stops_over_cap(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(agents.settings, "max_research_loops", 2)
        state = {"needs_more": True, "loop_count": 3}
        assert _route_after_critic(state) == "synthesizer"


class TestRunResearch:
    async def test_single_pass_when_context_is_good(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[str] = []

        async def fake_research(sub_query: str, limit: int = 10) -> dict[str, Any]:
            calls.append(sub_query)
            return fake_retrieval([make_source(score=0.9, content="Paris is the capital.")])

        monkeypatch.setattr(agents, "research_node", fake_research)

        result = await run_research("What is the capital of France?")

        assert calls == ["What is the capital of France?"]
        assert result["loops"] == 1
        assert result["error"] is None
        assert "Paris is the capital." in result["answer"]
        assert "sufficient" in result["critique"]
        # Trace covers all three agents.
        assert any(s.startswith("researcher:") for s in result["steps"])
        assert any(s.startswith("critic:") for s in result["steps"])
        assert any(s.startswith("synthesizer:") for s in result["steps"])

    async def test_weak_retrieval_triggers_bounded_retries(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(agents.settings, "max_research_loops", 2)
        calls: list[str] = []

        async def always_weak(sub_query: str, limit: int = 10) -> dict[str, Any]:
            calls.append(sub_query)
            return fake_retrieval([make_source(score=0.05)])

        monkeypatch.setattr(agents, "research_node", always_weak)

        result = await run_research("obscure question")

        # 1 initial + max_research_loops broadened retries, then forced synthesis.
        assert len(calls) == 3
        assert result["loops"] == 3
        assert result["sub_queries"][0] == "obscure question"
        # Broadened retries are distinct rephrasings, not repeats.
        assert len(set(result["sub_queries"])) == 3
        assert len(result["critiques"]) == 3
        assert result["answer"]  # still synthesizes with what it has

    async def test_recovery_on_second_loop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        attempts = iter(
            [
                fake_retrieval([], low_confidence=True),
                fake_retrieval([make_source(score=0.8, content="Good stuff.")]),
            ]
        )

        async def improving(sub_query: str, limit: int = 10) -> dict[str, Any]:
            return next(attempts)

        monkeypatch.setattr(agents, "research_node", improving)

        result = await run_research("question")

        assert result["loops"] == 2
        assert len(result["sources"]) == 1
        assert "Good stuff." in result["answer"]

    async def test_keeps_best_retrieval_across_loops(self, monkeypatch: pytest.MonkeyPatch) -> None:
        attempts = iter(
            [
                fake_retrieval(
                    [make_source(score=0.2, content="two"), make_source(score=0.2)],
                    low_confidence=True,
                ),
                fake_retrieval([make_source(score=0.1, content="one")], low_confidence=True),
            ]
        )

        async def degrading(sub_query: str, limit: int = 10) -> dict[str, Any]:
            try:
                return next(attempts)
            except StopIteration:
                return fake_retrieval([], low_confidence=True)

        monkeypatch.setattr(agents, "research_node", degrading)

        result = await run_research("question")

        # The 2-source retrieval is kept over the later, smaller ones.
        assert len(result["sources"]) == 2

    async def test_backend_error_is_surfaced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def backend_down(sub_query: str, limit: int = 10) -> dict[str, Any]:
            return fake_retrieval([], low_confidence=True, error="Could not reach the RAG backend")

        monkeypatch.setattr(agents, "research_node", backend_down)

        result = await run_research("anything")

        assert result["error"] == "Could not reach the RAG backend"
        assert result["answer"].startswith("No relevant information was found")
        assert result["sources"] == []
