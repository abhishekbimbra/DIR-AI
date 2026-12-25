"""CLI-facing runner around the native tool-calling agent loop."""

from __future__ import annotations

import asyncio
import os

from rich.console import Console

from dir_ai.agent.loop import AgentLoop, Emit, EventApprovalHandler, TurnResult
from dir_ai.agent.prompts import SYSTEM_PROMPT
from dir_ai.approval import ApprovalHandler, CliApprovalHandler
from dir_ai.config import Settings
from dir_ai.context import build_project_context, build_system_prompt
from dir_ai.events import (
    AssistantDelta,
    ErrorEvent,
    Event,
    ToolResultEvent,
    TurnDone,
)
from dir_ai.execution import ToolExecutor
from dir_ai.providers import ProviderClient, create_provider_client
from dir_ai.sandbox import SandboxPolicy, default_policy

console = Console()


def cli_emitter(active_console: Console | None = None) -> Emit:
    """Render loop events to the terminal as they arrive."""
    target = active_console or console

    async def emit(event: Event) -> None:
        if isinstance(event, AssistantDelta):
            target.print(event.text, end="", markup=False, highlight=False)
        elif isinstance(event, ToolResultEvent):
            status = "ok" if event.ok else f"failed ({event.error_code or 'error'})"
            target.print(f"\n  [dim]tool {event.tool}: {status}[/dim]")
        elif isinstance(event, ErrorEvent):
            target.print(f"\n  [bold red]Error:[/bold red] {event.message}")
        elif isinstance(event, TurnDone):
            target.print()

    return emit


def build_agent_loop(
    settings: Settings,
    *,
    root: str | os.PathLike[str] | None = None,
    handler: ApprovalHandler | None = None,
    emit: Emit | None = None,
    provider: ProviderClient | None = None,
    sandbox: SandboxPolicy | None = None,
    console_override: Console | None = None,
    system_prompt: str | None = None,
    include_project_context: bool = True,
) -> AgentLoop:
    """Wire sandbox, approval events, executor, context, and provider into a loop."""
    policy = sandbox or default_policy(root)
    sink = emit or cli_emitter(console_override)
    approval = EventApprovalHandler(handler or CliApprovalHandler(), sink)
    executor = ToolExecutor(policy, approval)
    client = provider or create_provider_client(settings)
    if system_prompt is None:
        system_prompt = SYSTEM_PROMPT
        if include_project_context:
            system_prompt = build_system_prompt(SYSTEM_PROMPT, build_project_context(policy))
    return AgentLoop(executor, client, settings, sink, system_prompt=system_prompt)


async def run_agent_async(
    user_input: str,
    settings: Settings,
    *,
    turn_id: str | None = None,
    root: str | os.PathLike[str] | None = None,
    handler: ApprovalHandler | None = None,
    emit: Emit | None = None,
    provider: ProviderClient | None = None,
    sandbox: SandboxPolicy | None = None,
    console_override: Console | None = None,
) -> TurnResult:
    loop = build_agent_loop(
        settings,
        root=root,
        handler=handler,
        emit=emit,
        provider=provider,
        sandbox=sandbox,
        console_override=console_override,
    )
    return await loop.run_turn(user_input, turn_id=turn_id)


def run_agent(
    user_input: str,
    settings: Settings,
    *,
    handler: ApprovalHandler | None = None,
) -> None:
    """Synchronous CLI entry point (kept for the interactive REPL)."""
    asyncio.run(run_agent_async(user_input, settings, handler=handler))


__all__ = ["build_agent_loop", "cli_emitter", "run_agent", "run_agent_async"]
