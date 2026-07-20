"""MCP Agentic RAG server.

Registers the direct RAG proxy tool plus the multi-agent research tools, then
runs on the FastMCP http transport. Importing this module must NOT start the
server (the server only starts under ``__main__``).
"""

from __future__ import annotations

from typing import Any

import structlog
from fastmcp import FastMCP

from . import rag_client
from .config import settings
from .graph import run_research
from .tasks import registry

logger = structlog.get_logger(__name__)

mcp = FastMCP("AgenticRAG", version="0.1.0")


@mcp.tool()
async def query_rag(query: str, limit: int = 10) -> dict[str, Any]:
    """Query the RAG backend directly using hybrid Vector + Graph search.

    Proxies straight to the backend /api/v1/query endpoint and returns its
    answer and sources. Returns a structured error dict if the backend is
    unreachable. Use this for a single fast retrieval; use `research` for a
    multi-agent, critiqued answer.
    """
    return await rag_client.query_rag(query, limit=limit)


@mcp.tool()
async def research(question: str) -> dict[str, Any]:
    """Run the full multi-agent research workflow for a question.

    Runs a Researcher -> Critic -> Synthesizer LangGraph loop: retrieves context
    from the RAG backend, critiques its sufficiency, optionally broadens the
    query and retries (bounded), then synthesizes a cited final answer. Works
    fully offline. Returns {answer, sources, critique, steps, loops, ...}.
    """
    return await run_research(question)


@mcp.tool()
async def submit_research(question: str) -> dict[str, Any]:
    """Start a research job in the background and return its task_id.

    Use this for long-running questions instead of blocking on `research`. Poll
    progress with `get_research_status` using the returned task_id.
    """
    task_id = await registry.submit(question, run_research)
    return {"task_id": task_id, "status": "pending"}


@mcp.tool()
async def get_research_status(task_id: str) -> dict[str, Any]:
    """Poll a background research job by task_id.

    Returns {status, ...}; when status is 'completed' the full research result
    is included under 'result'. Returns status 'not_found' for unknown ids.
    """
    return await registry.status(task_id)


if __name__ == "__main__":
    logger.info("Starting MCP Agentic RAG Server", backend=settings.rag_backend_url)
    mcp.run(transport="http", host=settings.mcp_host, port=settings.mcp_port)
