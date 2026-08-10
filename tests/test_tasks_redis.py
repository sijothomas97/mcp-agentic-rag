"""Redis-backed task store: durability semantics via fakeredis.

Skips cleanly if fakeredis isn't installed (it's a dev-only dependency), so
the suite still runs green in environments that trim dev extras.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

fakeredis = pytest.importorskip("fakeredis")
from fakeredis.aioredis import FakeRedis  # noqa: E402

from mcp_rag.tasks import RedisTaskStore, Task, TaskRegistry, build_task_store  # noqa: E402


async def _wait_for_status(
    registry: TaskRegistry, task_id: str, wanted: set[str], timeout: float = 2.0
) -> dict[str, Any]:
    async with asyncio.timeout(timeout):
        while True:
            status = await registry.status(task_id)
            if status["status"] in wanted:
                return status
            await asyncio.sleep(0.005)


@pytest.fixture
async def redis_store():
    client = FakeRedis()
    store = RedisTaskStore(client)
    yield store
    await store.aclose()


class TestRedisTaskStore:
    async def test_save_and_load_roundtrip(self, redis_store: RedisTaskStore) -> None:
        task = Task(task_id="abc", question="what is RAG?", status="pending")
        await redis_store.save(task)

        loaded = await redis_store.load("abc")
        assert loaded is not None
        assert loaded.task_id == "abc"
        assert loaded.question == "what is RAG?"
        assert loaded.status == "pending"

    async def test_load_unknown_id_returns_none(self, redis_store: RedisTaskStore) -> None:
        assert await redis_store.load("nope") is None

    async def test_save_overwrites_previous_state(self, redis_store: RedisTaskStore) -> None:
        task = Task(task_id="x", question="q")
        await redis_store.save(task)

        task.status = "completed"
        task.result = {"answer": "42"}
        await redis_store.save(task)

        loaded = await redis_store.load("x")
        assert loaded is not None
        assert loaded.status == "completed"
        assert loaded.result == {"answer": "42"}

    async def test_survives_reconnect_new_store_instance_same_client_data(self) -> None:
        """Simulates durability: a second store (e.g. after a process restart)
        backed by the same Redis data can still read a previously saved task.
        """
        client = FakeRedis()
        store_a = RedisTaskStore(client)
        await store_a.save(Task(task_id="durable", question="q", status="completed"))

        # New store instance, same underlying Redis — as if the process
        # restarted and reconnected to the same Redis deployment.
        store_b = RedisTaskStore(client)
        loaded = await store_b.load("durable")
        assert loaded is not None
        assert loaded.status == "completed"

        await store_a.aclose()


class TestTaskRegistryWithRedisStore:
    async def test_full_lifecycle_through_registry(self) -> None:
        client = FakeRedis()
        registry = TaskRegistry(RedisTaskStore(client))

        async def runner(question: str) -> dict[str, Any]:
            return {"answer": f"answer to {question}"}

        task_id = await registry.submit("life?", runner)
        status = await _wait_for_status(registry, task_id, {"completed", "failed"})

        assert status["status"] == "completed"
        assert status["result"] == {"answer": "answer to life?"}
        await registry.aclose()

    async def test_failure_recorded_via_redis_store(self) -> None:
        client = FakeRedis()
        registry = TaskRegistry(RedisTaskStore(client))

        async def bad(question: str) -> dict[str, Any]:
            raise RuntimeError("boom")

        task_id = await registry.submit("q", bad)
        status = await _wait_for_status(registry, task_id, {"completed", "failed"})

        assert status["status"] == "failed"
        assert status["error"] == "boom"
        await registry.aclose()

    async def test_unknown_task_id_reports_not_found(self) -> None:
        registry = TaskRegistry(RedisTaskStore(FakeRedis()))
        status = await registry.status("missing")
        assert status == {"status": "not_found", "task_id": "missing"}


class TestBuildTaskStore:
    def test_no_redis_url_falls_back_to_in_memory(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from mcp_rag import tasks

        monkeypatch.setattr(tasks.settings, "redis_url", None)
        store = build_task_store()
        assert store.__class__.__name__ == "InMemoryTaskStore"

    def test_unreachable_redis_url_falls_back_to_in_memory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from mcp_rag import tasks

        # Port 1 is reserved and will refuse connections almost instantly.
        monkeypatch.setattr(tasks.settings, "redis_url", "redis://localhost:1/0")
        store = build_task_store()
        assert store.__class__.__name__ == "InMemoryTaskStore"
