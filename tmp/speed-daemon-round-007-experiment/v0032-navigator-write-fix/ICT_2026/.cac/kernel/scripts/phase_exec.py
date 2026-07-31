from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from kernel_common import (
    KernelError,
    append_jsonl,
    read_json,
    resolve_inside,
    sha256_file,
    workspace_root,
)
from validate_artifact import validate


def execute(root: Path, check_id: str, *, timeout: int = 300) -> int:
    policy_path = root / "workbench" / "runtime-policy.json"
    capabilities_path = root / "workbench" / "capabilities.json"
    policy = read_json(policy_path)
    capabilities = read_json(capabilities_path)
    validate("runtime-policy", policy)
    validate("capabilities", capabilities)
    if check_id not in policy["allowed_check_ids"]:
        raise KernelError(f"check-id 未被当前 Slice 授权: {check_id}")
    command = capabilities["commands"].get(check_id)
    if command is None:
        raise KernelError(f"check-id 未注册: {check_id}")
    cwd = resolve_inside(root, command["cwd"], must_exist=True)
    started = datetime.now(timezone.utc).isoformat()
    event = {
        "schema_version": 3,
        "event": "check",
        "phase_id": policy["phase_id"],
        "role": policy["role"],
        "check_id": check_id,
        "argv": command["argv"],
        "cwd": command["cwd"],
        "started_at": started,
        "policy_sha256": sha256_file(policy_path),
        "runner_pid": os.getpid(),
    }
    try:
        completed = subprocess.run(
            command["argv"],
            cwd=cwd,
            shell=False,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        event["exit_code"] = completed.returncode
        event["classification"] = "PASS" if completed.returncode == 0 else (
            "INFRA_ERROR" if command["kind"] == "environment" else "SUT_FAIL"
        )
        return_code = completed.returncode
    except subprocess.TimeoutExpired:
        event["exit_code"] = None
        event["classification"] = "INFRA_ERROR"
        event["error"] = f"timeout after {timeout}s"
        return_code = 124
    except OSError as exc:
        event["exit_code"] = None
        event["classification"] = "INFRA_ERROR"
        event["error"] = str(exc)
        return_code = 125
    finally:
        event["finished_at"] = datetime.now(timezone.utc).isoformat()
        append_jsonl(root / "workbench" / "runs" / "checks.jsonl", event)
    return return_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute exactly one registered check.")
    parser.add_argument("--id", required=True)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    try:
        return execute(workspace_root(), args.id, timeout=args.timeout)
    except KernelError as exc:
        print(f"CHECK_BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

