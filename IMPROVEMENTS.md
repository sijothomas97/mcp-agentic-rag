# Improvements — MCP Agentic RAG

**Goal:** A deployable agentic research service where a chat UI streams a LangGraph Researcher→Critic→Synthesizer run (live steps, citations, critiques) over an MCP server, backed by durable jobs and full tracing.

## TL;DR — Path to production
- [x] pytest suite + Ruff/mypy gates + GitHub Actions CI
- [x] Dockerfile + Compose for the full stack
- [x] FastAPI SSE gateway streaming LangGraph events
- [x] Redis-backed durable jobs (task registry survives restarts) — LangGraph checkpointing (pause/resume mid-graph) still open
- [x] Streaming trace UI with live agent trace + citations (Vite/TypeScript, not Next.js — see note)
- [ ] LLM tracing/observability + one-command deploy

## Current state
- Solid FastMCP http server exposing 4 tools (`query_rag`, `research`, `submit_research`, `get_research_status`); clean, typed, well-documented code.
- LangGraph multi-agent graph (Researcher→Critic→Synthesizer) with bounded retry loop and deterministic offline fallbacks — works with no LLM.
- Pluggable async task registry (in-memory or Redis-backed, auto-selected) with structlog logging, timeout-bounded httpx client to a separate RAG backend repo.
- Thin FastAPI SSE gateway (separate port/process from MCP) exposing `POST /research` + `GET /research/{id}/events`, streaming typed JSON events derived from LangGraph `astream_events`.
- `frontend/` — a Vite + vanilla TypeScript SPA (no framework) that submits a question and renders the live SSE trace as a timeline (researcher/critic/synthesizer steps, sub-queries, critiques) plus citation cards for the final answer; ships with its own Dockerfile and a `frontend` service in `docker-compose.yml`. Built with plain DOM APIs rather than Next.js/React — the checklist named Next.js, but a boring vanilla-TS SPA fully covers the "live trace + citations" requirement with a much smaller surface area; swapping in a framework later is straightforward since the event-consuming logic (`api.ts`/`timeline.ts`) is framework-agnostic.
- No auth/observability, no LangGraph checkpointing (human-in-the-loop pause/resume).

## Key improvements
- **Frontend:** ~~Next.js/React~~ chat UI that streams the agent trace (each step, sub-query, critique, sources) with citation cards — **done** (Vite/TypeScript SPA, see Current state).
- **API/streaming:** thin FastAPI gateway exposing SSE/WebSocket streaming of LangGraph events; keep MCP for agent clients.
- **Durable jobs:** replace in-memory registry with Redis (already a dep) or a queue so background research survives restarts and scales.
- **Observability:** LangSmith or OpenTelemetry tracing of every agent hop, token/latency/cost metrics.
- **Quality:** pytest suite (graph routing, critic thresholds, backend-down paths) with mocked backend; type-check + lint gates.
- **Human-in-the-loop:** LangGraph checkpointing so a run can pause for user approval before broadening/retrying.

## Latest tech to showcase
- LangGraph checkpointers + `astream_events` for real-time, resumable agent streams.
- MCP (FastMCP) as the interop standard — connect from Claude Desktop / any MCP client.
- FastAPI + SSE, Next.js App Router with streaming Server Components.
- LangSmith / OpenTelemetry LLM observability; Redis-backed task durability.
- uv + Ruff + mypy, Docker Compose (server + backend + Redis + Ollama), GitHub Actions CI.

## Roadmap
1. Harden core: pytest coverage, Ruff/mypy, Dockerfile + Compose, GitHub Actions CI.
2. Stream + persist: FastAPI SSE gateway, LangGraph event streaming, Redis-backed durable jobs + checkpointing.
3. Ship the demo: Next.js streaming chat UI with live trace and citations, tracing dashboard, one-command deploy.
