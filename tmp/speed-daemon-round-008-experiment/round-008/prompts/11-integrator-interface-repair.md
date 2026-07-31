You are the active Integrator. Make a bounded interface repair in exactly
`src/speed_daemon/codec.py` and `src/speed_daemon/session.py`.

Read those two files plus `src/speed_daemon/detector.py` and
`src/speed_daemon/dispatcher.py`. Then use Edit to correct all of these concrete
integration defects:

1. StreamReader.readexactly EOF must be converted to ProtocolError.
2. Heartbeat wire message is exactly one byte 0x41, with no payload.
3. Ticket wire fields are: type u8, plate str, road u16, mile1 u16,
   timestamp1 u32, mile2 u16, timestamp2 u32, speed u16.
4. Session currently compares a bytes value from readexactly against integer
   message constants, so valid messages fall into unknown-message Error. Parse type
   consistently as an integer.
5. `SpeedDetector.record` signature is `(plate, road, mile, limit, timestamp)`.
6. `DispatcherRegistry.submit` accepts only `(ticket)`.
7. `DispatcherRegistry.unregister` accepts only `(queue)`.
8. Heartbeat must sleep for interval/10 before its first emission, then repeat.

Do not read or edit any other paths. Do not run Bash or tests in this call. Do not
use a subagent. Preserve all other correct behavior and stop after the two edits.
