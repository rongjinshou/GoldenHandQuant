"""Command-line entry point for the speed daemon server.

Supports ``python -m speed_daemon --host HOST --port PORT`` using only the
standard library, delegating to :func:`speed_daemon.server.serve`.
"""

from __future__ import annotations

import argparse

from .server import serve


def main(argv: list[str] | None = None) -> None:
    """Parse command-line arguments and start the server."""
    parser = argparse.ArgumentParser(
        prog="speed_daemon",
        description="Run the speed daemon TCP server.",
    )
    parser.add_argument(
        "--host",
        default="localhost",
        help="Host/interface to bind (default: %(default)s).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="TCP port to bind (default: %(default)s).",
    )
    args = parser.parse_args(argv)

    serve(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
