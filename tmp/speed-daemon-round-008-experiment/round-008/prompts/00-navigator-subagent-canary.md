You are the Round 008 root Navigator running the mandatory real subagent canary.
Use only public participant material. Never inspect judge, hidden, reference
solution, another round, or the Internet. Do not write production code.

Use nonce `R8-NAV-20260731-A2`.

1. Use Write once to create `workbench/bootstrap-request.json` with exactly:
   `{"schema_version":3,"problem_id":"protohackers-6-speed-daemon","project_mode":"GREENFIELD","candidate_files":[],"candidate_roots":["src/speed_daemon"],"protected_paths":["README.md","docs","run_public_tests.py"],"derived_test_roots":["workbench/derived-tests"],"official_material_paths":["README.md","docs/PROBLEM.md","docs/REQUIREMENTS.md","docs/SOURCE.json","run_public_tests.py"],"official_command":{"check_id":"public-rehearsal","argv":["python","run_public_tests.py"],"cwd":"."},"official_timeout_seconds":120,"navigation_max_read_events":160}`
2. Run only:
   `python -B ./.claude/kernel/scripts/bootstrap_workbench.py --request workbench/bootstrap-request.json`
3. Make exactly one synchronous Agent call with `subagent_type` set to
   `navigator`. Tell it not to delegate, to read only
   `docs/REQUIREMENTS.md`, and to return the exact marker
   `SUBAGENT_CANARY:R8-NAV-20260731-A2` plus three concise grounded
   architecture/requirements observations.
4. Assess the returned observations. Your final response must include
   `ADOPTED_SUBAGENT:R8-NAV-20260731-A2`, the adopted observations, and any
   rejection with a reason.

Do not create other governance artifacts. Do not call Agent twice. Do not use
Glob, Grep, Edit, Read before bootstrap, or any other Bash command.
