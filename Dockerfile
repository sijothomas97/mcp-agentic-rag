# syntax=docker/dockerfile:1
# ---------------------------------------------------------------------------
# Build stage: resolve and install dependencies with uv into /app/.venv
# ---------------------------------------------------------------------------
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Install third-party deps first for maximal layer caching.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

# Then install the project itself.
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---------------------------------------------------------------------------
# Runtime stage: slim image, non-root user, venv on PATH
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm

RUN groupadd -r app && useradd -r -g app -d /app app

WORKDIR /app
COPY --from=builder --chown=app:app /app /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

USER app
EXPOSE 8001 8002

# FastMCP http transport answers on /mcp; any HTTP response means we're up.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,urllib.error;\
exec('try:\\n urllib.request.urlopen(\"http://127.0.0.1:8001/mcp\", timeout=3)\\nexcept urllib.error.HTTPError:\\n pass')" || exit 1

# Default command runs the MCP server; the compose "gateway" service overrides
# this to run `python -m mcp_rag.gateway` (FastAPI SSE gateway) on port 8002.
CMD ["python", "-m", "mcp_rag.main"]
