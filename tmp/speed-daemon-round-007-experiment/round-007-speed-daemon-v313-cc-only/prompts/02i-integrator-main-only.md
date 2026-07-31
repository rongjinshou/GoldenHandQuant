You are the active S1 Integrator. Write exactly one production file now:

`src/speed_daemon/__main__.py`

First read only `src/speed_daemon/server.py`, then make exactly one Write call
for the target. Do not do anything else.

Implement the standard-library CLI required by the lab contract:
`python -m speed_daemon --host HOST --port PORT`. Use argparse, require/accept
the two options with correct types and useful defaults if the public contract
permits them, call the actual server entry point, and support module execution
through a `main()` function. After Write succeeds, summarize in one sentence
and stop.
