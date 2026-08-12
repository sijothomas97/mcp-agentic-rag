# MCP Agentic RAG System

MCP (Model Context Protocol) + Agentic layer that connects to the RAG backend
([`ai-research-qa-system-RAG`](../ai-research-qa-system-RAG)).

This repo is the **agent-facing layer**. It exposes MCP tools that consume the RAG
backend's REST API over HTTP. See the backend's `ARCHITECTURE.md` for the full
two-repository design.

> **Project status: functional.** The MCP server exposes a multi-agent research
> workflow over the RAG backend. It is **offline-safe**: the agents use a real LLM
> when Ollama/OpenAI is configured, otherwise deterministic fallbacks. The graph is
> served on the FastMCP **http** transport at `http://<host>:<port>/mcp`, and a
> separate FastAPI gateway streams the same workflow as Server-Sent Events for the
> browser UI in `frontend/`.

## Features (all ✅ Implemented)

- **MCP server** (FastMCP, http transport)
- **Multi-agent orchestration** with LangGraph — a **Researcher → Critic → Synthesizer**
  graph, bounded by `MAX_RESEARCH_LOOPS` (the Critic can broaden the query and retry)
- **Background task monitoring** — submit long research jobs and poll their status
- **Durable job registry** — in-memory by default, Redis-backed (survives restarts)
  when `REDIS_URL` is set and reachable
- **FastAPI SSE gateway** — `POST /research` + `GET /research/{id}/events`, streaming
  typed JSON trace events for a browser client
- **Frontend** (`frontend/`) — a Vite + TypeScript single-page app that submits a
  question and renders the live agent trace (steps, sub-queries, critiques, sources)
  plus citation cards for the final answer
- Structured error handling when the backend is unreachable (no hangs/crashes)

### MCP tools

| Tool | Description |
|---|---|
| `query_rag(query, limit)` | Direct proxy to the backend `POST /api/v1/query` (fast single retrieval) |
| `research(question)` | Full Researcher→Critic→Synthesizer workflow; returns `{answer, sources, critique, steps, loops}` |
| `submit_research(question)` | Start a background research job; returns a `task_id` |
| `get_research_status(task_id)` | Poll a background job; includes `result` when completed |

### Gateway HTTP API (for the frontend / any browser client)

| Endpoint | Description |
|---|---|
| `POST /research` | `{"question": "..."}` → `{"task_id": "...", "status": "pending"}`; runs the graph in the background |
| `GET /research/{task_id}/events` | Server-Sent-Events stream of typed trace events for that job (see below); replays the terminal event immediately if the job already finished |
| `GET /health` | Liveness check |

**Event types** streamed on `/research/{task_id}/events` (see
`src/mcp_rag/events.py` for the authoritative schema):

| `event:` | Emitted by | `data` shape |
|---|---|---|
| `step_started` | any node | `{step: "researcher"\|"critic"\|"synthesizer"}` |
| `sub_query` | researcher | `{query, index}` |
| `sources` | researcher | `{sources: [...], low_confidence, error}` |
| `critique` | critic | `{critique, needs_more, loop}` |
| `step_finished` | any node | `{step, output}` |
| `result` | terminal | `{answer, sources, critique, critiques, steps, loops, sub_queries, error}` |
| `error` | terminal (graph failure) | `{message}` |

## Prerequisites

- The RAG backend ([`ai-research-qa-system-RAG`](../ai-research-qa-system-RAG)) running
  and reachable at `RAG_BACKEND_URL` (default `http://localhost:8000`). **Not required**
  to run the demo — every component works offline with deterministic fallbacks when the
  backend is unreachable; you'll just get "no sources found" answers instead of real
  retrieval.
- Node.js 20+ and npm, for the frontend.
- uv, for the Python side.
- Docker (optional), for the one-command full-stack run.

## Quick Start — full local run (Docker Compose + UI)

This is the fastest way to see the whole system (MCP server, SSE gateway, Redis,
frontend UI) running together:

```bash
cp .env.example .env        # edit if you have a real RAG backend / Ollama / OpenAI key
docker compose up -d --build
```

This starts 4 containers:

| Service | URL | Purpose |
|---|---|---|
| `frontend` | http://localhost:8080 | The research trace UI — open this in a browser |
| `gateway` | http://localhost:8002 | FastAPI SSE gateway the UI talks to |
| `mcp-server` | http://localhost:8001/mcp | MCP server for agent clients (Claude Desktop, etc.) |
| `redis` | (internal only) | Durable job storage for both `mcp-server` and `gateway` |

Open **http://localhost:8080**, type a question, and submit — you'll see the live
agent trace (Researcher → Critic → Synthesizer, with sub-queries and critiques)
stream in, followed by the final answer and citation cards.

Check everything is healthy and tear down when done:

```bash
docker compose ps
curl http://localhost:8002/health
docker compose down -v   # -v also drops the redis-data volume
```

**Notes**

- The RAG backend and Ollama are expected on the *host* machine by default
  (`host.docker.internal`); override `RAG_BACKEND_URL` / `OLLAMA_BASE_URL` in `.env`
  if yours run elsewhere. With no backend reachable, the graph still runs end-to-end
  using its offline fallback path (verified — see below).
- The frontend's gateway URL is **baked in at image build time** (Vite inlines
  `import.meta.env.VITE_GATEWAY_URL`). If you change `GATEWAY_PORT`, also set
  `VITE_GATEWAY_URL`/rebuild the `frontend` image, or the UI will call the wrong port.
- The gateway's CORS allow-list (`CORS_ALLOW_ORIGINS`) defaults to covering the Vite
  dev server (`:5173`), `vite preview` (`:4173`), and the compose frontend's published
  port — override it if you serve the UI from somewhere else.

## Running components individually (without Docker)

### 1. Python backend (MCP server + gateway)

```bash
uv sync
cp .env.example .env
uv run -m mcp_rag.main             # MCP server on http://0.0.0.0:8001/mcp
uv run -m mcp_rag.gateway          # SSE gateway on http://0.0.0.0:8002 (separate process)
```

Without `REDIS_URL` set, jobs are held in memory (fine for local dev; lost on
restart). Run tests/lint/type-check with:

```bash
uv run pytest -q
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy
```

### 2. Frontend (dev server)

```bash
cd frontend
npm install
cp .env.example .env          # VITE_GATEWAY_URL, defaults to http://localhost:8002
npm run dev                    # Vite dev server, http://localhost:5173
```

The gateway must already be running (step 1) and reachable at `VITE_GATEWAY_URL`
for the UI to work — the dev server only serves static assets, it does not proxy.

Build and typecheck (this is what CI runs):

```bash
npm run build                  # tsc --noEmit-equivalent check + vite build -> dist/
```

Preview the production build locally:

```bash
npm run preview -- --port 4173
```

### Calling the MCP server directly

```python
import asyncio
from fastmcp import Client

async def main():
    async with Client("http://localhost:8001/mcp") as c:
        print([t.name for t in await c.list_tools()])
        print(await c.call_tool("research", {"question": "How does hybrid retrieval work?"}))

asyncio.run(main())
```

### Calling the gateway directly (what the frontend does)

```bash
curl -X POST http://localhost:8002/research \
  -H "Content-Type: application/json" \
  -d '{"question": "How does hybrid retrieval combine BM25 and vector search?"}'
# => {"task_id": "...", "status": "pending"}

curl -N http://localhost:8002/research/<task_id>/events
# => text/event-stream of step_started/sub_query/sources/critique/step_finished/result frames
```

## Tech Stack

- **MCP**: FastMCP (http transport)
- **Agents**: LangGraph (`Researcher/Critic/Synthesizer`), `astream_events` for live
  trace streaming
- **API**: FastAPI + Server-Sent Events (`src/mcp_rag/gateway.py`)
- **Frontend**: Vite + TypeScript, no framework — plain DOM rendering of the trace
  timeline and citation cards (`frontend/`)
- **LLM**: Ollama / OpenAI when configured, deterministic offline fallback otherwise
- **HTTP client**: httpx
- **Durable jobs**: Redis (optional; falls back to in-memory automatically)
- **Dependency management**: uv (Python), npm (frontend)
- **Quality gates**: pytest, Ruff, mypy, GitHub Actions CI (`quality`, `docker`,
  `frontend` jobs)
- **Containerization**: Dockerfile + docker-compose.yml for the full stack
  (`mcp-server`, `gateway`, `redis`, `frontend`)

See `IMPROVEMENTS.md` for the current state and roadmap.
