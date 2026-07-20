"""Optional LLM access.

Everything here is best-effort and OFFLINE-SAFE: creating a chat model never
raises, and returns ``None`` when no LLM is reachable/configured. Import of this
module must not touch the network.
"""

from __future__ import annotations

import socket
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import structlog

from .config import settings

logger = structlog.get_logger(__name__)


def _host_reachable(url: str, timeout: float = 0.75) -> bool:
    """Cheap TCP probe so we never construct a client against a dead host."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or "localhost"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _try_ollama() -> Any | None:
    if not _host_reachable(settings.ollama_base_url):
        return None
    try:
        from langchain_community.chat_models import ChatOllama

        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=0.0,
        )
    except Exception as exc:  # noqa: BLE001 - never let LLM setup crash us
        logger.debug("ollama_unavailable", error=str(exc))
        return None


def _try_openai() -> Any | None:
    if not settings.openai_api_key:
        return None
    try:
        from langchain_community.chat_models import ChatOpenAI

        return ChatOpenAI(
            api_key=settings.openai_api_key,
            temperature=0.0,
        )
    except Exception as exc:  # noqa: BLE001 - never let LLM setup crash us
        logger.debug("openai_unavailable", error=str(exc))
        return None


@lru_cache(maxsize=1)
def get_chat_model() -> Any | None:
    """Return a LangChain chat model, or ``None`` when no LLM is available.

    Preference order: a reachable Ollama instance, then OpenAI if an API key is
    set. Never raises.
    """
    model = _try_ollama()
    if model is not None:
        logger.info("llm_selected", provider="ollama", model=settings.ollama_model)
        return model

    model = _try_openai()
    if model is not None:
        logger.info("llm_selected", provider="openai")
        return model

    logger.info("llm_unavailable", note="running offline with deterministic stubs")
    return None


def is_llm_available() -> bool:
    """True when a real chat model is available."""
    return get_chat_model() is not None
