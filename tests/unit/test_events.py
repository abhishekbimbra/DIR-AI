from __future__ import annotations

import json
from pathlib import Path

import pytest

from dir_ai.approval import (
    ApprovalKind,
    ApprovalRequest,
    request_for_command,
    request_for_write,
)
from dir_ai.events import (
    CLIENT_EVENT_TYPES,
    EVENT_MODELS,
    PROTOCOL_VERSION,
    SERVER_EVENT_TYPES,
    ApprovalDecisionEvent,
    ApprovalRequestEvent,
    ApprovalResolvedEvent,
    AssistantDelta,
    ChatSend,
    ErrorEvent,
    EventParseError,
    PolicyChanged,
    PolicySet,
    ProtocolErrorCode,
    SessionReady,
    SessionStart,
    ToolResultEvent,
    TurnDone,
    TurnStatus,
    WorkspaceInfo,
    _summarize_validation_error,
    encode_event,
    parse_client_event,
    parse_server_event,
)
from dir_ai.policy import PolicyMode
from dir_ai.results import ErrorCode, ToolResult
from dir_ai.sandbox import SandboxPolicy

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "docs" / "schema"


def sample_client_events() -> list[object]:
    return [
        SessionStart(token="secret-token", workspace="/work/repo", mode=PolicyMode.ASK_ALL),
        ChatSend(turn_id="turn-1", text="Hello"),
        ApprovalDecisionEvent(request_id="req-1", approved=True, note="ok"),
        PolicySet(mode=PolicyMode.READ_ONLY),
    ]


def sample_server_events() -> list[object]:
    return [
        SessionReady(
            session_id="ses-1",
            workspace=WorkspaceInfo(path="/work/repo", name="repo"),
            mode=PolicyMode.AUTO_READ,
        ),
        AssistantDelta(turn_id="turn-1", message_id="msg-1", text="Hi"),
        ApprovalRequestEvent(
            request_id="req-1",
            kind=ApprovalKind.WRITE,
            summary="Write new file: a.txt",
            target="a.txt",
            diff="+hello",
            is_new=True,
        ),
        ApprovalResolvedEvent(request_id="req-1", approved=False, note="no", timed_out=True),
        ToolResultEvent(
            turn_id="turn-1",
            call_id="call-1",
            tool="read_file",
            ok=False,
            output="missing",
            error_code=ErrorCode.NOT_FOUND,
        ),
        PolicyChanged(mode=PolicyMode.ASK_ALL),
        TurnDone(turn_id="turn-1", message_id="msg-1", status=TurnStatus.COMPLETED),
        ErrorEvent(
            code=ProtocolErrorCode.BUSY,
            message="busy",
            turn_id="turn-1",
            request_id="req-1",
        ),
    ]


@pytest.mark.parametrize("event", sample_client_events())
def test_client_events_round_trip(event: object) -> None:
    encoded = encode_event(event)  # type: ignore[arg-type]
    parsed = parse_client_event(encoded)
    assert parsed == event
    assert parsed.protocol == PROTOCOL_VERSION
    assert json.loads(encoded)["protocol"] == 1


@pytest.mark.parametrize("event", sample_server_events())
def test_server_events_round_trip(event: object) -> None:
    encoded = encode_event(event)  # type: ignore[arg-type]
    parsed = parse_server_event(encoded)
    assert parsed == event
    assert parsed.protocol == PROTOCOL_VERSION


def test_parse_accepts_bytes_and_defaults() -> None:
    parsed = parse_client_event(b'{"type":"policy.set","mode":"read-only"}')
    assert isinstance(parsed, PolicySet)
    assert parsed.mode is PolicyMode.READ_ONLY
    assert parsed.protocol == 1

    started = parse_client_event('{"type":"session.start","token":"t","workspace":"."}')
    assert isinstance(started, SessionStart)
    assert started.mode is PolicyMode.AUTO_READ


def test_chat_send_rejects_blank_text() -> None:
    with pytest.raises(EventParseError):
        parse_client_event('{"type":"chat.send","turn_id":"t","text":"   "}')
    assert ChatSend(turn_id="t", text="  padded  ").text == "  padded  "


def test_error_messages_never_echo_input_values() -> None:
    raw = '{"type":"session.start","token":"super-secret-token-value","workspace":123}'
    with pytest.raises(EventParseError) as exc:
        parse_client_event(raw)
    message = str(exc.value)
    assert "super-secret-token-value" not in message
    assert "workspace" in message
    assert exc.value.code is ProtocolErrorCode.INVALID_MESSAGE


def test_session_start_repr_hides_token() -> None:
    started = SessionStart(token="super-secret-token-value", workspace=".")
    assert "super-secret-token-value" not in repr(started)
    assert started.token == "super-secret-token-value"


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("not json", "not valid JSON"),
        (b"\xff\xfe", "not valid UTF-8"),
        ('{"type":"unknown.event"}', "Unable to extract tag|does not match"),
        ('{"type":"policy.set","mode":"wild","extra":1}', "policy.set"),
    ],
)
def test_malformed_frames_raise_clean_errors(raw: str | bytes, match: str) -> None:
    with pytest.raises(EventParseError, match=match):
        parse_client_event(raw)


def test_server_parser_rejects_client_only_event() -> None:
    with pytest.raises(EventParseError):
        parse_server_event('{"type":"chat.send","turn_id":"t","text":"hi"}')


def test_approval_request_from_write_request(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    policy = SandboxPolicy(root=root)
    request = request_for_write(policy, "new.txt", "hello\n", request_id="req-w")
    event = ApprovalRequestEvent.from_request(request)
    assert event.kind is ApprovalKind.WRITE
    assert event.summary == "Write new file: new.txt"
    assert event.target == "new.txt"
    assert event.diff and "+hello" in event.diff
    assert event.is_new is True
    assert event.argv is None and event.cwd is None and event.timeout is None
    payload = json.loads(encode_event(event))
    assert "argv" not in payload
    assert payload["is_new"] is True


def test_approval_request_from_command_request() -> None:
    request = request_for_command(
        ["pytest", "-q"], cwd="/work/repo", timeout=30.0, request_id="req-c", reason="tests"
    )
    event = ApprovalRequestEvent.from_request(request)
    assert event.argv == ["pytest", "-q"]
    assert event.cwd == "/work/repo"
    assert event.timeout == 30.0
    assert event.summary == "Run command: pytest -q"
    assert event.reason == "tests"
    payload = json.loads(encode_event(event))
    assert payload["argv"] == ["pytest", "-q"]
    assert payload["cwd"] == "/work/repo"


def test_approval_request_from_read_request_omits_command_fields() -> None:
    request = ApprovalRequest(request_id="req-r", kind=ApprovalKind.READ, target=".")
    event = ApprovalRequestEvent.from_request(request)
    assert event.argv is None
    assert event.kind is ApprovalKind.READ
    assert event.summary == "Read existing file: ."


def test_tool_result_event_maps_success_and_failure() -> None:
    ok = ToolResultEvent.from_result(
        turn_id="t",
        call_id="c1",
        tool="read_file",
        result=ToolResult.success("contents", truncated=True),
    )
    assert ok.ok is True and ok.error_code is None and ok.truncated is True
    assert "error_code" not in json.loads(encode_event(ok))

    failure = ToolResultEvent.from_result(
        turn_id="t",
        call_id="c2",
        tool="write_file",
        result=ToolResult.failure(ErrorCode.DENIED, "nope"),
    )
    assert failure.ok is False
    assert failure.error_code is ErrorCode.DENIED
    assert json.loads(encode_event(failure))["error_code"] == "denied"


def test_turn_done_and_error_optional_fields_are_omitted_when_none() -> None:
    done = TurnDone(turn_id="t", status=TurnStatus.ERROR, error="boom")
    payload = json.loads(encode_event(done))
    assert payload["status"] == "error"
    assert payload["error"] == "boom"
    assert "message_id" not in payload

    error = ErrorEvent(code=ProtocolErrorCode.INTERNAL_ERROR, message="bad")
    payload = json.loads(encode_event(error))
    assert "turn_id" not in payload and "request_id" not in payload


def test_event_registry_covers_all_types() -> None:
    assert len(CLIENT_EVENT_TYPES) == 4
    assert len(SERVER_EVENT_TYPES) == 8
    assert len(EVENT_MODELS) == 12
    assert set(EVENT_MODELS) == {
        "session.start",
        "chat.send",
        "approval.decision",
        "policy.set",
        "session.ready",
        "assistant.delta",
        "approval.request",
        "approval.resolved",
        "tool.result",
        "policy.changed",
        "turn.done",
        "error",
    }


def test_schema_files_match_models() -> None:
    schema_files = sorted(path.name for path in SCHEMA_DIR.glob("*.schema.json"))
    expected = sorted(f"{event_type}.schema.json" for event_type in EVENT_MODELS)
    assert schema_files == expected
    for event_type, model in EVENT_MODELS.items():
        on_disk = json.loads((SCHEMA_DIR / f"{event_type}.schema.json").read_text(encoding="utf-8"))
        assert on_disk == model.model_json_schema(), event_type


def test_validation_summary_handles_empty_location() -> None:
    assert _summarize_validation_error([{"loc": (), "msg": "bad"}]) == "bad"
    assert _summarize_validation_error([]) == "invalid event"
    assert _summarize_validation_error([{"msg": "bad"}]) == "bad"
    assert _summarize_validation_error([{"loc": ("a", 0), "msg": "bad"}]) == "a.0: bad"


def test_event_parse_error_default_code() -> None:
    error = EventParseError("oops")
    assert error.code is ProtocolErrorCode.INVALID_MESSAGE
    assert str(error) == "oops"
