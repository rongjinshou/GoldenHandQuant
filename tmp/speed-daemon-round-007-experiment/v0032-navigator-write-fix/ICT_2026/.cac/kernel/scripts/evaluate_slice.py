from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path

from kernel_common import (
    KernelError,
    enumerate_scope_files,
    normalize_rel,
    path_matches,
    read_json,
    resolve_inside,
    sha256_file,
    tree_sha256,
    workspace_root,
)
from validate_artifact import validate


def _default_behavior_evidence(root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Use recorded Baseline and the latest deterministic check outcomes."""
    baseline_doc = read_json(
        resolve_inside(root, "workbench/baseline.json", must_exist=True)
    )
    baseline = {
        item["check_id"]: item["classification"]
        for item in baseline_doc.get("results", [])
    }
    # Checks not rerun during the Slice retain their Baseline classification;
    # only recorded current outcomes represent behavior changes.
    current: dict[str, str] = dict(baseline)
    checks_path = resolve_inside(root, "workbench/runs/checks.jsonl")
    if checks_path.is_file():
        for raw_line in checks_path.read_text(encoding="utf-8").splitlines():
            if not raw_line.strip():
                continue
            event = json.loads(raw_line)
            if event.get("event") == "check":
                current[event["check_id"]] = event["classification"]
    return baseline, current


def _git_numstat(root: Path) -> list[dict]:
    completed = subprocess.run(
        ["git", "diff", "--numstat", "--no-renames"],
        cwd=root,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode != 0:
        raise KernelError(f"git diff 失败: {completed.stderr.strip()}")
    rows: list[dict] = []
    for line in completed.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3:
            raise KernelError(f"无法解析 git numstat: {line}")
        added, deleted, path = parts
        rows.append(
            {
                "path": normalize_rel(path),
                "additions": None if added == "-" else int(added),
                "deletions": None if deleted == "-" else int(deleted),
                "binary": added == "-" or deleted == "-",
            }
        )
    tracked_paths = {row["path"] for row in rows}
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=root,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if untracked.returncode != 0:
        raise KernelError(f"git ls-files 失败: {untracked.stderr.strip()}")
    for item in untracked.stdout.splitlines():
        if not item.strip():
            continue
        path = normalize_rel(item)
        if path in {"AGENT.md", "AGENTS.md", "VERSION.json"} or path.startswith(
            (".cac/", ".opencode/", "workbench/")
        ):
            continue
        if path in tracked_paths:
            continue
        target = resolve_inside(root, path, must_exist=True)
        data = target.read_bytes()
        binary = b"\x00" in data
        additions = None if binary else len(target.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines())
        rows.append(
            {
                "path": path,
                "additions": additions,
                "deletions": None if binary else 0,
                "binary": binary,
            }
        )
    return sorted(rows, key=lambda row: row["path"])


def _snapshot_numstat(
    root: Path,
    snapshot_dir: Path,
    predecessor_files: list[str],
    current_files: list[str],
) -> list[dict]:
    rows: list[dict] = []
    for relative in sorted(set(predecessor_files) | set(current_files)):
        rel = normalize_rel(relative)
        old_path = resolve_inside(snapshot_dir, rel)
        new_path = resolve_inside(root, rel)
        old_data = old_path.read_bytes() if old_path.is_file() else b""
        new_data = new_path.read_bytes() if new_path.is_file() else b""
        if old_data == new_data:
            continue
        binary = b"\x00" in old_data or b"\x00" in new_data
        additions: int | None
        deletions: int | None
        if binary:
            additions = None
            deletions = None
        else:
            old_lines = old_data.decode("utf-8", errors="replace").splitlines()
            new_lines = new_data.decode("utf-8", errors="replace").splitlines()
            additions = 0
            deletions = 0
            for tag, old_start, old_end, new_start, new_end in (
                difflib.SequenceMatcher(
                    a=old_lines, b=new_lines, autojunk=False
                ).get_opcodes()
            ):
                if tag in {"replace", "delete"}:
                    deletions += old_end - old_start
                if tag in {"replace", "insert"}:
                    additions += new_end - new_start
        rows.append(
            {
                "path": rel,
                "additions": additions,
                "deletions": deletions,
                "binary": binary,
            }
        )
    return rows


def _predecessor_snapshot(
    root: Path,
    slice_doc: dict,
    *,
    baseline_path: str,
    context_path: str,
) -> tuple[Path, list[str]]:
    baseline = read_json(resolve_inside(root, baseline_path, must_exist=True))
    context = read_json(resolve_inside(root, context_path, must_exist=True))
    validate("baseline", baseline, gate_ready=True)
    validate("context-pack", context)
    predecessor = baseline
    predecessor_ref = context["predecessor_green_point"]
    if predecessor_ref is not None:
        green_path = resolve_inside(
            root, predecessor_ref["path"], must_exist=True
        )
        if sha256_file(green_path) != predecessor_ref["sha256"]:
            raise KernelError("Predecessor Last Green 哈希已变化")
        predecessor = read_json(green_path)
        validate("green-point", predecessor)
        if predecessor["candidate_sha256"] != predecessor_ref["candidate_sha256"]:
            raise KernelError("Predecessor Last Green 候选绑定不一致")
    if (
        predecessor["candidate_sha256"]
        != slice_doc["predecessor_candidate_sha256"]
    ):
        raise KernelError("Slice predecessor 与快照候选不一致")
    snapshot = resolve_inside(
        root, predecessor["snapshot_dir"], must_exist=True
    )
    if (
        tree_sha256(snapshot, predecessor["candidate_files"])
        != predecessor["candidate_sha256"]
    ):
        raise KernelError("Predecessor 源码快照已变化")
    return snapshot, predecessor["candidate_files"]


def evaluate(
    slice_doc: dict,
    changes: list[dict],
    behavior_baseline: dict | None,
    behavior_current: dict | None,
) -> dict:
    validate("slice", slice_doc)
    issues: list[str] = []
    budget = slice_doc["diff_budget"]
    allowed_paths = slice_doc["allowed_write_paths"]
    for row in changes:
        if not path_matches(row["path"], allowed_paths, []):
            issues.append(f"unauthorized file: {row['path']}")
        if row.get("binary"):
            issues.append(f"binary/full rewrite not allowed: {row['path']}")
    additions = sum(row["additions"] or 0 for row in changes)
    deletions = sum(row["deletions"] or 0 for row in changes)
    if len(changes) > budget["max_files_changed"]:
        issues.append(f"files {len(changes)} > {budget['max_files_changed']}")
    if additions > budget["max_additions"]:
        issues.append(f"additions {additions} > {budget['max_additions']}")
    if deletions > budget["max_deletions"]:
        issues.append(f"deletions {deletions} > {budget['max_deletions']}")

    delta = slice_doc["behavior_delta"]
    behavior_changed: list[str] = []
    if delta["mode"] != "disabled":
        if behavior_baseline is None or behavior_current is None:
            if delta["mode"] == "required":
                issues.append("required behavior baseline/current missing")
        else:
            keys = sorted(set(behavior_baseline) | set(behavior_current))
            behavior_changed = [
                key for key in keys if behavior_baseline.get(key) != behavior_current.get(key)
            ]
            unauthorized = sorted(
                set(behavior_changed) - set(delta["allowed_change_check_ids"])
            )
            if unauthorized:
                issues.append("unauthorized behavior delta: " + ", ".join(unauthorized))
    return {
        "schema_version": 3,
        "classification": "PASS" if not issues else "SCOPE_FAIL",
        "issues": issues,
        "changed_files": changes,
        "totals": {
            "files": len(changes),
            "additions": additions,
            "deletions": deletions,
        },
        "behavior_changed_check_ids": behavior_changed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate file and behavior delta for a Slice.")
    parser.add_argument("--slice", default="workbench/active/slice.json")
    parser.add_argument("--changes-json")
    parser.add_argument("--behavior-baseline")
    parser.add_argument("--behavior-current")
    parser.add_argument("--scope", default="workbench/scope-manifest.json")
    parser.add_argument("--baseline", default="workbench/baseline.json")
    parser.add_argument("--context", default="workbench/active/context-pack.json")
    parser.add_argument("--output", default="workbench/artifacts/slice-evaluation.json")
    args = parser.parse_args()
    try:
        root = workspace_root()
        slice_path = resolve_inside(root, args.slice, must_exist=True)
        slice_doc = read_json(slice_path)
        scope = read_json(resolve_inside(root, args.scope, must_exist=True))
        current_files = enumerate_scope_files(root, scope)
        changes = (
            read_json(resolve_inside(root, args.changes_json, must_exist=True))
            if args.changes_json
            else None
        )
        if changes is None:
            snapshot, predecessor_files = _predecessor_snapshot(
                root,
                slice_doc,
                baseline_path=args.baseline,
                context_path=args.context,
            )
            changes = _snapshot_numstat(
                root, snapshot, predecessor_files, current_files
            )
        baseline = (
            read_json(resolve_inside(root, args.behavior_baseline, must_exist=True))
            if args.behavior_baseline
            else None
        )
        current = (
            read_json(resolve_inside(root, args.behavior_current, must_exist=True))
            if args.behavior_current
            else None
        )
        if baseline is None and current is None:
            baseline, current = _default_behavior_evidence(root)
        result = evaluate(slice_doc, changes, baseline, current)
        candidate_sha256 = tree_sha256(root, current_files)
        result.update(
            {
                "slice_id": slice_doc["slice_id"],
                "slice_sha256": sha256_file(slice_path),
                "candidate_sha256": candidate_sha256,
                "predecessor_candidate_sha256": slice_doc[
                    "predecessor_candidate_sha256"
                ],
            }
        )
        validate("slice-evaluation", result)
        output = resolve_inside(root, args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"SLICE_{result['classification']} output={args.output}")
        return 0 if result["classification"] == "PASS" else 2
    except (KernelError, ValueError) as exc:
        print(f"SLICE_ERROR: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
