"""LLM client for any OpenAI-compatible chat API (Google Gemini and Groq free tiers both offer one).

Configured only by ``LLM_BASE_URL``, ``LLM_MODEL`` and ``LLM_API_KEY``. Tests use a fake client that
implements the same :class:`LLMClient` protocol, so no network is ever needed.
"""
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from hrms.config import get_settings

logger = logging.getLogger("atliq.agent.llm")


class LLMError(Exception):
    """The language model could not answer. The message is safe to show to users."""

    code = "llm_unavailable"


class LLMNotConfigured(LLMError):
    """No API key is set."""

    code = "llm_not_configured"


class LLMRateLimited(LLMError):
    """HTTP 429: the free-tier quota is used up (or too many requests per minute)."""

    code = "llm_rate_limited"


@dataclass(frozen=True)
class ToolCall:
    """One tool call requested by the model. ``arguments`` is None when the model sent invalid JSON."""

    id: str
    name: str
    arguments: dict[str, Any] | None
    #: Provider extras that must be echoed back unchanged (Gemini 3 ``thought_signature``).
    extra_content: dict[str, Any] | None = None


@dataclass(frozen=True)
class LLMReply:
    """One model answer: text, tool calls, or both."""

    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMClient(Protocol):
    """What the agent needs from a language model."""

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        """Send the conversation and tool definitions; return the next reply."""
        ...


class OpenAICompatClient:
    """``POST {base_url}/chat/completions`` with tool calling (non-streaming)."""

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        settings = get_settings()
        key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else ""
        if not key:
            raise LLMNotConfigured(
                "The AI assistant is not set up yet: add LLM_API_KEY (and optionally LLM_BASE_URL / LLM_MODEL) "
                "to the backend .env file and restart the API."
            )
        body: dict[str, Any] = {"model": settings.llm_model, "messages": messages, "temperature": 0.2}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        response = None
        for attempt in range(3):  # 502/503/504 are usually a short overload on the provider's side
            try:
                response = httpx.post(
                    url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=settings.llm_timeout_seconds
                )
            except httpx.TimeoutException:
                raise LLMError("The AI service took too long to answer. Please try again.") from None
            except httpx.HTTPError:
                logger.warning("LLM request failed (network)")
                raise LLMError("Cannot reach the AI service. Check your internet and LLM_BASE_URL.") from None
            if response.status_code not in (502, 503, 504) or attempt == 2:
                break
            logger.warning("LLM returned HTTP %s, retrying", response.status_code)
            time.sleep(1.5 * (attempt + 1))

        if response.status_code == 429:
            raise LLMRateLimited(
                "The free AI quota is used up for now (or too many requests). Please wait a minute and try again."
            )
        if response.status_code in (401, 403):
            raise LLMError("The AI service rejected the API key. Check LLM_API_KEY in the backend .env file.")
        if response.status_code == 404:
            raise LLMError(f"The AI service does not know the model '{settings.llm_model}'. Check LLM_MODEL.")
        if response.status_code in (502, 503, 504):
            raise LLMError(
                f"The AI service is overloaded right now (HTTP {response.status_code}). "
                "Please try again in a moment, or set a different LLM_MODEL."
            )
        if response.status_code >= 400:
            logger.warning("LLM returned HTTP %s: %s", response.status_code, response.text[:500])
            raise LLMError(f"The AI service returned an error (HTTP {response.status_code}). Please try again.")
        try:
            return parse_reply(response.json())
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("The AI service sent an answer I could not read. Please try again.") from None


def parse_reply(data: dict) -> LLMReply:
    """Read an OpenAI-style ``chat.completions`` response."""
    message = data["choices"][0]["message"]
    calls: list[ToolCall] = []
    for i, raw in enumerate(message.get("tool_calls") or []):
        fn = raw["function"]
        arguments: dict[str, Any] | None
        try:
            parsed = json.loads(fn.get("arguments") or "{}")
            arguments = parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            arguments = None
        calls.append(ToolCall(id=str(raw.get("id") or f"call_{i}"), name=str(fn["name"]), arguments=arguments,
                              extra_content=raw.get("extra_content")))
    return LLMReply(content=message.get("content"), tool_calls=calls)


_client_override: LLMClient | None = None


def set_llm_client(client: LLMClient | None) -> None:
    """Replace the client (tests). ``None`` restores the real one."""
    global _client_override
    _client_override = client


def get_llm_client() -> LLMClient:
    """The client the agent uses."""
    return _client_override or OpenAICompatClient()


def llm_configured() -> bool:
    """True when a client override exists or an API key is set."""
    if _client_override is not None:
        return True
    key = get_settings().llm_api_key
    return bool(key and key.get_secret_value())
