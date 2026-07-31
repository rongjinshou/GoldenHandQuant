from __future__ import annotations

from common import (
    append_audit,
    block,
    configured_paths,
    count_phase_reads,
    event_paths,
    is_bootstrap_mode,
    is_bootstrap_read_allowed,
    read_event,
    read_policy,
    role_matches,
    within,
)


def authorize(event: dict, policy: dict) -> tuple[bool, str, list[str]]:
    matched, reason = role_matches(event, policy)
    if not matched:
        return False, reason, []
    paths, error = event_paths(event)
    if paths is None:
        return False, error or "缺少读取路径", []
    # Claude Code requires an existing file to be read before Edit/Write can
    # overwrite it. A role's write authority therefore necessarily implies
    # read authority for the same bounded path.
    allowed = configured_paths(policy, "allowed_read_paths") + configured_paths(
        policy, "allowed_write_paths"
    )
    disallowed = [str(path) for path in paths if not within(path, allowed)]
    if disallowed:
        return False, "读取超出 Context Pack: " + ", ".join(disallowed), disallowed
    used = count_phase_reads(policy["phase_id"])
    if used + 1 > policy["max_read_events"]:
        return (
            False,
            f"Context 读取预算耗尽: {used}/{policy['max_read_events']}",
            [str(path) for path in paths],
        )
    return True, "", [str(path) for path in paths]


def main() -> int:
    event, event_error = read_event()
    policy, policy_error = read_policy()
    if event is None:
        return block("pre-read", event_error or "Hook 状态未知")
    if policy is None:
        paths, path_error = event_paths(event)
        if (
            is_bootstrap_mode()
            and paths is not None
            and all(is_bootstrap_read_allowed(path) for path in paths)
        ):
            append_audit(
                "pre-read",
                "PASS",
                {"bootstrap": True, "paths": [str(path) for path in paths]},
            )
            return 0
        return block("pre-read", path_error or policy_error or "Hook 状态未知")
    ok, reason, paths = authorize(event, policy)
    if not ok:
        return block(
            "pre-read",
            reason,
            phase_id=policy.get("phase_id"),
            role=policy.get("role"),
            paths=paths,
        )
    append_audit(
        "pre-read",
        "PASS",
        {
            "phase_id": policy["phase_id"],
            "role": policy["role"],
            "paths": paths,
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
