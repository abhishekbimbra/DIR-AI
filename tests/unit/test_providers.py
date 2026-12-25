from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import langchain_google_genai
import langchain_groq
import langchain_mistralai
import langchain_ollama
import langchain_openai
import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
)

from dir_ai.config import ConfigError, Settings
from dir_ai.providers import (
    FakeChatModel,
    ProviderClient,
    ProviderError,
    ProviderErrorCode,
    _tool_name,
    classify_provider_error,
    content_text,
    create_chat_model,
    create_provider_client,
    default_fake_responder,
    responding_model,
    scripted_model,
    with_retries,
)


def fake_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "provider": "fake",
        "model": "fake-1",
        "google_api_key": "google-secret",
        "groq_api_key": "",
        "mistral_api_key": "mistral-secret",
    }
    values.update(overrides)
    return Settings(**values)


def real_settings(provider: str) -> Settings:
    return Settings(
        provider=provider,
        model="test-model",
        temperature=0.3,
        timeout=33.0,
        google_api_key="google-k",
        groq_api_key="groq-k",
        mistral_api_key="mistral-k",
        ollama_base_url="http://127.0.0.1:11434",
        lmstudio_base_url="http://127.0.0.1:1234/v1",
    )


class DummyModel:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = {
            key: value.get_secret_value() if hasattr(value, "get_secret_value") else value
            for key, value in kwargs.items()
        }


@pytest.mark.parametrize(
    ("provider", "module", "attribute", "expected"),
    [
        (
            "gemini",
            langchain_google_genai,
            "ChatGoogleGenerativeAI",
            {
                "model": "test-model",
                "google_api_key": "google-k",
                "temperature": 0.3,
                "timeout": 33.0,
                "max_retries": 0,
            },
        ),
        (
            "groq",
            langchain_groq,
            "ChatGroq",
            {
                "model": "test-model",
                "api_key": "groq-k",
                "temperature": 0.3,
                "timeout": 33.0,
                "max_retries": 0,
            },
        ),
        (
            "mistral",
            langchain_mistralai,
            "ChatMistralAI",
            {
                "model_name": "test-model",
                "api_key": "mistral-k",
                "temperature": 0.3,
                "timeout": 33,
                "max_retries": 0,
            },
        ),
        (
            "ollama",
            langchain_ollama,
            "ChatOllama",
            {"model": "test-model", "base_url": "http://127.0.0.1:11434", "temperature": 0.3},
        ),
        (
            "lmstudio",
            langchain_openai,
            "ChatOpenAI",
            {
                "model": "test-model",
                "base_url": "http://127.0.0.1:1234/v1",
                "api_key": "lm-studio",
                "temperature": 0.3,
                "timeout": 33.0,
                "max_retries": 0,
            },
        ),
    ],
)
def test_factory_builds_each_real_provider(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    module: Any,
    attribute: str,
    expected: dict[str, Any],
) -> None:
    monkeypatch.setattr(module, attribute, DummyModel)
    model = create_chat_model(real_settings(provider))
    assert isinstance(model, DummyModel)
    assert model.kwargs == expected


def test_factory_rejects_unknown_provider() -> None:
    with pytest.raises(ConfigError, match="Unknown provider"):
        create_chat_model(Settings(provider="bogus", model="m"))


def test_factory_fake_variants() -> None:
    default = create_chat_model(fake_settings())
    assert isinstance(default, FakeChatModel)
    assert default.chunk_size == 24

    scripted = create_chat_model(fake_settings(), fake_responses=[AIMessage(content="fixed")])
    assert isinstance(scripted, FakeChatModel)
    assert scripted.remaining == 1

    responder = create_chat_model(
        fake_settings(), fake_responder=lambda messages, tools: AIMessage(content="responded")
    )
    assert isinstance(responder, FakeChatModel)
    assert responder.invoke([HumanMessage(content="x")]).content == "responded"


def test_scripted_model_generate_and_exhaustion() -> None:
    model = scripted_model([AIMessage(content="first"), AIMessage(content="second")])
    assert model._llm_type == "dir-ai-fake"
    assert model.remaining == 2
    assert model.invoke([HumanMessage(content="hi")]).content == "first"
    assert model.remaining == 1
    assert model.invoke([HumanMessage(content="again")]).content == "second"
    assert model.remaining == 0
    assert len(model.calls) == 2
    with pytest.raises(AssertionError, match="exhausted"):
        model.invoke([HumanMessage(content="third")])


def test_responding_model_binds_tool_names() -> None:
    seen: dict[str, Any] = {}

    def responder(messages: list[BaseMessage], tools: list[str]) -> AIMessage:
        seen["tools"] = tools
        seen["last"] = messages[-1].content
        return AIMessage(content="ok")

    model = responding_model(responder)
    from types import SimpleNamespace

    model.bind_tools(
        [
            {"type": "function", "function": {"name": "read_file"}},
            {"name": "write_file"},
            SimpleNamespace(name="list_directory"),
            {"type": "function", "function": {}},
            {},
            {"name": ""},
        ],
        tool_choice="auto",
    )
    assert model.bound_tool_names == ["read_file", "write_file", "list_directory", "", "", ""]
    result = model.invoke([HumanMessage(content="hello")])
    assert result.content == "ok"
    assert seen == {"tools": model.bound_tool_names, "last": "hello"}
    assert _tool_name(object()) == ""


async def test_fake_model_streams_text_chunks_and_tool_calls() -> None:
    model = scripted_model(
        [
            AIMessage(
                content="hello world",
                tool_calls=[
                    {
                        "name": "read_file",
                        "args": {"filename": "a.py"},
                        "id": "c1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content=""),
        ],
        chunk_size=4,
    )
    chunks = [chunk async for chunk in model.astream([HumanMessage(content="x")])]
    text = "".join(content_text(chunk.content) for chunk in chunks)
    assert text == "hello world"
    tool_chunks = [chunk for chunk in chunks if chunk.tool_call_chunks]
    assert len(tool_chunks) == 1
    assert tool_chunks[0].tool_call_chunks[0]["name"] == "read_file"
    assert tool_chunks[0].tool_call_chunks[0]["id"] == "c1"
    assert json.loads(tool_chunks[0].tool_call_chunks[0]["args"]) == {"filename": "a.py"}

    empty = [chunk async for chunk in model.astream([HumanMessage(content="y")])]
    assert content_text(empty[0].content) == ""
    assert all(content_text(chunk.content) == "" for chunk in empty)


async def test_fake_model_streams_without_chunk_size_and_generates_tool_ids() -> None:
    model = scripted_model(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "glob", "args": {"pattern": "*.py"}, "id": None, "type": "tool_call"}
                ],
            )
        ]
    )
    chunks = [chunk async for chunk in model.astream([HumanMessage(content="x")])]
    assert [chunk.tool_call_chunks for chunk in chunks if chunk.tool_call_chunks][0][0][
        "id"
    ] == "call-1"


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("plain", "plain"),
        ([{"type": "text", "text": "a"}, "b", {"type": "image"}, 7], "ab"),
        (7, "7"),
    ],
)
def test_content_text_flattens_blocks(content: Any, expected: str) -> None:
    assert content_text(content) == expected


def test_default_fake_responder_routes_prompts() -> None:
    all_tools = [
        "list_directory",
        "read_file",
        "write_file",
        "edit_file",
        "grep",
        "glob",
        "run_command",
    ]
    assert default_fake_responder([], []).content == "DIR-AI fake model is active."
    assert default_fake_responder([AIMessage(content="no human")], all_tools).content.startswith(
        "DIR-AI fake model is active. Ask me"
    )

    def call_for(prompt: str, tools: list[str] | None = None) -> AIMessage:
        messages = [AIMessage(content="system"), HumanMessage(content=prompt)]
        return default_fake_responder(messages, all_tools if tools is None else tools)

    run = call_for("Run the test suite")
    assert run.tool_calls[0]["name"] == "run_command"
    assert run.tool_calls[0]["args"]["argv"][1:] == ["-c", "print('DIR-AI fake command completed')"]

    write = call_for("Add a helper to src/greeter.py")
    assert write.tool_calls[0]["name"] == "write_file"
    assert write.tool_calls[0]["args"]["filename"] == "dirai-demo.txt"

    read = call_for("Read README")
    assert read.tool_calls[0]["name"] == "read_file"

    list_call = call_for("Explain this workspace layout")
    assert list_call.tool_calls[0]["name"] == "list_directory"

    assert "fake model is active. Ask me" in str(call_for("hello there").content)
    assert "fake model is active. Ask me" in str(call_for("run tests", ["read_file"]).content)
    assert "fake model is active. Ask me" in str(call_for("write file", ["read_file"]).content)
    assert "fake model is active. Ask me" in str(call_for("read README", ["glob"]).content)
    assert "fake model is active. Ask me" in str(call_for("list files", ["read_file"]).content)


def test_default_fake_responder_summarizes_tool_results() -> None:
    def tool_messages(payload: str, name: str | None = "read_file") -> list[BaseMessage]:
        return [
            HumanMessage(content="read it"),
            AIMessage(content=""),
            ToolMessage(content=payload, tool_call_id="c1", name=name),
        ]

    ok = default_fake_responder(
        tool_messages(json.dumps({"ok": True, "output": "file body"})), ["read_file"]
    )
    assert "I ran `read_file`" in str(ok.content)
    assert "file body" in str(ok.content)

    clipped = default_fake_responder(
        tool_messages(json.dumps({"ok": True, "output": "x" * 700})), ["read_file"]
    )
    assert "truncated" in str(clipped.content)

    failure = default_fake_responder(
        tool_messages(json.dumps({"ok": False, "output": "denied"})), ["read_file"]
    )
    assert "could not complete: denied" in str(failure.content)

    failure_empty = default_fake_responder(
        tool_messages(json.dumps({"ok": False, "output": ""})), ["read_file"]
    )
    assert "unknown error" in str(failure_empty.content)

    plain = default_fake_responder(tool_messages("not json"), ["read_file"])
    assert "not json" in str(plain.content)

    non_dict = default_fake_responder(tool_messages("[]", name=None), ["read_file"])
    assert "I ran `tool`" in str(non_dict.content)


def test_classify_provider_error_categories() -> None:
    class StatusError(Exception):
        def __init__(self, message: str, status_code: int) -> None:
            super().__init__(message)
            self.status_code = status_code

    class CodeError(Exception):
        def __init__(self, message: str, code: int) -> None:
            super().__init__(message)
            self.code = code

    class ResponseError(Exception):
        def __init__(self, message: str, status: int) -> None:
            super().__init__(message)
            self.response = type("R", (), {"status_code": status})()

    already = ProviderError("wrapped", code=ProviderErrorCode.TIMEOUT, retryable=True)
    wrapped = classify_provider_error(already, secrets=("sk-wrapped",))
    assert wrapped.code is ProviderErrorCode.TIMEOUT and wrapped.retryable is True

    for error in (
        StatusError("bad", 401),
        StatusError("forbidden", 403),
        ValueError("Invalid API key sk-secret"),
        ValueError("unauthorized request"),
    ):
        mapped = classify_provider_error(error, secrets=("sk-secret",))
        assert mapped.code is ProviderErrorCode.AUTH
        assert mapped.retryable is False
        assert "sk-secret" not in str(mapped)

    for error in (
        StatusError("slow down", 429),
        ValueError("rate limit reached"),
        ValueError("quota exceeded"),
    ):
        mapped = classify_provider_error(error)
        assert mapped.code is ProviderErrorCode.RATE_LIMIT
        assert mapped.retryable is True

    for error in (TimeoutError("slow"), ValueError("request timed out")):
        mapped = classify_provider_error(error)
        assert mapped.code is ProviderErrorCode.TIMEOUT
        assert mapped.retryable is True

    for error in (
        ConnectionError("reset"),
        OSError("disk gone"),
        CodeError("server", 503),
        ResponseError("gateway", 502),
        ValueError("service unavailable"),
    ):
        mapped = classify_provider_error(error)
        assert mapped.code is ProviderErrorCode.UNAVAILABLE
        assert mapped.retryable is True

    unknown = classify_provider_error(ValueError("odd"))
    assert unknown.code is ProviderErrorCode.ERROR
    assert unknown.retryable is False

    assert classify_provider_error(ValueError("odd"), secrets=("",)).code is ProviderErrorCode.ERROR

    passthrough = classify_provider_error(already)
    assert passthrough.code is ProviderErrorCode.TIMEOUT
    assert passthrough is not already


class AsyncScriptedModel:
    """Minimal duck-typed model used to exercise ProviderClient retry paths."""

    def __init__(self, scripts: list[list[Any]]) -> None:
        self.scripts = scripts
        self.calls = 0

    def bind_tools(self, tools: list[Any], **kwargs: Any) -> AsyncScriptedModel:
        return self

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[Any]:
        script = self.scripts[self.calls]
        self.calls += 1
        for item in script:
            if isinstance(item, BaseException):
                raise item
            yield item


async def collect(
    client: ProviderClient, messages: list[BaseMessage] | None = None, **kwargs: Any
) -> list[AIMessageChunk]:
    chunk_list: list[AIMessageChunk] = []
    async for chunk in client.stream(messages or [HumanMessage(content="hi")], **kwargs):
        chunk_list.append(chunk)
    return chunk_list


async def test_provider_client_streams_with_and_without_tools() -> None:
    scripted = scripted_model([AIMessage(content="a"), AIMessage(content="b")], chunk_size=1)
    client = ProviderClient(scripted)
    no_tools = await collect(client)
    assert "".join(str(chunk.content) for chunk in no_tools) == "a"
    assert scripted.bound_tool_names == []

    tools = [{"name": "read_file", "description": "d", "parameters": {"type": "object"}}]
    with_tools = await collect(client, tools=tools)
    assert "".join(str(chunk.content) for chunk in with_tools) == "b"
    assert scripted.bound_tool_names == ["read_file"]


async def test_provider_client_handles_empty_stream() -> None:
    client = ProviderClient(AsyncScriptedModel([[]]))
    assert await collect(client) == []


async def test_provider_client_retries_before_first_chunk() -> None:
    model = AsyncScriptedModel(
        [
            [TimeoutError("slow")],
            [ConnectionError("reset")],
            [AIMessageChunk(content="ok")],
        ]
    )
    client = ProviderClient(model, attempts=3, retry_delay=0.0)
    chunks = await collect(client)
    assert "".join(str(chunk.content) for chunk in chunks) == "ok"
    assert model.calls == 3


async def test_provider_client_does_not_retry_after_output_started() -> None:
    model = AsyncScriptedModel([[AIMessageChunk(content="partial"), ConnectionError("drop")]])
    client = ProviderClient(model, attempts=3, retry_delay=0.0)
    with pytest.raises(ProviderError) as exc:
        await collect(client)
    assert exc.value.code is ProviderErrorCode.UNAVAILABLE
    assert model.calls == 1


async def test_provider_client_raises_after_exhausting_attempts_and_for_non_retryable() -> None:
    always = AsyncScriptedModel([[ConnectionError("down")], [ConnectionError("down")]])
    client = ProviderClient(always, attempts=2, retry_delay=0.0)
    with pytest.raises(ProviderError) as exc:
        await collect(client)
    assert exc.value.code is ProviderErrorCode.UNAVAILABLE
    assert always.calls == 2

    fatal = AsyncScriptedModel([[ValueError("bad key sk-secret")]])
    client = ProviderClient(fatal, attempts=3, retry_delay=0.0, secrets=("sk-secret",))
    with pytest.raises(ProviderError) as exc:
        await collect(client)
    assert exc.value.code is ProviderErrorCode.AUTH
    assert "sk-secret" not in str(exc.value)
    assert fatal.calls == 1


@pytest.mark.parametrize("attempts", [0, -1])
async def test_with_retries_validates_attempts(attempts: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        await with_retries(lambda: _never(), attempts=attempts)


async def _never() -> str:
    return "never"


async def test_with_retries_backoff_and_unused_sleep_paths() -> None:
    delays: list[float] = []

    async def record(delay: float) -> None:
        delays.append(delay)

    outcomes: list[object] = [TimeoutError("t"), ConnectionError("c"), "done"]

    async def operation() -> str:
        item = outcomes.pop(0)
        if isinstance(item, BaseException):
            raise item
        return str(item)

    assert await with_retries(operation, attempts=3, base_delay=0.5, sleep=record) == "done"
    assert delays == [0.5, 1.0]

    async def immediate() -> str:
        return "now"

    assert await with_retries(immediate, attempts=1, sleep=record) == "now"
    assert delays == [0.5, 1.0]

    async def fail() -> str:
        raise ValueError("fatal")

    with pytest.raises(ProviderError):
        await with_retries(fail, attempts=5, sleep=record)


def test_create_provider_client_collects_only_set_secrets() -> None:
    client = create_provider_client(fake_settings())
    assert isinstance(client.model, FakeChatModel)
    assert client.secrets == ("google-secret", "mistral-secret")

    empty = create_provider_client(fake_settings(google_api_key=None, mistral_api_key=None))
    assert empty.secrets == ()
