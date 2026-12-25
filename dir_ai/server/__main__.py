"""``dir-ai-server`` entry point: run the loopback WebSocket server."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence

from dir_ai.config import DEFAULT_MODELS, PROVIDERS, ConfigError, Settings
from dir_ai.server.server import DirAiServer

TOKEN_ENV = "DIRAI_AUTH_TOKEN"


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port must be an integer") from exc
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return port


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dir-ai-server",
        description="Local loopback WebSocket server for the DIR-AI desktop app.",
    )
    parser.add_argument("--provider", choices=PROVIDERS, help="Model provider to use.")
    parser.add_argument("--model", help="Provider model name.")
    parser.add_argument(
        "--fake-llm",
        action="store_true",
        help="Use the scripted fake model instead of a real provider.",
    )
    parser.add_argument(
        "--port",
        type=_port,
        default=0,
        help="Loopback port to bind (default: 0 picks a free port).",
    )
    return parser


def _overrides(args: argparse.Namespace) -> dict[str, str]:
    overrides: dict[str, str] = {}
    if args.provider:
        overrides["provider"] = args.provider
    if args.model:
        overrides["model"] = args.model
    if args.fake_llm:
        overrides["provider"] = "fake"
        if not args.model:
            overrides["model"] = DEFAULT_MODELS["fake"]
    return overrides


async def serve(settings: Settings, token: str, *, port: int = 0) -> None:
    """Start the server, print its loopback address, and run until cancelled."""
    server = DirAiServer(settings, token, port=port)
    await server.start()
    print(f"[DIR-AI] Listening on {server.url}", flush=True)
    try:
        await server.wait_stopped()
    finally:
        await server.close()


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        settings = Settings.from_env(load_file=True, overrides=_overrides(args))
    except ConfigError as exc:
        print(f"[DIR-AI] Configuration error:\n{exc}", file=sys.stderr)
        return 2

    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        print(
            f"[DIR-AI] {TOKEN_ENV} is not set; refusing to start without authentication.",
            file=sys.stderr,
        )
        return 2

    try:
        asyncio.run(serve(settings, token, port=args.port))
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"[DIR-AI] Could not start server: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
