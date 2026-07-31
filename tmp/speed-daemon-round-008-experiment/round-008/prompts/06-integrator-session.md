You are the active Integrator for slice S1. Implement exactly one production file:
`src/speed_daemon/session.py`.

Use your Write tool once to create the complete file. Do not read files, run Bash,
invoke a subagent, or touch any other path. Stop immediately after the write.

Implement one Speed Daemon TCP client session (R-002 through R-009), using these
interfaces already established:

- codec: constants plus async `read_u8/read_u16/read_u32/read_str`,
  `ProtocolError`, `encode_error`, `encode_heartbeat`, `encode_ticket`.
- detector: `SpeedDetector.record(...) -> list[Ticket]`.
- dispatcher: `DispatcherRegistry.register/unregister/submit`.

Provide `async def handle_session(reader, writer, detector, dispatchers) -> None`.
Parse concatenated and fragmented messages directly from StreamReader:
WantHeartbeat(0x40,u32 interval); IAmCamera(0x80,u16 road,u16 mile,u16 limit);
IAmDispatcher(0x81,u8 count,count*u16 roads); Plate(0x20,str plate,u32 timestamp).

Connection rules: at most one heartbeat request; identification at most once;
only an identified camera may send Plate; client must not send server-only or
unknown message types. On any illegal message/state/protocol error send one
nonempty Error and immediately close. Normal EOF just closes.

Heartbeat interval is deciseconds; zero means none. For nonzero interval, start
an asyncio task that writes Heartbeat periodically. A dispatcher owns a queue and
a sender task writing encoded tickets. Camera observations go through detector,
then submit each returned ticket. Serialize all writes with one asyncio.Lock and
await drain so heartbeat/tickets/errors never interleave. Cleanup must cancel tasks,
unregister dispatcher queue, close writer, and tolerate disconnect races. Standard
library only.
