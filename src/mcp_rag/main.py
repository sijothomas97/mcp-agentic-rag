from fastmcp import FastMCP
import structlog
from pydantic_settings import BaseSettings

logger = structlog.get_logger(__name__)

class Settings(BaseSettings):
    rag_backend_url: str = "http://localhost:8000"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001

settings = Settings()

mcp = FastMCP("AgenticRAG", version="0.1.0")

@mcp.tool()
async def query_rag(query: str, limit: int = 10) -> dict:
    """Query the RAG backend using hybrid Vector + Graph search."""
    import httpx
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{settings.rag_backend_url}/api/v1/query",
            json={"query": query, "limit": limit}
        )
        response.raise_for_status()
        return response.json()

if __name__ == "__main__":
    logger.info("Starting MCP Agentic RAG Server", 
                backend=settings.rag_backend_url)
    mcp.run(transport="http", host=settings.mcp_host, port=settings.mcp_port)
