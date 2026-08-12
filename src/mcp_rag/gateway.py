"""FastAPI SSE gateway for the agentic research workflow.

A thin HTTP layer, separate from the MCP server (different port/process),
built for browser/chat-UI clients that want:

- ``POST /research`` — submit a question, get back a ``task_id`` immediately
  (the job runs in the background via the shared :mod:`mcp_rag.tasks` registry,
  so it is durable when Redis is configured).
- ``GET /research/{id}/events`` — subscribe to a live Server-Sent-Events stream
  of typed JSON events (``step_started``, ``sub_query``, ``critique``,
  ``sources``, ``step_finished``, ``result``, ``error``) for that job.

The graph itself only runs once per submitted question: the SSE endpoint
replays the same typed event stream produced by :mod:`mcp_rag.events` to
whichever client is attached when the job runs. If no client is attached in
time (job already finished), the endpoint immediately replays the final
``result``/``error`` event from the task registry instead of live streaming.

Import of this module must not start a server or touch the network.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import structlog
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .config import settings
from .events import StreamEvent, stream_typed_events
from .tasks import registry

logger = structlog.get_logger(__name__)

app = FastAPI(title="MCP Agentic RAG Gateway", version="0.1.0")

# The gateway is consumed by a browser UI served from a different origin
# (Vite dev server on :5173, or any static host in production) than this
# API (:8002), so the browser needs explicit CORS allowance for both the
# JSON POST and the EventSource GET. Origins are configurable via
# CORS_ALLOW_ORIGINS (comma-separated); defaults cover local dev.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Per-task pub/sub queues for live event fan-out. A job's events are pushed
# here as they're produced and consumed by whichever SSE client is attached.
# Bounded so a slow/absent consumer cannot grow memory without bound; the
# producer is the source of truth (registry has the final result regardless).
_MAX_QUEUE = 512
_event_queues: dict[str, asyncio.Queue[StreamEvent | None]] = {}


class ResearchRequest(BaseModel):
    question: str


class ResearchResponse(BaseModel):
    task_id: str
    status: str = "pending"


def _sse_format(event: StreamEvent) -> str:
    """Render one typed event as an SSE ``event:``/``data:`` frame."""
    return f"event: {event['type']}\ndata: {json.dumps(event['data'])}\nid: {event['seq']}\n\n"


async def _run_and_publish(task_id: str, question: str) -> dict[str, Any]:
    """Stream the graph for ``question``, publishing each typed event to the
    task's queue as it happens, and return the final result payload (which
    the task registry stores as the job's ``result``).
    """
    queue = _event_queues.setdefault(task_id, asyncio.Queue(maxsize=_MAX_QUEUE))
    result: dict[str, Any] = {}
    try:
        async for event in stream_typed_events(question, task_id):
            if event["type"] == "result":
                result = event["data"]
            await queue.put(event)
    finally:
        # Sentinel tells any attached SSE consumer the stream is over.
        await queue.put(None)
    return result


@app.post("/research", response_model=ResearchResponse)
async def submit_research(payload: ResearchRequest) -> ResearchResponse:
    """Submit a research question; returns immediately with a ``task_id``.

    The job runs in the background (durable via Redis when configured).
    Stream its progress with ``GET /research/{task_id}/events``.
    """
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="question must not be empty")

    async def runner(q: str) -> dict[str, Any]:
        return await _run_and_publish(task_id, q)

    task_id = await registry.submit(question, runner)
    return ResearchResponse(task_id=task_id, status="pending")


async def _replay_final(task_id: str, status: dict[str, Any]) -> AsyncIterator[str]:
    """Yield a single synthetic ``result``/``error`` SSE frame for a job that
    already finished before any client attached to its live stream.
    """
    if status["status"] == "completed":
        event: StreamEvent = {
            "type": "result",
            "task_id": task_id,
            "seq": 1,
            "data": status.get("result") or {},
        }
    else:
        event = {
            "type": "error",
            "task_id": task_id,
            "seq": 1,
            "data": {"message": status.get("error") or "task failed"},
        }
    yield _sse_format(event)


async def _live_stream(
    task_id: str, queue: asyncio.Queue[StreamEvent | None]
) -> AsyncIterator[str]:
    """Yield SSE frames from the live per-task queue until the sentinel arrives."""
    try:
        while True:
            event = await queue.get()
            if event is None:
                break
            yield _sse_format(event)
    finally:
        _event_queues.pop(task_id, None)


@app.get("/research/{task_id}/events")
async def research_events(task_id: str) -> StreamingResponse:
    """Server-Sent-Events stream of typed research events for ``task_id``.

    Streams live if the job is pending/running. If the job already finished
    (or doesn't exist), replays a single terminal event immediately instead
    of hanging — this keeps the offline/fallback path (a job that completes
    before any client subscribes) fast and testable.
    """
    status = await registry.status(task_id)
    if status["status"] == "not_found":
        raise HTTPException(status_code=404, detail="unknown task_id")

    queue = _event_queues.get(task_id)
    if queue is not None:
        generator = _live_stream(task_id, queue)
    elif status["status"] in ("completed", "failed"):
        generator = _replay_final(task_id, status)
    else:
        # pending/running but no queue yet (rare race right after submit) —
        # briefly wait for the runner to register its queue.
        for _ in range(20):
            await asyncio.sleep(0.01)
            queue = _event_queues.get(task_id)
            if queue is not None:
                break
        generator = (
            _live_stream(task_id, queue)
            if queue is not None
            else _replay_final(task_id, await registry.status(task_id))
        )

    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    logger.info("Starting Gateway", host=settings.gateway_host, port=settings.gateway_port)
    uvicorn.run(app, host=settings.gateway_host, port=settings.gateway_port)
