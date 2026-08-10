"""FastAPI SSE gateway: POST /research + GET /research/{id}/events, offline mode.

Uses httpx's ASGI transport to exercise the real app in-process (no socket),
against the deterministic offline stub path (see conftest's autouse fixture).
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from mcp_rag import gateway
from mcp_rag.tasks import InMemoryTaskStore, TaskRegistry


@pytest.fixture(autouse=True)
def _isolated_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test a fresh in-memory registry and event-queue map.

    Prevents state (and background asyncio tasks) from leaking between tests.
    """
    monkeypatch.setattr(gateway, "registry", TaskRegistry(InMemoryTaskStore()))
    monkeypatch.setattr(gateway, "_event_queues", {})


async def _client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=gateway.app)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _parse_sse(body: str) -> list[dict]:
    """Parse ``event: ...\\ndata: ...\\nid: ...\\n\\n`` frames into dicts."""
    import json

    events = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_type = None
        data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event_type = line[len("event: ") :]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: ") :])
        events.append({"type": event_type, "data": data})
    return events


class TestSubmitResearch:
    async def test_submit_returns_task_id_immediately(self) -> None:
        async with await _client() as client:
            resp = await client.post("/research", json={"question": "what is RAG?"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "pending"
        assert isinstance(body["task_id"], str) and body["task_id"]

    async def test_empty_question_is_rejected(self) -> None:
        async with await _client() as client:
            resp = await client.post("/research", json={"question": "   "})
        assert resp.status_code == 422

    async def test_missing_question_field_is_rejected(self) -> None:
        async with await _client() as client:
            resp = await client.post("/research", json={})
        assert resp.status_code == 422


class TestResearchEventsStream:
    async def test_unknown_task_id_returns_404(self) -> None:
        async with await _client() as client:
            resp = await client.get("/research/does-not-exist/events")
        assert resp.status_code == 404

    async def test_stream_emits_typed_events_ending_in_result(self) -> None:
        async with await _client() as client:
            submit = await client.post("/research", json={"question": "what is a vector store"})
            task_id = submit.json()["task_id"]

            resp = await client.get(f"/research/{task_id}/events")
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")

            events = _parse_sse(resp.text)
            assert events, "expected at least one SSE frame"
            types = [ev["type"] for ev in events]
            assert types[-1] == "result"
            assert "step_started" in types
            assert "step_finished" in types
            assert types.count("result") == 1

            result_data = events[-1]["data"]
            assert "answer" in result_data
            assert "sources" in result_data

    async def test_replay_after_job_already_completed(self) -> None:
        """Subscribing after the job finished still yields the terminal event."""
        async with await _client() as client:
            submit = await client.post("/research", json={"question": "what is BM25"})
            task_id = submit.json()["task_id"]

            # Drain the live stream fully once so the job is "done" and its
            # queue has been cleaned up (mirrors a client that finished, then
            # a second client attaching later).
            first = await client.get(f"/research/{task_id}/events")
            assert _parse_sse(first.text)[-1]["type"] == "result"

            # Wait for the registry to report completed (runner awaits queue drain).
            async with asyncio.timeout(2.0):
                while (await gateway.registry.status(task_id))["status"] not in (
                    "completed",
                    "failed",
                ):
                    await asyncio.sleep(0.005)

            second = await client.get(f"/research/{task_id}/events")
            assert second.status_code == 200
            replayed = _parse_sse(second.text)
            assert len(replayed) == 1
            assert replayed[0]["type"] == "result"
            assert replayed[0]["data"]["answer"]

    async def test_health_endpoint(self) -> None:
        async with await _client() as client:
            resp = await client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
