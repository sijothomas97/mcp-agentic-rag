"""Async client for the RAG backend HTTP API.

All calls are timeout-bounded and never hang the caller. On failure they return
a structured error dict rather than raising, so tools stay responsive even when
the backend is down.
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog

from .config import settings

logger = structlog.get_logger(__name__)


def _error(message: str, detail: str | None = None) -> dict[str, Any]:
    """Structured error payload shared by all client functions."""
    return {
        "error": message,
        "detail": detail,
        "answer": "",
        "sources": [],
        "low_confidence": True,
    }


async def query_rag(query: str, limit: int = 10) -> dict[str, Any]:
    """POST /api/v1/query and return the parsed JSON response.

    Returns the backend's ``QueryResponse`` dict on success, or a structured
    error dict (with ``error`` set) if the backend is unreachable / errors.
    """
    url = f"{settings.rag_backend_url}/api/v1/query"
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            response = await client.post(url, json={"query": query, "limit": limit})
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("rag_query_http_error", status=exc.response.status_code)
        return _error(
            f"Backend returned HTTP {exc.response.status_code}",
            detail=exc.response.text[:500],
        )
    except httpx.RequestError as exc:
        logger.warning("rag_query_request_error", error=str(exc))
        return _error("Could not reach the RAG backend", detail=str(exc))
    except Exception as exc:  # noqa: BLE001 - defensive; never propagate
        logger.warning("rag_query_unexpected_error", error=str(exc))
        return _error("Unexpected error querying the RAG backend", detail=str(exc))


async def health() -> dict[str, Any]:
    """Best-effort health check of the RAG backend.

    Tries ``/health`` and falls back to the API root. Returns
    ``{"healthy": bool, "detail": ...}`` and never raises.
    """
    base = settings.rag_backend_url
    try:
        async with httpx.AsyncClient(timeout=min(settings.request_timeout, 5.0)) as client:
            for path in ("/health", "/api/v1/health", "/"):
                try:
                    response = await client.get(f"{base}{path}")
                    if response.status_code < 500:
                        return {"healthy": True, "status_code": response.status_code, "path": path}
                except httpx.RequestError:
                    continue
    except Exception as exc:  # noqa: BLE001
        return {"healthy": False, "detail": str(exc)}
    return {"healthy": False, "detail": "no health endpoint responded"}
