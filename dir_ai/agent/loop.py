"""Native async tool-calling agent loop.

The loop talks to any chat model through :class:`dir_ai.providers.ProviderClient`,
streams assistant text as ``assistant.delta`` events, and executes every tool
call through :class:`dir_ai.execution.ToolExecutor`. It never touches the
filesystem directly and never imports raw tool modules.

Event flow for one turn::

    assistant.delta*  (one or more model messages)
    [approval.request / approval.resolved via EventApprovalHandler]
    [tool.result per executed, denied, or malformed tool call]
    ...
    turn.done         (always exactly one, including on error)

Errors are reported as an ``error`` event followed by ``turn.done``. Provider
error text has already been redacted of API keys by the provider layer.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from dir_ai.agent.prompts import SYSTEM_PROMPT
from dir_ai.approval import ApprovalDecision, ApprovalHandler, ApprovalRequest
from dir_ai.config import Settings
from dir_ai.events import (
    ApprovalRequestEvent,
    ApprovalResolvedEvent,
    AssistantDelta,
    ErrorEvent,
    Event,
    ProtocolErrorCode,
    ToolResultEvent,
    TurnDone,
    TurnStatus,
)
from dir_ai.execution import ToolExecutor
from dir_ai.providers import ProviderClient, ProviderError, content_text
from dir_ai.results import ErrorCode, ToolResult
from dir_ai.tools.schemas import TOOL_SCHEMAS

Emit = Callable[[Event], Awaitable[None]]


def new_message_id() -> str:
    return f"msg-{uuid.uuid4().hex[:12]}"


def new_call_id() -> str:
    return f"call-{uuid.uuid4().hex[:12]}"


class EventApprovalHandler:
    """Wrap any approval handler and emit request/resolved wire events.

    The inner handler still decides (CLI prompt, RemoteApprovalHandler, or a
    test double). Events are emitted before and after it resolves.
    """

    def __init__(self, inner: ApprovalHandler, emit: Emit) -> None:
        self.inner = inner
        self.emit = emit

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        await self.emit(ApprovalRequestEvent.from_request(request))
        decision = await self.inner.request(request)
        await self.emit(
            ApprovalResolvedEvent(
                request_id=request.request_id,
                approved=decision.approved,
                note=decision.note,
                timed_out=decision.timed_out,
            )
        )
        return decision


@dataclass(frozen=True, slots=True)
class TurnResult:
    """Outcome of one user turn."""

    turn_id: str
    status: TurnStatus
    message_id: str | None = None
    text: str = ""
    tool_calls: int = 0
    error: str | None = None


class AgentLoop:
    """Run user turns against a provider with a single approval-gated executor."""

    def __init__(
        self,
        executor: ToolExecutor,
        provider: ProviderClient,
        settings: Settings,
        emit: Emit,
        *,
        system_prompt: str = SYSTEM_PROMPT,
        tools: Sequence[dict[str, Any]] | None = None,
    ) -> None:
        self.executor = executor
        self.provider = provider
        self.settings = settings
        self.emit = emit
        self.system_prompt = system_prompt
        self.tools: list[dict[str, Any]] = list(TOOL_SCHEMAS if tools is None else tools)

    async def run_turn(self, text: str, *, turn_id: str | None = None) -> TurnResult:
        """Run one user turn and always finish with exactly one ``turn.done``."""
        resolved_turn_id = turn_id or f"turn-{uuid.uuid4().hex[:12]}"
        messages: list[BaseMessage] = [
            SystemMessage(content=self.system_prompt),
            HumanMessage(content=text),
        ]
        try:
            return await self._run(resolved_turn_id, messages)
        except asyncio.CancelledError:
            await self.emit(TurnDone(turn_id=resolved_turn_id, status=TurnStatus.CANCELLED))
            raise

    async def _run(self, turn_id: str, messages: list[BaseMessage]) -> TurnResult:
        last_message_id: str | None = None
        last_text = ""
        tool_count = 0
        last_tool_result: ToolResult | None = None

        for _ in range(self.settings.max_iterations):
            message_id = new_message_id()
            last_message_id = message_id
            text_parts: list[str] = []
            merged: Any = None

            try:
                async for chunk in self.provider.stream(messages, tools=self.tools):
                    piece = content_text(chunk.content)
                    if piece:
                        text_parts.append(piece)
                        await self.emit(
                            AssistantDelta(turn_id=turn_id, message_id=message_id, text=piece)
                        )
                    merged = chunk if merged is None else merged + chunk
            except ProviderError as exc:
                message = str(exc) or "Provider request failed."
                return await self._fail(
                    turn_id, message, ProtocolErrorCode.PROVIDER_ERROR, message_id
                )
            except Exception:
                return await self._fail(
                    turn_id,
                    "Unexpected error while contacting the model provider.",
                    ProtocolErrorCode.INTERNAL_ERROR,
                    message_id,
                )

            text = "".join(text_parts)
            if merged is None:
                await self.emit(
                    TurnDone(turn_id=turn_id, message_id=message_id, status=TurnStatus.COMPLETED)
                )
                return TurnResult(
                    turn_id=turn_id,
                    status=TurnStatus.COMPLETED,
                    message_id=message_id,
                    text="",
                    tool_calls=tool_count,
                )

            raw_calls = list(getattr(merged, "tool_calls", None) or [])
            raw_invalid = list(getattr(merged, "invalid_tool_calls", None) or [])
            tool_calls, invalid_from_calls = self._normalize_calls(raw_calls)
            invalid_calls = invalid_from_calls + self._normalize_invalid(raw_invalid)

            if not tool_calls and not invalid_calls:
                status = TurnStatus.COMPLETED
                if (
                    not text
                    and last_tool_result is not None
                    and last_tool_result.error_code is ErrorCode.DENIED
                ):
                    status = TurnStatus.DENIED
                await self.emit(TurnDone(turn_id=turn_id, message_id=message_id, status=status))
                return TurnResult(
                    turn_id=turn_id,
                    status=status,
                    message_id=message_id,
                    text=text,
                    tool_calls=tool_count,
                )

            messages.append(
                AIMessage(
                    content=text,
                    tool_calls=tool_calls,
                    invalid_tool_calls=invalid_calls,
                )
            )

            for call in tool_calls:
                name = str(call["name"])
                call_id = str(call["id"])
                result = await self._execute(name, call["args"])
                tool_count += 1
                last_tool_result = result
                await self.emit(
                    ToolResultEvent.from_result(
                        turn_id=turn_id,
                        call_id=call_id,
                        tool=name,
                        result=result,
                    )
                )
                messages.append(
                    ToolMessage(
                        content=result.to_json(),
                        tool_call_id=call_id,
                        name=name,
                    )
                )

            for bad in invalid_calls:
                name = str(bad.get("name") or "unknown")
                call_id = str(bad["id"])
                detail = str(bad.get("error") or "malformed arguments")
                result = ToolResult.failure(
                    ErrorCode.INVALID_ARGUMENT, f"Invalid tool call for {name}: {detail}"
                )
                tool_count += 1
                last_tool_result = result
                await self.emit(
                    ToolResultEvent.from_result(
                        turn_id=turn_id,
                        call_id=call_id,
                        tool=name,
                        result=result,
                    )
                )
                messages.append(
                    ToolMessage(content=result.to_json(), tool_call_id=call_id, name=name)
                )

            last_text = text

        limit = self.settings.max_iterations
        message = f"Reached the maximum of {limit} model iterations."
        await self.emit(
            ErrorEvent(
                code=ProtocolErrorCode.MAX_ITERATIONS,
                message=message,
                turn_id=turn_id,
            )
        )
        await self.emit(
            TurnDone(
                turn_id=turn_id,
                message_id=last_message_id,
                status=TurnStatus.ERROR,
                error=message,
            )
        )
        return TurnResult(
            turn_id=turn_id,
            status=TurnStatus.ERROR,
            message_id=last_message_id,
            text=last_text,
            tool_calls=tool_count,
            error=message,
        )

    async def _execute(self, name: str, args: dict[str, Any]) -> ToolResult:
        try:
            return await self.executor.call(name, **args)
        except Exception as exc:  # defensive: executor.call is expected to return ToolResult
            return ToolResult.failure(
                ErrorCode.UNKNOWN, f"Tool execution failed: {type(exc).__name__}"
            )

    async def _fail(
        self,
        turn_id: str,
        message: str,
        code: ProtocolErrorCode,
        message_id: str | None,
    ) -> TurnResult:
        await self.emit(ErrorEvent(code=code, message=message, turn_id=turn_id))
        await self.emit(
            TurnDone(
                turn_id=turn_id,
                message_id=message_id,
                status=TurnStatus.ERROR,
                error=message,
            )
        )
        return TurnResult(
            turn_id=turn_id,
            status=TurnStatus.ERROR,
            message_id=message_id,
            error=message,
        )

    @staticmethod
    def _normalize_calls(
        raw_calls: list[Any],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        calls: list[dict[str, Any]] = []
        invalid: list[dict[str, Any]] = []
        for raw in raw_calls:
            call = raw if isinstance(raw, dict) else getattr(raw, "model_dump", lambda: {})()
            call = dict(call) if isinstance(call, dict) else {}
            name = str(call.get("name") or "")
            call_id = str(call.get("id") or new_call_id())
            args = call.get("args")
            if not name:
                invalid.append(
                    {
                        "name": "unknown",
                        "args": "",
                        "id": call_id,
                        "error": "tool name is empty",
                        "type": "invalid_tool_call",
                    }
                )
                continue
            if not isinstance(args, dict):
                invalid.append(
                    {
                        "name": name,
                        "args": "",
                        "id": call_id,
                        "error": "tool arguments must be a JSON object",
                        "type": "invalid_tool_call",
                    }
                )
                continue
            calls.append({"name": name, "args": args, "id": call_id, "type": "tool_call"})
        return calls, invalid

    @staticmethod
    def _normalize_invalid(raw_calls: list[Any]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for raw in raw_calls:
            call = raw if isinstance(raw, dict) else getattr(raw, "model_dump", lambda: {})()
            call = dict(call) if isinstance(call, dict) else {}
            raw_args = call.get("args", "")
            normalized.append(
                {
                    "name": str(call.get("name", "")),
                    "args": raw_args if isinstance(raw_args, str) else "",
                    "id": str(call.get("id") or new_call_id()),
                    "error": str(call.get("error") or "malformed arguments"),
                    "type": "invalid_tool_call",
                }
            )
        return normalized


__all__ = [
    "AgentLoop",
    "Emit",
    "EventApprovalHandler",
    "TurnResult",
    "new_call_id",
    "new_message_id",
]
