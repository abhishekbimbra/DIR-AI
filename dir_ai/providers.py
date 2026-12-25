"""Provider abstraction: model factory, error classification, retries, and fake LLM.

No provider is contacted at import or construction time. Recoverable provider
failures (timeouts, rate limits, connection loss) are classified and retried
with exponential backoff; non-recoverable failures raise immediately. Error
messages never include configured secrets.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from enum import StrEnum
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolCallChunk,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from pydantic import Field, PrivateAttr, SecretStr

from dir_ai.config import ConfigError, Settings

FakeResponder = Callable[[list[BaseMessage], list[str]], AIMessage]


class ProviderErrorCode(StrEnum):
    AUTH = "provider_auth"
    RATE_LIMIT = "provider_rate_limited"
    TIMEOUT = "provider_timeout"
    UNAVAILABLE = "provider_unavailable"
    INVALID_RESPONSE = "provider_invalid_response"
    ERROR = "provider_error"


class ProviderError(RuntimeError):
    """A classified, UI-safe provider failure."""

    def __init__(
        self,
        message: str,
        *,
        code: ProviderErrorCode = ProviderErrorCode.ERROR,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def _status_code(exc: BaseException) -> int | None:
    for attribute in ("status_code", "code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def _redact(message: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        if secret:
            message = message.replace(secret, "<redacted>")
    return message


def classify_provider_error(exc: BaseException, *, secrets: Sequence[str] = ()) -> ProviderError:
    """Map any provider exception to a safe, retry-aware :class:`ProviderError`."""
    if isinstance(exc, ProviderError):
        return ProviderError(_redact(str(exc), secrets), code=exc.code, retryable=exc.retryable)

    status = _status_code(exc)
    text = f"{type(exc).__name__}: {exc}".lower()
    message = _redact(f"{type(exc).__name__}: {exc}", secrets)

    if status in (401, 403) or any(
        needle in text
        for needle in (
            "api key",
            "api_key",
            "bad key",
            "invalid key",
            "unauthorized",
            "authentication",
        )
    ):
        return ProviderError(message, code=ProviderErrorCode.AUTH, retryable=False)
    if status == 429 or any(
        needle in text
        for needle in ("rate limit", "too many requests", "quota", "resource_exhausted")
    ):
        return ProviderError(message, code=ProviderErrorCode.RATE_LIMIT, retryable=True)
    if isinstance(exc, TimeoutError) or any(needle in text for needle in ("timeout", "timed out")):
        return ProviderError(message, code=ProviderErrorCode.TIMEOUT, retryable=True)
    if (
        isinstance(exc, (ConnectionError, OSError))
        or (status is not None and status >= 500)
        or any(needle in text for needle in ("connection", "unavailable"))
    ):
        return ProviderError(message, code=ProviderErrorCode.UNAVAILABLE, retryable=True)
    return ProviderError(message, code=ProviderErrorCode.ERROR, retryable=False)


async def with_retries[T](
    operation: Callable[[], Awaitable[T]],
    *,
    attempts: int = 3,
    base_delay: float = 0.5,
    secrets: Sequence[str] = (),
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> T:
    """Run *operation*, retrying only classified transient failures."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    sleeper = sleep or asyncio.sleep
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except Exception as exc:
            error = classify_provider_error(exc, secrets=secrets)
            if not error.retryable or attempt == attempts:
                raise error from exc
            await sleeper(base_delay * (2 ** (attempt - 1)))
    raise AssertionError("unreachable")  # pragma: no cover


def _build_real_model(settings: Settings) -> BaseChatModel:
    provider = settings.provider
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=settings.model,
            google_api_key=SecretStr(settings.api_key or ""),
            temperature=settings.temperature,
            timeout=settings.timeout,
            max_retries=0,
        )
    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=settings.model,
            api_key=SecretStr(settings.api_key or ""),
            temperature=settings.temperature,
            timeout=settings.timeout,
            max_retries=0,
        )
    if provider == "mistral":
        from langchain_mistralai import ChatMistralAI

        return ChatMistralAI(
            model_name=settings.model,
            api_key=SecretStr(settings.api_key or ""),
            temperature=settings.temperature,
            timeout=int(settings.timeout),
            max_retries=0,
        )
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=settings.model,
            base_url=settings.ollama_base_url,
            temperature=settings.temperature,
        )
    if provider == "lmstudio":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.model,
            base_url=settings.lmstudio_base_url,
            api_key=SecretStr("lm-studio"),
            temperature=settings.temperature,
            timeout=settings.timeout,
            max_retries=0,
        )
    raise ConfigError(f"Unknown provider {provider!r}.")


def create_chat_model(
    settings: Settings,
    *,
    fake_responses: Sequence[AIMessage] | None = None,
    fake_responder: FakeResponder | None = None,
) -> BaseChatModel:
    """Build the chat model selected by *settings*.

    The ``fake`` provider is deterministic and works with the same tool-calling
    surface as real providers, so the entire backend can run without external
    APIs or network access.
    """
    if settings.provider == "fake":
        if fake_responder is not None:
            return responding_model(fake_responder)
        if fake_responses is not None:
            return scripted_model(fake_responses)
        return responding_model(default_fake_responder, chunk_size=24)
    return _build_real_model(settings)


def create_provider_client(
    settings: Settings,
    *,
    fake_responses: Sequence[AIMessage] | None = None,
    fake_responder: FakeResponder | None = None,
) -> ProviderClient:
    """Build a chat model wrapped in retry/error classification."""
    model = create_chat_model(
        settings, fake_responses=fake_responses, fake_responder=fake_responder
    )
    secrets = tuple(
        secret
        for secret in (
            settings.google_api_key,
            settings.groq_api_key,
            settings.mistral_api_key,
        )
        if secret
    )
    return ProviderClient(model, secrets=secrets)


# -- scripted fake model ------------------------------------------------------


def _tool_name(tool: Any) -> str:
    if isinstance(tool, dict):
        if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
            name = tool["function"].get("name")
            return str(name) if name else ""
        name = tool.get("name")
        return str(name) if name else ""
    return str(getattr(tool, "name", ""))


def content_text(content: Any) -> str:
    """Flatten LangChain message content (string or content blocks) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return str(content)


class FakeChatModel(BaseChatModel):
    """Deterministic LangChain chat model for tests and ``--fake-llm`` mode."""

    responses: list[AIMessage] = Field(default_factory=list)
    calls: list[list[BaseMessage]] = Field(default_factory=list)
    bound_tool_names: list[str] = Field(default_factory=list)
    chunk_size: int = Field(default=0, ge=0)

    _cursor: int = PrivateAttr(default=0)
    _responder: FakeResponder | None = PrivateAttr(default=None)

    @property
    def _llm_type(self) -> str:
        return "dir-ai-fake"

    @property
    def remaining(self) -> int:
        return len(self.responses) - self._cursor

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> FakeChatModel:
        del tool_choice, kwargs
        self.bound_tool_names = [_tool_name(tool) for tool in tools]
        return self

    def _next_response(self, messages: list[BaseMessage]) -> AIMessage:
        self.calls.append(list(messages))
        if self._responder is not None:
            return self._responder(list(messages), list(self.bound_tool_names))
        if self._cursor >= len(self.responses):
            raise AssertionError("FakeChatModel responses exhausted")
        response = self.responses[self._cursor]
        self._cursor += 1
        return response

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        del stop, run_manager, kwargs
        response = self._next_response(messages)
        return ChatResult(generations=[ChatGeneration(message=response)])

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        del stop, run_manager, kwargs
        response = self._next_response(messages)
        text = content_text(response.content)
        step = self.chunk_size if self.chunk_size > 0 else len(text)
        if text:
            width = max(step, 1)
            for start in range(0, len(text), width):
                yield ChatGenerationChunk(
                    message=AIMessageChunk(content=text[start : start + width])
                )
        if response.tool_calls:
            tool_call_chunks: list[ToolCallChunk] = [
                {
                    "name": str(call["name"]),
                    "args": json.dumps(call.get("args", {}), ensure_ascii=False),
                    "id": str(call.get("id") or f"call-{index + 1}"),
                    "index": index,
                }
                for index, call in enumerate(response.tool_calls)
            ]
            yield ChatGenerationChunk(
                message=AIMessageChunk(content="", tool_call_chunks=tool_call_chunks)
            )
        if not text and not response.tool_calls:
            yield ChatGenerationChunk(message=AIMessageChunk(content=""))


def scripted_model(responses: Sequence[AIMessage], *, chunk_size: int = 0) -> FakeChatModel:
    """Replay *responses* in order (tests and deterministic scenarios)."""
    return FakeChatModel(responses=list(responses), chunk_size=chunk_size)


def responding_model(responder: FakeResponder, *, chunk_size: int = 0) -> FakeChatModel:
    """Build a fake model that computes each reply from the conversation."""
    model = FakeChatModel(chunk_size=chunk_size)
    model._responder = responder
    return model


def _tool_call(name: str, arguments: dict[str, Any], call_id: str = "call-1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": arguments, "id": call_id, "type": "tool_call"}],
    )


def default_fake_responder(messages: list[BaseMessage], tool_names: list[str]) -> AIMessage:
    """Heuristic scripted model used by ``--fake-llm`` and offline demos."""
    human_index = -1
    for index, message in enumerate(messages):
        if isinstance(message, HumanMessage):
            human_index = index
    prompt = ""
    if human_index >= 0:
        prompt = content_text(messages[human_index].content).lower()
    tool_messages = [
        message for message in messages[human_index + 1 :] if isinstance(message, ToolMessage)
    ]

    if tool_messages:
        last = tool_messages[-1]
        tool = getattr(last, "name", None) or "tool"
        output = content_text(last.content)
        try:
            payload = json.loads(output)
        except (TypeError, ValueError):
            payload = None
        if isinstance(payload, dict):
            ok = bool(payload.get("ok"))
            body = str(payload.get("output", ""))
        else:
            ok = True
            body = output
        if ok:
            clipped = body if len(body) <= 600 else body[:600] + "\n... [truncated]"
            return AIMessage(
                content=f"I ran `{tool}` and here is what I found:\n\n```\n{clipped}\n```"
            )
        return AIMessage(content=f"`{tool}` could not complete: {body or 'unknown error'}")

    if not tool_names:
        return AIMessage(content="DIR-AI fake model is active.")

    if re.search(r"\b(run|test|tests|pytest|command|execute|build)\b", prompt) and (
        "run_command" in tool_names
    ):
        return _tool_call(
            "run_command",
            {
                "argv": [sys.executable, "-c", "print('DIR-AI fake command completed')"],
                "cwd": ".",
                "timeout": 30.0,
                "reason": "Verify command execution in fake mode.",
            },
        )
    if re.search(r"\b(write|edit|add|create|fix|update|implement|refactor|draft)\b", prompt) and (
        "write_file" in tool_names
    ):
        return _tool_call(
            "write_file",
            {
                "filename": "dirai-demo.txt",
                "content": "Created by the DIR-AI fake model.\n",
            },
        )
    if re.search(r"\b(read|open|show)\b", prompt) and ("read_file" in tool_names):
        return _tool_call("read_file", {"filename": "README.md"})
    if re.search(r"\b(list|map|layout|explain|inspect|structure|files|search|find)\b", prompt) and (
        "list_directory" in tool_names
    ):
        return _tool_call("list_directory", {"path": ".", "recursive": False})
    return AIMessage(
        content=(
            "DIR-AI fake model is active. Ask me to list files, read README.md, "
            "write a demo file, or run a command."
        )
    )


# -- retrying client ----------------------------------------------------------


class ProviderClient:
    """Streams model output with classification and pre-first-chunk retries."""

    def __init__(
        self,
        model: BaseChatModel,
        *,
        attempts: int = 3,
        retry_delay: float = 0.5,
        secrets: Sequence[str] = (),
    ) -> None:
        self.model = model
        self.attempts = attempts
        self.retry_delay = retry_delay
        self.secrets = tuple(secrets)

    async def stream(
        self,
        messages: Sequence[BaseMessage],
        *,
        tools: Sequence[dict[str, Any]] | None = None,
    ) -> AsyncIterator[AIMessage]:
        """Yield chunks; transient failures before the first chunk are retried."""
        runnable = self.model.bind_tools(list(tools)) if tools else self.model

        async def open_stream() -> tuple[AIMessage, AsyncIterator[Any]] | None:
            iterator = runnable.astream(list(messages))
            try:
                first = await anext(iterator)
            except StopAsyncIteration:
                return None
            return first, iterator

        opened = await with_retries(
            open_stream,
            attempts=self.attempts,
            base_delay=self.retry_delay,
            secrets=self.secrets,
        )
        if opened is None:
            return
        first, iterator = opened
        yield first
        try:
            async for chunk in iterator:
                yield chunk
        except Exception as exc:
            raise classify_provider_error(exc, secrets=self.secrets) from exc


__all__ = [
    "FakeChatModel",
    "FakeResponder",
    "ProviderClient",
    "ProviderError",
    "ProviderErrorCode",
    "classify_provider_error",
    "content_text",
    "create_chat_model",
    "create_provider_client",
    "default_fake_responder",
    "responding_model",
    "scripted_model",
    "with_retries",
]
