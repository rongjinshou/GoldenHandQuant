You are the active S1 Integrator. Write exactly one production file now:

`src/speed_daemon/dispatcher.py`

Do not read, plan other files, test, use subagents, or call Bash. Your first and
only tool call must be Write for that exact path.

Implement a thread-safe dispatcher registry compatible with later server and
session integration:

- register one dispatcher connection for one or more road IDs using an injected
  ticket-writer callback and a stable connection token;
- unregister the connection without disturbing a replacement;
- route each ticket to exactly one currently registered dispatcher responsible
  for its road, or queue it until one exists;
- flush queued tickets when a dispatcher for that road registers;
- at-most-once semantics: once a delivery callback is attempted, never requeue
  that ticket even when the callback fails or the connection disconnects;
- synchronize shared maps and queues with a supplied or internal lock without
  holding inconsistent state across callbacks.

Standard library only. Do not write any other path. After Write succeeds, give
a one-sentence summary and stop.
