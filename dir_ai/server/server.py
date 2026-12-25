"""Local loopback WebSocket server implementing the DIR-AI protocol v1.

Security properties:

- Binds ``127.0.0.1`` only, never another interface.
- Requires the per-launch token from ``DIRAI_AUTH_TOKEN`` in the first
  ``session.start`` frame; comparison is constant time.
- Validates every frame with the shared Pydantic event models. Validation
  failures never echo frame contents, so tokens stay secret.
- Every tool call still goes through :class:`ToolExecutor`, so the sandbox,
  approval policy, and approval handler apply exactly as in the CLI.
- Outbound frames are bounded: streamed deltas are split, error text is
  clipped, and tool and diff output are already bounded by the executor.

The wire contract lives in ``docs/PROTOCOL.md`` and ``dir_ai/events.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, cast

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from dir_ai.agent.loop import AgentLoop, EventApprovalHandler
from dir_ai.agent.prompts import SYSTEM_PROMPT
from dir_ai.approval import ApprovalDecision, RemoteApprovalHandler
from dir_ai.config import Settings
from dir_ai.context import build_project_context, build_system_prompt
from dir_ai.events import (
    PROTOCOL_VERSION,
    ApprovalDecisionEvent,
    AssistantDelta,
    ChatSend,
    ClientEvent,
    ErrorEvent,
    Event,
    EventParseError,
    PolicyChanged,
    ProtocolErrorCode,
    SessionReady,
    SessionStart,
    TurnDone,
    TurnStatus,
    WorkspaceInfo,
    encode_event,
    parse_client_event,
)
from dir_ai.execution import ToolExecutor
from dir_ai.policy import ApprovalPolicy, PolicyMode
from dir_ai.providers import ProviderClient, create_provider_client
from dir_ai.sandbox import SandboxError, SandboxPolicy

HOST = "127.0.0.1"
DEFAULT_HANDSHAKE_TIMEOUT = 10.0
DEFAULT_APPROVAL_TIMEOUT = 60.0

CLOSE_NORMAL = 1000
CLOSE_PROTOCOL_ERROR = 4400
CLOSE_AUTH_FAILED = 4401
CLOSE_HANDSHAKE_TIMEOUT = 4408
CLOSE_INTERNAL_ERROR = 1011

MAX_FRAME_BYTES = 1_048_576
MAX_DELTA_CHARS = 8_000
MAX_ERROR_CHARS = 4_000
TRUNCATED_SUFFIX = " [truncated]"
INTERNAL_ERROR_MESSAGE = "Internal server error."

_CLIENT_TYPE_NAMES: frozenset[str] = frozenset({"chat.send", "approval.decision", "policy.set"})


class _FrameError(Exception):
    """A protocol error detected before full Pydantic event validation."""

    def __init__(self, code: ProtocolErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def _decode_object(raw: str | bytes) -> dict[str, Any]:
    """Decode one frame into a JSON object without echoing its contents."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _FrameError(
                ProtocolErrorCode.INVALID_MESSAGE, "Event is not valid UTF-8."
            ) from exc
    else:
        text = raw
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _FrameError(ProtocolErrorCode.INVALID_MESSAGE, "Event is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise _FrameError(ProtocolErrorCode.INVALID_MESSAGE, "Event must be a JSON object.")
    return data


def _protocol_mismatch(data: dict[str, Any]) -> bool:
    """True when the frame carries a numeric protocol version other than v1."""
    protocol = data.get("protocol")
    return (
        isinstance(protocol, int)
        and not isinstance(protocol, bool)
        and protocol != PROTOCOL_VERSION
    )


def _parse_frame(raw: str | bytes) -> ClientEvent:
    """Validate a post-handshake client frame with specific protocol errors."""
    data = _decode_object(raw)
    if _protocol_mismatch(data):
        raise _FrameError(
            ProtocolErrorCode.PROTOCOL_VERSION,
            f"Unsupported protocol version; expected {PROTOCOL_VERSION}.",
        )
    try:
        return parse_client_event(raw)
    except EventParseError as exc:
        raise _FrameError(exc.code, str(exc)) from exc


def _workspace_info(root: Path) -> WorkspaceInfo:
    """Describe a resolved workspace root for ``session.ready``."""
    return WorkspaceInfo(path=str(root), name=root.name or str(root))


@dataclass(slots=True)
class _ActiveSession:
    """State that exists only after a successful ``session.start``."""

    session_id: str
    sandbox: SandboxPolicy
    approval: RemoteApprovalHandler
    executor: ToolExecutor
    loop: AgentLoop
    mode: PolicyMode


class _Session:
    """One WebSocket connection: handshake, event loop, and turn task."""

    def __init__(self, server: DirAiServer, websocket: ServerConnection) -> None:
        self.server = server
        self.websocket = websocket
        self._send_lock = asyncio.Lock()
        self._closed = False
        self._turn_task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        try:
            active = await self._handshake()
            if active is not None:
                await self._receive_loop(active)
        except ConnectionClosed:
            pass
        except Exception:
            await self._emit(
                ErrorEvent(
                    code=ProtocolErrorCode.INTERNAL_ERROR,
                    message=INTERNAL_ERROR_MESSAGE,
                )
            )
            await self._close(CLOSE_INTERNAL_ERROR, "internal error")
        finally:
            self._closed = True
            await self._shutdown()

    async def _handshake(self) -> _ActiveSession | None:
        try:
            raw = await asyncio.wait_for(self.websocket.recv(), self.server.handshake_timeout)
        except TimeoutError:
            await self._close(CLOSE_HANDSHAKE_TIMEOUT, "handshake timeout")
            return None
        try:
            event = self._validate_session_start(raw)
        except _FrameError as exc:
            close_code = (
                CLOSE_AUTH_FAILED
                if exc.code is ProtocolErrorCode.AUTH_FAILED
                else CLOSE_PROTOCOL_ERROR
            )
            await self._fail_and_close(exc.code, str(exc), close_code)
            return None

        try:
            resolved = Path(event.workspace).expanduser().resolve(strict=True)
            if not resolved.is_dir():
                raise SandboxError("Workspace is not a directory.")
            sandbox = SandboxPolicy(root=resolved)
        except (OSError, RuntimeError, SandboxError):
            await self._fail_and_close(
                ProtocolErrorCode.INVALID_WORKSPACE,
                "Workspace must be an existing directory.",
                CLOSE_PROTOCOL_ERROR,
            )
            return None

        approval = RemoteApprovalHandler(timeout=self.server.approval_timeout)
        executor = ToolExecutor(
            sandbox,
            EventApprovalHandler(approval, self._emit),
            ApprovalPolicy(mode=event.mode),
        )
        context = build_project_context(sandbox)
        system_prompt = build_system_prompt(SYSTEM_PROMPT, context)
        provider = self.server.provider_factory()
        loop = AgentLoop(
            executor,
            provider,
            self.server.settings,
            self._emit,
            system_prompt=system_prompt,
        )
        active = _ActiveSession(
            session_id=f"ses-{uuid.uuid4().hex[:12]}",
            sandbox=sandbox,
            approval=approval,
            executor=executor,
            loop=loop,
            mode=event.mode,
        )
        await self._emit(
            SessionReady(
                session_id=active.session_id,
                workspace=_workspace_info(sandbox.root),
                mode=active.mode,
            )
        )
        return active

    def _validate_session_start(self, raw: str | bytes) -> SessionStart:
        """Authenticate and validate the first frame without echoing secrets."""
        data = _decode_object(raw)
        frame_type = data.get("type")
        if frame_type != "session.start":
            if frame_type in _CLIENT_TYPE_NAMES:
                raise _FrameError(
                    ProtocolErrorCode.SESSION_REQUIRED,
                    "First frame must be session.start.",
                )
            raise _FrameError(
                ProtocolErrorCode.INVALID_MESSAGE,
                "First frame must be session.start.",
            )
        token = data.get("token")
        expected = self.server.token.encode("utf-8")
        if (
            not isinstance(token, str)
            or not token
            or not hmac.compare_digest(token.encode("utf-8"), expected)
        ):
            raise _FrameError(ProtocolErrorCode.AUTH_FAILED, "Authentication failed.")
        if _protocol_mismatch(data):
            raise _FrameError(
                ProtocolErrorCode.PROTOCOL_VERSION,
                f"Unsupported protocol version; expected {PROTOCOL_VERSION}.",
            )
        try:
            event = parse_client_event(raw)
        except EventParseError as exc:
            raise _FrameError(exc.code, str(exc)) from exc
        return cast(SessionStart, event)

    async def _receive_loop(self, active: _ActiveSession) -> None:
        async for raw in self.websocket:
            await self._handle_frame(active, raw)

    async def _handle_frame(self, active: _ActiveSession, raw: str | bytes) -> None:
        try:
            event = _parse_frame(raw)
        except _FrameError as exc:
            await self._emit(ErrorEvent(code=exc.code, message=str(exc)))
            return
        if isinstance(event, SessionStart):
            await self._emit(
                ErrorEvent(
                    code=ProtocolErrorCode.ALREADY_STARTED,
                    message="Session is already started.",
                )
            )
        elif isinstance(event, ChatSend):
            await self._start_turn(active, event)
        elif isinstance(event, ApprovalDecisionEvent):
            active.approval.resolve(
                event.request_id,
                ApprovalDecision(approved=event.approved, note=event.note),
            )
        else:
            await self._apply_policy(active, event.mode)

    async def _start_turn(self, active: _ActiveSession, event: ChatSend) -> None:
        if self._turn_task is not None and not self._turn_task.done():
            await self._emit(
                ErrorEvent(
                    code=ProtocolErrorCode.BUSY,
                    message="A turn is already running.",
                    turn_id=event.turn_id,
                )
            )
            return
        self._turn_task = asyncio.create_task(self._run_turn(active, event))

    async def _run_turn(self, active: _ActiveSession, event: ChatSend) -> None:
        try:
            await active.loop.run_turn(event.text, turn_id=event.turn_id)
        except Exception:
            await self._emit(
                ErrorEvent(
                    code=ProtocolErrorCode.INTERNAL_ERROR,
                    message=INTERNAL_ERROR_MESSAGE,
                    turn_id=event.turn_id,
                )
            )
            await self._emit(
                TurnDone(
                    turn_id=event.turn_id,
                    status=TurnStatus.ERROR,
                    error=INTERNAL_ERROR_MESSAGE,
                )
            )

    async def _apply_policy(self, active: _ActiveSession, mode: PolicyMode) -> None:
        active.mode = mode
        active.executor.approval_policy = ApprovalPolicy(mode=mode)
        await self._emit(PolicyChanged(mode=mode))

    async def _emit(self, event: Event) -> None:
        """Send one event, splitting oversized deltas and clipping errors."""
        if self._closed:
            return
        if isinstance(event, AssistantDelta) and len(event.text) > MAX_DELTA_CHARS:
            for start in range(0, len(event.text), MAX_DELTA_CHARS):
                await self._send_event(
                    AssistantDelta(
                        turn_id=event.turn_id,
                        message_id=event.message_id,
                        text=event.text[start : start + MAX_DELTA_CHARS],
                    )
                )
            return
        if isinstance(event, ErrorEvent) and len(event.message) > MAX_ERROR_CHARS:
            event = ErrorEvent(
                code=event.code,
                message=event.message[:MAX_ERROR_CHARS] + TRUNCATED_SUFFIX,
                turn_id=event.turn_id,
                request_id=event.request_id,
            )
        await self._send_event(event)

    async def _send_event(self, event: Event) -> None:
        payload = encode_event(event)
        try:
            async with self._send_lock:
                await self.websocket.send(payload)
        except ConnectionClosed:
            self._closed = True

    async def _fail_and_close(self, code: ProtocolErrorCode, message: str, close_code: int) -> None:
        await self._emit(ErrorEvent(code=code, message=message))
        await self._close(close_code, code.value)

    async def _close(self, code: int, reason: str) -> None:
        with contextlib.suppress(ConnectionClosed):
            await self.websocket.close(code, reason)

    async def _shutdown(self) -> None:
        task = self._turn_task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


class DirAiServer:
    """Owns the loopback listener; one independent session per connection."""

    def __init__(
        self,
        settings: Settings,
        token: str,
        *,
        port: int = 0,
        handshake_timeout: float = DEFAULT_HANDSHAKE_TIMEOUT,
        approval_timeout: float = DEFAULT_APPROVAL_TIMEOUT,
        provider_factory: Callable[[], ProviderClient] | None = None,
    ) -> None:
        if not isinstance(token, str) or not token:
            raise ValueError("A non-empty authentication token is required.")
        if not 0 <= port <= 65535:
            raise ValueError("port must be between 0 and 65535.")
        if handshake_timeout <= 0:
            raise ValueError("handshake_timeout must be greater than zero.")
        if approval_timeout <= 0:
            raise ValueError("approval_timeout must be greater than zero.")
        self.settings = settings
        self.token = token
        self.handshake_timeout = handshake_timeout
        self.approval_timeout = approval_timeout
        self.provider_factory: Callable[[], ProviderClient] = provider_factory or partial(
            create_provider_client, settings
        )
        self._requested_port = port
        self._server: Server | None = None
        self._stopped = asyncio.Event()

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("Server is not running.")
        return int(self._server.sockets[0].getsockname()[1])

    @property
    def url(self) -> str:
        return f"ws://{HOST}:{self.port}"

    async def start(self) -> None:
        if self._server is not None:
            raise RuntimeError("Server is already running.")
        self._stopped.clear()
        self._server = await serve(
            self._handle_connection,
            HOST,
            self._requested_port,
            server_header=None,
            compression=None,
            max_size=MAX_FRAME_BYTES,
        )

    async def close(self) -> None:
        server = self._server
        self._stopped.set()
        if server is None:
            return
        self._server = None
        server.close(close_connections=True, code=CLOSE_NORMAL, reason="server shutting down")
        await server.wait_closed()

    async def wait_stopped(self) -> None:
        await self._stopped.wait()

    async def _handle_connection(self, websocket: ServerConnection) -> None:
        await _Session(self, websocket).run()


__all__ = [
    "CLOSE_AUTH_FAILED",
    "CLOSE_HANDSHAKE_TIMEOUT",
    "CLOSE_INTERNAL_ERROR",
    "CLOSE_NORMAL",
    "CLOSE_PROTOCOL_ERROR",
    "DEFAULT_APPROVAL_TIMEOUT",
    "DEFAULT_HANDSHAKE_TIMEOUT",
    "HOST",
    "INTERNAL_ERROR_MESSAGE",
    "MAX_DELTA_CHARS",
    "MAX_ERROR_CHARS",
    "MAX_FRAME_BYTES",
    "DirAiServer",
]
