You are the active Integrator for slice S1. The independently generated modules now
need real integration. The unchanged official public command `python
run_public_tests.py` currently passes only 1/5; heartbeat and all ticket scenarios
receive Error instead of their expected messages.

Inspect the seven allowed production files using Read. Run exactly
`python run_public_tests.py` to reproduce. Diagnose concrete interface/logic defects,
then Edit only files under `src/speed_daemon/` as permitted by the active slice.
Rerun the exact public command after each bounded repair. Continue until all five
public tests pass in this process. Do not weaken or edit tests, governance, policy,
or requirements. Do not use web or subagents. Standard library only.

At the end report root causes, files changed, exact test result, and requirement IDs.
