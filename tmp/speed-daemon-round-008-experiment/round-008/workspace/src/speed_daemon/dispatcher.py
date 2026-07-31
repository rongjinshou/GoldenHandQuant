"""R-007: Registry of connected dispatcher queues per road.

A dispatcher is represented by an ``asyncio.Queue`` receiving Ticket objects.
Every submitted ticket must be delivered to exactly one dispatcher registered
for the ticket's road, using deterministic round-robin when several exist, and
never duplicated.  Tickets submitted while no dispatcher is registered are
retained and delivered once, in FIFO order, when a dispatcher registers.

All calls occur on a single asyncio event loop, so ordinary synchronous
methods are sufficient; no locking or await points are required.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING, Deque, Dict, List

import asyncio

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids import cycle
    from .ticket import Ticket


class DispatcherRegistry:
    """Maps roads to the dispatcher queues currently serving them."""

    def __init__(self) -> None:
        # road -> ordered list of (queue, round-robin slot)
        self._per_road: Dict[int, List[asyncio.Queue]] = defaultdict(list)
        # queue -> roads it is registered for (for efficient unregister)
        self._by_queue: Dict[asyncio.Queue, List[int]] = defaultdict(list)
        # road -> round-robin cursor
        self._cursor: Dict[int, int] = defaultdict(int)
        # road -> pending tickets awaiting a dispatcher (FIFO)
        self._pending: Dict[int, Deque["Ticket"]] = defaultdict(deque)

    def register(self, roads: Collection[int], queue: asyncio.Queue) -> None:
        """Register ``queue`` as a dispatcher for each road in ``roads``."""
        for road in roads:
            self._per_road[road].append(queue)
            self._by_queue[queue].append(road)
        # Flush any tickets that arrived while this dispatcher was absent.
        for road in roads:
            self._flush(road)

    def unregister(self, queue: asyncio.Queue) -> None:
        """Remove ``queue`` from all roads it was registered for.

        Retained (pending) tickets are unaffected: they stay queued for a
        dispatcher that is still connected to the road.
        """
        for road in self._by_queue.pop(queue, []):
            try:
                self._per_road[road].remove(queue)
            except ValueError:
                pass
            if not self._per_road[road]:
                del self._per_road[road]

    def submit(self, ticket: "Ticket") -> None:
        """Deliver ``ticket`` to exactly one dispatcher for its road.

        If a dispatcher is connected to the ticket's road, deliver immediately
        (round-robin).  Otherwise retain the ticket until a dispatcher
        registers, then deliver once in FIFO order.
        """
        road = ticket.road
        if self._per_road[road]:
            self._deliver_one(road, ticket)
        else:
            self._pending[road].append(ticket)

    # -- internals -------------------------------------------------------

    def _deliver_one(self, road: int, ticket: "Ticket") -> None:
        queues = self._per_road[road]
        index = self._cursor[road] % len(queues)
        self._cursor[road] = (self._cursor[road] + 1) % len(queues)
        queues[index].put_nowait(ticket)

    def _flush(self, road: int) -> None:
        """Deliver all pending tickets for ``road`` once, in FIFO order."""
        if not self._per_road[road]:
            return
        pending = self._pending.pop(road, None)
        if pending is None:
            return
        while pending:
            self._deliver_one(road, pending.popleft())
