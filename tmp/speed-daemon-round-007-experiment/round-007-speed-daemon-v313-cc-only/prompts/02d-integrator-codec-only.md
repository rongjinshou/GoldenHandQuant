You are the active S1 Integrator. Write exactly one production file now:

`src/speed_daemon/codec.py`

Do not read, plan other files, test, use subagents, or call Bash. Your first and
only tool call must be Write for that exact path. Implement the complete
standard-library wire codec needed by Protohackers Speed Daemon:

- incremental decoding of fragmented and concatenated client messages;
- u8 and big-endian unsigned u16/u32;
- u8-length-prefixed ASCII strings;
- client message types Plate 0x20, WantHeartbeat 0x40, IAmCamera 0x80,
  IAmDispatcher 0x81;
- distinguish incomplete input from illegal/unknown messages;
- encoders for Error 0x10, Ticket 0x21, and Heartbeat 0x41;
- exact field order and range-safe binary packing.

Keep the API cohesive for the later detector/session/server files. Standard
library only. After the Write succeeds, give a one-sentence summary and stop.
