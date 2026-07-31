from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "workbench" / "runtime-policy.json"
AUDIT = ROOT / "workbench" / "runs" / "tool-audit.jsonl"


BOOTSTRAP_BASH_PATTERNS = (
    re.compile(
        rf"^(?:python|python3|py)(?: -B)? \./\.cac/kernel/scripts/discover\.py"
        rf"(?: --output workbench/artifacts/[A-Za-z0-9_.-]+\.json)?$"
    ),
    re.compile(
        rf"^(?:python|python3|py)(?: -B)? \./\.cac/kernel/scripts/bootstrap_workbench\.py"
        rf"(?: --request workbench/bootstrap-request\.json)?$"
    ),
)
BOOTSTRAP_READ_PATHS = {
    ".cac/kernel/templates/bootstrap-request.json",
    ".cac/kernel/scripts/discover.py",
    ".cac/kernel/scripts/bootstrap_workbench.py",
    ".cac/kernel/scripts/kernel_common.py",
    "AGENT.md",
    "VERSION.json",
    "使用手册.md",
}
BOOTSTRAP_WRITE_PATHS = {"workbench/bootstrap-request.json"}


def is_bootstrap_mode() -> bool:
    """Return true only before the kernel has created a Runtime Policy."""
    return not POLICY.exists()


def is_bootstrap_bash_allowed(command: str) -> bool:
    """Allow only exact deterministic cold-start commands."""
    normalized = command.strip().replace("\\", "/")
    root = ROOT.resolve().as_posix().rstrip("/")
    cwd_prefix = re.compile(
        rf'^cd\s+(?:"{re.escape(root)}"|\'{re.escape(root)}\'|{re.escape(root)})\s*&&\s*',
        flags=re.IGNORECASE,
    )
    normalized = cwd_prefix.sub("", normalized, count=1)
    normalized = re.sub(
        re.escape(root) + r"/", "./", normalized, flags=re.IGNORECASE
    )
    return any(pattern.fullmatch(normalized) for pattern in BOOTSTRAP_BASH_PATTERNS)


def _bootstrap_path_allowed(path: Path, allowed: set[str]) -> bool:
    try:
        relative = path.resolve(strict=False).relative_to(ROOT.resolve())
    except ValueError:
        return False
    return relative.as_posix() in allowed


def is_bootstrap_read_allowed(path: Path) -> bool:
    """Allow the minimum documentation and kernel files needed for cold-start."""
    return _bootstrap_path_allowed(path, BOOTSTRAP_READ_PATHS)


def is_bootstrap_write_allowed(path: Path) -> bool:
    """Allow the Agent to create only the bootstrap request before policy activation."""
    return _bootstrap_path_allowed(path, BOOTSTRAP_WRITE_PATHS)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_event() -> tuple[dict[str, Any] | None, str | None]:
    raw = sys.stdin.read()
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, f"Hook 输入无法解析: {exc}"
    if not isinstance(value, dict):
        return None, "Hook 输入不是 JSON 对象"
    return value, None


def read_policy() -> tuple[dict[str, Any] | None, str | None]:
    try:
        value = json.loads(POLICY.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None, "workbench/runtime-policy.json 不存在"
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"runtime-policy.json 无效: {exc}"
    required = {
        "schema_version",
        "phase_id",
        "role",
        "role_names",
        "allowed_read_paths",
        "allowed_write_paths",
        "allowed_check_ids",
        "max_read_events",
        "protected_paths",
    }
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != 3
        or not required <= set(value)
    ):
        return None, "runtime-policy.json Schema 无效"
    return value, None


def tool_input(event: dict[str, Any]) -> dict[str, Any]:
    value = event.get("tool_input", event)
    return value if isinstance(value, dict) else {}


def role_name(event: dict[str, Any]) -> str | None:
    # 已在真实 CodeAgent 上验证 agent_name 存在。缺失时始终 fail closed。
    value = event.get("agent_name")
    return value if isinstance(value, str) and value.strip() else None


def role_matches(event: dict[str, Any], policy: dict[str, Any]) -> tuple[bool, str]:
    role = role_name(event)
    if role is None:
        return False, "工具事件缺少已验证的 agent_name"
    if role not in set(policy.get("role_names", [])):
        return False, f"agent_name={role!r} 与活动 Role={policy.get('role')!r} 不匹配"
    return True, ""


def append_audit(kind: str, status: str, detail: dict[str, Any]) -> None:
    record = {
        "schema_version": 3,
        "recorded_at": utc_now(),
        "kind": kind,
        "status": status,
        "hook_pid": os.getpid(),
        **detail,
    }
    try:
        AUDIT.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        # Hook 审计写失败不能使一个本来应阻止的操作变成允许；调用方仍按返回码阻止。
        pass


def normalize_event_path(raw: str) -> tuple[Path | None, str | None]:
    if not isinstance(raw, str) or not raw.strip():
        return None, "工具事件缺少路径"
    path = Path(raw.strip())
    candidate = (
        path.resolve(strict=False)
        if path.is_absolute()
        else (ROOT / path).resolve(strict=False)
    )
    try:
        candidate.relative_to(ROOT.resolve())
    except ValueError:
        return None, f"路径越出项目根目录: {raw}"
    return candidate, None


def configured_paths(policy: dict[str, Any], key: str) -> list[Path]:
    result: list[Path] = []
    for raw in policy.get(key, []):
        if isinstance(raw, str) and raw.strip():
            result.append((ROOT / raw.replace("/", os.sep)).resolve(strict=False))
    return result


def within(path: Path, roots: Iterable[Path]) -> bool:
    for root in roots:
        if path == root:
            return True
        try:
            path.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def event_paths(event: dict[str, Any]) -> tuple[list[Path] | None, str | None]:
    data = tool_input(event)
    raw_paths: list[str] = []
    for key in ("file_path", "path"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            raw_paths.append(value)
    edits = data.get("edits")
    if isinstance(edits, list):
        for edit in edits:
            if isinstance(edit, dict):
                value = edit.get("file_path", edit.get("path"))
                if isinstance(value, str) and value.strip():
                    raw_paths.append(value)
    if not raw_paths:
        return None, "工具事件没有可验证的 file_path/path"
    paths: list[Path] = []
    for raw in raw_paths:
        path, error = normalize_event_path(raw)
        if path is None:
            return None, error
        paths.append(path)
    return paths, None


def count_phase_reads(phase_id: str) -> int:
    if not AUDIT.is_file():
        return 0
    count = 0
    try:
        for line in AUDIT.read_text(encoding="utf-8-sig").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (
                event.get("kind") == "pre-read"
                and event.get("status") == "PASS"
                and event.get("phase_id") == phase_id
            ):
                count += 1
    except OSError:
        return 0
    return count


def block(kind: str, reason: str, **detail: Any) -> int:
    append_audit(kind, "BLOCKED", {"reason": reason, **detail})
    print(f"[{kind}] BLOCKED: {reason}", file=sys.stderr)
    return 2
