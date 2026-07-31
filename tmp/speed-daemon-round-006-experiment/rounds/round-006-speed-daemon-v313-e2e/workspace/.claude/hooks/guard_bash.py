from __future__ import annotations

import re

from common import (
    append_audit,
    block,
    is_bootstrap_bash_allowed,
    is_bootstrap_mode,
    read_event,
    read_policy,
    role_matches,
    tool_input,
)


SAFE_ID = r"[A-Za-z0-9_.-]+"
SAFE_PATH = r"[A-Za-z0-9_./\\-]+"
PATTERNS = [
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/scripts/phase_exec\.py --id ({SAFE_ID})(?: --timeout [1-9][0-9]{{0,3}})?$"
    ),
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/scripts/validate_artifact\.py --kind ({SAFE_ID}) --file ({SAFE_PATH})(?: --gate-ready)?$"
    ),
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/scripts/activate_phase\.py(?: --role (?:navigator|integrator|hunter))?(?: --(?:slice|contract|scope|capabilities|baseline|problem-model|slice-backlog|output) {SAFE_PATH})*$"
    ),
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/scripts/discover\.py(?: --output {SAFE_PATH})?$"
    ),
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/scripts/bootstrap_workbench\.py(?: --request {SAFE_PATH})?$"
    ),
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/scripts/evaluate_slice\.py(?: --(?:slice|changes-json|behavior-baseline|behavior-current|scope|baseline|context|output) {SAFE_PATH})*$"
    ),
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/scripts/record_baseline\.py(?: --(?:report|scope|output) {SAFE_PATH})*$"
    ),
    re.compile(
        rf"^(?:python|python3|py) \./\.claude/kernel/harness/harness\.py (?:inspect|run|gate|checkpoint|freeze|status)(?: --(?:level|config|manifest|report|output) {SAFE_PATH})*$"
    ),
]


def authorize(event: dict, policy: dict) -> tuple[bool, str, str | None]:
    matched, reason = role_matches(event, policy)
    if not matched:
        return False, reason, None
    command = tool_input(event).get("command")
    if not isinstance(command, str) or not command.strip():
        return False, "Bash 事件缺少 command", None
    command = command.strip()
    match = next((pattern.fullmatch(command) for pattern in PATTERNS if pattern.fullmatch(command)), None)
    if match is None:
        return False, "只允许确定性内核包装命令；不允许管道、串联、重定向或任意 Shell", command
    if "phase_exec.py" in command:
        check_match = PATTERNS[0].fullmatch(command)
        assert check_match is not None
        check_id = check_match.group(1)
        if check_id not in policy["allowed_check_ids"]:
            return False, f"check-id 未被活动 Slice 授权: {check_id}", command
    if "record_baseline.py" in command and policy["role"] != "navigator":
        return False, "只有 Navigator 可以固定初始 Baseline", command
    return True, "", command


def main() -> int:
    event, event_error = read_event()
    policy, policy_error = read_policy()
    if event is None:
        return block("pre-bash", event_error or "Hook 状态未知")
    if policy is None:
        command = tool_input(event).get("command")
        if (
            is_bootstrap_mode()
            and isinstance(command, str)
            and is_bootstrap_bash_allowed(command)
        ):
            append_audit(
                "pre-bash",
                "PASS",
                {"bootstrap": True, "command": command.strip()},
            )
            return 0
        return block("pre-bash", policy_error or "Hook 状态未知")
    ok, reason, command = authorize(event, policy)
    if not ok:
        return block(
            "pre-bash",
            reason,
            phase_id=policy.get("phase_id"),
            role=policy.get("role"),
            command=command,
        )
    append_audit(
        "pre-bash",
        "PASS",
        {
            "phase_id": policy["phase_id"],
            "role": policy["role"],
            "command": command,
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
