"""Launch the THE FLUSSINATOR control room.

    python run.py                # dashboard + bot (if DISCORD_TOKEN is set)
    python run.py --no-bot       # dashboard only, always demo mode
    python run.py --port 8100    # pick another port

The control room binds to 127.0.0.1 by default and requires the case-sensitive
WORKSPACE_PASSWORD from .env for every API call, action and WebSocket session.
Expose it remotely only through a TLS tunnel or reverse proxy; the password is
checked server-side and is never shipped to the browser.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

BANNER = """
  THE FLUSSINATOR · your server, in perfect formation
  -------------------------------------------
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the THE FLUSSINATOR Discord bot dashboard.")
    parser.add_argument("--host", default=os.getenv("KESTREL_HOST", "127.0.0.1"), help="Bind address (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=int(os.getenv("KESTREL_PORT", "8000")), help="Bind port (default: 8000).")
    parser.add_argument("--no-bot", action="store_true", help="Skip the Discord runtime and stay in demo mode.")
    parser.add_argument("--reload", action="store_true", help="Auto-reload on file changes (development only).")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        import uvicorn
    except ImportError:
        print(
            "THE FLUSSINATOR's dependencies are missing.\n"
            "Install them with:  python -m pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    if args.no_bot:
        os.environ["DISCORD_TOKEN"] = ""

    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except Exception:  # noqa: BLE001 - optional dependency
        pass

    token_set = bool(os.getenv("DISCORD_TOKEN", "").strip())
    if args.no_bot:
        mode = "demo mode (--no-bot)"
    elif token_set:
        mode = "live Discord mode"
    else:
        mode = "demo mode (no DISCORD_TOKEN in .env)"

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    print(BANNER)
    print(f"  Mode:      {mode}")
    print(f"  Dashboard: http://{args.host}:{args.port}")
    print(f"  API docs:  http://{args.host}:{args.port}/api/docs")
    print()

    uvicorn.run(
        "server.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
