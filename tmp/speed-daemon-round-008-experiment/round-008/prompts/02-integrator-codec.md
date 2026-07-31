You are the active Integrator for slice S1. Implement exactly one production file:
`src/speed_daemon/codec.py`.

This is a greenfield Python standard-library implementation of Protohackers problem 6,
Speed Daemon. Use your Write tool once to create the complete file. Do not read files,
run Bash, invoke a subagent, or touch any other path. Stop immediately after the write.

Requirements covered: R-002, R-003, R-006.

Define a small, reusable binary protocol codec with these public interfaces for the
other modules:

- `class ProtocolError(Exception)`.
- Message type constants: ERROR=0x10, PLATE=0x20, TICKET=0x21,
  WANT_HEARTBEAT=0x40, HEARTBEAT=0x41, I_AM_CAMERA=0x80,
  I_AM_DISPATCHER=0x81.
- Async reader helpers using `asyncio.StreamReader`: `read_u8`, `read_u16`,
  `read_u32`, `read_str`. Integers are unsigned big-endian; strings are
  one-byte-length-prefixed ASCII. EOF or invalid ASCII must become ProtocolError.
- Encoding helpers: `encode_str`, `encode_error(message)`, `encode_heartbeat()`,
  and `encode_ticket(ticket)`.
- `encode_ticket` accepts an object exposing plate, road, mile1, timestamp1, mile2,
  timestamp2, speed. It emits exactly the public Ticket wire layout and validates
  wire ranges. Error text must be nonempty, ASCII-safe, and fit the one-byte string.

Keep it clear, typed, and self-contained. No third-party dependencies.
