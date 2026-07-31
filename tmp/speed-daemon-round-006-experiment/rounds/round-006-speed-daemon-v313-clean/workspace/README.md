# Speed Daemon — local V3.1 rehearsal package

This package mirrors Protohackers problem 6, **Speed Daemon**, from its public
API. The upstream task is a TCP binary-protocol server challenge.

- Public statement: `docs/PROBLEM.md`
- Source provenance: `docs/SOURCE.json`
- Requirement index: `docs/REQUIREMENTS.md`
- Rehearsal public command: `python run_public_tests.py`
- Candidate production root: `src/speed_daemon/`

The original Protohackers checker is remote and is not distributed here.
`run_public_tests.py` is a small local rehearsal check derived from the public
statement; it is not represented as the official upstream checker.

## Local launch contract

The rehearsal expects:

```text
python -m speed_daemon --host 127.0.0.1 --port <PORT>
```

The test runner sets `PYTHONPATH=src`, waits until the TCP port accepts
connections, and then exercises the public wire protocol. Use only the Python
standard library.
