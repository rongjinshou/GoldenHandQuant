from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from kernel_common import KernelError, canonical_json_sha256, relative_posix, sha256_file, workspace_root


MANIFEST_PATH = ".claude/kernel/toolkit-manifest.json"
EXCLUDED_PARTS = {"__pycache__", ".pytest_cache"}


def build(root: Path) -> dict:
    layout_dirs = [
        path
        for path in root.iterdir()
        if path.is_dir() and path.name in {".claude", ".opencode"}
    ]
    if len(layout_dirs) != 1:
        raise KernelError(
            f"工具包必须恰有一个活动 layout，当前={[path.name for path in layout_dirs]}"
        )
    layout = layout_dirs[0]
    files: list[dict[str, str]] = []
    for path in sorted(layout.rglob("*")):
        if not path.is_file() or any(part in EXCLUDED_PARTS for part in path.parts):
            continue
        rel = relative_posix(root, path)
        if rel == MANIFEST_PATH or rel.endswith(".pyc"):
            continue
        files.append({"path": rel, "sha256": sha256_file(path)})
    for path in sorted(root.iterdir()):
        if not path.is_file():
            continue
        if (
            path.name == "VERSION.json"
            or path.name == "opencode.json"
            or (path.name.startswith("AGENT") and path.suffix.lower() == ".md")
            or (path.suffix.lower() == ".md" and (root / "workflows").is_dir())
        ):
            files.append({"path": path.name, "sha256": sha256_file(path)})
    workflows = root / "workflows"
    if workflows.is_dir():
        for path in sorted(workflows.rglob("*")):
            if path.is_file():
                files.append(
                    {"path": relative_posix(root, path), "sha256": sha256_file(path)}
                )
    files.sort(key=lambda item: item["path"])
    if not files:
        raise KernelError("工具包没有可绑定文件")
    return {
        "schema_version": 3,
        "algorithm": "sha256(canonical-json(files))",
        "files": files,
        "toolkit_sha256": canonical_json_sha256(files),
    }


def verify(root: Path, manifest: dict) -> None:
    expected = build(root)
    if manifest != expected:
        raise KernelError(
            f"工具包完整性失败: expected={expected['toolkit_sha256']} "
            f"actual={manifest.get('toolkit_sha256')}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or verify V3 toolkit manifest.")
    parser.add_argument("action", choices=["build", "verify"])
    args = parser.parse_args()
    try:
        root = workspace_root()
        output = root / MANIFEST_PATH
        if args.action == "build":
            value = build(root)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"TOOLKIT_MANIFEST_BUILT sha256={value['toolkit_sha256']}")
        else:
            if not output.is_file():
                raise KernelError(f"工具包清单不存在: {MANIFEST_PATH}")
            verify(root, json.loads(output.read_text(encoding="utf-8-sig")))
            print("TOOLKIT_MANIFEST_VALID")
        return 0
    except (KernelError, json.JSONDecodeError) as exc:
        print(f"TOOLKIT_MANIFEST_INVALID: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
