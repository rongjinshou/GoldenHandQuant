from __future__ import annotations

import json
import sys
from pathlib import Path

from common import AUDIT, ROOT, append_audit, read_event


def summarize(path: Path) -> dict:
    summary = {
        "events": 0,
        "blocked": 0,
        "missing_agent_name": 0,
        "read_pass": 0,
        "write_pass": 0,
        "bash_pass": 0,
    }
    if not path.is_file():
        return summary
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        summary["events"] += 1
        if item.get("status") == "BLOCKED":
            summary["blocked"] += 1
        if "agent_name" in str(item.get("reason", "")):
            summary["missing_agent_name"] += 1
        if item.get("kind") == "pre-read" and item.get("status") == "PASS":
            summary["read_pass"] += 1
        if item.get("kind") == "pre-write" and item.get("status") == "PASS":
            summary["write_pass"] += 1
        if item.get("kind") == "pre-bash" and item.get("status") == "PASS":
            summary["bash_pass"] += 1
    return summary


def main() -> int:
    event, error = read_event()
    summary = summarize(AUDIT)
    status = "OBSERVED" if event is not None else "UNPARSEABLE"
    append_audit("stop", status, {"summary": summary, "reason": error})
    output = ROOT / "workbench" / "artifacts" / "last-stop-report.json"
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        print(f"[stop-report] 无法写入摘要: {exc}", file=sys.stderr)
    if summary["blocked"] or summary["missing_agent_name"]:
        print(
            f"[stop-report] 本阶段存在阻止事件: {json.dumps(summary, ensure_ascii=False)}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
