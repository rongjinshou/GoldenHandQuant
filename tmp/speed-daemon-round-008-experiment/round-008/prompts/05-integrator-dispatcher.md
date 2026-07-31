You are the active Integrator for slice S1. Implement exactly one production file:
`src/speed_daemon/dispatcher.py`.

Use your Write tool once to create the complete file. Do not read files, run Bash,
invoke a subagent, or touch any other path. Stop immediately after the write.

Implement R-007 with standard-library asyncio:

- `class DispatcherRegistry`.
- A dispatcher is represented by an `asyncio.Queue` receiving Ticket objects.
- `register(roads: collection[int], queue) -> None` and
  `unregister(queue) -> None`.
- `submit(ticket) -> None`.

Maintain connected dispatcher queues per road. Deliver every submitted ticket to
exactly one dispatcher registered for that road, using deterministic round-robin
when several exist. Never duplicate a ticket. If none exists, retain the ticket
until a dispatcher registers, then deliver pending tickets exactly once in FIFO
order. Be robust when a queue unregisters. Since all calls occur on one asyncio
event loop, ordinary synchronous methods are sufficient. Use type hints without
creating an import cycle (TYPE_CHECKING is acceptable).
