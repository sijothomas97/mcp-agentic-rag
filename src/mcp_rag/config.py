"""Application settings, driven by environment variables / .env."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven configuration for the MCP Agentic RAG server."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- RAG backend ---
    rag_backend_url: str = "http://localhost:8000"

    # --- MCP transport ---
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001

    # --- FastAPI SSE gateway transport (separate port/process from MCP) ---
    gateway_host: str = "0.0.0.0"
    gateway_port: int = 8002

    # --- CORS (gateway is called from a browser UI on a different origin) ---
    # Comma-separated list of allowed origins, e.g.
    # "http://localhost:5173,https://my-ui.example.com". Defaults cover the
    # Vite dev server and the `docker compose` frontend's default port.
    cors_allow_origins: list[str] = ["http://localhost:5173", "http://localhost:4173"]

    # --- Redis (durable job registry) ---
    # When unset (None), the task registry falls back to an in-memory store.
    # When set but unreachable at startup, it also falls back (never blocks boot).
    redis_url: str | None = None

    # --- LLM (all optional; everything must work with none of these set) ---
    openai_api_key: str | None = None
    ollama_model: str = "llama3"
    ollama_base_url: str = "http://localhost:11434"

    # --- Agent workflow ---
    # Max number of extra RESEARCHER loops the critic may request before we
    # give up and synthesize with whatever we have. Bounds the graph.
    max_research_loops: int = 2

    # httpx timeout (seconds) for backend calls.
    request_timeout: float = 30.0


settings = Settings()
