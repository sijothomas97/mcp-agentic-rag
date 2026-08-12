"""Critic threshold logic and offline (stub) fallback paths."""

from __future__ import annotations

from conftest import make_source
from mcp_rag import agents
from mcp_rag.agents import (
    STUB_SNIPPET_LEN,
    WEAK_SCORE_THRESHOLD,
    broaden_query,
    critique,
    source_title,
    synthesize,
)


class TestCriticThresholds:
    async def test_no_sources_needs_more(self) -> None:
        text, needs_more = await critique("q", [], low_confidence=False)
        assert needs_more is True
        assert "insufficient" in text

    async def test_low_confidence_flag_needs_more(self, good_source: dict) -> None:
        text, needs_more = await critique("q", [good_source], low_confidence=True)
        assert needs_more is True
        assert "low confidence" in text

    async def test_weak_top_score_needs_more(self, weak_source: dict) -> None:
        text, needs_more = await critique("q", [weak_source], low_confidence=False)
        assert needs_more is True
        assert str(WEAK_SCORE_THRESHOLD) in text

    async def test_score_just_below_threshold_needs_more(self) -> None:
        src = make_source(score=WEAK_SCORE_THRESHOLD - 0.01)
        _, needs_more = await critique("q", [src], low_confidence=False)
        assert needs_more is True

    async def test_score_at_threshold_is_sufficient(self) -> None:
        src = make_source(score=WEAK_SCORE_THRESHOLD)
        text, needs_more = await critique("q", [src], low_confidence=False)
        assert needs_more is False
        assert "sufficient" in text

    async def test_uses_best_score_among_sources(
        self, weak_source: dict, good_source: dict
    ) -> None:
        _, needs_more = await critique("q", [weak_source, good_source], low_confidence=False)
        assert needs_more is False

    async def test_none_score_treated_as_zero(self) -> None:
        src = make_source()
        src["score"] = None
        _, needs_more = await critique("q", [src], low_confidence=False)
        assert needs_more is True


class TestBroadenQuery:
    def test_first_broadening_strips_punctuation(self) -> None:
        out = broaden_query("What is X?", ["What is X?"])
        assert out == "overview and key facts about What is X"

    def test_second_broadening_differs_from_first(self) -> None:
        first = broaden_query("What is X?", ["What is X?"])
        second = broaden_query("What is X?", ["What is X?", first])
        assert second != first
        assert "What is X" in second


class TestSynthesizerStub:
    async def test_backend_answer_wins(self, good_source: dict) -> None:
        answer = await synthesize("q", [good_source], "  The backend answer.  ")
        assert answer == "The backend answer."

    async def test_no_sources_no_answer(self) -> None:
        answer = await synthesize("my question", [], "")
        assert answer == "No relevant information was found for: my question"

    async def test_extractive_answer_cites_sources(self) -> None:
        src = make_source(content="Key fact here.", title="My Doc")
        answer = await synthesize("q", [src], "")
        assert '"Key fact here." [Source: My Doc]' in answer
        assert answer.startswith("Based on the retrieved context:")

    async def test_long_content_is_truncated_with_ellipsis(self) -> None:
        src = make_source(content="x" * (STUB_SNIPPET_LEN + 100))
        answer = await synthesize("q", [src], "")
        assert "..." in answer
        assert "x" * (STUB_SNIPPET_LEN + 1) not in answer

    async def test_sources_with_empty_content_fall_through(self) -> None:
        src = make_source(content="")
        answer = await synthesize("my q", [src], "")
        assert answer == "No relevant information was found for: my q"

    async def test_at_most_three_sources_cited(self) -> None:
        sources = [make_source(content=f"fact {i}", title=f"Doc{i}") for i in range(5)]
        answer = await synthesize("q", sources, "")
        assert "Doc2" in answer
        assert "Doc3" not in answer and "Doc4" not in answer


class TestSourceTitle:
    def test_prefers_metadata_title(self) -> None:
        assert source_title(make_source(title="T", filename="F")) == "T"

    def test_falls_back_to_filename_then_source(self) -> None:
        assert source_title(make_source(filename="F")) == "F"
        assert source_title(make_source(source="S")) == "S"

    def test_falls_back_to_document_id_then_unknown(self) -> None:
        src = {"document_id": "d-42", "metadata": {}}
        assert source_title(src) == "d-42"
        assert source_title({"metadata": None}) == "unknown"


class TestLlmFallback:
    async def test_llm_failure_falls_back_to_stub(self, monkeypatch, good_source: dict) -> None:
        class ExplodingModel:
            async def ainvoke(self, messages):
                raise RuntimeError("boom")

        monkeypatch.setattr(agents, "get_chat_model", lambda: ExplodingModel())

        _text, needs_more = await critique("q", [good_source], low_confidence=False)
        assert needs_more is False  # stub verdict, not a crash
        answer = await synthesize("q", [good_source], "backend says hi")
        assert answer == "backend says hi"

    async def test_llm_used_when_available(self, monkeypatch, good_source: dict) -> None:
        class FakeResponse:
            content = "Context is great.\nNEEDS_MORE: no"

        class FakeModel:
            async def ainvoke(self, messages):
                return FakeResponse()

        monkeypatch.setattr(agents, "get_chat_model", lambda: FakeModel())

        text, needs_more = await critique("q", [good_source], low_confidence=False)
        assert text == "Context is great."
        assert needs_more is False
