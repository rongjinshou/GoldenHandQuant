You are the active Integrator for slice S1. Implement exactly one production file:
`src/speed_daemon/server.py`.

Use your Write tool once to create the complete file. Do not read files, run Bash,
invoke a subagent, or touch any other path. Stop immediately after the write.

Implement the shared asyncio TCP server for Speed Daemon (R-001, R-007):
- `async def serve(host: str, port: int) -> None`.
- Instantiate exactly one shared `SpeedDetector` and one shared
  `DispatcherRegistry` for the server lifetime.
- Use `asyncio.start_server` and dispatch every connection to
  `handle_session(reader, writer, detector, dispatchers)`.
- Serve forever inside the server async context manager.
- Configure a reasonable backlog of at least 150.
Use imports from sibling modules and standard library only.
