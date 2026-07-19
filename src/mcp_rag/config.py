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
