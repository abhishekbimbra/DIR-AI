from __future__ import annotations

import asyncio
import math
import signal
import sys
from pathlib import Path
from typing import Any

import pytest

from dir_ai.approval import AutoApprove, AutoDeny
from dir_ai.execution import ToolExecutor
from dir_ai.policy import ApprovalPolicy, PolicyMode
from dir_ai.results import ErrorCode, ToolResult
from dir_ai.sandbox import PathEscapeError, SandboxPolicy
from dir_ai.tools import command
from dir_ai.tools.command import (
    CommandArgumentError,
    default_command_runner,
    normalize_command_argv,
    normalize_command_timeout,
    run_command,
)


@pytest.fixture
def policy(tmp_path: Path) -> SandboxPolicy:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "sub").mkdir()
    (root / "app.py").write_text("print('hi')\n", encoding="utf-8", newline="\n")
    return SandboxPolicy(root=root)


def python(code: str, *extra: str) -> list[str]:
    return [sys.executable, "-c", code, *extra]


# -- validation helpers -------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        ("echo", "list of strings"),
        (b"echo", "list of strings"),
        (123, "list of strings"),
        (None, "list of strings"),
        ([], "must not be empty"),
        (["echo", 1], "must be a string"),
        (["echo", "a\x00b"], "null bytes"),
        (["   "], "executable name"),
    ],
)
def test_normalize_argv_rejects_bad_shapes(argv: object, message: str) -> None:
    with pytest.raises(CommandArgumentError, match=message):
        normalize_command_argv(argv)


def test_normalize_argv_accepts_valid_sequence() -> None:
    assert normalize_command_argv(("echo", "")) == ("echo", "")


@pytest.mark.parametrize("timeout", [True, False, "5", None, object()])
def test_normalize_timeout_requires_number(timeout: object) -> None:
    with pytest.raises(CommandArgumentError, match="must be a number"):
        normalize_command_timeout(timeout)


@pytest.mark.parametrize("timeout", [0, -1, math.nan, math.inf, -math.inf])
def test_normalize_timeout_requires_positive_finite(timeout: float) -> None:
    with pytest.raises(CommandArgumentError, match="greater than zero"):
        normalize_command_timeout(timeout)


def test_normalize_timeout_accepts_int_and_float() -> None:
    assert normalize_command_timeout(5) == 5.0
    assert normalize_command_timeout(1.5) == 1.5


# -- low-level helpers --------------------------------------------------------


async def test_read_bounded_handles_none_stream() -> None:
    sink = bytearray()
    assert await command._read_bounded(None, 10, sink) is False
    assert sink == bytearray()


def test_spawn_options_platforms(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(command, "_IS_WINDOWS", False)
    assert command._spawn_options() == {"start_new_session": True}
    monkeypatch.setattr(command, "_IS_WINDOWS", True)
    assert command._spawn_options() == {}


def test_kill_posix_group_success(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []

    def fake_killpg(pgid: int, sig: int) -> None:
        calls.append((pgid, sig))

    monkeypatch.setattr(command.os, "getpgid", lambda pid: pid + 1, raising=False)
    monkeypatch.setattr(command.os, "killpg", fake_killpg, raising=False)
    command._kill_posix_group(123)
    assert calls == [(124, getattr(signal, "SIGKILL", signal.SIGTERM))]


def test_kill_posix_group_missing_functions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(command.os, "killpg", None, raising=False)
    command._kill_posix_group(123)
    monkeypatch.setattr(command.os, "getpgid", None, raising=False)
    command._kill_posix_group(123)


def test_kill_posix_group_swallows_os_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_killpg(pgid: int, sig: int) -> None:
        raise OSError("gone")

    monkeypatch.setattr(command.os, "getpgid", lambda pid: pid + 1, raising=False)
    monkeypatch.setattr(command.os, "killpg", fail_killpg, raising=False)
    command._kill_posix_group(123)


class FakeProcess:
    def __init__(
        self,
        *,
        returncode: int | None = None,
        kill_error: bool = False,
        wait_error: bool = False,
        kill_sets: int | None = -9,
    ) -> None:
        self.pid = 4242
        self.returncode = returncode
        self.kill_error = kill_error
        self.wait_error = wait_error
        self.kill_sets = kill_sets
        self.killed = False
        self.waited = False

    def kill(self) -> None:
        self.killed = True
        if self.kill_error:
            raise OSError("cannot kill")
        if self.kill_sets is not None:
            self.returncode = self.kill_sets

    async def wait(self) -> int:
        self.waited = True
        if self.wait_error:
            raise OSError("wait failed")
        return 0 if self.returncode is None else self.returncode


class FakeKiller:
    def __init__(self, *, hang: bool = False) -> None:
        self.hang = hang
        self.killed = False

    async def wait(self) -> int:
        if self.hang and not self.killed:
            await asyncio.sleep(60)
        return 0

    def kill(self) -> None:
        self.killed = True


async def test_taskkill_success(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    killer = FakeKiller()

    async def fake_exec(*args: Any, **kwargs: Any) -> FakeKiller:
        calls.append(tuple(str(arg) for arg in args))
        assert kwargs["stdin"] == asyncio.subprocess.DEVNULL
        return killer

    monkeypatch.setattr(command.asyncio, "create_subprocess_exec", fake_exec)
    await command._taskkill(77)
    assert calls == [("taskkill", "/F", "/T", "/PID", "77")]
    assert killer.killed is False


async def test_taskkill_timeout_kills_taskkill(monkeypatch: pytest.MonkeyPatch) -> None:
    killer = FakeKiller(hang=True)

    async def fake_exec(*args: Any, **kwargs: Any) -> FakeKiller:
        return killer

    monkeypatch.setattr(command.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(command, "_KILLER_TIMEOUT_SECONDS", 0.01)
    await command._taskkill(77)
    assert killer.killed is True


async def test_taskkill_spawn_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_exec(*args: Any, **kwargs: Any) -> FakeKiller:
        raise OSError("taskkill missing")

    monkeypatch.setattr(command.asyncio, "create_subprocess_exec", fake_exec)
    await command._taskkill(77)


async def test_stop_process_already_exited(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = FakeProcess(returncode=0)
    called: list[int] = []
    monkeypatch.setattr(command, "_IS_WINDOWS", False)
    monkeypatch.setattr(command, "_kill_posix_group", called.append)
    await command._stop_process(proc)  # type: ignore[arg-type]
    assert called == []
    assert proc.killed is False
    assert proc.waited is True


async def test_stop_process_posix_kills_group_then_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = FakeProcess(returncode=None)
    called: list[int] = []
    monkeypatch.setattr(command, "_IS_WINDOWS", False)
    monkeypatch.setattr(command, "_kill_posix_group", called.append)
    await command._stop_process(proc)  # type: ignore[arg-type]
    assert called == [4242]
    assert proc.killed is True
    assert proc.returncode == -9
    assert proc.waited is True


async def test_stop_process_skips_kill_when_group_kill_set_returncode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = FakeProcess(returncode=None)

    def fake_group_kill(pid: int) -> None:
        proc.returncode = -15

    monkeypatch.setattr(command, "_IS_WINDOWS", False)
    monkeypatch.setattr(command, "_kill_posix_group", fake_group_kill)
    await command._stop_process(proc)  # type: ignore[arg-type]
    assert proc.killed is False


async def test_stop_process_handles_kill_and_wait_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = FakeProcess(returncode=None, kill_error=True, wait_error=True)
    monkeypatch.setattr(command, "_IS_WINDOWS", False)
    monkeypatch.setattr(command, "_kill_posix_group", lambda pid: None)
    await command._stop_process(proc)  # type: ignore[arg-type]
    assert proc.killed is True
    assert proc.waited is True


async def test_stop_process_windows_taskkill_path(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = FakeProcess(returncode=None)
    called: list[int] = []

    async def fake_taskkill(pid: int) -> None:
        called.append(pid)
        proc.returncode = 1

    monkeypatch.setattr(command, "_IS_WINDOWS", True)
    monkeypatch.setattr(command, "_taskkill", fake_taskkill)
    await command._stop_process(proc)  # type: ignore[arg-type]
    assert called == [4242]
    assert proc.killed is False


async def test_stop_process_windows_falls_back_to_kill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = FakeProcess(returncode=None)
    called: list[int] = []

    async def fake_taskkill(pid: int) -> None:
        called.append(pid)

    monkeypatch.setattr(command, "_IS_WINDOWS", True)
    monkeypatch.setattr(command, "_taskkill", fake_taskkill)
    await command._stop_process(proc)  # type: ignore[arg-type]
    assert called == [4242]
    assert proc.killed is True


def test_decode_normalizes_newlines_and_bad_bytes() -> None:
    raw = bytearray(b"a\r\nb\rc\xff")
    assert command._decode(raw) == "a\nb\nc\ufffd"


def test_format_output_variants() -> None:
    assert command._format_output(None, "", "", timed_out=True, timeout=1.5) == (
        "command timed out after 1.5s\n(no output)"
    )
    assert command._format_output(0, "hello\n", "", timed_out=False, timeout=5) == (
        "exit code: 0\nstdout:\nhello"
    )
    assert command._format_output(2, "", "bad\n", timed_out=False, timeout=5) == (
        "exit code: 2\nstderr:\nbad"
    )
    assert command._format_output(0, "out\n", "err\n", timed_out=False, timeout=5) == (
        "exit code: 0\nstdout:\nout\nstderr:\nerr"
    )
    assert command._format_output(0, "", "", timed_out=False, timeout=5) == (
        "exit code: 0\n(no output)"
    )


# -- run_command --------------------------------------------------------------


async def test_run_command_validation_errors(policy: SandboxPolicy) -> None:
    assert (await run_command(policy, [])).error_code is ErrorCode.INVALID_ARGUMENT
    assert (await run_command(policy, ["echo"], timeout=0)).error_code is ErrorCode.INVALID_ARGUMENT
    bool_cap = await run_command(policy, python("pass"), max_output_chars=True)
    text_cap = await run_command(policy, python("pass"), max_output_chars="5")  # type: ignore[arg-type]
    zero_cap = await run_command(policy, python("pass"), max_output_chars=0)
    assert bool_cap.output == "max_output_chars must be an integer."
    assert text_cap.output == "max_output_chars must be an integer."
    assert zero_cap.output == "max_output_chars must be positive."


async def test_run_command_cwd_validation(policy: SandboxPolicy, tmp_path: Path) -> None:
    escaped = await run_command(policy, python("pass"), cwd="../")
    assert escaped.error_code is ErrorCode.DENIED
    outside = await run_command(policy, python("pass"), cwd=tmp_path)
    assert outside.error_code is ErrorCode.DENIED
    missing = await run_command(policy, python("pass"), cwd="missing")
    assert missing.error_code is ErrorCode.NOT_FOUND
    not_dir = await run_command(policy, python("pass"), cwd="app.py")
    assert not_dir.error_code is ErrorCode.NOT_A_DIRECTORY


def test_resolve_cwd_propagates_resolution_failure(
    policy: SandboxPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: Path, strict: bool = False) -> Path:
        raise OSError("disk gone")

    monkeypatch.setattr(Path, "resolve", boom)
    with pytest.raises(PathEscapeError, match="cannot be resolved"):
        command._resolve_cwd(policy, policy.root)


async def test_run_command_stdout_stderr_cwd_and_newlines(policy: SandboxPolicy) -> None:
    code = (
        "import os, sys\n"
        "print('out-line')\n"
        "print('err-line', file=sys.stderr)\n"
        "print('cwd=' + os.path.basename(os.getcwd()))\n"
        "sys.stdout.buffer.write('héllo\\n'.encode('utf-8'))\n"
    )
    result = await run_command(policy, python(code), cwd="sub")
    assert result.ok is True, result.output
    assert result.error_code is None
    assert result.truncated is False
    assert "exit code: 0" in result.output
    assert "stdout:" in result.output
    assert "out-line" in result.output
    assert "err-line" in result.output
    assert "cwd=sub" in result.output
    assert "héllo" in result.output
    assert "\r" not in result.output


async def test_run_command_accepts_resolved_absolute_cwd(policy: SandboxPolicy) -> None:
    result = await run_command(policy, python("print('from-root')"), cwd=policy.root)
    assert result.ok is True
    assert "from-root" in result.output


async def test_run_command_no_output(policy: SandboxPolicy) -> None:
    result = await run_command(policy, python("pass"))
    assert result.ok is True
    assert result.output == "exit code: 0\n(no output)"


async def test_run_command_nonzero_exit(policy: SandboxPolicy) -> None:
    code = "import sys; print('bad'); print('oops', file=sys.stderr); sys.exit(3)"
    result = await run_command(policy, python(code))
    assert result.ok is False
    assert result.error_code is ErrorCode.COMMAND_FAILED
    assert "exit code: 3" in result.output
    assert "stdout:\nbad" in result.output
    assert "stderr:\noops" in result.output


async def test_run_command_not_found(policy: SandboxPolicy) -> None:
    result = await run_command(policy, ["dir-ai-definitely-not-a-real-binary"])
    assert result.ok is False
    assert result.error_code is ErrorCode.NOT_FOUND
    assert "Command not found" in result.output


async def test_run_command_does_not_use_a_shell(policy: SandboxPolicy) -> None:
    # Shell metacharacters must be passed as literal argv, not interpreted.
    result = await run_command(
        policy,
        python("import sys; print(sys.argv[1])", "hello; echo INJECTED && exit 9"),
    )
    assert result.ok is True, result.output
    assert "hello; echo INJECTED && exit 9" in result.output
    assert "exit code: 0" in result.output


@pytest.mark.parametrize(
    ("error", "code", "message"),
    [
        (PermissionError(13, "denied"), ErrorCode.COMMAND_FAILED, "Permission denied"),
        (ValueError("embedded null byte"), ErrorCode.INVALID_ARGUMENT, "Invalid command"),
        (OSError(5, "Input/output error"), ErrorCode.COMMAND_FAILED, "Input/output error"),
        (OSError(), ErrorCode.COMMAND_FAILED, "OSError"),
    ],
)
async def test_run_command_spawn_errors(
    policy: SandboxPolicy,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    code: ErrorCode,
    message: str,
) -> None:
    async def fake_exec(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(command.asyncio, "create_subprocess_exec", fake_exec)
    result = await run_command(policy, python("pass"))
    assert result.ok is False
    assert result.error_code is code
    assert message in result.output


async def test_run_command_timeout_kills_process(policy: SandboxPolicy) -> None:
    code = "import time; print('started', flush=True); time.sleep(30)"
    result = await run_command(policy, python(code), timeout=0.3)
    assert result.ok is False
    assert result.error_code is ErrorCode.TIMEOUT
    assert "command timed out after 0.3s" in result.output
    assert "started" in result.output
    assert "exit code:" in result.output


async def test_run_command_truncates_large_output(policy: SandboxPolicy) -> None:
    result = await run_command(policy, python("print('x' * 10000)"), max_output_chars=100)
    assert result.ok is True
    assert result.truncated is True
    assert len(result.output) == 100
    assert result.output.startswith("exit code: 0\nstdout:\n")


async def test_run_command_drain_timeout_marks_truncated(
    policy: SandboxPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hanging(stream: Any, cap: int, sink: bytearray) -> bool:
        await asyncio.sleep(60)
        return False

    monkeypatch.setattr(command, "_DRAIN_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(command, "_read_bounded", hanging)
    result = await run_command(policy, python("pass"), timeout=5)
    assert result.ok is True
    assert result.truncated is True
    assert result.output == "exit code: 0\n(no output)"


async def test_default_command_runner_adapter(policy: SandboxPolicy) -> None:
    result = await default_command_runner(
        python("print('adapter-ok')"),
        cwd=policy.root,
        timeout=5,
        sandbox=policy,
    )
    assert result.ok is True
    assert "adapter-ok" in result.output


# -- executor integration -----------------------------------------------------


async def test_executor_approved_command_runs_with_default_runner(
    policy: SandboxPolicy,
) -> None:
    handler = AutoApprove()
    executor = ToolExecutor(policy, handler, ApprovalPolicy(mode=PolicyMode.AUTO_READ))
    result = await executor.call(
        "run_command", argv=python("print('executor-ok')"), cwd=".", timeout=5, reason="demo"
    )
    assert isinstance(result, ToolResult)
    assert result.ok is True
    assert "executor-ok" in result.output
    assert len(handler.requests) == 1
    assert handler.requests[0].kind.value == "command"
    assert handler.requests[0].reason == "demo"
    assert handler.requests[0].timeout == 5.0


async def test_executor_denied_command_never_runs(policy: SandboxPolicy) -> None:
    handler = AutoDeny(note="no")
    executor = ToolExecutor(policy, handler, ApprovalPolicy(mode=PolicyMode.AUTO_READ))
    result = await executor.call(
        "run_command",
        argv=python("from pathlib import Path; Path('created.txt').write_text('x')"),
    )
    assert result.ok is False
    assert result.error_code is ErrorCode.DENIED
    assert not (policy.root / "created.txt").exists()


async def test_executor_read_only_policy_blocks_commands(policy: SandboxPolicy) -> None:
    handler = AutoApprove()
    executor = ToolExecutor(policy, handler, ApprovalPolicy(mode=PolicyMode.READ_ONLY))
    result = await executor.call("run_command", argv=python("print('nope')"))
    assert result.error_code is ErrorCode.DENIED
    assert handler.requests == []
