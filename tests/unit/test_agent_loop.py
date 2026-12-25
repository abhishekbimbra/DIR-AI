from __future__ import annotations

import asyncio
import io
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from rich.console import Console

from dir_ai.agent.loop import AgentLoop, EventApprovalHandler
from dir_ai.agent.runner import build_agent_loop, cli_emitter, run_agent, run_agent_async
from dir_ai.approval import (
    ApprovalDecision,
    ApprovalKind,
    ApprovalRequest,
    AutoApprove,
    AutoDeny,
)
from dir_ai.config import Settings
from dir_ai.events import (
    ApprovalRequestEvent,
    ApprovalResolvedEvent,
    AssistantDelta,
    ErrorEvent,
    PolicyChanged,
    ProtocolErrorCode,
    ToolResultEvent,
    TurnDone,
    TurnStatus,
    encode_event,
    parse_server_event,
)
from dir_ai.execution import ToolExecutor
from dir_ai.policy import ApprovalPolicy, PolicyMode
from dir_ai.providers import (
    ProviderClient,
    ProviderError,
    ProviderErrorCode,
    create_provider_client,
)
from dir_ai.results import ErrorCode, ToolResult
from dir_ai.sandbox import SandboxPolicy
from dir_ai.tools.schemas import TOOL_SCHEMAS


def fake_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "provider": "fake",
        "model": "scripted-fake",
        "max_iterations": 5,
    }
    values.update(overrides)
    return Settings(**values)


class EventLog:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def __call__(self, event: Any) -> None:
        self.events.append(event)

    def types(self) -> list[str]:
        return [event.type for event in self.events]


class ChunkScriptModel:
    """Duck-typed model yielding raw chunks/errors per call (for edge cases)."""

    def __init__(self, scripts: list[list[Any]]) -> None:
        self.scripts = scripts
        self.messages: list[list[BaseMessage]] = []
        self.bound_tools: list[str] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> ChunkScriptModel:
        del kwargs
        self.bound_tools = [tool["name"] for tool in tools]
        return self

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[Any]:
        self.messages.append(list(messages))
        script = self.scripts[len(self.messages) - 1]
        for item in script:
            if isinstance(item, BaseException):
                raise item
            yield item


class RaisingBindModel:
    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        del tools, kwargs
        raise RuntimeError("secret-value-should-not-leak")

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[Any]:
        del messages
        if False:  # pragma: no cover - makes this an async generator
            yield None


class ExplodingExecutor:
    async def call(self, name: str, **arguments: Any) -> ToolResult:
        del name, arguments
        raise ValueError("kaboom")


class BlockingModel:
    def __init__(self) -> None:
        self.started = asyncio.Event()

    def bind_tools(self, tools: Any, **kwargs: Any) -> BlockingModel:
        del tools, kwargs
        return self

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[Any]:
        del messages
        self.started.set()
        await asyncio.Event().wait()
        if False:  # pragma: no cover
            yield None


def tool_call(name: str, args: Any, call_id: str | None = "call-1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def make_loop(
    tmp_path: Path,
    responses: list[Any] | None = None,
    *,
    settings: Settings | None = None,
    handler: Any = None,
    mode: PolicyMode = PolicyMode.AUTO_READ,
    executor: Any = None,
    provider: ProviderClient | None = None,
    emit: EventLog | None = None,
) -> tuple[AgentLoop, EventLog]:
    log = emit or EventLog()
    settings = settings or fake_settings()
    active_handler = handler or AutoApprove()
    sandbox = SandboxPolicy(root=tmp_path)
    if executor is None:
        active: Any = ToolExecutor(
            sandbox,
            EventApprovalHandler(active_handler, log),
            ApprovalPolicy(mode),
        )
    else:
        active = executor
    client = provider or create_provider_client(settings, fake_responses=responses or [])
    return AgentLoop(active, client, settings, log), log


async def test_final_text_streams_and_completes(tmp_path: Path) -> None:
    loop, log = make_loop(tmp_path, [AIMessage(content="Hello from the fake model.")])
    result = await loop.run_turn("Hi", turn_id="turn-1")

    assert result.status is TurnStatus.COMPLETED
    assert result.text == "Hello from the fake model."
    assert result.tool_calls == 0
    assert result.error is None
    assert result.message_id is not None
    assert log.types() == ["assistant.delta", "turn.done"]

    delta = log.events[0]
    done = log.events[1]
    assert isinstance(delta, AssistantDelta)
    assert delta.turn_id == "turn-1"
    assert delta.message_id == result.message_id
    assert done == TurnDone(
        turn_id="turn-1", message_id=result.message_id, status=TurnStatus.COMPLETED
    )
    assert parse_server_event(encode_event(delta)) == delta
    assert parse_server_event(encode_event(done)) == done

    model = loop.provider.model
    assert model.bound_tool_names == [schema["name"] for schema in TOOL_SCHEMAS]
    assert isinstance(model.calls[0][0], SystemMessage)
    assert isinstance(model.calls[0][1], HumanMessage)
    assert "sandboxed local workspace" in str(model.calls[0][0].content)


async def test_tool_call_round_trip_feeds_tool_message_back(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    responses = [
        AIMessage(
            content="Let me read.",
            tool_calls=[
                {
                    "name": "read_file",
                    "args": {"filename": "app.py"},
                    "id": "call-1",
                    "type": "tool_call",
                }
            ],
        ),
        AIMessage(content="It adds two numbers."),
    ]
    loop, log = make_loop(tmp_path, responses)
    result = await loop.run_turn("read app.py", turn_id="turn-2")

    assert result.status is TurnStatus.COMPLETED
    assert result.text == "It adds two numbers."
    assert result.tool_calls == 1
    assert log.types() == ["assistant.delta", "tool.result", "assistant.delta", "turn.done"]

    tool_event = log.events[1]
    assert isinstance(tool_event, ToolResultEvent)
    assert tool_event.ok is True
    assert tool_event.tool == "read_file"
    assert tool_event.call_id == "call-1"
    assert "def add" in tool_event.output
    assert parse_server_event(encode_event(tool_event)) == tool_event

    second_call = loop.provider.model.calls[1]
    assert isinstance(second_call[2], AIMessage)
    assert second_call[2].tool_calls[0]["name"] == "read_file"
    tool_message = second_call[3]
    assert isinstance(tool_message, ToolMessage)
    assert tool_message.tool_call_id == "call-1"
    assert tool_message.name == "read_file"
    payload = json.loads(str(tool_message.content))
    assert payload["ok"] is True
    assert "def add" in payload["output"]


async def test_write_approval_emits_events_and_writes_after_approval(tmp_path: Path) -> None:
    handler = AutoApprove()
    responses = [
        tool_call("write_file", {"filename": "new.txt", "content": "hello\n"}, "call-w"),
        AIMessage(content="Created new.txt."),
    ]
    loop, log = make_loop(tmp_path, responses, handler=handler)
    result = await loop.run_turn("write it", turn_id="turn-w")

    assert result.status is TurnStatus.COMPLETED
    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "hello\n"
    assert log.types() == [
        "approval.request",
        "approval.resolved",
        "tool.result",
        "assistant.delta",
        "turn.done",
    ]
    request, resolved, tool_event = log.events[0], log.events[1], log.events[2]
    assert isinstance(request, ApprovalRequestEvent)
    assert request.kind is ApprovalKind.WRITE
    assert request.target == "new.txt"
    assert request.is_new is True
    assert "+hello" in request.diff
    assert request.argv is None
    assert parse_server_event(encode_event(request)) == request
    assert isinstance(resolved, ApprovalResolvedEvent)
    assert resolved.request_id == request.request_id
    assert resolved.approved is True
    assert resolved.note == "auto-approved"
    assert resolved.timed_out is False
    assert isinstance(tool_event, ToolResultEvent)
    assert tool_event.ok is True
    assert handler.requests[0].summary == "Write new file: new.txt"


async def test_denied_write_is_reported_and_status_depends_on_final_text(tmp_path: Path) -> None:
    for final_text, expected in [("", TurnStatus.DENIED), ("Okay, skipped.", TurnStatus.COMPLETED)]:
        name = f"denied-{final_text or 'silent'}.txt"
        responses = [
            tool_call("write_file", {"filename": name, "content": "x"}, f"call-{name}"),
            AIMessage(content=final_text),
        ]
        loop, log = make_loop(tmp_path, responses, handler=AutoDeny(note="not now"))
        result = await loop.run_turn("write")

        assert result.status is expected
        assert (tmp_path / name).exists() is False
        assert log.types()[0:2] == ["approval.request", "approval.resolved"]
        resolved = log.events[1]
        assert isinstance(resolved, ApprovalResolvedEvent)
        assert resolved.approved is False
        assert resolved.note == "not now"
        tool_event = log.events[2]
        assert isinstance(tool_event, ToolResultEvent)
        assert tool_event.ok is False
        assert tool_event.error_code is ErrorCode.DENIED
        assert "not now" in tool_event.output
        done = log.events[-1]
        assert isinstance(done, TurnDone)
        assert done.status is expected


async def test_read_only_policy_denies_without_approval_events(tmp_path: Path) -> None:
    handler = AutoApprove()
    responses = [
        tool_call("write_file", {"filename": "x.txt", "content": "x"}, "call-ro"),
        AIMessage(content=""),
    ]
    loop, log = make_loop(tmp_path, responses, handler=handler, mode=PolicyMode.READ_ONLY)
    result = await loop.run_turn("write")

    assert result.status is TurnStatus.DENIED
    assert handler.requests == []
    assert "approval.request" not in log.types()
    tool_event = log.events[0]
    assert isinstance(tool_event, ToolResultEvent)
    assert tool_event.error_code is ErrorCode.DENIED
    assert "does not allow write" in tool_event.output
    assert (tmp_path / "x.txt").exists() is False


async def test_unknown_tool_and_bad_arguments_become_tool_errors(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x\n", encoding="utf-8")
    responses = [
        AIMessage(
            content="",
            tool_calls=[
                {"name": "missing_tool", "args": {}, "id": "c1", "type": "tool_call"},
                {
                    "name": "read_file",
                    "args": {"filename": "app.py", "nonsense": True},
                    "id": "c2",
                    "type": "tool_call",
                },
            ],
        ),
        AIMessage(content="Both failed."),
    ]
    loop, log = make_loop(tmp_path, responses)
    result = await loop.run_turn("do things")

    assert result.tool_calls == 2
    assert result.status is TurnStatus.COMPLETED
    first, second = log.events[0], log.events[1]
    assert isinstance(first, ToolResultEvent) and first.error_code is ErrorCode.INVALID_ARGUMENT
    assert "Unknown tool" in first.output
    assert isinstance(second, ToolResultEvent)
    assert second.error_code is ErrorCode.INVALID_ARGUMENT
    assert "Bad arguments" in second.output


async def test_malformed_tool_calls_become_invalid_results(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x\n", encoding="utf-8")
    first_chunk = SimpleNamespace(
        content="",
        tool_calls=[],
        invalid_tool_calls=[
            {"name": "read_file", "args": "not-an-object", "id": "bad-1", "error": "bad json"},
            {"name": "", "args": {}, "id": None},
        ],
    )
    second_chunk = AIMessageChunk(content="Recovered.")
    model = ChunkScriptModel([[first_chunk], [second_chunk]])
    provider = ProviderClient(model)
    loop, log = make_loop(tmp_path, provider=provider)
    result = await loop.run_turn("go")

    assert result.status is TurnStatus.COMPLETED
    assert result.text == "Recovered."
    assert result.tool_calls == 2
    assert log.types() == ["tool.result", "tool.result", "assistant.delta", "turn.done"]
    assert all(
        isinstance(event, ToolResultEvent) and event.error_code is ErrorCode.INVALID_ARGUMENT
        for event in log.events[:2]
    )
    assert log.events[0].call_id == "bad-1"
    assert log.events[1].tool == "unknown"
    assert "Invalid tool call" in log.events[0].output
    assert "malformed arguments" in log.events[1].output

    tool_messages = [m for m in model.messages[1] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_messages] == ["bad-1", tool_messages[1].tool_call_id]
    assert tool_messages[1].tool_call_id.startswith("call-")
    assert tool_messages[1].name == "unknown"


async def test_calls_without_ids_get_generated_ids_and_object_dumps(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x\n", encoding="utf-8")

    class Dumpable:
        def model_dump(self) -> dict[str, Any]:
            return {"name": "read_file", "args": {"filename": "app.py"}, "id": None}

    chunk = SimpleNamespace(
        content="",
        tool_calls=[
            Dumpable(),
            {"name": "read_file", "args": {"filename": "app.py"}, "id": ""},
            {"name": "read_file", "args": "bad", "id": "bad-args"},
            {"args": {}, "id": "no-name"},
            12345,
        ],
        invalid_tool_calls=[
            "not-a-dict",
            {"name": "glob", "args": {"pattern": "*.py"}, "id": None, "error": "broken"},
        ],
    )
    model = ChunkScriptModel([[chunk], [AIMessageChunk(content="done")]])
    loop, log = make_loop(tmp_path, provider=ProviderClient(model))
    result = await loop.run_turn("go")

    assert result.status is TurnStatus.COMPLETED
    assert result.tool_calls == 7
    tool_results = [event for event in log.events if isinstance(event, ToolResultEvent)]
    ok_results = [event for event in tool_results if event.ok]
    assert len(ok_results) == 2
    assert all(event.call_id.startswith("call-") for event in ok_results)
    invalid = [event for event in tool_results if not event.ok]
    assert len(invalid) == 5
    assert {event.error_code for event in invalid} == {ErrorCode.INVALID_ARGUMENT}
    assert any("tool name is empty" in event.output for event in invalid)
    assert any("tool arguments must be a JSON object" in event.output for event in invalid)
    assert any("broken" in event.output for event in invalid)

    tool_messages = [m for m in model.messages[1] if isinstance(m, ToolMessage)]
    assert len(tool_messages) == 7
    assert len({m.tool_call_id for m in tool_messages}) == 7


async def test_empty_stream_completes_with_empty_text(tmp_path: Path) -> None:
    model = ChunkScriptModel([[]])
    loop, log = make_loop(tmp_path, provider=ProviderClient(model))
    result = await loop.run_turn("hello")

    assert result.status is TurnStatus.COMPLETED
    assert result.text == ""
    assert result.message_id is not None
    assert result.tool_calls == 0
    assert log.types() == ["turn.done"]
    done = log.events[0]
    assert isinstance(done, TurnDone)
    assert done.status is TurnStatus.COMPLETED
    assert done.message_id == result.message_id
    assert done.turn_id == result.turn_id


async def test_max_iterations_emits_error_and_turn_done(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x\n", encoding="utf-8")
    settings = fake_settings(max_iterations=2)
    responses = [
        tool_call("read_file", {"filename": "app.py"}, "c1"),
        tool_call("read_file", {"filename": "app.py"}, "c2"),
        AIMessage(content="never reached"),
    ]
    loop, log = make_loop(tmp_path, responses, settings=settings)
    result = await loop.run_turn("loop forever", turn_id="turn-max")

    assert result.status is TurnStatus.ERROR
    assert result.tool_calls == 2
    assert result.error == "Reached the maximum of 2 model iterations."
    assert log.types()[-2:] == ["error", "turn.done"]
    error = log.events[-2]
    assert isinstance(error, ErrorEvent)
    assert error.code is ProtocolErrorCode.MAX_ITERATIONS
    assert error.turn_id == "turn-max"
    done = log.events[-1]
    assert isinstance(done, TurnDone)
    assert done.status is TurnStatus.ERROR
    assert done.error == result.error
    assert done.message_id == result.message_id


async def test_provider_error_emits_error_and_turn_done(tmp_path: Path) -> None:
    model = ChunkScriptModel([[ProviderError("rate limited", code=ProviderErrorCode.RATE_LIMIT)]])
    provider = ProviderClient(model, attempts=1, retry_delay=0)
    loop, log = make_loop(tmp_path, provider=provider)
    result = await loop.run_turn("hi", turn_id="turn-err")

    assert result.status is TurnStatus.ERROR
    assert result.error == "rate limited"
    assert log.types() == ["error", "turn.done"]
    error = log.events[0]
    assert isinstance(error, ErrorEvent)
    assert error.code is ProtocolErrorCode.PROVIDER_ERROR
    assert error.message == "rate limited"
    done = log.events[1]
    assert isinstance(done, TurnDone)
    assert done.status is TurnStatus.ERROR
    assert done.error == "rate limited"
    assert done.message_id == result.message_id


async def test_provider_error_with_empty_message_uses_fallback(tmp_path: Path) -> None:
    model = ChunkScriptModel([[ProviderError("", code=ProviderErrorCode.ERROR)]])
    loop, log = make_loop(tmp_path, provider=ProviderClient(model, attempts=1))
    result = await loop.run_turn("hi")
    assert result.error == "Provider request failed."
    assert isinstance(log.events[0], ErrorEvent)
    assert log.events[0].message == "Provider request failed."


async def test_unexpected_provider_exception_is_internal_and_redacted(tmp_path: Path) -> None:
    provider = ProviderClient(RaisingBindModel(), attempts=1)
    loop, log = make_loop(tmp_path, provider=provider)
    result = await loop.run_turn("hi")

    assert result.status is TurnStatus.ERROR
    assert result.error == "Unexpected error while contacting the model provider."
    assert "secret-value-should-not-leak" not in encode_event(log.events[0])
    assert log.types() == ["error", "turn.done"]
    assert log.events[0].code is ProtocolErrorCode.INTERNAL_ERROR


async def test_cancellation_emits_turn_done_cancelled(tmp_path: Path) -> None:
    model = BlockingModel()
    loop, log = make_loop(tmp_path, provider=ProviderClient(model))
    task = asyncio.create_task(loop.run_turn("wait", turn_id="turn-cancel"))
    await asyncio.wait_for(model.started.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert log.events == [TurnDone(turn_id="turn-cancel", status=TurnStatus.CANCELLED)]


async def test_executor_exception_is_turned_into_unknown_tool_result(tmp_path: Path) -> None:
    responses = [tool_call("read_file", {"filename": "x"}, "c1"), AIMessage(content="Failed.")]
    provider = create_provider_client(fake_settings(), fake_responses=responses)
    loop, log = make_loop(tmp_path, executor=ExplodingExecutor(), provider=provider)
    result = await loop.run_turn("go")

    assert result.status is TurnStatus.COMPLETED
    tool_event = log.events[0]
    assert isinstance(tool_event, ToolResultEvent)
    assert tool_event.error_code is ErrorCode.UNKNOWN
    assert tool_event.output == "Tool execution failed: ValueError"


def test_normalize_calls_edge_shapes() -> None:
    calls, invalid = AgentLoop._normalize_calls(
        [
            {"name": "", "args": {}, "id": "x"},
            {"name": "read_file", "args": ["bad"], "id": "y"},
            {"name": "read_file", "args": {"filename": "a"}, "id": None},
            SimpleNamespace(model_dump=lambda: {"name": "glob", "args": {}}),
            7,
        ]
    )
    assert [call["name"] for call in calls] == ["read_file", "glob"]
    assert calls[0]["id"].startswith("call-")
    assert [item["error"] for item in invalid[:3]] == [
        "tool name is empty",
        "tool arguments must be a JSON object",
        "tool name is empty",
    ]
    assert invalid[-1]["name"] == "unknown"

    norm_invalid = AgentLoop._normalize_invalid(
        [{"name": "x", "id": "i1"}, SimpleNamespace(model_dump=lambda: {"name": "y"}), 5]
    )
    assert norm_invalid[0]["id"] == "i1"
    assert norm_invalid[0]["error"] == "malformed arguments"
    assert norm_invalid[1]["id"].startswith("call-")
    assert norm_invalid[2]["name"] == ""


async def test_event_approval_handler_round_trip_and_timeout_fields(tmp_path: Path) -> None:
    log = EventLog()

    class TimedOut:
        async def request(self, request: ApprovalRequest) -> ApprovalDecision:
            del request
            return ApprovalDecision(False, note="too slow", timed_out=True)

    handler = EventApprovalHandler(TimedOut(), log)
    request = ApprovalRequest(request_id="req-1", kind=ApprovalKind.READ, target="a.txt")
    decision = await handler.request(request)

    assert decision == ApprovalDecision(False, note="too slow", timed_out=True)
    assert log.types() == ["approval.request", "approval.resolved"]
    resolved = log.events[1]
    assert isinstance(resolved, ApprovalResolvedEvent)
    assert resolved.request_id == "req-1"
    assert resolved.timed_out is True
    assert resolved.note == "too slow"


async def test_runner_fake_llm_list_files_round_trip(repo: Path) -> None:
    log = EventLog()
    settings = fake_settings()
    result = await run_agent_async(
        "List the files in this workspace",
        settings,
        root=repo,
        handler=AutoApprove(),
        emit=log,
        turn_id="turn-run",
    )
    assert result.status is TurnStatus.COMPLETED
    assert result.tool_calls == 1
    tool_event = next(event for event in log.events if isinstance(event, ToolResultEvent))
    assert tool_event.tool == "list_directory"
    assert tool_event.ok is True
    assert "README.md" in tool_event.output
    assert result.text and "I ran `list_directory`" in result.text


async def test_runner_fake_llm_write_requires_and_uses_approval(tmp_path: Path) -> None:
    log = EventLog()
    settings = fake_settings()
    result = await run_agent_async(
        "Create a demo helper",
        settings,
        root=tmp_path,
        handler=AutoApprove(),
        emit=log,
    )
    assert result.status is TurnStatus.COMPLETED
    assert (tmp_path / "dirai-demo.txt").read_text(encoding="utf-8").startswith("Created by")
    assert log.types()[0:2] == ["approval.request", "approval.resolved"]
    assert log.types()[-1] == "turn.done"


async def test_build_agent_loop_defaults(tmp_path: Path) -> None:
    settings = fake_settings()
    provider = create_provider_client(settings, fake_responses=[])
    loop = build_agent_loop(
        settings,
        sandbox=SandboxPolicy(root=tmp_path),
        provider=provider,
        handler=AutoApprove(),
    )
    assert isinstance(loop, AgentLoop)
    assert loop.provider is provider

    log = EventLog()
    loop2 = build_agent_loop(settings, root=tmp_path, emit=log)
    assert loop2.executor.approval.inner is not None
    assert isinstance(loop2.provider, ProviderClient)


def test_runner_cli_emitter_renders_each_event_type() -> None:
    buffer = io.StringIO()
    console = Console(file=buffer, force_terminal=False, width=200, color_system=None)
    emit = cli_emitter(console)

    async def drive() -> None:
        await emit(AssistantDelta(turn_id="t", message_id="m", text="streamed text"))
        await emit(
            ToolResultEvent(turn_id="t", call_id="c1", tool="read_file", ok=True, output="body")
        )
        await emit(
            ToolResultEvent(
                turn_id="t",
                call_id="c2",
                tool="write_file",
                ok=False,
                output="denied",
                error_code=ErrorCode.DENIED,
            )
        )
        await emit(
            ToolResultEvent(
                turn_id="t",
                call_id="c3",
                tool="write_file",
                ok=False,
                output="failed",
            )
        )
        await emit(ErrorEvent(code=ProtocolErrorCode.INTERNAL_ERROR, message="boom"))
        await emit(TurnDone(turn_id="t", status=TurnStatus.COMPLETED))
        await emit(PolicyChanged(mode=PolicyMode.AUTO_READ))

    asyncio.run(drive())
    output = buffer.getvalue()
    assert "streamed text" in output
    assert "tool read_file: ok" in output
    assert "tool write_file: failed (denied)" in output
    assert "tool write_file: failed (error)" in output
    assert "Error: boom" in output

    default_emit = cli_emitter()
    assert callable(default_emit)


def test_run_agent_sync_entrypoint_prints_and_returns(capsys: pytest.CaptureFixture[str]) -> None:
    run_agent("hello", fake_settings(), handler=AutoApprove())
    output = capsys.readouterr().out
    assert "fake model is active" in output
