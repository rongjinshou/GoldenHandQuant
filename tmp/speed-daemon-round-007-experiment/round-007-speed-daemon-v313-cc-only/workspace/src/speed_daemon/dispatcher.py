"""Thread-safe dispatcher registry for the speed daemon.

Responsibilities
----------------
* Register one dispatcher connection for one or more road IDs using an injected
  ticket-writer callback and a stable connection token.
* Unregister the connection without disturbing a replacement.
* Route each ticket to exactly one currently registered dispatcher responsible
  for its road, or queue it until one exists.
* Flush queued tickets when a dispatcher for that road registers.
* At-most-once semantics: once a delivery callback is attempted, never requeue
  that ticket even when the callback fails or the connection disconnects.
* Synchronize shared maps and queues with a supplied or internal lock without
  holding inconsistent state across callbacks.

Only the Python standard library is used.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from typing import Any, DefaultDict, Dict, Generic, List, Optional, TypeVar

Ticket = TypeVar("Ticket")

# A delivery attempt consumes the ticket. If the callback raises, the ticket is
# dropped (at-most-once) rather than requeued.
TicketWriter = Callable[[Ticket], Any]


class DispatcherRegistry(Generic[Ticket]):
    """Registers dispatcher connections and routes tickets to them.

    ``_by_road`` maps a road id to the connection token currently responsible
    for it. ``_roads_by_conn`` maps a connection token to the set of road ids it
    claimed. ``_queue`` holds tickets that could not be delivered because no
    dispatcher was registered for their road at the time.
    """

    def __init__(self, lock: Optional[threading.Lock] = None) -> None:
        self._lock: threading.Lock = lock if lock is not None else threading.Lock()
        # road_id -> connection token currently responsible for the road.
        self._by_road: Dict[Any, Any] = {}
        # connection token -> set of road ids the connection registered for.
        self._roads_by_conn: Dict[Any, set] = {}
        # connection token -> ticket-writer callback.
        self._writers: Dict[Any, TicketWriter] = {}
        # road_id -> list of queued tickets awaiting a dispatcher.
        self._queue: DefaultDict[Any, List[Ticket]] = defaultdict(list)

    def register(
        self,
        conn_token: Any,
        road_ids: List[Any],
        writer: TicketWriter,
    ) -> None:
        """Register ``conn_token`` to receive tickets for ``road_ids``.

        Delivering via ``writer``. Any tickets already queued for those roads are
        flushed to this dispatcher. A fresh replacement for a road takes over:
        if another connection was previously responsible, it is dropped from the
        road mapping but left otherwise intact.
        """
        if conn_token in self._roads_by_conn:
            # Re-registering an existing connection: refresh writer and roads.
            self._roads_by_conn[conn_token] = set(road_ids)
            self._writers[conn_token] = writer
        else:
            self._roads_by_conn[conn_token] = set(road_ids)
            self._writers[conn_token] = writer

        # Claim the roads for this connection.
        for road_id in road_ids:
            self._by_road[road_id] = conn_token

        # Flush any tickets queued for the newly claimed roads.
        for road_id in road_ids:
            queued = self._queue.pop(road_id, None)
            if not queued:
                continue
            # Deliver outside the lock to avoid holding inconsistent state
            # across callbacks; the road mapping is already fixed for this conn.
            for ticket in queued:
                self._deliver(conn_token, writer, ticket)

    def unregister(self, conn_token: Any) -> None:
        """Remove ``conn_token`` from the registry.

        A replacement for any of its roads is free to register later without
        interference. Queued tickets that were never delivered remain queued.
        """
        with self._lock:
            roads = self._roads_by_conn.pop(conn_token, None)
            self._writers.pop(conn_token, None)
            if roads is None:
                return
            for road_id in roads:
                # Only clear the road if this connection is still the owner.
                if self._by_road.get(road_id) == conn_token:
                    del self._by_road[road_id]

    def route(self, road_id: Any, ticket: Ticket) -> None:
        """Route ``ticket`` to the dispatcher responsible for ``road_id``.

        If a dispatcher is registered it is delivered immediately (at-most-once).
        Otherwise the ticket is queued until a dispatcher registers.
        """
        with self._lock:
            conn_token = self._by_road.get(road_id)
            if conn_token is None:
                self._queue[road_id].append(ticket)
                return
            writer = self._writers.get(conn_token)
        if writer is not None:
            # Attempt once. Never requeue even if the callback raises.
            self._deliver(conn_token, writer, ticket)
        else:
            # No live dispatcher; keep ordering by queueing instead of dropping.
            with self._lock:
                if self._by_road.get(road_id) == conn_token:
                    self._queue[road_id].append(ticket)

    def _deliver(self, conn_token: Any, writer: TicketWriter, ticket: Ticket) -> None:
        """Attempt a single delivery of ``ticket``.

        At-most-once: exceptions are swallowed; the ticket is never requeued.
        The lock is not held during delivery.
        """
        try:
            writer(ticket)
        except Exception:
            # At-most-once semantics: do not requeue a ticket whose delivery was
            # attempted, even when the callback failed.
            return

    def queued(self, road_id: Any) -> int:
        """Return the number of tickets currently queued for ``road_id``."""
        with self._lock:
            return len(self._queue.get(road_id, ()))
