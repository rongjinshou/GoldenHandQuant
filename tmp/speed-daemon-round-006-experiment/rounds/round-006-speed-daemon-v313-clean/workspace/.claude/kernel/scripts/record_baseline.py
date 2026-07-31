from __future__ import annotations

import argparse
import copy
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from kernel_common import (
    KernelError,
    canonical_json_sha256,
    enumerate_scope_files,
    read_json,
    resolve_inside,
    sha256_file,
    tree_sha256,
    workspace_root,
    write_json_atomic,
)
from validate_artifact import validate


def record_baseline(
    root: Path,
    report_path: str,
    scope_path: str = "workbench/scope-manifest.json",
    output_path: str = "workbench/baseline.json",
) -> dict:
    output = resolve_inside(root, output_path)
    if output.exists():
        existing = read_json(output)
        validate("baseline", existing)
        if existing["status"] == "READY":
            raise KernelError("Baseline 已 READY；初始基线不可覆盖")
    report_file = resolve_inside(root, report_path, must_exist=True)
    report = read_json(report_file)
    validate("verification-report", report)
    if report["level"] != "task":
        raise KernelError("Baseline 必须来自 task 级原始验证报告")
    payload = copy.deepcopy(report)
    stated_integrity = payload.pop("integrity_sha256", None)
    if stated_integrity != canonical_json_sha256(payload):
        raise KernelError("Baseline 来源报告 integrity 失败")
    if report["candidate_drift"]:
        raise KernelError("Baseline 执行期间候选发生漂移")

    scope = read_json(resolve_inside(root, scope_path, must_exist=True))
    validate("scope", scope)
    candidate_files = enumerate_scope_files(root, scope)
    candidate_sha256 = tree_sha256(root, candidate_files)
    if report["candidate_sha256"] != candidate_sha256:
        raise KernelError("Baseline 报告候选哈希与当前初始候选不一致")
    if report.get("candidate_files") != candidate_files:
        raise KernelError("Baseline 报告候选文件集合不一致")

    results: list[dict[str, str]] = []
    for result in report["results"]:
        classification = result.get("classification")
        if classification not in {"PASS", "SUT_FAIL"}:
            raise KernelError(
                f"Baseline 包含不可用证据: {result.get('check_id')}={classification}"
            )
        results.append(
            {
                "check_id": result["check_id"],
                "classification": classification,
            }
        )
    if not results:
        raise KernelError("Baseline 没有检查结果")
    official_command_sha256 = report.get("bindings", {}).get(
        "official_command_sha256"
    )
    if not isinstance(official_command_sha256, str):
        raise KernelError("Baseline 报告缺少官方命令绑定")

    baseline = {
        "schema_version": 3,
        "problem_id": scope["problem_id"],
        "status": "READY",
        "candidate_sha256": candidate_sha256,
        "candidate_files": candidate_files,
        "snapshot_dir": (
            "workbench/candidates/evidence/"
            f"baseline-{candidate_sha256[:12]}-snapshot"
        ),
        "official_command_sha256": official_command_sha256,
        "verification_report": report_file.relative_to(root).as_posix(),
        "verification_report_sha256": sha256_file(report_file),
        "results": results,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    validate("baseline", baseline, gate_ready=True)
    snapshot_dir = resolve_inside(root, baseline["snapshot_dir"])
    if snapshot_dir.exists():
        raise KernelError("Baseline 快照目标已存在，拒绝覆盖")
    snapshot_dir.mkdir(parents=True, exist_ok=False)
    for relative in candidate_files:
        source = resolve_inside(root, relative, must_exist=True)
        destination = snapshot_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    if tree_sha256(snapshot_dir, candidate_files) != candidate_sha256:
        raise KernelError("Baseline 快照复核失败")
    write_json_atomic(output, baseline)
    return baseline


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Bind the initial candidate and task report as the immutable baseline."
    )
    parser.add_argument(
        "--report",
        default="workbench/runs/latest-baseline-verification-report.json",
    )
    parser.add_argument("--scope", default="workbench/scope-manifest.json")
    parser.add_argument("--output", default="workbench/baseline.json")
    args = parser.parse_args()
    try:
        baseline = record_baseline(
            workspace_root(),
            args.report,
            scope_path=args.scope,
            output_path=args.output,
        )
        print(
            "BASELINE_READY "
            f"candidate={baseline['candidate_sha256']} results={len(baseline['results'])}"
        )
        return 0
    except KernelError as exc:
        print(f"BASELINE_BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
