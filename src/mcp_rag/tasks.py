"""In-memory background task registry for long research runs.

Single-process, asyncio-based. Each submitted job runs as a background task; its
status and result can be polled by ``task_id``. A single asyncio lock guards the
registry, which is sufficient for a single-process MCP server.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from time import time
from typing import Any, Awaitable, Callable

import structlog

logger = structlog.get_logger(__name__)


@dataclass
class Task:
    task_id: str
    question: str
    status: str = "pending"  # pending | running | completed | failed
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: float = field(default_factory=time)
    updated_at: float = field(default_factory=time)

    def to_status(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "task_id": self.task_id,
            "question": self.question,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        if self.status == "completed":
            payload["result"] = self.result
        if self.status == "failed":
            payload["error"] = self.error
        return payload


class TaskRegistry:
    """Registry of background research jobs."""

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        # Hold strong references to running asyncio tasks so they are not GC'd.
        self._running: set[asyncio.Task[Any]] = set()
        self._lock = asyncio.Lock()

    async def submit(
        self, question: str, runner: Callable[[str], Awaitable[dict[str, Any]]]
    ) -> str:
        """Register a job and start it in the background. Returns the task_id."""
        task_id = uuid.uuid4().hex
        task = Task(task_id=task_id, question=question)
        async with self._lock:
            self._tasks[task_id] = task

        bg = asyncio.create_task(self._run(task, runner))
        self._running.add(bg)
        bg.add_done_callback(self._running.discard)
        logger.info("task_submitted", task_id=task_id)
        return task_id

    async def _run(
        self, task: Task, runner: Callable[[str], Awaitable[dict[str, Any]]]
    ) -> None:
        async with self._lock:
            task.status = "running"
            task.updated_at = time()
        try:
            result = await runner(task.question)
            async with self._lock:
                task.status = "completed"
                task.result = result
                task.updated_at = time()
            logger.info("task_completed", task_id=task.task_id)
        except Exception as exc:  # noqa: BLE001 - record, never crash the loop
            async with self._lock:
                task.status = "failed"
                task.error = str(exc)
                task.updated_at = time()
            logger.warning("task_failed", task_id=task.task_id, error=str(exc))

    async def status(self, task_id: str) -> dict[str, Any]:
        """Return the status/result for a task, or an error dict if unknown."""
        async with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return {"status": "not_found", "task_id": task_id}
            return task.to_status()


# Shared registry for the process.
registry = TaskRegistry()
