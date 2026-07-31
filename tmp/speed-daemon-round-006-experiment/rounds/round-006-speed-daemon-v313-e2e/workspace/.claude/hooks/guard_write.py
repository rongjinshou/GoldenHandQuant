from __future__ import annotations

from common import (
    ROOT,
    append_audit,
    block,
    configured_paths,
    event_paths,
    is_bootstrap_mode,
    is_bootstrap_write_allowed,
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
        return False, error or "缺少写入路径", []
    protected = configured_paths(policy, "protected_paths")
    allowed = configured_paths(policy, "allowed_write_paths")
    for path in paths:
        if within(path, protected):
            return False, f"目标位于保护范围: {path}", [str(item) for item in paths]
        if not within(path, allowed):
            return False, f"目标不在活动 Slice 写集: {path}", [str(item) for item in paths]
    if policy["role"] == "navigator":
        governance_root = (ROOT / "workbench").resolve(strict=False)
        outside_governance = [
            str(path) for path in paths if not within(path, [governance_root])
        ]
        if outside_governance:
            return (
                False,
                "Navigator 只能写 workbench 治理产物: "
                + ", ".join(outside_governance),
                [str(item) for item in paths],
            )
    return True, "", [str(item) for item in paths]


def main() -> int:
    event, event_error = read_event()
    policy, policy_error = read_policy()
    if event is None:
        return block("pre-write", event_error or "Hook 状态未知")
    if policy is None:
        paths, path_error = event_paths(event)
        if (
            is_bootstrap_mode()
            and paths is not None
            and all(is_bootstrap_write_allowed(path) for path in paths)
        ):
            append_audit(
                "pre-write",
                "PASS",
                {"bootstrap": True, "paths": [str(path) for path in paths]},
            )
            return 0
        return block("pre-write", path_error or policy_error or "Hook 状态未知")
    ok, reason, paths = authorize(event, policy)
    if not ok:
        return block(
            "pre-write",
            reason,
            phase_id=policy.get("phase_id"),
            role=policy.get("role"),
            paths=paths,
        )
    append_audit(
        "pre-write",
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
