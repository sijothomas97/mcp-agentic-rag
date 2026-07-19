# MCP Agentic RAG System

MCP (Model Context Protocol) + Agentic layer that connects to the RAG backend
([`ai-research-qa-system-RAG`](../ai-research-qa-system-RAG)).

This repo is the **agent-facing layer**. It exposes MCP tools that consume the RAG
backend's REST API over HTTP. See the backend's `ARCHITECTURE.md` for the full
two-repository design.

> **Project status: functional.** The MCP server exposes a multi-agent research
> workflow over the RAG backend. It is **offline-safe**: the agents use a real LLM
> when Ollama/OpenAI is configured, otherwise deterministic fallbacks. The graph is
> served on the FastMCP **http** transport at `http://<host>:<port>/mcp`.

## Features (all ✅ Implemented)

- **MCP server** (FastMCP, http transport)
- **Multi-agent orchestration** with LangGraph — a **Researcher → Critic → Synthesizer**
  graph, bounded by `MAX_RESEARCH_LOOPS` (the Critic can broaden the query and retry)
- **Background task monitoring** — submit long research jobs and poll their status
- Structured error handling when the backend is unreachable (no hangs/crashes)

### MCP tools

| Tool | Description |
|---|---|
| `query_rag(query, limit)` | Direct proxy to the backend `POST /api/v1/query` (fast single retrieval) |
| `research(question)` | Full Researcher→Critic→Synthesizer workflow; returns `{answer, sources, critique, steps, loops}` |
| `submit_research(question)` | Start a background research job; returns a `task_id` |
| `get_research_status(task_id)` | Poll a background job; includes `result` when completed |

## Prerequisites

- The RAG backend ([`ai-research-qa-system-RAG`](../ai-research-qa-system-RAG)) running
  and reachable at `RAG_BACKEND_URL` (default `http://localhost:8000`).

## Quick Start

```bash
uv sync
cp .env.example .env
uv run -m src.mcp_rag.main          # serves MCP on http://0.0.0.0:8001/mcp
```

Call it with any MCP client, e.g. FastMCP's:

```python
import asyncio
from fastmcp import Client

async def main():
    async with Client("http://localhost:8001/mcp") as c:
        print([t.name for t in await c.list_tools()])
        print(await c.call_tool("research", {"question": "How does hybrid retrieval work?"}))

asyncio.run(main())
```

## Tech Stack

- **MCP**: FastMCP (http transport)
- **Agents**: LangGraph (`Researcher/Critic/Synthesizer`)
- **LLM**: Ollama / OpenAI when configured, deterministic offline fallback otherwise
- **HTTP client**: httpx
- **Dependency management**: uv
