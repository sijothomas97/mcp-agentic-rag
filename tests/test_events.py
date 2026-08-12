"""Typed SSE event stream: node lifecycle, sub-queries, critiques, sources, result."""

from __future__ import annotations

from mcp_rag.events import stream_typed_events


async def _collect(question: str) -> list[dict]:
    return [ev async for ev in stream_typed_events(question, task_id="t-1")]


class TestStreamTypedEvents:
    async def test_offline_run_emits_expected_event_types_in_order(self) -> None:
        events = await _collect("what is retrieval augmented generation")

        # Every event carries the task_id and a monotonically increasing seq.
        assert all(ev["task_id"] == "t-1" for ev in events)
        assert [ev["seq"] for ev in events] == list(range(1, len(events) + 1))

        types = [ev["type"] for ev in events]
        # Backend is unreachable offline -> critic always wants more -> the
        # graph loops to the configured cap, then synthesizes. Bounded, so the
        # stream must terminate with exactly one terminal result.
        assert types[0] == "step_started"
        assert types[-1] == "result"
        assert types.count("result") == 1
        # Every step_started for researcher/critic is followed eventually by
        # a matching step_finished, and node-specific events appear.
        assert "sub_query" in types
        assert "sources" in types
        assert "critique" in types

    async def test_result_event_matches_run_research_shape(self) -> None:
        events = await _collect("life the universe and everything")
        result = events[-1]
        assert result["type"] == "result"
        data = result["data"]
        assert set(data.keys()) == {
            "answer",
            "sources",
            "critique",
            "critiques",
            "steps",
            "loops",
            "sub_queries",
            "error",
        }
        assert data["answer"]  # offline stub always produces *some* text
        assert data["loops"] >= 1

    async def test_sub_query_events_have_increasing_index(self) -> None:
        events = await _collect("what is a vector database")
        sub_query_events = [ev for ev in events if ev["type"] == "sub_query"]
        assert [ev["data"]["index"] for ev in sub_query_events] == list(
            range(1, len(sub_query_events) + 1)
        )

    async def test_critique_events_carry_needs_more_and_loop(self) -> None:
        events = await _collect("what is BM25")
        critique_events = [ev for ev in events if ev["type"] == "critique"]
        assert critique_events, "expected at least one critique event"
        for ev in critique_events:
            assert "needs_more" in ev["data"]
            assert "critique" in ev["data"]
            assert isinstance(ev["data"]["loop"], int)

    async def test_sources_events_carry_low_confidence_and_error(self) -> None:
        events = await _collect("what is hybrid search")
        sources_events = [ev for ev in events if ev["type"] == "sources"]
        assert sources_events
        for ev in sources_events:
            assert "sources" in ev["data"]
            assert "low_confidence" in ev["data"]
            # Offline: backend is unreachable, so every retrieval surfaces an error.
            assert ev["data"]["error"] == "Could not reach the RAG backend"

    async def test_step_started_and_finished_are_paired_per_node(self) -> None:
        events = await _collect("what is reranking")
        started = [ev["data"]["step"] for ev in events if ev["type"] == "step_started"]
        finished = [ev["data"]["step"] for ev in events if ev["type"] == "step_finished"]
        assert started == finished
        assert started[-1] == "synthesizer"
