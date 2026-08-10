"""Background task registry for long research runs.

Pluggable persistence: an in-memory store (single-process, lost on restart) or
a Redis-backed store (durable across restarts, shareable across processes).
The store is selected automatically — ``Settings.redis_url`` set and reachable
picks Redis; anything else falls back to in-memory so the server always starts.

Each submitted job runs as a local asyncio background task; its status/result
is persisted to the selected store so ``status()`` can be served even after a
restart (for Redis) or from any coroutine in this process (for in-memory).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from time import time
from typing import Any

import structlog

from .config import settings

logger = structlog.get_logger(__name__)

# Keys in Redis expire after this long so completed/failed jobs don't accumulate
# forever. Generous enough for a client to poll a result after completion.
TASK_TTL_SECONDS = 6 * 60 * 60  # 6 hours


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

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> Task:
        return cls(**json.loads(raw))


# --------------------------------------------------------------------------- #
# Pluggable storage backends
# --------------------------------------------------------------------------- #
class TaskStore(ABC):
    """Persistence for :class:`Task` records, keyed by ``task_id``."""

    @abstractmethod
    async def save(self, task: Task) -> None: ...

    @abstractmethod
    async def load(self, task_id: str) -> Task | None: ...

    async def aclose(self) -> None:
        """Release any resources (connections, etc). Optional to override."""
        return None


class InMemoryTaskStore(TaskStore):
    """Single-process dict-backed store. Jobs are lost on restart."""

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._lock = asyncio.Lock()

    async def save(self, task: Task) -> None:
        async with self._lock:
            self._tasks[task.task_id] = task

    async def load(self, task_id: str) -> Task | None:
        async with self._lock:
            return self._tasks.get(task_id)


class RedisTaskStore(TaskStore):
    """Redis-backed store so jobs survive process restarts.

    Accepts any async client exposing ``get``/``set``/``aclose`` compatible
    with ``redis.asyncio.Redis`` (including ``fakeredis`` for tests).
    """

    def __init__(self, client: Any, ttl_seconds: int = TASK_TTL_SECONDS) -> None:
        self._client = client
        self._ttl = ttl_seconds

    @staticmethod
    def _key(task_id: str) -> str:
        return f"mcp_rag:task:{task_id}"

    async def save(self, task: Task) -> None:
        await self._client.set(self._key(task.task_id), task.to_json(), ex=self._ttl)

    async def load(self, task_id: str) -> Task | None:
        raw = await self._client.get(self._key(task_id))
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return Task.from_json(raw)

    async def aclose(self) -> None:
        aclose = getattr(self._client, "aclose", None)
        if aclose is not None:
            await aclose()


def _redis_reachable(url: str, timeout: float = 0.75) -> bool:
    """Cheap TCP probe so we never hand out a Redis store against a dead host."""
    import socket
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        host = parsed.hostname or "localhost"
        port = parsed.port or 6379
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def build_task_store() -> TaskStore:
    """Pick a store based on config: Redis if ``redis_url`` is set and reachable,
    else in-memory.

    Never raises — an unset URL, an unreachable host, or any construction
    failure all fall back to the in-memory store so the server always starts.
    """
    if not settings.redis_url:
        logger.info("task_store_selected", backend="in-memory", reason="REDIS_URL not set")
        return InMemoryTaskStore()

    if not _redis_reachable(settings.redis_url):
        logger.warning(
            "task_store_redis_unreachable",
            url=settings.redis_url,
            fallback="in-memory",
        )
        return InMemoryTaskStore()

    try:
        import redis.asyncio as redis_asyncio

        client = redis_asyncio.from_url(settings.redis_url, socket_connect_timeout=2.0)
        logger.info("task_store_selected", backend="redis", url=settings.redis_url)
        return RedisTaskStore(client)
    except Exception as exc:
        logger.warning("task_store_redis_unavailable", error=str(exc), fallback="in-memory")
        return InMemoryTaskStore()


# --------------------------------------------------------------------------- #
# Registry: orchestrates background execution over a pluggable store
# --------------------------------------------------------------------------- #
class TaskRegistry:
    """Registry of background research jobs, backed by a pluggable :class:`TaskStore`."""

    def __init__(self, store: TaskStore | None = None) -> None:
        self._store = store or InMemoryTaskStore()
        # Hold strong references to running asyncio tasks so they are not GC'd.
        self._running: set[asyncio.Task[Any]] = set()

    async def submit(
        self, question: str, runner: Callable[[str], Awaitable[dict[str, Any]]]
    ) -> str:
        """Register a job and start it in the background. Returns the task_id."""
        task_id = uuid.uuid4().hex
        task = Task(task_id=task_id, question=question)
        await self._store.save(task)

        bg = asyncio.create_task(self._run(task, runner))
        self._running.add(bg)
        bg.add_done_callback(self._running.discard)
        logger.info("task_submitted", task_id=task_id)
        return task_id

    async def _run(self, task: Task, runner: Callable[[str], Awaitable[dict[str, Any]]]) -> None:
        task.status = "running"
        task.updated_at = time()
        await self._store.save(task)
        try:
            result = await runner(task.question)
            task.status = "completed"
            task.result = result
            task.updated_at = time()
            await self._store.save(task)
            logger.info("task_completed", task_id=task.task_id)
        except Exception as exc:
            task.status = "failed"
            task.error = str(exc)
            task.updated_at = time()
            await self._store.save(task)
            logger.warning("task_failed", task_id=task.task_id, error=str(exc))

    async def status(self, task_id: str) -> dict[str, Any]:
        """Return the status/result for a task, or an error dict if unknown."""
        task = await self._store.load(task_id)
        if task is None:
            return {"status": "not_found", "task_id": task_id}
        return task.to_status()

    async def aclose(self) -> None:
        await self._store.aclose()


# Shared registry for the process. Store is chosen lazily at first use so
# importing this module never touches the network.
registry = TaskRegistry(build_task_store())
