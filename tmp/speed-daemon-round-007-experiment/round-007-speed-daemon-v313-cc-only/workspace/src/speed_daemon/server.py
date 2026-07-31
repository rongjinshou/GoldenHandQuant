"""Composition root for the speed daemon server.

Owns the single shared :class:`~speed_daemon.detector.SpeedDetector`, a shared
:class:`~speed_daemon.dispatcher.DispatcherRegistry`, and the shared threading
lock passed to both so that registry state and detector state are synchronised
consistently. Binds the requested host/port over TCP with ``SO_REUSEADDR``,
listens with a backlog comfortably over 150 clients, accepts continuously and
hands each connection to a daemon ``Session`` thread. Only the standard library
is used.
"""

from __future__ import annotations

import socket
import threading

from .detector import SpeedDetector
from .dispatcher import DispatcherRegistry
from .session import Session

# Default road speed limit (mph) applied to the shared detector.
DEFAULT_SPEED_LIMIT_MPH = 100

# Listen backlog: comfortably over the 150-client target.
LISTEN_BACKLOG = 512

# Accept-loop socket buffer / read size hints.
_ACCEPT_TIMEOUT = 0.5


def serve(
    host: str = "localhost",
    port: int = 8080,
    speed_limit_mph: int = DEFAULT_SPEED_LIMIT_MPH,
) -> None:
    """Bind ``host:port`` over TCP and run the accept loop until interrupted.

    Owns one shared detector, one dispatcher registry and one shared lock. Each
    accepted connection is handled by its own daemon ``Session`` thread; a
    failure in one session is contained and does not stop the accept loop.
    """
    # Single synchronisation strategy shared by both the detector and the
    # dispatcher registry so cross-cutting state is consistent.
    shared_lock = threading.Lock()
    detector = SpeedDetector(speed_limit_mph=speed_limit_mph)
    registry: DispatcherRegistry = DispatcherRegistry(lock=shared_lock)

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # Reusable address so the port can be rebound quickly after a restart.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host, port))
        listener.listen(LISTEN_BACKLOG)

        while True:
            try:
                client_sock, _ = listener.accept()
            except (socket.timeout, OSError):
                # Timeout/interrupt: keep the accept loop alive.
                continue

            try:
                client_sock.setsockopt(
                    socket.IPPROTO_TCP, socket.TCP_NODELAY, 1
                )
            except OSError:
                pass

            session = Session(
                sock=client_sock,
                detector=detector,
                registry=registry,
            )
            thread = threading.Thread(
                target=session.serve,
                name="speed-daemon-session",
                daemon=True,
            )
            thread.start()
    finally:
        try:
            listener.close()
        except OSError:
            pass
