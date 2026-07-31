from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from kernel_common import KernelError, relative_posix, sha256_file, workspace_root


SEALED_WORDS = {"judge", "hidden", "reference_solution", "reference-solution"}


def looks_sealed(path: Path) -> bool:
    return any(
        marker in part.lower() for part in path.parts for marker in SEALED_WORDS
    )


def discover(root: Path) -> dict:
    layouts = [name for name in (".claude", ".opencode") if (root / name).exists()]
    root_guides = [
        name for name in ("AGENT.md", "AGENTS.md", "CLAUDE.md") if (root / name).is_file()
    ]
    suspicious: list[str] = []
    participant_files: list[dict[str, object]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.parts or "workbench" in path.parts:
            continue
        rel = relative_posix(root, path)
        if looks_sealed(Path(rel)):
            suspicious.append(rel)
            continue
        if rel.startswith(".claude/") or rel in root_guides or rel == "VERSION.json":
            continue
        participant_files.append(
            {"path": rel, "bytes": path.stat().st_size, "sha256": sha256_file(path)}
        )
    issues: list[str] = []
    if len(layouts) != 1:
        issues.append(f"活动工作区必须恰有一个 agent layout，当前={layouts}")
    expected_guide = "CLAUDE.md" if layouts == [".claude"] else "AGENTS.md"
    if root_guides != [expected_guide]:
        issues.append(f"根指令文件必须仅有 {expected_guide}，当前={root_guides}")
    if suspicious:
        issues.append("发现疑似封存/隐藏材料路径；未读取内容")
    return {
        "schema_version": 3,
        "root": str(root),
        "active_layouts": layouts,
        "root_guides": root_guides,
        "participant_files": participant_files,
        "suspicious_paths_not_read": suspicious,
        "issues": issues,
        "ready": not issues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only cold-start inventory.")
    parser.add_argument("--output", default="workbench/artifacts/discovery.json")
    args = parser.parse_args()
    try:
        root = workspace_root()
        result = discover(root)
        output = root / args.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"DISCOVERY_{'READY' if result['ready'] else 'BLOCKED'} output={args.output}")
        return 0 if result["ready"] else 2
    except (KernelError, OSError) as exc:
        print(f"DISCOVERY_ERROR: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
