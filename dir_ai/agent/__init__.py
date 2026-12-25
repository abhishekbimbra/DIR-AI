"""Agent layer: native async tool-calling loop with event streaming."""

from dir_ai.agent.loop import (
    AgentLoop,
    Emit,
    EventApprovalHandler,
    TurnResult,
    new_call_id,
    new_message_id,
)
from dir_ai.agent.prompts import SYSTEM_PROMPT

__all__ = [
    "SYSTEM_PROMPT",
    "AgentLoop",
    "Emit",
    "EventApprovalHandler",
    "TurnResult",
    "new_call_id",
    "new_message_id",
]
