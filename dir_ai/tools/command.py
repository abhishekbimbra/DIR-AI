"""run_command: approval-gated async subprocess execution without a shell.

The command runs with a sandboxed working directory, no shell interpretation,
a hard timeout that terminates the process tree, and bounded output capture.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import os
import signal
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dir_ai.results import ErrorCode, ToolResult
from dir_ai.sandbox import PathEscapeError, SandboxError, SandboxPolicy

MAX_COMMAND_OUTPUT_CHARS = 20_000
_READ_CHUNK_BYTES = 8192
_DRAIN_TIMEOUT_SECONDS = 2.0
_KILLER_TIMEOUT_SECONDS = 5.0
_IS_WINDOWS = os.name == "nt"


class CommandArgumentError(ValueError):
    """A command argument was malformed before anything was executed."""


def normalize_command_argv(argv: object) -> tuple[str, ...]:
    """Validate argv as a non-empty sequence of strings."""
    if isinstance(argv, (str, bytes)) or not isinstance(argv, Sequence):
        raise CommandArgumentError("argv must be a list of strings.")
    items = tuple(argv)
    if not items:
        raise CommandArgumentError("argv must not be empty.")
    for index, item in enumerate(items):
        if not isinstance(item, str):
            raise CommandArgumentError(f"argv[{index}] must be a string.")
        if "\x00" in item:
            raise CommandArgumentError("Command arguments must not contain null bytes.")
    if not items[0].strip():
        raise CommandArgumentError("argv[0] must be an executable name.")
    return items


def normalize_command_timeout(timeout: object) -> float:
    """Validate timeout as a positive, finite number of seconds."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise CommandArgumentError("timeout must be a number.")
    value = float(timeout)
    if not math.isfinite(value) or value <= 0:
        raise CommandArgumentError("timeout must be greater than zero.")
    return value


def _resolve_cwd(policy: SandboxPolicy, cwd: str | os.PathLike[str]) -> Path:
    # ToolExecutor already resolved and validated cwd, then passes it as a Path.
    if isinstance(cwd, Path) and cwd.is_absolute():
        try:
            resolved = cwd.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise PathEscapeError("Working directory cannot be resolved.") from exc
        if policy.is_denied(resolved):
            raise PathEscapeError("Working directory is outside the sandbox or denied.")
        return resolved
    return policy.resolve(cwd, operation="list")


def _spawn_options() -> dict[str, Any]:
    """Give POSIX commands their own process group so timeouts can kill children."""
    if not _IS_WINDOWS:
        return {"start_new_session": True}
    return {}


def _kill_posix_group(pid: int) -> None:
    killpg = getattr(os, "killpg", None)
    getpgid = getattr(os, "getpgid", None)
    if killpg is None or getpgid is None:
        return
    with contextlib.suppress(OSError):
        killpg(getpgid(pid), getattr(signal, "SIGKILL", signal.SIGTERM))


async def _read_bounded(stream: asyncio.StreamReader | None, cap: int, sink: bytearray) -> bool:
    """Read *stream* into *sink* up to *cap* bytes; report whether data was dropped."""
    if stream is None:
        return False
    truncated = False
    while True:
        chunk = await stream.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        room = cap - len(sink)
        if room > 0:
            sink.extend(chunk[:room])
            if len(chunk) > room:
                truncated = True
        else:
            truncated = True
    return truncated


async def _taskkill(pid: int) -> None:
    """Best-effort Windows process-tree kill via the system taskkill tool."""
    try:
        killer = await asyncio.create_subprocess_exec(
            "taskkill",
            "/F",
            "/T",
            "/PID",
            str(pid),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return
    try:
        await asyncio.wait_for(killer.wait(), timeout=_KILLER_TIMEOUT_SECONDS)
    except TimeoutError:
        killer.kill()
        await killer.wait()


async def _stop_process(proc: asyncio.subprocess.Process) -> None:
    """Terminate the process (and its process group/tree where possible)."""
    if proc.returncode is None:
        if not _IS_WINDOWS:
            _kill_posix_group(proc.pid)
        else:
            await _taskkill(proc.pid)
        if proc.returncode is None:
            with contextlib.suppress(OSError):
                proc.kill()
    with contextlib.suppress(OSError):
        await proc.wait()


def _decode(data: bytearray) -> str:
    text = bytes(data).decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _format_output(
    exit_code: int | None,
    stdout_text: str,
    stderr_text: str,
    *,
    timed_out: bool,
    timeout: float,
) -> str:
    lines: list[str] = []
    if timed_out:
        lines.append(f"command timed out after {timeout:g}s")
    if exit_code is not None:
        lines.append(f"exit code: {exit_code}")
    if stdout_text:
        lines.append("stdout:")
        lines.append(stdout_text.rstrip("\n"))
    if stderr_text:
        lines.append("stderr:")
        lines.append(stderr_text.rstrip("\n"))
    if not stdout_text and not stderr_text:
        lines.append("(no output)")
    return "\n".join(lines)


async def run_command(
    policy: SandboxPolicy,
    argv: Sequence[str],
    *,
    cwd: str | os.PathLike[str] = ".",
    timeout: float = 30.0,
    max_output_chars: int = MAX_COMMAND_OUTPUT_CHARS,
) -> ToolResult:
    """Run *argv* without a shell inside *policy*'s root and capture its output."""
    try:
        args = normalize_command_argv(argv)
        seconds = normalize_command_timeout(timeout)
    except CommandArgumentError as exc:
        return ToolResult.failure(ErrorCode.INVALID_ARGUMENT, str(exc))
    if isinstance(max_output_chars, bool) or not isinstance(max_output_chars, int):
        return ToolResult.failure(
            ErrorCode.INVALID_ARGUMENT, "max_output_chars must be an integer."
        )
    if max_output_chars < 1:
        return ToolResult.failure(ErrorCode.INVALID_ARGUMENT, "max_output_chars must be positive.")

    try:
        resolved_cwd = _resolve_cwd(policy, cwd)
    except SandboxError as exc:
        return ToolResult.failure(ErrorCode.DENIED, str(exc))
    if not policy.exists(resolved_cwd):
        return ToolResult.failure(ErrorCode.NOT_FOUND, f"Path not found: {cwd}")
    if not policy.is_dir(resolved_cwd):
        return ToolResult.failure(ErrorCode.NOT_A_DIRECTORY, f"Not a directory: {cwd}")

    spawn_options = _spawn_options()
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            cwd=str(resolved_cwd),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **spawn_options,
        )
    except FileNotFoundError:
        return ToolResult.failure(ErrorCode.NOT_FOUND, f"Command not found: {args[0]}")
    except PermissionError:
        return ToolResult.failure(ErrorCode.COMMAND_FAILED, f"Permission denied: {args[0]}")
    except ValueError as exc:
        return ToolResult.failure(ErrorCode.INVALID_ARGUMENT, f"Invalid command: {exc}")
    except OSError as exc:
        detail = exc.strerror or type(exc).__name__
        return ToolResult.failure(ErrorCode.COMMAND_FAILED, f"Failed to start command: {detail}")

    byte_cap = max_output_chars * 4
    stdout_buf = bytearray()
    stderr_buf = bytearray()
    stdout_task = asyncio.create_task(_read_bounded(proc.stdout, byte_cap, stdout_buf))
    stderr_task = asyncio.create_task(_read_bounded(proc.stderr, byte_cap, stderr_buf))

    timed_out = False
    try:
        await asyncio.wait_for(proc.wait(), timeout=seconds)
    except TimeoutError:
        timed_out = True
        await _stop_process(proc)

    truncated = False
    try:
        out_dropped, err_dropped = await asyncio.wait_for(
            asyncio.gather(stdout_task, stderr_task), timeout=_DRAIN_TIMEOUT_SECONDS
        )
        truncated = out_dropped or err_dropped
    except TimeoutError:
        for task in (stdout_task, stderr_task):
            task.cancel()
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
        truncated = True

    stdout_text = _decode(stdout_buf)
    stderr_text = _decode(stderr_buf)
    exit_code = proc.returncode
    output = _format_output(
        exit_code, stdout_text, stderr_text, timed_out=timed_out, timeout=seconds
    )
    if len(output) > max_output_chars:
        output = output[:max_output_chars]
        truncated = True

    if timed_out:
        return ToolResult(
            ok=False, output=output, error_code=ErrorCode.TIMEOUT, truncated=truncated
        )
    if exit_code != 0:
        return ToolResult(
            ok=False, output=output, error_code=ErrorCode.COMMAND_FAILED, truncated=truncated
        )
    return ToolResult.success(output, truncated=truncated)


async def default_command_runner(
    argv: Sequence[str],
    *,
    cwd: str | os.PathLike[str],
    timeout: float,
    sandbox: SandboxPolicy,
) -> ToolResult:
    """Adapter matching :data:`dir_ai.execution.CommandRunner`."""
    return await run_command(sandbox, argv, cwd=cwd, timeout=timeout)


__all__ = [
    "MAX_COMMAND_OUTPUT_CHARS",
    "CommandArgumentError",
    "default_command_runner",
    "normalize_command_argv",
    "normalize_command_timeout",
    "run_command",
]
