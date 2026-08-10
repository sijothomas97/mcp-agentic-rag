"""Async task registry: lifecycle, concurrency, failure recording, unknown ids."""

from __future__ import annotations

import asyncio
from typing import Any

from mcp_rag.tasks import TaskRegistry


async def _wait_for_status(
    registry: TaskRegistry, task_id: str, wanted: set[str], timeout: float = 2.0
) -> dict[str, Any]:
    async with asyncio.timeout(timeout):
        while True:
            status = await registry.status(task_id)
            if status["status"] in wanted:
                return status
            await asyncio.sleep(0.005)


class TestTaskRegistry:
    async def test_submit_returns_unique_ids(self) -> None:
        registry = TaskRegistry()

        async def runner(question: str) -> dict[str, Any]:
            return {"answer": question}

        ids = {await registry.submit(f"q{i}", runner) for i in range(5)}
        assert len(ids) == 5

    async def test_successful_job_completes_with_result(self) -> None:
        registry = TaskRegistry()

        async def runner(question: str) -> dict[str, Any]:
            return {"answer": f"answer to {question}"}

        task_id = await registry.submit("life?", runner)
        status = await _wait_for_status(registry, task_id, {"completed", "failed"})

        assert status["status"] == "completed"
        assert status["result"] == {"answer": "answer to life?"}
        assert status["question"] == "life?"
        assert status["updated_at"] >= status["created_at"]
        assert "error" not in status

    async def test_failing_job_records_error_without_crashing(self) -> None:
        registry = TaskRegistry()

        async def runner(question: str) -> dict[str, Any]:
            raise RuntimeError("backend exploded")

        task_id = await registry.submit("q", runner)
        status = await _wait_for_status(registry, task_id, {"completed", "failed"})

        assert status["status"] == "failed"
        assert status["error"] == "backend exploded"
        assert "result" not in status

    async def test_running_state_visible_while_job_in_flight(self) -> None:
        registry = TaskRegistry()
        release = asyncio.Event()

        async def runner(question: str) -> dict[str, Any]:
            await release.wait()
            return {"done": True}

        task_id = await registry.submit("slow", runner)
        status = await _wait_for_status(registry, task_id, {"running"})
        assert status["status"] == "running"
        assert "result" not in status

        release.set()
        status = await _wait_for_status(registry, task_id, {"completed"})
        assert status["result"] == {"done": True}

    async def test_unknown_task_id_reports_not_found(self) -> None:
        registry = TaskRegistry()
        status = await registry.status("does-not-exist")
        assert status == {"status": "not_found", "task_id": "does-not-exist"}

    async def test_concurrent_jobs_do_not_interfere(self) -> None:
        registry = TaskRegistry()

        async def runner(question: str) -> dict[str, Any]:
            await asyncio.sleep(0.01)
            return {"echo": question}

        ids = [await registry.submit(f"q{i}", runner) for i in range(10)]
        statuses = await asyncio.gather(
            *(_wait_for_status(registry, tid, {"completed"}) for tid in ids)
        )
        assert [s["result"]["echo"] for s in statuses] == [f"q{i}" for i in range(10)]

    async def test_failed_job_does_not_break_registry_for_next_jobs(self) -> None:
        registry = TaskRegistry()

        async def bad(question: str) -> dict[str, Any]:
            raise ValueError("nope")

        async def good(question: str) -> dict[str, Any]:
            return {"ok": True}

        bad_id = await registry.submit("bad", bad)
        await _wait_for_status(registry, bad_id, {"failed"})

        good_id = await registry.submit("good", good)
        status = await _wait_for_status(registry, good_id, {"completed"})
        assert status["result"] == {"ok": True}
