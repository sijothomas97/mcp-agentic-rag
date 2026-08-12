"""RAG backend HTTP client: success, HTTP errors, and network failures (mocked httpx)."""

from __future__ import annotations

import json

import httpx
import respx

from mcp_rag import rag_client
from mcp_rag.config import settings

BASE = settings.rag_backend_url


class TestQueryRag:
    @respx.mock
    async def test_success_returns_backend_payload(self) -> None:
        payload = {
            "answer": "42",
            "sources": [{"document_id": "d1", "content": "c", "score": 0.9}],
            "low_confidence": False,
        }
        route = respx.post(f"{BASE}/api/v1/query").mock(
            return_value=httpx.Response(200, json=payload)
        )

        result = await rag_client.query_rag("meaning of life", limit=3)

        assert result == payload
        assert route.called
        assert json.loads(route.calls.last.request.content) == {
            "query": "meaning of life",
            "limit": 3,
        }

    @respx.mock
    async def test_http_error_returns_structured_error(self) -> None:
        respx.post(f"{BASE}/api/v1/query").mock(
            return_value=httpx.Response(500, text="internal broken")
        )

        result = await rag_client.query_rag("q")

        assert result["error"] == "Backend returned HTTP 500"
        assert "internal broken" in result["detail"]
        assert result["sources"] == []
        assert result["low_confidence"] is True

    @respx.mock
    async def test_connection_error_returns_structured_error(self) -> None:
        respx.post(f"{BASE}/api/v1/query").mock(
            side_effect=httpx.ConnectError("connection refused")
        )

        result = await rag_client.query_rag("q")

        assert result["error"] == "Could not reach the RAG backend"
        assert result["answer"] == ""
        assert result["sources"] == []

    @respx.mock
    async def test_invalid_json_returns_structured_error(self) -> None:
        respx.post(f"{BASE}/api/v1/query").mock(return_value=httpx.Response(200, text="not json"))

        result = await rag_client.query_rag("q")

        assert result["error"] == "Unexpected error querying the RAG backend"

    @respx.mock
    async def test_never_raises(self) -> None:
        respx.post(f"{BASE}/api/v1/query").mock(side_effect=httpx.ReadTimeout("slow"))
        result = await rag_client.query_rag("q")  # must not raise
        assert result["error"]


class TestHealth:
    @respx.mock
    async def test_healthy_on_first_endpoint(self) -> None:
        respx.get(f"{BASE}/health").mock(return_value=httpx.Response(200))

        result = await rag_client.health()

        assert result == {"healthy": True, "status_code": 200, "path": "/health"}

    @respx.mock
    async def test_falls_back_through_endpoints(self) -> None:
        respx.get(f"{BASE}/health").mock(side_effect=httpx.ConnectError("no"))
        respx.get(f"{BASE}/api/v1/health").mock(side_effect=httpx.ConnectError("no"))
        respx.get(f"{BASE}/").mock(return_value=httpx.Response(200))

        result = await rag_client.health()

        assert result["healthy"] is True
        assert result["path"] == "/"

    @respx.mock
    async def test_unhealthy_when_nothing_responds(self) -> None:
        for path in ("/health", "/api/v1/health", "/"):
            respx.get(f"{BASE}{path}").mock(side_effect=httpx.ConnectError("no"))

        result = await rag_client.health()

        assert result == {"healthy": False, "detail": "no health endpoint responded"}


class TestGraphWithMockedBackend:
    """End-to-end offline run: graph + agents over a mocked httpx backend."""

    @respx.mock
    async def test_full_run_with_backend_down(self) -> None:
        from mcp_rag.graph import run_research

        respx.post(f"{BASE}/api/v1/query").mock(side_effect=httpx.ConnectError("refused"))

        result = await run_research("anything at all")

        assert result["error"] == "Could not reach the RAG backend"
        assert result["answer"].startswith("No relevant information was found")
        # Retries were attempted (initial + broadened), all against the mock.
        assert result["loops"] >= 2

    @respx.mock
    async def test_full_run_with_good_backend(self) -> None:
        from mcp_rag.graph import run_research

        respx.post(f"{BASE}/api/v1/query").mock(
            return_value=httpx.Response(
                200,
                json={
                    "answer": "",
                    "sources": [
                        {
                            "document_id": "d1",
                            "content": "The answer is 42.",
                            "score": 0.91,
                            "metadata": {"title": "Guide"},
                        }
                    ],
                    "low_confidence": False,
                },
            )
        )

        result = await run_research("meaning of life?")

        assert result["loops"] == 1
        assert result["error"] is None
        assert "[Source: Guide]" in result["answer"]
