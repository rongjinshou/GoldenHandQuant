"""Lab launch entry point for the speed daemon.

Contract R-010:
    python -m speed_daemon --host HOST --port PORT
"""

import argparse
import asyncio

from speed_daemon.server import serve


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="speed_daemon",
        description="Speed daemon TCP server.",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Address to bind (default: 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=port_type,
        default=9090,
        help="Port to bind, 0..65535 (default: 9090).",
    )
    return parser.parse_args(argv)


def port_type(value):
    port = int(value)
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError(
            "port must be an integer in the range 0..65535"
        )
    return port


def main(argv=None):
    args = parse_args(argv)
    try:
        asyncio.run(serve(host=args.host, port=args.port))
    except KeyboardInterrupt:
        # Normal Ctrl-C shutdown: exit cleanly without a traceback.
        pass


if __name__ == "__main__":
    main()
