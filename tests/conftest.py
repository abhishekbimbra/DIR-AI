"""Shared pytest fixtures and Windows platform shims."""

from __future__ import annotations

import contextlib
import socket
import sys
from pathlib import Path

import pytest

from dir_ai.config import Settings

_WINDOWS_SOCKETPAIR_INSTALLED = False


def _install_windows_socketpair() -> None:
    """Allow asyncio's internal loopback socketpair on Windows.

    pytest-socket blocks ``socket.socket`` for every test. On Windows,
    ``asyncio`` creates its wakeup pipe with ``socket.socketpair()``, which
    falls back to an AF_INET loopback pair. We provide a socketpair built from
    the original socket class so event loops can start while test code still
    sees the guarded ``socket.socket`` and cannot reach the network.
    """
    global _WINDOWS_SOCKETPAIR_INSTALLED
    if sys.platform != "win32" or _WINDOWS_SOCKETPAIR_INSTALLED:
        return

    real_socket = socket.socket

    def local_socketpair(
        family: int = socket.AF_INET,
        sock_type: int = socket.SOCK_STREAM,
        proto: int = 0,
    ) -> tuple[socket.socket, socket.socket]:
        if family not in (socket.AF_INET, socket.AF_INET6):
            raise ValueError("Only AF_INET and AF_INET6 socket address families are supported")
        if sock_type != socket.SOCK_STREAM:
            raise ValueError("Only SOCK_STREAM socket type is supported")
        if proto != 0:
            raise ValueError("Only protocol zero is supported")

        host = "127.0.0.1" if family == socket.AF_INET else "::1"
        listener = real_socket(family, sock_type, proto)
        try:
            listener.bind((host, 0))
            listener.listen()
            port = listener.getsockname()[1]
            client = real_socket(family, sock_type, proto)
            try:
                client.setblocking(False)
                with contextlib.suppress(BlockingIOError, InterruptedError):
                    client.connect((host, port))
                client.setblocking(True)
                server_fd, _ = listener._accept()
                server = real_socket(family, sock_type, proto, fileno=server_fd)
            except BaseException:
                client.close()
                raise
        finally:
            listener.close()
        return server, client

    socket.socketpair = local_socketpair
    _WINDOWS_SOCKETPAIR_INSTALLED = True


_install_windows_socketpair()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        provider="gemini",
        model="gemini-test",
        google_api_key="test-key-not-real",
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A small fixture repo with a couple of files, always written with LF."""
    (tmp_path / "app.py").write_text(
        "def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n"
    )
    (tmp_path / "README.md").write_text("# Fixture\n", encoding="utf-8", newline="\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "notes.txt").write_text("hello\n", encoding="utf-8", newline="\n")
    return tmp_path
