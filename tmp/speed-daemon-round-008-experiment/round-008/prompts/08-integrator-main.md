You are the active Integrator for slice S1. Implement exactly one production file:
`src/speed_daemon/__main__.py`.

Use your Write tool once to create the complete file. Do not read files, run Bash,
invoke a subagent, or touch any other path. Stop immediately after the write.

Implement the lab launch contract R-010:
`python -m speed_daemon --host HOST --port PORT`.
Use argparse, default host `0.0.0.0`, default port `9090`, validate the port is
0..65535, and run `speed_daemon.server.serve` with `asyncio.run`. Standard library
only. Handle normal Ctrl-C without a traceback. Provide a conventional `main()`.
