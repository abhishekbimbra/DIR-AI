from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

import dir_ai.server.__main__ as cli
from dir_ai.config import ConfigError, Settings
from dir_ai.server.__main__ import TOKEN_ENV, _overrides, _port, build_parser, serve


def fake_settings() -> Settings:
    return Settings(provider="fake", model="scripted-fake")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("0", 0), ("65535", 65_535), ("4821", 4821)],
)
def test_port_accepts_valid_values(raw: str, expected: int) -> None:
    assert _port(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "-1", "65536", "1.5", ""])
def test_port_rejects_invalid_values(raw: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        _port(raw)


def test_parser_and_overrides() -> None:
    parser = build_parser()

    default_args = parser.parse_args([])
    assert _overrides(default_args) == {}
    assert default_args.port == 0

    explicit = parser.parse_args(
        ["--provider", "ollama", "--model", "qwen2.5-coder:7b", "--port", "1234"]
    )
    assert explicit.port == 1234
    assert _overrides(explicit) == {
        "provider": "ollama",
        "model": "qwen2.5-coder:7b",
    }

    fake = parser.parse_args(["--fake-llm"])
    assert _overrides(fake) == {"provider": "fake", "model": "scripted-fake"}

    fake_custom = parser.parse_args(["--fake-llm", "--model", "my-fake"])
    assert _overrides(fake_custom) == {"provider": "fake", "model": "my-fake"}

    fake_wins = parser.parse_args(["--provider", "groq", "--fake-llm"])
    assert _overrides(fake_wins) == {"provider": "fake", "model": "scripted-fake"}


def test_parser_rejects_unknown_provider_and_bad_port() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--provider", "unknown"])
    with pytest.raises(SystemExit):
        parser.parse_args(["--port", "70000"])


async def test_serve_starts_prints_url_and_closes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    created: list[Any] = []

    class FakeServer:
        def __init__(self, settings: Settings, token: str, *, port: int = 0) -> None:
            self.settings = settings
            self.token = token
            self.port = port
            self.started = False
            self.closed = False
            created.append(self)

        @property
        def url(self) -> str:
            return f"ws://127.0.0.1:{self.port}"

        async def start(self) -> None:
            self.started = True

        async def wait_stopped(self) -> None:
            return None

        async def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(cli, "DirAiServer", FakeServer)
    settings = fake_settings()
    await serve(settings, "launch-token", port=4321)

    assert len(created) == 1
    server = created[0]
    assert server.settings is settings
    assert server.token == "launch-token"
    assert server.port == 4321
    assert server.started is True
    assert server.closed is True
    captured = capsys.readouterr()
    assert "[DIR-AI] Listening on ws://127.0.0.1:4321" in captured.out
    assert "launch-token" not in captured.out
    assert "launch-token" not in captured.err


async def test_serve_closes_server_when_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    created: list[Any] = []

    class WaitingServer:
        def __init__(self, settings: Settings, token: str, *, port: int = 0) -> None:
            del settings, token, port
            self.closed = False
            created.append(self)

        @property
        def url(self) -> str:
            return "ws://127.0.0.1:0"

        async def start(self) -> None:
            return None

        async def wait_stopped(self) -> None:
            await asyncio.Event().wait()

        async def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(cli, "DirAiServer", WaitingServer)
    task = asyncio.create_task(serve(fake_settings(), "token"))
    while not created:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert created[0].closed is True


def test_main_reports_configuration_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_config(*args: Any, **kwargs: Any) -> Settings:
        del args, kwargs
        raise ConfigError("Provider 'gemini' requires GOOGLE_API_KEY.")

    monkeypatch.setattr(cli.Settings, "from_env", staticmethod(fail_config))
    monkeypatch.setenv(TOKEN_ENV, "launch-token")

    assert cli.main([]) == 2
    captured = capsys.readouterr()
    assert "[DIR-AI] Configuration error:" in captured.err
    assert "GOOGLE_API_KEY" in captured.err
    assert "launch-token" not in captured.err


@pytest.mark.parametrize("token", [None, "", "   "])
def test_main_requires_auth_token(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token: str | None,
) -> None:
    monkeypatch.setattr(cli.Settings, "from_env", lambda **kwargs: fake_settings())
    if token is None:
        monkeypatch.delenv(TOKEN_ENV, raising=False)
    else:
        monkeypatch.setenv(TOKEN_ENV, token)

    assert cli.main([]) == 2
    captured = capsys.readouterr()
    assert TOKEN_ENV in captured.err
    assert "refusing to start" in captured.err


def test_main_runs_server_with_stripped_token_and_port(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    def fake_from_env(
        *, load_file: bool = False, overrides: dict[str, Any] | None = None
    ) -> Settings:
        seen["load_file"] = load_file
        seen["overrides"] = overrides
        return fake_settings()

    async def fake_serve(settings: Settings, token: str, *, port: int = 0) -> None:
        seen["settings"] = settings
        seen["token"] = token
        seen["port"] = port

    monkeypatch.setattr(cli.Settings, "from_env", staticmethod(fake_from_env))
    monkeypatch.setattr(cli, "serve", fake_serve)
    monkeypatch.setenv(TOKEN_ENV, "  launch-token  ")

    assert cli.main(["--fake-llm", "--port", "9876"]) == 0
    assert seen["load_file"] is True
    assert seen["overrides"] == {"provider": "fake", "model": "scripted-fake"}
    assert seen["token"] == "launch-token"
    assert seen["port"] == 9876
    captured = capsys.readouterr()
    assert "launch-token" not in captured.out
    assert "launch-token" not in captured.err


def test_main_fake_llm_works_without_provider_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in (
        "GOOGLE_API_KEY",
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "MISTRAL_API_KEY",
        "DIRAI_MODEL",
        "DIRAI_TEMPERATURE",
        "DIRAI_TIMEOUT",
        "DIRAI_MAX_ITERATIONS",
        "DIRAI_MAX_TOOL_OUTPUT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DIRAI_PROVIDER", "gemini")
    monkeypatch.setenv(TOKEN_ENV, "launch-token")
    monkeypatch.chdir(tmp_path)

    seen: dict[str, Any] = {}

    async def fake_serve(settings: Settings, token: str, *, port: int = 0) -> None:
        seen["settings"] = settings
        seen["token"] = token
        seen["port"] = port

    monkeypatch.setattr(cli, "serve", fake_serve)
    assert cli.main(["--fake-llm"]) == 0
    assert seen["settings"].provider == "fake"
    assert seen["settings"].model == "scripted-fake"
    assert seen["token"] == "launch-token"
    assert seen["port"] == 0


def test_main_missing_provider_key_is_config_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    for name in (
        "GOOGLE_API_KEY",
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "MISTRAL_API_KEY",
        "DIRAI_MODEL",
        "DIRAI_TEMPERATURE",
        "DIRAI_TIMEOUT",
        "DIRAI_MAX_ITERATIONS",
        "DIRAI_MAX_TOOL_OUTPUT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DIRAI_PROVIDER", "gemini")
    monkeypatch.setenv(TOKEN_ENV, "launch-token")
    monkeypatch.chdir(tmp_path)

    assert cli.main([]) == 2
    captured = capsys.readouterr()
    assert "GOOGLE_API_KEY" in captured.err
    assert "launch-token" not in captured.err


def test_main_keyboard_interrupt_returns_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.Settings, "from_env", lambda **kwargs: fake_settings())
    monkeypatch.setenv(TOKEN_ENV, "launch-token")

    async def interrupted(settings: Settings, token: str, *, port: int = 0) -> None:
        del settings, token, port
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "serve", interrupted)
    assert cli.main([]) == 0


def test_main_os_error_returns_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.Settings, "from_env", lambda **kwargs: fake_settings())
    monkeypatch.setenv(TOKEN_ENV, "launch-token")

    async def failing(settings: Settings, token: str, *, port: int = 0) -> None:
        del settings, token, port
        raise OSError("address already in use")

    monkeypatch.setattr(cli, "serve", failing)
    assert cli.main([]) == 1
    captured = capsys.readouterr()
    assert "Could not start server: address already in use" in captured.err
    assert "launch-token" not in captured.err


def test_main_accepts_sequence_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.Settings, "from_env", lambda **kwargs: fake_settings())
    monkeypatch.setenv(TOKEN_ENV, "launch-token")
    seen: list[Sequence[str] | None] = []
    original_parse = argparse.ArgumentParser.parse_args

    def spy(self: argparse.ArgumentParser, args: Any = None, namespace: Any = None) -> Any:
        seen.append(args)
        return original_parse(self, args, namespace)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", spy)

    async def fake_serve(settings: Settings, token: str, *, port: int = 0) -> None:
        del settings, token, port

    monkeypatch.setattr(cli, "serve", fake_serve)
    assert cli.main(["--port", "0"]) == 0
    assert seen == [["--port", "0"]]
