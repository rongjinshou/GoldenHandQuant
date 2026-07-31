from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from kernel_common import (
    KernelError,
    canonical_json_sha256,
    enumerate_scope_files,
    normalize_rel,
    path_matches,
    read_json,
    resolve_inside,
    tree_sha256,
    workspace_root,
    write_json_atomic,
)
from validate_artifact import validate


def _check_request(request: dict) -> None:
    required = {
        "schema_version",
        "problem_id",
        "candidate_files",
        "candidate_roots",
        "protected_paths",
        "derived_test_roots",
        "official_material_paths",
        "official_command",
    }
    if not isinstance(request, dict) or not required <= set(request):
        raise KernelError("bootstrap-request 缺少字段")
    if request["schema_version"] != 3:
        raise KernelError("bootstrap-request.schema_version 必须为 3")
    if request.get("project_mode", "GREENFIELD") not in {
        "GREENFIELD",
        "EXISTING",
        "HYBRID",
    }:
        raise KernelError("bootstrap-request.project_mode 无效")
    if not isinstance(request["problem_id"], str) or not request["problem_id"]:
        raise KernelError("problem_id 无效")
    for field in (
        "candidate_files",
        "candidate_roots",
        "protected_paths",
        "derived_test_roots",
        "official_material_paths",
    ):
        if not isinstance(request[field], list):
            raise KernelError(f"{field} 必须是数组")
        for item in request[field]:
            rel = normalize_rel(item)
            if any(
                marker in part.lower()
                for part in Path(rel).parts
                for marker in (
                    "judge",
                    "hidden",
                    "reference_solution",
                    "reference-solution",
                )
            ):
                raise KernelError(f"请求引用了禁止材料路径: {rel}")
    official = request["official_command"]
    if (
        not isinstance(official, dict)
        or not {"check_id", "argv", "cwd"} <= set(official)
        or not isinstance(official["argv"], list)
        or not official["argv"]
    ):
        raise KernelError("official_command 无效")
    normalize_rel(official["cwd"])


def bootstrap(root: Path, request: dict) -> dict:
    _check_request(request)
    scope = {
        "schema_version": 3,
        "problem_id": request["problem_id"],
        "candidate_files": request["candidate_files"],
        "candidate_roots": request["candidate_roots"],
        "protected_paths": sorted(
            set(
                request["protected_paths"]
                + request["official_material_paths"]
                + ["CLAUDE.md", ".claude", "workbench/runs", "workbench/candidates"]
            )
        ),
        "derived_test_roots": request["derived_test_roots"],
        "official_material_paths": request["official_material_paths"],
    }
    validate("scope", scope)
    for candidate in scope["candidate_files"]:
        resolve_inside(root, candidate)
    for candidate_root in scope["candidate_roots"]:
        resolve_inside(root, candidate_root)
    for protected in scope["protected_paths"]:
        if path_matches(protected, scope["candidate_files"], scope["candidate_roots"]):
            raise KernelError(f"candidate 与 protected 范围相交: {protected}")

    official = request["official_command"]
    environment_id = "environment-python"
    capabilities = {
        "schema_version": 3,
        "problem_id": request["problem_id"],
        "commands": {
            environment_id: {
                "argv": ["python", "--version"],
                "cwd": ".",
                "kind": "environment",
            },
            official["check_id"]: {
                "argv": official["argv"],
                "cwd": official["cwd"],
                "kind": "official",
            },
        },
        "candidate_paths": sorted(
            set(request["candidate_files"] + request["candidate_roots"])
        ),
        "unknowns": ["尚未注册 focused/derived/audit 检查"],
    }
    validate("capabilities", capabilities)
    contract = {
        "schema_version": 3,
        "problem_id": request["problem_id"],
        "requirements": [
            {
                "id": "R-001",
                "evidence_kind": "UNKNOWN",
                "source": "bootstrap placeholder; Navigator 必须替换为公开证据",
                "behavior": "待从公开规格提取第一个可执行行为",
                "blocking": True,
                "preconditions": [],
                "postconditions": [],
                "side_effects": [],
                "boundaries": [],
                "coverage": {
                    "official_check_ids": [official["check_id"]],
                    "derived_check_ids": [],
                },
            }
        ],
        "conflicts": [],
        "unknowns": [
            {
                "id": "U-BOOTSTRAP",
                "question": "公开规格是否已完整转化为 Requirement IDs？",
                "blocking": True,
                "status": "OPEN",
                "resolution_evidence": [],
            }
        ],
    }
    validate("contract", contract)
    candidate_files = enumerate_scope_files(root, scope)
    candidate_sha256 = tree_sha256(root, candidate_files)
    baseline = {
        "schema_version": 3,
        "problem_id": request["problem_id"],
        "status": "PENDING",
        "candidate_sha256": candidate_sha256,
        "candidate_files": candidate_files,
        "snapshot_dir": "workbench/candidates/PENDING-baseline-snapshot",
        "official_command_sha256": canonical_json_sha256(
            {
                "check_id": official["check_id"],
                "argv": official["argv"],
            }
        ),
        "verification_report": "workbench/runs/PENDING.json",
        "verification_report_sha256": "0" * 64,
        "results": [],
        "recorded_at": None,
    }
    validate("baseline", baseline)
    problem_model = {
        "schema_version": 3,
        "problem_id": request["problem_id"],
        "project_mode": request.get("project_mode", "GREENFIELD"),
        "status": "DRAFT",
        "scope_sha256": "0" * 64,
        "baseline_sha256": "0" * 64,
        "contract_sha256": "0" * 64,
        "modules": [],
        "dependencies": [],
        "interfaces": [],
        "state_machines": [],
        "transaction_boundaries": [],
        "event_chains": [],
        "business_chains": [],
        "architecture": {
            "strategy": "PENDING",
            "rationale": (
                "Navigator 必须依据公开需求、运行边界和风险生成目录与依赖蓝图"
            ),
            "directory_plan": [],
            "dependency_rules": [],
            "composition_roots": [],
            "build_order": [],
            "decisions": [],
        },
        "public_coverage": [],
        "risks": [],
        "unknowns": [
            {
                "id": "PM-U-BOOTSTRAP",
                "question": "Problem Model 是否覆盖公开模块与端到端业务链？",
                "blocking": True,
                "status": "OPEN",
                "evidence": [],
            }
        ],
    }
    validate("problem-model", problem_model)
    slice_backlog = {
        "schema_version": 3,
        "problem_id": request["problem_id"],
        "status": "DRAFT",
        "contract_sha256": "0" * 64,
        "baseline_sha256": "0" * 64,
        "problem_model_sha256": "0" * 64,
        "items": [],
        "unknowns": [
            {
                "id": "BACKLOG-U-BOOTSTRAP",
                "question": "是否已按公开得分价值建立 Slice Backlog？",
                "blocking": True,
                "status": "OPEN",
                "evidence": [],
            }
        ],
    }
    validate("slice-backlog", slice_backlog)
    config = {
        "schema_version": 3,
        "checks": {
            environment_id: {
                "kind": "environment",
                "argv": ["python", "--version"],
                "cwd": ".",
                "timeout_seconds": 30,
                "repetitions": 1,
                "protocol": "exit-code",
                "requirement_ids": [],
            },
            official["check_id"]: {
                "kind": "official",
                "argv": official["argv"],
                "cwd": official["cwd"],
                "timeout_seconds": request.get("official_timeout_seconds", 300),
                "repetitions": 1,
                "protocol": "exit-code",
                "requirement_ids": ["R-001"],
            },
        },
    }
    manifest = {
        "schema_version": 3,
        "problem_id": request["problem_id"],
        "files": {
            "scope": "workbench/scope-manifest.json",
            "contract": "workbench/contract.json",
            "capabilities": "workbench/capabilities.json",
            "baseline": "workbench/baseline.json",
            "problem_model": "workbench/problem-model.json",
            "slice_backlog": "workbench/slice-backlog.json",
            "active_context": "workbench/active/context-pack.json",
            "active_slice": "workbench/active/slice.json",
            "slice_evaluation": "workbench/artifacts/slice-evaluation.json",
            "findings_dir": "workbench/findings",
            "toolkit_manifest": ".claude/kernel/toolkit-manifest.json",
        },
        "levels": {
            "focused": [environment_id],
            "task": [environment_id, official["check_id"]],
            "candidate": [environment_id, official["check_id"]],
        },
        "official_public": {
            "check_id": official["check_id"],
            "argv": official["argv"],
        },
        "fresh_process_repetitions": 2,
        "sensitivity_required_for": [],
    }
    outputs = {
        "scope": root / "workbench" / "scope-manifest.json",
        "capabilities": root / "workbench" / "capabilities.json",
        "contract": root / "workbench" / "contract.json",
        "baseline": root / "workbench" / "baseline.json",
        "problem_model": root / "workbench" / "problem-model.json",
        "slice_backlog": root / "workbench" / "slice-backlog.json",
        "config": root / "workbench" / "harness" / "config.json",
        "manifest": root / "workbench" / "harness" / "manifest.json",
    }
    for name, value in (
        ("scope", scope),
        ("capabilities", capabilities),
        ("contract", contract),
        ("baseline", baseline),
        ("problem_model", problem_model),
        ("slice_backlog", slice_backlog),
        ("config", config),
        ("manifest", manifest),
    ):
        write_json_atomic(outputs[name], value)
    for folder in (
        root / "workbench" / "active",
        root / "workbench" / "artifacts",
        root / "workbench" / "findings",
        root / "workbench" / "runs",
        root / "workbench" / "derived-tests",
    ):
        folder.mkdir(parents=True, exist_ok=True)
    navigation_policy = {
        "schema_version": 3,
        "phase_id": "BOOTSTRAP-NAVIGATION",
        "role": "navigator",
        "role_names": ["navigator", "导航员"],
        "slice_sha256": canonical_json_sha256(request),
        "allowed_read_paths": sorted(
            set(
                [
                    "CLAUDE.md",
                    "VERSION.json",
                    ".claude/agents/navigator.md",
                    ".claude/skills/change-contract/SKILL.md",
                    ".claude/skills/implement-feature-slice/SKILL.md",
                    "workbench/bootstrap-request.json",
                    "workbench/contract.json",
                    "workbench/scope-manifest.json",
                    "workbench/capabilities.json",
                    "workbench/baseline.json",
                    "workbench/problem-model.json",
                    "workbench/slice-backlog.json",
                ]
                + request["candidate_files"]
                + request["candidate_roots"]
                + request["official_material_paths"]
            )
        ),
        "allowed_write_paths": [
            "workbench/contract.json",
            "workbench/scope-manifest.json",
            "workbench/capabilities.json",
            "workbench/problem-model.json",
            "workbench/slice-backlog.json",
            "workbench/active",
            "workbench/harness",
        ],
        "allowed_check_ids": [environment_id, official["check_id"]],
        "max_read_events": request.get("navigation_max_read_events", 80),
        "protected_paths": sorted(
            set(
                [
                    "CLAUDE.md",
                    "VERSION.json",
                    ".claude",
                    "workbench/runtime-policy.json",
                    "workbench/baseline.json",
                    "workbench/runs",
                    "workbench/candidates",
                    "workbench/submit",
                ]
                + request["protected_paths"]
                + request["official_material_paths"]
            )
        ),
    }
    validate("runtime-policy", navigation_policy)
    write_json_atomic(root / "workbench" / "runtime-policy.json", navigation_policy)
    return {
        "problem_id": request["problem_id"],
        "outputs": {k: str(v) for k, v in outputs.items()},
        "active_phase": navigation_policy["phase_id"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a fail-closed V3 workbench.")
    parser.add_argument("--request", default="workbench/bootstrap-request.json")
    args = parser.parse_args()
    try:
        root = workspace_root()
        request = read_json(resolve_inside(root, args.request, must_exist=True))
        result = bootstrap(root, request)
        print(f"BOOTSTRAP_READY problem_id={result['problem_id']}")
        print("CONTRACT_BLOCKED: Navigator 必须消除 U-BOOTSTRAP 后才能运行 candidate Gate")
        return 0
    except KernelError as exc:
        print(f"BOOTSTRAP_BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
