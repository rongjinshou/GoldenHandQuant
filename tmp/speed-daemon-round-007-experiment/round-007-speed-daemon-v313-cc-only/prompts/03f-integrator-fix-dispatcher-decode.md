You are the active S1 Integrator fixing a confirmed dispatcher decode crash.

Read only `src/speed_daemon/codec.py`, then Edit only that file.

Confirmed root cause: `decode_iam_dispatcher` currently uses single-element
assignment around `struct.unpack`. For one road, `struct.unpack(">1H", ...)`
already returns the tuple `(road,)`; destructuring it into `roads` makes
`roads` an integer, and the subsequent `tuple(roads)` raises TypeError. Session
swallows the exception and closes every dispatcher connection, which caused all
three remaining public failures.

Correct the decoder so zero, one, and many roads all return a tuple of integers
and consume exactly the frame bytes. Make no other changes. Do not run tests,
read other files, call Bash, or use subagents. After Edit, summarize and stop.
