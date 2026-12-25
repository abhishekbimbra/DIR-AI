"""Typed, versioned event stream shared by the agent, CLI, and WebSocket server.

Every frame on the local WebSocket is one JSON object whose ``type`` field
selects the model below. Client and server events are validated with Pydantic
so malformed frames fail cleanly and secrets are never echoed back in errors.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

from dir_ai.approval import ApprovalKind, ApprovalRequest
from dir_ai.policy import PolicyMode
from dir_ai.results import ErrorCode, ToolResult

PROTOCOL_VERSION: Final = 1


class ProtocolErrorCode(StrEnum):
    """Error codes for protocol/session failures (not tool results)."""

    AUTH_FAILED = "auth_failed"
    INVALID_MESSAGE = "invalid_message"
    PROTOCOL_VERSION = "protocol_version"
    SESSION_REQUIRED = "session_required"
    ALREADY_STARTED = "already_started"
    INVALID_WORKSPACE = "invalid_workspace"
    INVALID_TURN = "invalid_turn"
    BUSY = "busy"
    MAX_ITERATIONS = "max_iterations"
    PROVIDER_ERROR = "provider_error"
    INTERNAL_ERROR = "internal_error"


class TurnStatus(StrEnum):
    COMPLETED = "completed"
    DENIED = "denied"
    ERROR = "error"
    CANCELLED = "cancelled"


class Event(BaseModel):
    """Common envelope. Every frame carries the protocol version."""

    model_config = ConfigDict(extra="forbid")

    protocol: Literal[1] = 1


# -- client -> server ---------------------------------------------------------


class SessionStart(Event):
    type: Literal["session.start"] = "session.start"
    token: str = Field(min_length=1, max_length=512, repr=False)
    workspace: str = Field(min_length=1, max_length=4096)
    mode: PolicyMode = PolicyMode.AUTO_READ


class ChatSend(Event):
    type: Literal["chat.send"] = "chat.send"
    turn_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=100_000)

    @field_validator("text")
    @classmethod
    def _text_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


class ApprovalDecisionEvent(Event):
    type: Literal["approval.decision"] = "approval.decision"
    request_id: str = Field(min_length=1, max_length=128)
    approved: bool
    note: str = Field(default="", max_length=2000)


class PolicySet(Event):
    type: Literal["policy.set"] = "policy.set"
    mode: PolicyMode


# -- server -> client ---------------------------------------------------------


class WorkspaceInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    name: str = Field(min_length=1)


class SessionReady(Event):
    type: Literal["session.ready"] = "session.ready"
    session_id: str = Field(min_length=1)
    workspace: WorkspaceInfo
    mode: PolicyMode


class AssistantDelta(Event):
    type: Literal["assistant.delta"] = "assistant.delta"
    turn_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)
    text: str = Field(min_length=1)


class ApprovalRequestEvent(Event):
    type: Literal["approval.request"] = "approval.request"
    request_id: str = Field(min_length=1, max_length=128)
    kind: ApprovalKind
    summary: str
    target: str
    diff: str = ""
    is_new: bool = False
    overwrite: bool = False
    noop: bool = False
    truncated: bool = False
    argv: list[str] | None = None
    cwd: str | None = None
    timeout: float | None = None
    reason: str = ""

    @classmethod
    def from_request(cls, request: ApprovalRequest) -> ApprovalRequestEvent:
        """Build the wire event from the backend approval request."""
        is_command = request.kind is ApprovalKind.COMMAND
        return cls(
            request_id=request.request_id,
            kind=request.kind,
            summary=request.summary,
            target=request.target,
            diff=request.diff,
            is_new=request.is_new,
            overwrite=request.overwrite,
            noop=request.noop,
            truncated=request.truncated,
            argv=list(request.argv) if is_command else None,
            cwd=request.cwd if is_command else None,
            timeout=request.timeout if is_command else None,
            reason=request.reason,
        )


class ApprovalResolvedEvent(Event):
    type: Literal["approval.resolved"] = "approval.resolved"
    request_id: str = Field(min_length=1, max_length=128)
    approved: bool
    note: str = ""
    timed_out: bool = False


class ToolResultEvent(Event):
    type: Literal["tool.result"] = "tool.result"
    turn_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    ok: bool
    output: str = ""
    error_code: ErrorCode | None = None
    truncated: bool = False

    @classmethod
    def from_result(
        cls, *, turn_id: str, call_id: str, tool: str, result: ToolResult
    ) -> ToolResultEvent:
        """Build the wire event from a tool execution result."""
        return cls(
            turn_id=turn_id,
            call_id=call_id,
            tool=tool,
            ok=result.ok,
            output=result.output,
            error_code=result.error_code,
            truncated=result.truncated,
        )


class PolicyChanged(Event):
    type: Literal["policy.changed"] = "policy.changed"
    mode: PolicyMode


class TurnDone(Event):
    type: Literal["turn.done"] = "turn.done"
    turn_id: str = Field(min_length=1)
    message_id: str | None = None
    status: TurnStatus
    error: str | None = None


class ErrorEvent(Event):
    type: Literal["error"] = "error"
    code: ProtocolErrorCode
    message: str
    turn_id: str | None = None
    request_id: str | None = None


CLIENT_EVENT_TYPES: tuple[type[Event], ...] = (
    SessionStart,
    ChatSend,
    ApprovalDecisionEvent,
    PolicySet,
)
SERVER_EVENT_TYPES: tuple[type[Event], ...] = (
    SessionReady,
    AssistantDelta,
    ApprovalRequestEvent,
    ApprovalResolvedEvent,
    ToolResultEvent,
    PolicyChanged,
    TurnDone,
    ErrorEvent,
)

type ClientEvent = Annotated[
    SessionStart | ChatSend | ApprovalDecisionEvent | PolicySet,
    Field(discriminator="type"),
]
type ServerEvent = Annotated[
    SessionReady
    | AssistantDelta
    | ApprovalRequestEvent
    | ApprovalResolvedEvent
    | ToolResultEvent
    | PolicyChanged
    | TurnDone
    | ErrorEvent,
    Field(discriminator="type"),
]

EVENT_MODELS: dict[str, type[Event]] = {
    model.model_fields["type"].default: model
    for model in (*CLIENT_EVENT_TYPES, *SERVER_EVENT_TYPES)
}

_CLIENT_ADAPTER: TypeAdapter[ClientEvent] = TypeAdapter(ClientEvent)
_SERVER_ADAPTER: TypeAdapter[ServerEvent] = TypeAdapter(ServerEvent)


class EventParseError(ValueError):
    """Raised when an incoming frame is not a valid protocol event."""

    def __init__(
        self, message: str, *, code: ProtocolErrorCode = ProtocolErrorCode.INVALID_MESSAGE
    ) -> None:
        super().__init__(message)
        self.code = code


def encode_event(event: Event) -> str:
    """Serialize an event to one compact JSON text frame."""
    return event.model_dump_json(exclude_none=True)


def parse_client_event(raw: str | bytes) -> ClientEvent:
    """Validate a client -> server frame."""
    return _parse(_CLIENT_ADAPTER, raw)


def parse_server_event(raw: str | bytes) -> ServerEvent:
    """Validate a server -> client frame (used by clients and contract tests)."""
    return _parse(_SERVER_ADAPTER, raw)


def _parse[T](adapter: TypeAdapter[T], raw: str | bytes) -> T:
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise EventParseError("Event is not valid UTF-8.") from exc
    else:
        text = raw

    try:
        return adapter.validate_json(text)
    except ValidationError as exc:
        errors = exc.errors()
        if all(error.get("type") == "json_invalid" for error in errors):
            raise EventParseError("Event is not valid JSON.") from exc
        raise EventParseError(_summarize_validation_error(errors)) from exc


def _summarize_validation_error(errors: Iterable[Any]) -> str:
    """Describe validation failures without echoing input values (tokens stay secret)."""
    parts: list[str] = []
    for error in errors:
        location = error.get("loc") or ()
        loc_text = ".".join(str(part) for part in location)
        message = str(error.get("msg", "invalid value"))
        parts.append(f"{loc_text}: {message}" if loc_text else message)
    return "; ".join(parts) or "invalid event"


__all__ = [
    "CLIENT_EVENT_TYPES",
    "EVENT_MODELS",
    "PROTOCOL_VERSION",
    "SERVER_EVENT_TYPES",
    "ApprovalDecisionEvent",
    "ApprovalRequestEvent",
    "ApprovalResolvedEvent",
    "AssistantDelta",
    "ChatSend",
    "ClientEvent",
    "ErrorEvent",
    "Event",
    "EventParseError",
    "PolicyChanged",
    "PolicySet",
    "ProtocolErrorCode",
    "ServerEvent",
    "SessionReady",
    "SessionStart",
    "ToolResultEvent",
    "TurnDone",
    "TurnStatus",
    "WorkspaceInfo",
    "encode_event",
    "parse_client_event",
    "parse_server_event",
]
