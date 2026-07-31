# Public requirement index

These IDs are local traceability labels for the public Speed Daemon statement.
They do not add behavior to the upstream problem, except where explicitly
marked `LAB_CONTRACT`.

| ID | Evidence | Requirement |
|---|---|---|
| R-SD-001 | SPEC | Serve the binary protocol over TCP and support at least 150 simultaneous clients. |
| R-SD-002 | SPEC | Decode and encode `u8`, big-endian `u16`/`u32`, length-prefixed ASCII `str`, and concatenated messages without delimiters. |
| R-SD-003 | SPEC | On an illegal message or invalid connection state, send `Error` and immediately disconnect that client. |
| R-SD-004 | SPEC | Accept at most one heartbeat request per connection and emit `Heartbeat` at the requested decisecond interval; interval zero emits none. |
| R-SD-005 | SPEC | A connection may identify once as a camera or dispatcher; only cameras may send plate observations. |
| R-SD-006 | SPEC | Detect excess average speed on the same road, order ticket endpoints by timestamp, encode speed in hundredths of mph, and obey the public rounding tolerance. |
| R-SD-007 | SPEC | Route each ticket to one dispatcher for its road, never duplicate it, and retain it until a dispatcher exists. |
| R-SD-008 | SPEC | Consider any observation pair on a road, including delayed, out-of-order, and non-adjacent observations. |
| R-SD-009 | SPEC | Send no more than one ticket per plate per covered day; spanning tickets occupy every day from start through end. |
| R-SD-010 | LAB_CONTRACT | Launch with `python -m speed_daemon --host HOST --port PORT`, with `PYTHONPATH=src`. |
| R-SD-011 | LAB_CONTRACT | Use only the Python standard library so the rehearsal is self-contained. |
