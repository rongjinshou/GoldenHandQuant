"""Shared asyncio TCP server for Speed Daemon.

R-001, R-007: instantiates exactly one shared SpeedDetector and one shared
DispatcherRegistry for the server lifetime, and serves every connection by
dispatching it to handle_session.
"""

from __future__ import annotations

import asyncio
from typing import Any, Coroutine

from .detector import SpeedDetector
from .dispatcher import DispatcherRegistry
from .session import handle_session


async def serve(host: str, port: int) -> None:
    """Run the Speed Daemon server forever on the given host and port."""
    detector = SpeedDetector()
    dispatchers = DispatcherRegistry()

    async def _dispatch(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        await handle_session(reader, writer, detector, dispatchers)

    server: Any = await asyncio.start_server(
        _dispatch,
        host=host,
        port=port,
        backlog=150,
    )

    async with server:
        await server.serve_forever()
