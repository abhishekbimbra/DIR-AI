from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from dir_ai.approval import (
    ApprovalKind,
    AutoDeny,
    RemoteApprovalHandler,
)
from dir_ai.config import Settings
from dir_ai.events import (
    ApprovalDecisionEvent,
    ApprovalRequestEvent,
    ApprovalResolvedEvent,
    AssistantDelta,
    ChatSend,
    ErrorEvent,
    PolicyChanged,
    PolicyMode,
    PolicySet,
    ProtocolErrorCode,
    SessionReady,
    SessionStart,
    ToolResultEvent,
    TurnDone,
    TurnStatus,
    encode_event,
    parse_server_event,
)
from dir_ai.execution import ToolExecutor
from dir_ai.providers import FakeChatModel, ProviderClient, create_provider_client
from dir_ai.results import ErrorCode
from dir_ai.sandbox import SandboxError, SandboxPolicy
from dir_ai.server import (
    CLOSE_AUTH_FAILED,
    CLOSE_HANDSHAKE_TIMEOUT,
    CLOSE_INTERNAL_ERROR,
    CLOSE_NORMAL,
    CLOSE_PROTOCOL_ERROR,
    INTERNAL_ERROR_MESSAGE,
    MAX_DELTA_CHARS,
    MAX_ERROR_CHARS,
    DirAiServer,
)
from dir_ai.server import server as server_module
from dir_ai.server.server import (
    _ActiveSession,
    _Session,
    _workspace_info,
)

pytestmark = pytest.mark.enable_socket
TOKEN = "test-token-123"
WORKSPACE_RULE = "Use small functions."


def fake_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "provider": "fake",
        "model": "scripted-fake",
        "max_iterations": 5,
    }
    values.update(overrides)
    return Settings(**values)


def tool_call(name: str, args: dict[str, Any], call_id: str = "call-1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def scripted_factory(responses: list[AIMessage]) -> Callable[[], ProviderClient]:
    def factory() -> ProviderClient:
        return create_provider_client(fake_settings(), fake_responses=responses)

    return factory


async def start_server(
    *,
    settings: Settings | None = None,
    token: str = TOKEN,
    provider_factory: Callable[[], ProviderClient] | None = None,
    **kwargs: Any,
) -> DirAiServer:
    server = DirAiServer(
        settings or fake_settings(),
        token,
        provider_factory=provider_factory,
        **kwargs,
    )
    await server.start()
    return server


async def connect_client(server: DirAiServer) -> Any:
    return await connect(server.url, proxy=None, compression=None, open_timeout=5)


async def recv_event(ws: Any, timeout: float = 5.0) -> Any:
    raw = await asyncio.wait_for(ws.recv(), timeout)
    return parse_server_event(raw)


async def expect_closed(ws: Any, code: int, timeout: float = 5.0) -> ConnectionClosed:
    with pytest.raises(ConnectionClosed) as excinfo:
        await asyncio.wait_for(ws.recv(), timeout)
    closed = excinfo.value
    assert closed.rcvd is not None
    assert closed.rcvd.code == code
    return closed


async def open_session(
    ws: Any,
    workspace: Path | str,
    *,
    token: str = TOKEN,
    mode: str | None = None,
) -> SessionReady:
    payload: dict[str, Any] = {
        "type": "session.start",
        "protocol": 1,
        "token": token,
        "workspace": str(workspace),
    }
    if mode is not None:
        payload["mode"] = mode
    await ws.send(json.dumps(payload))
    event = await recv_event(ws)
    assert isinstance(event, SessionReady)
    return event


async def send_chat(ws: Any, turn_id: str, text: str) -> None:
    await ws.send(encode_event(ChatSend(turn_id=turn_id, text=text)))


async def collect_turn(ws: Any, turn_id: str) -> list[Any]:
    events: list[Any] = []
    while True:
        event = await recv_event(ws)
        events.append(event)
        if isinstance(event, TurnDone) and event.turn_id == turn_id:
            return events


class StubWebSocket:
    """Minimal WebSocket stand-in for deterministic unit-level failure tests."""

    def __init__(
        self,
        *,
        send_error: BaseException | None = None,
        close_error: BaseException | None = None,
    ) -> None:
        self.sent: list[str] = []
        self.closed: list[tuple[int, str]] = []
        self._send_error = send_error
        self._close_error = close_error

    async def send(self, payload: str) -> None:
        if self._send_error is not None:
            raise self._send_error
        self.sent.append(payload)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if self._close_error is not None:
            raise self._close_error
        self.closed.append((code, reason))


# -- construction, properties, and unit-level session behaviour --------------


@pytest.mark.parametrize(
    ("token", "kwargs"),
    [
        ("", {}),
        (None, {}),
        ("token", {"port": -1}),
        ("token", {"port": 65_536}),
        ("token", {"handshake_timeout": 0}),
        ("token", {"approval_timeout": 0}),
    ],
)
def test_server_validates_constructor(token: Any, kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        DirAiServer(fake_settings(), token, **kwargs)


async def test_server_lifecycle_and_url() -> None:
    server = DirAiServer(fake_settings(), TOKEN)
    with pytest.raises(RuntimeError, match="not running"):
        _ = server.port
    with pytest.raises(RuntimeError, match="not running"):
        _ = server.url

    await server.close()
    await asyncio.wait_for(server.wait_stopped(), 1)

    await server.start()
    port = server.port
    assert port > 0
    assert server.url == f"ws://127.0.0.1:{port}"
    with pytest.raises(RuntimeError, match="already running"):
        await server.start()

    waiter = asyncio.create_task(server.wait_stopped())
    await asyncio.sleep(0)
    await server.close()
    await asyncio.wait_for(waiter, 5)
    await server.close()


def test_workspace_info_handles_roots_without_name(tmp_path: Path) -> None:
    named = _workspace_info(tmp_path)
    assert named.path == str(tmp_path)
    assert named.name == tmp_path.name

    root = Path(tmp_path.anchor or "/")
    unnamed = _workspace_info(root)
    assert unnamed.name == str(root)


async def test_session_emit_splits_long_deltas_and_clips_errors() -> None:
    server = DirAiServer(fake_settings(), TOKEN)
    ws = StubWebSocket()
    session = _Session(server, ws)  # type: ignore[arg-type]

    long_text = "a" * (MAX_DELTA_CHARS * 2 + 5)
    await session._emit(AssistantDelta(turn_id="t-1", message_id="m-1", text=long_text))
    chunks = [parse_server_event(raw) for raw in ws.sent]
    assert [len(chunk.text) for chunk in chunks] == [MAX_DELTA_CHARS, MAX_DELTA_CHARS, 5]
    assert "".join(chunk.text for chunk in chunks) == long_text
    assert {(chunk.turn_id, chunk.message_id) for chunk in chunks} == {("t-1", "m-1")}

    ws.sent.clear()
    await session._emit(
        ErrorEvent(
            code=ProtocolErrorCode.INTERNAL_ERROR,
            message="e" * (MAX_ERROR_CHARS + 10),
            turn_id="t-1",
            request_id="req-1",
        )
    )
    [clipped] = [parse_server_event(raw) for raw in ws.sent]
    assert clipped == ErrorEvent(
        code=ProtocolErrorCode.INTERNAL_ERROR,
        message="e" * MAX_ERROR_CHARS + " [truncated]",
        turn_id="t-1",
        request_id="req-1",
    )

    ws.sent.clear()
    short = ErrorEvent(code=ProtocolErrorCode.BUSY, message="short")
    await session._emit(short)
    assert parse_server_event(ws.sent[0]) == short


async def test_session_emit_stops_after_send_failure_and_skips_when_closed() -> None:
    server = DirAiServer(fake_settings(), TOKEN)
    failing = StubWebSocket(send_error=ConnectionClosed(None, None))
    session = _Session(server, failing)  # type: ignore[arg-type]

    await session._emit(PolicyChanged(mode=PolicyMode.ASK_ALL))
    assert session._closed is True

    await session._emit(PolicyChanged(mode=PolicyMode.READ_ONLY))
    assert failing.sent == []


async def test_session_close_tolerates_connection_closed() -> None:
    server = DirAiServer(fake_settings(), TOKEN)
    failing = StubWebSocket(close_error=ConnectionClosed(None, None))
    await _Session(server, failing)._close(CLOSE_PROTOCOL_ERROR, "protocol error")  # type: ignore[arg-type]

    ok = StubWebSocket()
    await _Session(server, ok)._close(CLOSE_NORMAL, "server shutting down")  # type: ignore[arg-type]
    assert ok.closed == [(CLOSE_NORMAL, "server shutting down")]


async def test_session_run_turn_reports_unexpected_loop_exception(tmp_path: Path) -> None:
    class ExplodingLoop:
        async def run_turn(self, text: str, *, turn_id: str | None = None) -> None:
            del text, turn_id
            raise RuntimeError("secret internal detail")

    server = DirAiServer(fake_settings(), TOKEN)
    ws = StubWebSocket()
    session = _Session(server, ws)  # type: ignore[arg-type]
    sandbox = SandboxPolicy(root=tmp_path)
    active = _ActiveSession(
        session_id="ses-1",
        sandbox=sandbox,
        approval=RemoteApprovalHandler(timeout=1.0),
        executor=ToolExecutor(sandbox, AutoDeny()),
        loop=ExplodingLoop(),  # type: ignore[arg-type]
        mode=PolicyMode.AUTO_READ,
    )

    await session._run_turn(active, ChatSend(turn_id="turn-x", text="hello"))
    events = [parse_server_event(raw) for raw in ws.sent]
    assert events[0] == ErrorEvent(
        code=ProtocolErrorCode.INTERNAL_ERROR,
        message=INTERNAL_ERROR_MESSAGE,
        turn_id="turn-x",
    )
    assert events[1] == TurnDone(
        turn_id="turn-x",
        status=TurnStatus.ERROR,
        error=INTERNAL_ERROR_MESSAGE,
    )


# -- handshake -----------------------------------------------------------------


async def test_handshake_ready_and_default_fake_turn(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Hi\n", encoding="utf-8", newline="\n")
    (tmp_path / "app.py").write_text("def main():\n    pass\n", encoding="utf-8", newline="\n")
    server = await start_server()
    ws = await connect_client(server)
    try:
        ready = await open_session(ws, tmp_path)
        assert ready.session_id.startswith("ses-") and len(ready.session_id) == 16
        assert ready.workspace.path == str(tmp_path.resolve())
        assert ready.workspace.name == tmp_path.name
        assert ready.mode is PolicyMode.AUTO_READ

        await send_chat(ws, "turn-1", "Explain this workspace layout")
        events = await collect_turn(ws, "turn-1")

        results = [event for event in events if isinstance(event, ToolResultEvent)]
        assert len(results) == 1
        result = results[0]
        assert result.turn_id == "turn-1"
        assert result.tool == "list_directory"
        assert result.ok is True
        assert result.error_code is None
        assert "app.py" in result.output and "README.md" in result.output

        deltas = [event for event in events if isinstance(event, AssistantDelta)]
        assert deltas
        assert {event.turn_id for event in deltas} == {"turn-1"}
        assert len({event.message_id for event in deltas}) == 1
        final = events[-1]
        assert isinstance(final, TurnDone)
        assert final.status is TurnStatus.COMPLETED
        assert final.message_id == deltas[0].message_id
        assert final.error is None
        assert "list_directory" in "".join(event.text for event in deltas)
        assert events.index(result) < events.index(deltas[0])
    finally:
        await ws.close()
        await server.close()


async def test_server_injects_project_context_into_prompt(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text(f"{WORKSPACE_RULE}\n", encoding="utf-8", newline="\n")
    (tmp_path / "main.py").write_text(
        "def answer():\n    return 1\n", encoding="utf-8", newline="\n"
    )
    models: list[FakeChatModel] = []

    def factory() -> ProviderClient:
        model = FakeChatModel(responses=[AIMessage(content="ok")])
        models.append(model)
        return ProviderClient(model)

    server = await start_server(provider_factory=factory)
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await send_chat(ws, "turn-1", "hello")
        events = await collect_turn(ws, "turn-1")
        assert isinstance(events[-1], TurnDone)
        assert events[-1].status is TurnStatus.COMPLETED

        assert len(models) == 1
        assert models[0].calls
        system_message = models[0].calls[0][0]
        assert WORKSPACE_RULE in system_message.content
        assert "  - def answer" in system_message.content
    finally:
        await ws.close()
        await server.close()


async def test_handshake_rejects_bad_tokens_without_echo(tmp_path: Path) -> None:
    server = await start_server()
    try:
        bad_tokens: list[dict[str, Any]] = [
            {"token": "wrong-secret-token"},
            {"token": ""},
            {},
            {"token": 123},
            {"token": "tökén-秘密"},
        ]
        for payload_extra in bad_tokens:
            ws = await connect_client(server)
            payload = {
                "type": "session.start",
                "protocol": 1,
                "workspace": str(tmp_path),
                **payload_extra,
            }
            await ws.send(json.dumps(payload))
            raw = await asyncio.wait_for(ws.recv(), 5)
            error = parse_server_event(raw)
            assert isinstance(error, ErrorEvent)
            assert error.code is ProtocolErrorCode.AUTH_FAILED
            assert error.message == "Authentication failed."
            assert "wrong-secret-token" not in raw
            assert "tökén" not in raw
            closed = await expect_closed(ws, CLOSE_AUTH_FAILED)
            assert closed.rcvd is not None
            assert closed.rcvd.reason == "auth_failed"
    finally:
        await server.close()


async def test_handshake_timeout_closes_4408_and_server_keeps_accepting(
    tmp_path: Path,
) -> None:
    server = await start_server(handshake_timeout=0.05)
    try:
        silent = await connect_client(server)
        closed = await expect_closed(silent, CLOSE_HANDSHAKE_TIMEOUT)
        assert closed.rcvd is not None
        assert closed.rcvd.reason == "handshake timeout"

        ws = await connect_client(server)
        try:
            ready = await open_session(ws, tmp_path)
            assert ready.session_id.startswith("ses-")
        finally:
            await ws.close()
    finally:
        await server.close()


async def test_handshake_rejects_malformed_first_frames(tmp_path: Path) -> None:
    server = await start_server()
    try:
        cases: list[tuple[str | bytes, ProtocolErrorCode]] = [
            ("not json", ProtocolErrorCode.INVALID_MESSAGE),
            ("[]", ProtocolErrorCode.INVALID_MESSAGE),
            (b"\xff\xfe", ProtocolErrorCode.INVALID_MESSAGE),
            (
                json.dumps({"type": "chat.send", "turn_id": "t", "text": "hi"}),
                ProtocolErrorCode.SESSION_REQUIRED,
            ),
            (
                json.dumps({"type": "policy.set", "mode": "read-only"}),
                ProtocolErrorCode.SESSION_REQUIRED,
            ),
            (
                '{"type":"session.ready","session_id":"s"}',
                ProtocolErrorCode.INVALID_MESSAGE,
            ),
            ('{"type":"unknown.event"}', ProtocolErrorCode.INVALID_MESSAGE),
        ]
        for raw, expected_code in cases:
            ws = await connect_client(server)
            await ws.send(raw)
            error = await recv_event(ws)
            assert isinstance(error, ErrorEvent)
            assert error.code is expected_code
            await expect_closed(ws, CLOSE_PROTOCOL_ERROR)
    finally:
        await server.close()


async def test_handshake_protocol_version_and_auth_ordering(tmp_path: Path) -> None:
    server = await start_server()
    try:
        mismatch = {
            "type": "session.start",
            "protocol": 2,
            "token": TOKEN,
            "workspace": str(tmp_path),
        }
        ws = await connect_client(server)
        await ws.send(json.dumps(mismatch))
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.PROTOCOL_VERSION
        assert error.message == "Unsupported protocol version; expected 1."
        await expect_closed(ws, CLOSE_PROTOCOL_ERROR)

        both_bad = {
            "type": "session.start",
            "protocol": 2,
            "token": "bad-token",
            "workspace": str(tmp_path),
        }
        ws = await connect_client(server)
        await ws.send(json.dumps(both_bad))
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.AUTH_FAILED
        await expect_closed(ws, CLOSE_AUTH_FAILED)

        string_version = {
            "type": "session.start",
            "protocol": "1",
            "token": TOKEN,
            "workspace": str(tmp_path),
        }
        ws = await connect_client(server)
        await ws.send(json.dumps(string_version))
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.INVALID_MESSAGE
        await expect_closed(ws, CLOSE_PROTOCOL_ERROR)
    finally:
        await server.close()


async def test_handshake_validates_session_start_fields_and_workspace(
    tmp_path: Path,
) -> None:
    server = await start_server()
    try:
        bad_events: list[dict[str, Any]] = [
            {"type": "session.start", "protocol": 1, "token": TOKEN, "workspace": ""},
            {"type": "session.start", "protocol": 1, "token": TOKEN},
            {
                "type": "session.start",
                "protocol": 1,
                "token": TOKEN,
                "workspace": str(tmp_path),
                "mode": "wild",
            },
            {
                "type": "session.start",
                "protocol": 1,
                "token": TOKEN,
                "workspace": str(tmp_path),
                "extra": True,
            },
        ]
        for payload in bad_events:
            ws = await connect_client(server)
            await ws.send(json.dumps(payload))
            error = await recv_event(ws)
            assert isinstance(error, ErrorEvent)
            assert error.code is ProtocolErrorCode.INVALID_MESSAGE
            await expect_closed(ws, CLOSE_PROTOCOL_ERROR)

        missing = tmp_path / "missing"
        file_path = tmp_path / "file.txt"
        file_path.write_text("content\n", encoding="utf-8", newline="\n")
        for workspace in (missing, file_path):
            ws = await connect_client(server)
            await ws.send(
                json.dumps(
                    {
                        "type": "session.start",
                        "protocol": 1,
                        "token": TOKEN,
                        "workspace": str(workspace),
                    }
                )
            )
            error = await recv_event(ws)
            assert isinstance(error, ErrorEvent)
            assert error.code is ProtocolErrorCode.INVALID_WORKSPACE
            assert error.message == "Workspace must be an existing directory."
            await expect_closed(ws, CLOSE_PROTOCOL_ERROR)
    finally:
        await server.close()


async def test_handshake_treats_sandbox_error_as_invalid_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ExplodingPolicy:
        def __init__(self, root: Path) -> None:
            del root
            raise SandboxError("boom")

    monkeypatch.setattr(server_module, "SandboxPolicy", ExplodingPolicy)
    server = await start_server()
    try:
        ws = await connect_client(server)
        await ws.send(
            json.dumps(
                {
                    "type": "session.start",
                    "protocol": 1,
                    "token": TOKEN,
                    "workspace": str(tmp_path),
                }
            )
        )
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.INVALID_WORKSPACE
        await expect_closed(ws, CLOSE_PROTOCOL_ERROR)
    finally:
        await server.close()


# -- post-handshake framing and policy ---------------------------------------


async def test_post_handshake_errors_and_policy_set(tmp_path: Path) -> None:
    server = await start_server()
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)

        await ws.send("not json")
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.INVALID_MESSAGE
        assert error.message == "Event is not valid JSON."

        await ws.send(b"\xff\xfe")
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.message == "Event is not valid UTF-8."

        await ws.send("[]")
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.message == "Event must be a JSON object."

        await ws.send('{"type":"policy.set","protocol":2,"mode":"read-only"}')
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.PROTOCOL_VERSION
        assert error.message == "Unsupported protocol version; expected 1."

        await ws.send('{"type":"unknown.event"}')
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.INVALID_MESSAGE
        assert error.message

        await ws.send('{"type":"chat.send","turn_id":"t","text":"   "}')
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.INVALID_MESSAGE

        await ws.send(encode_event(SessionStart(token=TOKEN, workspace=str(tmp_path))))
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.ALREADY_STARTED
        assert error.message == "Session is already started."

        await ws.send(encode_event(PolicySet(mode=PolicyMode.ASK_ALL)))
        changed = await recv_event(ws)
        assert isinstance(changed, PolicyChanged)
        assert changed.mode is PolicyMode.ASK_ALL

        await ws.send(encode_event(PolicySet(mode=PolicyMode.READ_ONLY)).encode("utf-8"))
        changed = await recv_event(ws)
        assert isinstance(changed, PolicyChanged)
        assert changed.mode is PolicyMode.READ_ONLY

        # Unknown approval decisions are silently ignored.
        await ws.send(
            encode_event(ApprovalDecisionEvent(request_id="req-unknown", approved=True, note=""))
        )
        await ws.send(encode_event(PolicySet(mode=PolicyMode.AUTO_READ)))
        changed = await recv_event(ws)
        assert isinstance(changed, PolicyChanged)
        assert changed.mode is PolicyMode.AUTO_READ
    finally:
        await ws.close()
        await server.close()


async def test_server_close_sends_normal_closure_to_clients(tmp_path: Path) -> None:
    server = await start_server()
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await server.close()
        await expect_closed(ws, CLOSE_NORMAL)
    finally:
        await ws.close()


async def test_connections_are_independent_sessions(tmp_path: Path) -> None:
    server = await start_server()
    ws1 = await connect_client(server)
    ws2 = await connect_client(server)
    try:
        first = await open_session(ws1, tmp_path, mode="ask-all")
        second = await open_session(ws2, tmp_path, mode="read-only")
        assert first.session_id != second.session_id
        assert first.mode is PolicyMode.ASK_ALL
        assert second.mode is PolicyMode.READ_ONLY

        await ws1.send(encode_event(PolicySet(mode=PolicyMode.AUTO_READ)))
        changed = await recv_event(ws1)
        assert isinstance(changed, PolicyChanged)
        assert changed.mode is PolicyMode.AUTO_READ

        await ws2.send(encode_event(PolicySet(mode=PolicyMode.ASK_ALL)))
        changed = await recv_event(ws2)
        assert isinstance(changed, PolicyChanged)
        assert changed.mode is PolicyMode.ASK_ALL
    finally:
        await ws1.close()
        await ws2.close()
        await server.close()


# -- turns, approvals, and policy enforcement ---------------------------------


async def test_default_fake_write_approval_flow(tmp_path: Path) -> None:
    server = await start_server()
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await send_chat(ws, "turn-1", "Create a demo file")

        request = await recv_event(ws)
        assert isinstance(request, ApprovalRequestEvent)
        assert request.kind is ApprovalKind.WRITE
        assert request.target == "dirai-demo.txt"
        assert request.summary == "Write new file: dirai-demo.txt"
        assert request.is_new is True and request.overwrite is False
        assert request.noop is False and request.truncated is False
        assert request.diff and "+Created by the DIR-AI fake model." in request.diff
        assert request.argv is None and request.cwd is None and request.timeout is None

        await ws.send(
            encode_event(
                ApprovalDecisionEvent(request_id=request.request_id, approved=True, note="ship it")
            )
        )
        resolved = await recv_event(ws)
        assert isinstance(resolved, ApprovalResolvedEvent)
        assert resolved == ApprovalResolvedEvent(
            request_id=request.request_id,
            approved=True,
            note="ship it",
            timed_out=False,
        )
        result = await recv_event(ws)
        assert isinstance(result, ToolResultEvent)
        assert result.turn_id == "turn-1"
        assert result.tool == "write_file"
        assert result.ok is True
        assert result.error_code is None

        rest = await collect_turn(ws, "turn-1")
        done = rest[-1]
        assert isinstance(done, TurnDone)
        assert done.status is TurnStatus.COMPLETED
        deltas = [event for event in rest if isinstance(event, AssistantDelta)]
        assert deltas
        assert {event.message_id for event in deltas} == {done.message_id}
        assert "write_file" in "".join(event.text for event in deltas)
        assert (tmp_path / "dirai-demo.txt").read_text(encoding="utf-8") == (
            "Created by the DIR-AI fake model.\n"
        )
    finally:
        await ws.close()
        await server.close()


async def test_write_denial_results_in_denied_turn(tmp_path: Path) -> None:
    factory = scripted_factory(
        [
            tool_call(
                "write_file",
                {"filename": "blocked.txt", "content": "nope\n"},
                "call-w",
            ),
            AIMessage(content=""),
        ]
    )
    server = await start_server(provider_factory=factory)
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await send_chat(ws, "turn-1", "write blocked")

        raw = await asyncio.wait_for(ws.recv(), 5)
        request = parse_server_event(raw)
        assert isinstance(request, ApprovalRequestEvent)
        payload = json.loads(raw)
        assert payload["type"] == "approval.request"
        assert "argv" not in payload and "cwd" not in payload and "timeout" not in payload
        assert request.kind is ApprovalKind.WRITE
        assert request.summary == "Write new file: blocked.txt"
        assert request.target == "blocked.txt"
        assert request.is_new is True
        assert request.diff and "+nope" in request.diff

        await ws.send(
            encode_event(
                ApprovalDecisionEvent(
                    request_id=request.request_id, approved=False, note="no thanks"
                )
            )
        )
        resolved = await recv_event(ws)
        assert isinstance(resolved, ApprovalResolvedEvent)
        assert resolved == ApprovalResolvedEvent(
            request_id=request.request_id,
            approved=False,
            note="no thanks",
            timed_out=False,
        )
        result = await recv_event(ws)
        assert isinstance(result, ToolResultEvent)
        assert result.turn_id == "turn-1"
        assert result.tool == "write_file"
        assert result.ok is False
        assert result.error_code is ErrorCode.DENIED
        assert "no thanks" in result.output

        done = await recv_event(ws)
        assert isinstance(done, TurnDone)
        assert done.status is TurnStatus.DENIED
        assert done.turn_id == "turn-1"
        assert done.error is None
        assert not (tmp_path / "blocked.txt").exists()
    finally:
        await ws.close()
        await server.close()


async def test_read_tool_requires_approval_under_ask_all(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Fixture\n", encoding="utf-8", newline="\n")
    factory = scripted_factory(
        [
            tool_call("read_file", {"filename": "README.md"}, "call-r"),
            AIMessage(content="read done"),
        ]
    )
    server = await start_server(provider_factory=factory)
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path, mode="ask-all")
        await send_chat(ws, "turn-1", "read the readme")

        request = await recv_event(ws)
        assert isinstance(request, ApprovalRequestEvent)
        assert request.kind is ApprovalKind.READ
        assert request.summary == "Read existing file: README.md"
        assert request.target == "README.md"
        assert request.diff == "" and request.is_new is False
        assert request.argv is None and request.cwd is None and request.timeout is None

        await ws.send(
            encode_event(ApprovalDecisionEvent(request_id=request.request_id, approved=True))
        )
        resolved = await recv_event(ws)
        assert isinstance(resolved, ApprovalResolvedEvent)
        assert resolved.approved is True and resolved.note == ""
        result = await recv_event(ws)
        assert isinstance(result, ToolResultEvent)
        assert result.ok is True and result.tool == "read_file"
        assert "# Fixture" in result.output
        rest = await collect_turn(ws, "turn-1")
        deltas = [event for event in rest if isinstance(event, AssistantDelta)]
        assert "".join(event.text for event in deltas) == "read done"
        assert isinstance(rest[-1], TurnDone)
        assert rest[-1].status is TurnStatus.COMPLETED
    finally:
        await ws.close()
        await server.close()


async def test_command_approval_and_policy_change_while_waiting(tmp_path: Path) -> None:
    args = [sys.executable, "-c", "print('server command ok')"]
    factory = scripted_factory(
        [
            tool_call(
                "run_command",
                {"argv": args, "cwd": ".", "timeout": 15.0, "reason": "check"},
                "call-cmd",
            ),
            AIMessage(content="Command finished."),
        ]
    )
    server = await start_server(provider_factory=factory)
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path, mode="auto-read")
        await send_chat(ws, "turn-1", "run it")

        request = await recv_event(ws)
        assert isinstance(request, ApprovalRequestEvent)
        assert request.kind is ApprovalKind.COMMAND
        assert request.argv == args
        assert request.target == args[0]
        assert request.summary == f"Run command: {' '.join(args)}"
        assert request.cwd == str(tmp_path.resolve())
        assert request.timeout == 15.0
        assert request.reason == "check"
        assert request.diff == "" and request.is_new is False

        await ws.send(encode_event(PolicySet(mode=PolicyMode.READ_ONLY)))
        changed = await recv_event(ws)
        assert isinstance(changed, PolicyChanged)
        assert changed.mode is PolicyMode.READ_ONLY

        await ws.send(
            encode_event(
                ApprovalDecisionEvent(request_id=request.request_id, approved=True, note="go")
            )
        )
        resolved = await recv_event(ws)
        assert isinstance(resolved, ApprovalResolvedEvent)
        assert resolved.approved is True and resolved.note == "go"
        result = await recv_event(ws)
        assert isinstance(result, ToolResultEvent)
        assert result.tool == "run_command"
        assert result.turn_id == "turn-1"
        assert result.ok is True
        assert result.error_code is None
        assert "server command ok" in result.output

        rest = await collect_turn(ws, "turn-1")
        deltas = [event for event in rest if isinstance(event, AssistantDelta)]
        assert "".join(event.text for event in deltas) == "Command finished."
        assert isinstance(rest[-1], TurnDone)
        assert rest[-1].status is TurnStatus.COMPLETED
    finally:
        await ws.close()
        await server.close()


async def test_initial_read_only_denies_write_without_approval(tmp_path: Path) -> None:
    factory = scripted_factory(
        [
            tool_call("write_file", {"filename": "ro.txt", "content": "x"}, "call-ro"),
            AIMessage(content=""),
        ]
    )
    server = await start_server(provider_factory=factory)
    ws = await connect_client(server)
    try:
        ready = await open_session(ws, tmp_path, mode="read-only")
        assert ready.mode is PolicyMode.READ_ONLY
        await send_chat(ws, "turn-1", "write it")

        events = await collect_turn(ws, "turn-1")
        assert [type(event) for event in events] == [ToolResultEvent, TurnDone]
        result = events[0]
        assert isinstance(result, ToolResultEvent)
        assert result.ok is False
        assert result.error_code is ErrorCode.DENIED
        assert "read-only" in result.output
        done = events[1]
        assert isinstance(done, TurnDone)
        assert done.status is TurnStatus.DENIED
        assert not (tmp_path / "ro.txt").exists()
    finally:
        await ws.close()
        await server.close()


async def test_approval_timeout_denies_and_late_decisions_are_ignored(
    tmp_path: Path,
) -> None:
    factory = scripted_factory(
        [
            tool_call("write_file", {"filename": "late.txt", "content": "x"}, "call-late"),
            AIMessage(content=""),
        ]
    )
    server = await start_server(provider_factory=factory, approval_timeout=0.05)
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await send_chat(ws, "turn-1", "write late")

        request = await recv_event(ws)
        assert isinstance(request, ApprovalRequestEvent)
        resolved = await recv_event(ws)
        assert isinstance(resolved, ApprovalResolvedEvent)
        assert resolved == ApprovalResolvedEvent(
            request_id=request.request_id,
            approved=False,
            note="approval timed out",
            timed_out=True,
        )
        result = await recv_event(ws)
        assert isinstance(result, ToolResultEvent)
        assert result.ok is False
        assert result.error_code is ErrorCode.DENIED
        assert "approval timed out" in result.output
        done = await recv_event(ws)
        assert isinstance(done, TurnDone)
        assert done.status is TurnStatus.DENIED
        assert not (tmp_path / "late.txt").exists()

        # A late decision for the expired request is ignored.
        await ws.send(
            encode_event(ApprovalDecisionEvent(request_id=request.request_id, approved=True))
        )
        await ws.send(encode_event(PolicySet(mode=PolicyMode.ASK_ALL)))
        changed = await recv_event(ws)
        assert isinstance(changed, PolicyChanged)
        assert changed.mode is PolicyMode.ASK_ALL
    finally:
        await ws.close()
        await server.close()


async def test_long_assistant_delta_is_split_into_bounded_frames(tmp_path: Path) -> None:
    text = "x" * (MAX_DELTA_CHARS + 50)
    factory = scripted_factory([AIMessage(content=text)])
    server = await start_server(provider_factory=factory)
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await send_chat(ws, "turn-1", "long answer")
        events = await collect_turn(ws, "turn-1")
        deltas = [event for event in events if isinstance(event, AssistantDelta)]
        assert [len(delta.text) for delta in deltas] == [MAX_DELTA_CHARS, 50]
        assert "".join(delta.text for delta in deltas) == text
        assert len({(delta.turn_id, delta.message_id) for delta in deltas}) == 1
        done = events[-1]
        assert isinstance(done, TurnDone)
        assert done.message_id == deltas[0].message_id
        assert done.status is TurnStatus.COMPLETED
    finally:
        await ws.close()
        await server.close()


class GatedModel:
    """Blocks the first stream until released, then answers sequentially."""

    def __init__(self, started: asyncio.Event, release: asyncio.Event) -> None:
        self.started = started
        self.release = release
        self.calls = 0

    def bind_tools(self, tools: Any, **kwargs: Any) -> GatedModel:
        del tools, kwargs
        return self

    async def astream(self, messages: Any) -> AsyncIterator[Any]:
        del messages
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            await self.release.wait()
        yield AIMessageChunk(content=f"reply {self.calls}")


class HangingModel:
    """Never yields; signals when its stream is cancelled."""

    def __init__(self, started: asyncio.Event, cancelled: asyncio.Event) -> None:
        self.started = started
        self.cancelled = cancelled

    def bind_tools(self, tools: Any, **kwargs: Any) -> HangingModel:
        del tools, kwargs
        return self

    async def astream(self, messages: Any) -> AsyncIterator[Any]:
        del messages
        self.started.set()
        try:
            await asyncio.Event().wait()
            yield AIMessageChunk(content="unreachable")
        finally:
            self.cancelled.set()


async def test_busy_turn_error_does_not_disturb_active_turn(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    model = GatedModel(started, release)
    server = await start_server(provider_factory=lambda: ProviderClient(model))
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await send_chat(ws, "turn-1", "first")
        await asyncio.wait_for(started.wait(), 5)

        await send_chat(ws, "turn-2", "second")
        busy = await recv_event(ws)
        assert isinstance(busy, ErrorEvent)
        assert busy.code is ProtocolErrorCode.BUSY
        assert busy.turn_id == "turn-2"
        assert busy.message == "A turn is already running."

        release.set()
        delta = await recv_event(ws)
        assert isinstance(delta, AssistantDelta)
        assert delta.turn_id == "turn-1" and delta.text == "reply 1"
        done = await recv_event(ws)
        assert isinstance(done, TurnDone)
        assert done.turn_id == "turn-1"
        assert done.message_id == delta.message_id
        assert done.status is TurnStatus.COMPLETED

        await send_chat(ws, "turn-3", "third")
        delta2 = await recv_event(ws)
        assert isinstance(delta2, AssistantDelta)
        assert delta2.turn_id == "turn-3" and delta2.text == "reply 2"
        done2 = await recv_event(ws)
        assert isinstance(done2, TurnDone)
        assert done2.turn_id == "turn-3"
        assert done2.status is TurnStatus.COMPLETED
    finally:
        await ws.close()
        await server.close()


async def test_disconnect_mid_turn_cancels_active_turn(tmp_path: Path) -> None:
    started = asyncio.Event()
    cancelled = asyncio.Event()
    model = HangingModel(started, cancelled)
    server = await start_server(provider_factory=lambda: ProviderClient(model))
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        await send_chat(ws, "turn-1", "hang")
        await asyncio.wait_for(started.wait(), 5)
        await ws.close()
        await asyncio.wait_for(cancelled.wait(), 5)
    finally:
        await server.close()


async def test_unexpected_error_sends_internal_error_and_closes_1011(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(self: _Session, active: _ActiveSession) -> None:
        del self, active
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(_Session, "_receive_loop", boom)
    server = await start_server()
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        error = await recv_event(ws)
        assert isinstance(error, ErrorEvent)
        assert error.code is ProtocolErrorCode.INTERNAL_ERROR
        assert error.message == INTERNAL_ERROR_MESSAGE
        assert "secret" not in error.message
        closed = await expect_closed(ws, CLOSE_INTERNAL_ERROR)
        assert closed.rcvd is not None
        assert closed.rcvd.reason == "internal error"
    finally:
        await ws.close()
        await server.close()


async def test_connection_closed_exception_is_handled_quietly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def dropped(self: _Session, active: _ActiveSession) -> None:
        del self, active
        raise ConnectionClosed(None, None)

    monkeypatch.setattr(_Session, "_receive_loop", dropped)
    server = await start_server()
    ws = await connect_client(server)
    try:
        await open_session(ws, tmp_path)
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(ws.recv(), 5)
    finally:
        await ws.close()
        await server.close()
