# MCP Agentic RAG System

MCP (Model Context Protocol) + Agentic layer that connects to the RAG backend
([`ai-research-qa-system-RAG`](../ai-research-qa-system-RAG)).

This repo is the **agent-facing layer**. It exposes MCP tools that consume the RAG
backend's REST API over HTTP. See the backend's `ARCHITECTURE.md` for the full
two-repository design.

> **Project status: early-stage scaffold.** A minimal MCP server with a single tool
> is in place; the multi-agent orchestration is still to be built. Capabilities are
> tagged **✅ Implemented** or **🚧 Planned** so the docs match the code.

## Features

**✅ Implemented**
- MCP server (FastMCP)
- `query_rag` tool — forwards a query to the RAG backend's `POST /api/v1/query`
  and returns the result

**🚧 Planned**
- Multi-agent orchestration using LangGraph
- Agentic workflows (Researcher, Critic, Synthesizer)
- Dedicated hybrid Vector + Graph RAG tool
- Background task monitoring

> **Note:** the `query_rag` tool depends on `POST /api/v1/query` in the RAG backend,
> which is itself still 🚧 planned. Until that endpoint exists, the tool has nothing
> to call.

## Prerequisites

- The RAG backend running and reachable at `RAG_BACKEND_URL` (default
  `http://localhost:8000`).

## Quick Start

```bash
uv sync
cp .env.example .env
uv run -m src.mcp_rag.main
```

The MCP server listens on `MCP_HOST:MCP_PORT` (default `0.0.0.0:8001`).

## Tech Stack

- **MCP**: FastMCP
- **Agents (planned)**: LangGraph
- **HTTP client**: httpx
- **Dependency management**: uv
