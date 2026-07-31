from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPTS = SCRIPT_DIR.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from build_toolkit_manifest import verify as verify_toolkit_manifest
from kernel_common import (
    KernelError,
    canonical_json_sha256,
    enumerate_scope_files,
    normalize_rel,
    path_matches,
    read_json,
    resolve_inside,
    sha256_file,
    tree_sha256,
    workspace_root,
    write_json_atomic,
)
from validate_artifact import blocking_contract_issues, validate


VALID_KINDS = {"environment", "official", "focused", "derived", "audit"}
VALID_PROTOCOLS = {"exit-code", "json"}
VALID_CLASSIFICATIONS = {
    "PASS",
    "SUT_FAIL",
    "TEST_ERROR",
    "INFRA_ERROR",
    "SCOPE_FAIL",
    "UNKNOWN",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_config(config: dict[str, Any]) -> None:
    if config.get("schema_version") != 3:
        raise KernelError("Harness config schema_version 必须为 3")
    checks = config.get("checks")
    if not isinstance(checks, dict) or not checks:
        raise KernelError("Harness config.checks 必须是非空对象")
    for check_id, check in checks.items():
        if not isinstance(check_id, str) or not check_id:
            raise KernelError("check-id 无效")
        required = {
            "kind",
            "argv",
            "cwd",
            "timeout_seconds",
            "repetitions",
            "protocol",
            "requirement_ids",
        }
        if not isinstance(check, dict) or not required <= set(check):
            raise KernelError(f"check {check_id} 缺少字段")
        if check["kind"] not in VALID_KINDS:
            raise KernelError(f"check {check_id} kind 无效")
        if (
            not isinstance(check["argv"], list)
            or not check["argv"]
            or not all(isinstance(item, str) and item for item in check["argv"])
        ):
            raise KernelError(f"check {check_id} argv 无效")
        if (
            not isinstance(check["timeout_seconds"], int)
            or check["timeout_seconds"] < 1
            or check["timeout_seconds"] > 3600
        ):
            raise KernelError(f"check {check_id} timeout_seconds 无效")
        if not isinstance(check["repetitions"], int) or check["repetitions"] < 1:
            raise KernelError(f"check {check_id} repetitions 无效")
        if check["protocol"] not in VALID_PROTOCOLS:
            raise KernelError(f"check {check_id} protocol 无效")
        if check["protocol"] == "json" and not check.get("result_file"):
            raise KernelError(f"check {check_id} JSON 协议缺少 result_file")
        if check.get("require_sensitivity") is True:
            sensitivity = check.get("sensitivity")
            if not isinstance(sensitivity, dict) or not {
                "negative_control_argv",
                "cwd",
                "timeout_seconds",
                "expected_exit",
            } <= set(sensitivity):
                raise KernelError(f"check {check_id} 缺少外部负对照定义")
            if (
                not isinstance(sensitivity["negative_control_argv"], list)
                or not sensitivity["negative_control_argv"]
                or not all(
                    isinstance(item, str) and item
                    for item in sensitivity["negative_control_argv"]
                )
            ):
                raise KernelError(f"check {check_id} negative_control_argv 无效")
            if sensitivity["expected_exit"] != "nonzero":
                raise KernelError(f"check {check_id} 负对照必须期望 nonzero")
            if (
                not isinstance(sensitivity["timeout_seconds"], int)
                or sensitivity["timeout_seconds"] < 1
                or sensitivity["timeout_seconds"] > 3600
            ):
                raise KernelError(f"check {check_id} sensitivity timeout 无效")


def validate_manifest(manifest: dict[str, Any], config: dict[str, Any]) -> None:
    required = {
        "schema_version",
        "problem_id",
        "files",
        "levels",
        "official_public",
        "fresh_process_repetitions",
        "sensitivity_required_for",
    }
    if not isinstance(manifest, dict) or not required <= set(manifest):
        raise KernelError("Harness manifest 缺少字段")
    if manifest["schema_version"] != 3:
        raise KernelError("Harness manifest schema_version 必须为 3")
    if not isinstance(manifest["problem_id"], str) or not manifest["problem_id"]:
        raise KernelError("Harness manifest.problem_id 无效")
    for level in ("focused", "task", "candidate"):
        ids = manifest["levels"].get(level)
        if not isinstance(ids, list) or not ids:
            raise KernelError(f"manifest.levels.{level} 必须是非空数组")
        missing = sorted(set(ids) - set(config["checks"]))
        if missing:
            raise KernelError(f"manifest.levels.{level} 引用未注册检查: {missing}")
    repetitions = manifest["fresh_process_repetitions"]
    if not isinstance(repetitions, int) or repetitions < 2:
        raise KernelError("candidate fresh_process_repetitions 必须至少为 2")
    official = manifest["official_public"]
    if not isinstance(official, dict) or not {"check_id", "argv"} <= set(official):
        raise KernelError("official_public 无效")
    check = config["checks"].get(official["check_id"])
    if check is None or check["kind"] != "official":
        raise KernelError("official_public.check_id 不是已注册 official 检查")
    if check["argv"] != official["argv"]:
        raise KernelError("官方命令与 Manifest 固定 argv 不一致")
    sensitivity = manifest["sensitivity_required_for"]
    if not isinstance(sensitivity, list):
        raise KernelError("sensitivity_required_for 必须是数组")
    for check_id in sensitivity:
        check = config["checks"].get(check_id)
        if check is None or check["kind"] != "derived":
            raise KernelError(f"敏感性检查不是已注册 derived check: {check_id}")
        if check["protocol"] != "json" or check.get("require_sensitivity") is not True:
            raise KernelError(f"敏感性检查必须使用 JSON 协议并显式启用: {check_id}")


def load_inputs(
    root: Path,
    config_path: str,
    manifest_path: str,
    *,
    gate_ready: bool,
    require_active: bool = False,
    require_evaluation: bool = False,
) -> dict[str, Any]:
    paths = {
        "config": resolve_inside(root, config_path, must_exist=True),
        "manifest": resolve_inside(root, manifest_path, must_exist=True),
    }
    config = read_json(paths["config"])
    manifest = read_json(paths["manifest"])
    validate_config(config)
    validate_manifest(manifest, config)
    files = manifest["files"]
    for required in (
        "scope",
        "contract",
        "capabilities",
        "baseline",
        "problem_model",
        "slice_backlog",
        "findings_dir",
        "toolkit_manifest",
    ):
        if required not in files:
            raise KernelError(f"manifest.files 缺少 {required}")
    paths.update(
        {
            "scope": resolve_inside(root, files["scope"], must_exist=True),
            "contract": resolve_inside(root, files["contract"], must_exist=True),
            "capabilities": resolve_inside(root, files["capabilities"], must_exist=True),
            "baseline": resolve_inside(root, files["baseline"], must_exist=True),
            "problem_model": resolve_inside(
                root, files["problem_model"], must_exist=True
            ),
            "slice_backlog": resolve_inside(
                root, files["slice_backlog"], must_exist=True
            ),
            "findings": resolve_inside(root, files["findings_dir"]),
            "toolkit_manifest": resolve_inside(
                root, files["toolkit_manifest"], must_exist=True
            ),
        }
    )
    scope = read_json(paths["scope"])
    contract = read_json(paths["contract"])
    capabilities = read_json(paths["capabilities"])
    baseline = read_json(paths["baseline"])
    problem_model = read_json(paths["problem_model"])
    slice_backlog = read_json(paths["slice_backlog"])
    toolkit_manifest = read_json(paths["toolkit_manifest"])
    validate("scope", scope)
    validate("contract", contract, gate_ready=gate_ready)
    validate("capabilities", capabilities)
    validate("baseline", baseline, gate_ready=gate_ready)
    validate("problem-model", problem_model, gate_ready=gate_ready)
    validate("slice-backlog", slice_backlog, gate_ready=gate_ready)
    verify_toolkit_manifest(root, toolkit_manifest)
    if len(
        {
            manifest["problem_id"],
            scope["problem_id"],
            contract["problem_id"],
            capabilities["problem_id"],
            baseline["problem_id"],
            problem_model["problem_id"],
            slice_backlog["problem_id"],
        }
    ) != 1:
        raise KernelError("problem_id 在 Harness 与治理产物间不一致")
    official_id = manifest["official_public"]["check_id"]
    cap_official = capabilities["commands"].get(official_id)
    if cap_official is None or cap_official["argv"] != manifest["official_public"]["argv"]:
        raise KernelError("Capabilities 中的官方命令与 Harness Manifest 不一致")
    if (
        baseline["status"] == "READY"
        and baseline["official_command_sha256"]
        != canonical_json_sha256(manifest["official_public"])
    ):
        raise KernelError("Baseline 的官方命令绑定与 Harness Manifest 不一致")
    candidate_files = enumerate_scope_files(root, scope)
    candidate_sha = tree_sha256(root, candidate_files)
    baseline_sha = sha256_file(paths["baseline"])
    problem_model_sha = sha256_file(paths["problem_model"])
    contract_sha = sha256_file(paths["contract"])
    if problem_model["status"] == "READY":
        if problem_model["scope_sha256"] != sha256_file(paths["scope"]):
            raise KernelError("Problem Model 未绑定当前 Scope")
        if problem_model["baseline_sha256"] != baseline_sha:
            raise KernelError("Problem Model 未绑定当前 Baseline")
        if problem_model["contract_sha256"] != contract_sha:
            raise KernelError("Problem Model 未绑定当前 Contract")
    if slice_backlog["status"] == "READY":
        if slice_backlog["contract_sha256"] != contract_sha:
            raise KernelError("Slice Backlog 未绑定当前 Contract")
        if slice_backlog["baseline_sha256"] != baseline_sha:
            raise KernelError("Slice Backlog 未绑定当前 Baseline")
        if slice_backlog["problem_model_sha256"] != problem_model_sha:
            raise KernelError("Slice Backlog 未绑定当前 Problem Model")
        requirement_ids = {item["id"] for item in contract["requirements"]}
        module_ids = {item["id"] for item in problem_model["modules"]}
        chain_ids = {item["id"] for item in problem_model["business_chains"]}
        risk_ids = {item["id"] for item in problem_model["risks"]}
        for chain in problem_model["business_chains"]:
            if set(chain["requirement_ids"]) - requirement_ids:
                raise KernelError(f"Problem Model 业务链 {chain['id']} 引用未知需求")
        for entry in problem_model["architecture"]["directory_plan"]:
            if set(entry["requirement_ids"]) - requirement_ids:
                raise KernelError(
                    f"Problem Model 目录计划 {entry['id']} 引用未知需求"
                )
        for decision in problem_model["architecture"]["decisions"]:
            if set(decision["requirement_ids"]) - requirement_ids:
                raise KernelError(
                    f"Problem Model 架构决策 {decision['id']} 引用未知需求"
                )
        for item in slice_backlog["items"]:
            if (
                set(item["requirement_ids"]) - requirement_ids
                or set(item["module_ids"]) - module_ids
                or set(item["business_chain_ids"]) - chain_ids
                or set(item["risk_ids"]) - risk_ids
            ):
                raise KernelError(f"Slice Backlog Item {item['id']} 存在未知引用")
    if gate_ready:
        baseline_snapshot = resolve_inside(
            root, baseline["snapshot_dir"], must_exist=True
        )
        if (
            tree_sha256(baseline_snapshot, baseline["candidate_files"])
            != baseline["candidate_sha256"]
        ):
            raise KernelError("Baseline 源码快照已变化")
        baseline_report = resolve_inside(
            root, baseline["verification_report"], must_exist=True
        )
        if sha256_file(baseline_report) != baseline["verification_report_sha256"]:
            raise KernelError("Baseline verification report 哈希已变化")
        baseline_report_doc = read_json(baseline_report)
        validate("verification-report", baseline_report_doc)
        baseline_payload = copy.deepcopy(baseline_report_doc)
        baseline_integrity = baseline_payload.pop("integrity_sha256", None)
        if baseline_integrity != canonical_json_sha256(baseline_payload):
            raise KernelError("Baseline verification report integrity 失败")
        expected_baseline_results = [
            {
                "check_id": item.get("check_id"),
                "classification": item.get("classification"),
            }
            for item in baseline_report_doc["results"]
        ]
        if (
            baseline_report_doc["level"] != "task"
            or baseline_report_doc["candidate_sha256"]
            != baseline["candidate_sha256"]
            or baseline_report_doc.get("candidate_files")
            != baseline["candidate_files"]
            or baseline_report_doc.get("candidate_drift") is not False
            or baseline_report_doc.get("submittable") is not False
            or baseline_report_doc.get("bindings", {}).get(
                "official_command_sha256"
            )
            != baseline["official_command_sha256"]
            or expected_baseline_results != baseline["results"]
        ):
            raise KernelError("Baseline 与来源 task report 的绑定不一致")

    result = {
        "paths": paths,
        "config": config,
        "manifest": manifest,
        "scope": scope,
        "contract": contract,
        "capabilities": capabilities,
        "baseline": baseline,
        "problem_model": problem_model,
        "slice_backlog": slice_backlog,
        "toolkit_manifest": toolkit_manifest,
        "candidate_files": candidate_files,
        "candidate_sha256": candidate_sha,
    }
    if require_active or require_evaluation:
        for required in ("active_context", "active_slice"):
            if required not in files:
                raise KernelError(f"manifest.files 缺少 {required}")
        paths["active_context"] = resolve_inside(
            root, files["active_context"], must_exist=True
        )
        paths["active_slice"] = resolve_inside(
            root, files["active_slice"], must_exist=True
        )
        context = read_json(paths["active_context"])
        slice_doc = read_json(paths["active_slice"])
        validate("context-pack", context)
        validate("slice", slice_doc)
        expected_hashes = {
            "contract_sha256": contract_sha,
            "baseline_sha256": baseline_sha,
            "problem_model_sha256": problem_model_sha,
            "slice_backlog_sha256": sha256_file(paths["slice_backlog"]),
        }
        for field, expected in expected_hashes.items():
            if context[field] != expected or slice_doc[field] != expected:
                raise KernelError(f"Active Context/Slice 的 {field} 已失配")
        if slice_doc["context_pack"] != files["active_context"]:
            raise KernelError("Active Slice 未指向 Manifest 中的 Context Pack")
        if slice_doc["context_pack_sha256"] != sha256_file(paths["active_context"]):
            raise KernelError("Active Slice 的 Context Pack 哈希已变化")
        if context["backlog_item_id"] != slice_doc["backlog_item_id"]:
            raise KernelError("Active Context/Slice 的 Backlog Item 不一致")
        backlog_items = {item["id"]: item for item in slice_backlog["items"]}
        backlog_item = backlog_items.get(slice_doc["backlog_item_id"])
        if backlog_item is None or backlog_item["status"] not in {"READY", "ACTIVE"}:
            raise KernelError("Active Slice 引用了不可执行的 Backlog Item")
        unmet = [
            dependency
            for dependency in backlog_item["depends_on"]
            if backlog_items[dependency]["status"] != "DONE"
        ]
        if unmet:
            raise KernelError(f"Active Slice 的 Backlog 前置未完成: {unmet}")
        if set(slice_doc["module_ids"]) - {
            item["id"] for item in problem_model["modules"]
        }:
            raise KernelError("Active Slice 引用了未知模块")
        if set(slice_doc["business_chain_ids"]) - {
            item["id"] for item in problem_model["business_chains"]
        }:
            raise KernelError("Active Slice 引用了未知业务链")
        if set(context["module_ids"]) != set(slice_doc["module_ids"]):
            raise KernelError("Active Context/Slice 模块集合不一致")
        if set(context["business_chain_ids"]) != set(
            slice_doc["business_chain_ids"]
        ):
            raise KernelError("Active Context/Slice 业务链集合不一致")
        if set(context["requirement_ids"]) != set(slice_doc["requirement_ids"]):
            raise KernelError("Active Context/Slice Requirement 集合不一致")
        model_reference_fields = {
            "interface_ids": "interfaces",
            "state_machine_ids": "state_machines",
            "transaction_boundary_ids": "transaction_boundaries",
            "event_chain_ids": "event_chains",
            "risk_ids": "risks",
        }
        for context_field, model_field in model_reference_fields.items():
            known_ids = {item["id"] for item in problem_model[model_field]}
            if set(context[context_field]) - known_ids:
                raise KernelError(f"Active Context 的 {context_field} 引用未知 ID")
        selected_chains = {
            item["id"]: item for item in problem_model["business_chains"]
        }
        active_chains = [
            selected_chains[item] for item in slice_doc["business_chain_ids"]
        ]
        if set(slice_doc["requirement_ids"]) - {
            req for chain in active_chains for req in chain["requirement_ids"]
        }:
            raise KernelError("Active Slice Requirement 未被业务链覆盖")
        if set(slice_doc["module_ids"]) - {
            module for chain in active_chains for module in chain["module_ids"]
        }:
            raise KernelError("Active Slice 模块未被业务链覆盖")
        if set(slice_doc["focused_check_ids"]) - set(
            backlog_item["acceptance_check_ids"]
        ):
            raise KernelError("Active Slice focused 检查未被 Backlog 验收覆盖")
        if set(context["risk_ids"]) - set(backlog_item["risk_ids"]):
            raise KernelError("Active Context 风险超出 Backlog Item")
        slice_writes = [normalize_rel(item) for item in slice_doc["allowed_write_paths"]]
        context_owns = {normalize_rel(item) for item in context["owns"]}
        context_forbidden = {
            normalize_rel(item) for item in context["must_not_change"]
        }
        if set(slice_writes) - context_owns or set(slice_writes) & context_forbidden:
            raise KernelError("Active Slice 写集与 Context owns/must_not_change 不一致")
        for write_path in slice_writes:
            if not path_matches(
                write_path, scope["candidate_files"], scope["candidate_roots"]
            ):
                raise KernelError("Active Slice 写集超出候选 Scope")
            matching_plan = [
                entry
                for entry in problem_model["architecture"]["directory_plan"]
                if set(entry["module_ids"]) & set(slice_doc["module_ids"])
                and set(entry["requirement_ids"])
                & set(slice_doc["requirement_ids"])
                and path_matches(
                    write_path,
                    [entry["path"]] if entry["kind"] == "file" else [],
                    [entry["path"]] if entry["kind"] == "directory" else [],
                )
            ]
            if not matching_plan:
                raise KernelError(
                    f"Active Slice 写路径未被架构目录计划授权: {write_path}"
                )
        selected_modules = set(slice_doc["module_ids"])
        interfaces = {
            item["id"]: item for item in problem_model["interfaces"]
        }
        for interface_id in context["interface_ids"]:
            interface = interfaces[interface_id]
            involved = {
                interface["provider_module_id"],
                *interface["consumer_module_ids"],
            }
            if involved - selected_modules:
                raise KernelError(
                    f"Active Context 接口 {interface_id} 的模块不完整"
                )
        state_machines = {
            item["id"]: item for item in problem_model["state_machines"]
        }
        for machine_id in context["state_machine_ids"]:
            if state_machines[machine_id]["module_id"] not in selected_modules:
                raise KernelError(
                    f"Active Context 状态机 {machine_id} 的模块不在 Slice"
                )
        for model_field, context_field in (
            ("transaction_boundaries", "transaction_boundary_ids"),
            ("event_chains", "event_chain_ids"),
        ):
            indexed = {item["id"]: item for item in problem_model[model_field]}
            for item_id in context[context_field]:
                if set(indexed[item_id]["module_ids"]) - selected_modules:
                    raise KernelError(
                        f"Active Context 的 {context_field} 模块不完整"
                    )
        expected_predecessor = baseline["candidate_sha256"]
        predecessor = context["predecessor_green_point"]
        if predecessor is not None:
            predecessor_file = resolve_inside(
                root, predecessor["path"], must_exist=True
            )
            if sha256_file(predecessor_file) != predecessor["sha256"]:
                raise KernelError("Predecessor Last Green 哈希已变化")
            green_point = read_json(predecessor_file)
            validate("green-point", green_point)
            if green_point["candidate_sha256"] != predecessor["candidate_sha256"]:
                raise KernelError("Predecessor Last Green 候选绑定不一致")
            predecessor_report = resolve_inside(
                root, green_point["verification_report"], must_exist=True
            )
            predecessor_decision = resolve_inside(
                root, green_point["gate_decision"], must_exist=True
            )
            if (
                sha256_file(predecessor_report)
                != green_point["verification_report_sha256"]
                or sha256_file(predecessor_decision)
                != green_point["gate_decision_sha256"]
            ):
                raise KernelError("Predecessor Last Green 证据哈希已变化")
            predecessor_report_doc = read_json(predecessor_report)
            predecessor_decision_doc = read_json(predecessor_decision)
            validate("verification-report", predecessor_report_doc)
            validate("gate-decision", predecessor_decision_doc)
            if (
                predecessor_decision_doc["submittable"] is not True
                or predecessor_decision_doc["candidate_sha256"]
                != green_point["candidate_sha256"]
                or predecessor_decision_doc["bindings"] != green_point["bindings"]
                or predecessor_report_doc["candidate_sha256"]
                != green_point["candidate_sha256"]
                or predecessor_report_doc["bindings"] != green_point["bindings"]
            ):
                raise KernelError("Predecessor Last Green 绿色证据不一致")
            predecessor_snapshot = resolve_inside(
                root, green_point["snapshot_dir"], must_exist=True
            )
            if (
                tree_sha256(predecessor_snapshot, green_point["candidate_files"])
                != green_point["candidate_sha256"]
            ):
                raise KernelError("Predecessor Last Green 源码快照已变化")
            expected_predecessor = green_point["candidate_sha256"]
        if slice_doc["predecessor_candidate_sha256"] != expected_predecessor:
            raise KernelError("Active Slice 的 predecessor_candidate_sha256 不正确")
        result["context"] = context
        result["slice"] = slice_doc
    if require_evaluation:
        if "slice_evaluation" not in files:
            raise KernelError("manifest.files 缺少 slice_evaluation")
        paths["slice_evaluation"] = resolve_inside(
            root, files["slice_evaluation"], must_exist=True
        )
        evaluation = read_json(paths["slice_evaluation"])
        validate("slice-evaluation", evaluation)
        if evaluation["classification"] != "PASS":
            raise KernelError("Active Slice Evaluation 非 PASS")
        if evaluation["slice_id"] != result["slice"]["slice_id"]:
            raise KernelError("Slice Evaluation 的 slice_id 不一致")
        if evaluation["slice_sha256"] != sha256_file(paths["active_slice"]):
            raise KernelError("Slice Evaluation 未绑定当前 Active Slice")
        if evaluation["candidate_sha256"] != candidate_sha:
            raise KernelError("Slice Evaluation 未绑定当前候选")
        if (
            evaluation["predecessor_candidate_sha256"]
            != result["slice"]["predecessor_candidate_sha256"]
        ):
            raise KernelError("Slice Evaluation 的前一绿色候选绑定不一致")
        for row in evaluation["changed_files"]:
            if not path_matches(
                row["path"], result["slice"]["allowed_write_paths"], []
            ):
                raise KernelError("Slice Evaluation 包含未授权变更")
        result["slice_evaluation"] = evaluation
    return result


def bindings(inputs: dict[str, Any]) -> dict[str, str]:
    paths = inputs["paths"]
    result = {
        "contract_sha256": sha256_file(paths["contract"]),
        "scope_sha256": sha256_file(paths["scope"]),
        "capabilities_sha256": sha256_file(paths["capabilities"]),
        "toolkit_sha256": inputs["toolkit_manifest"]["toolkit_sha256"],
        "harness_config_sha256": sha256_file(paths["config"]),
        "harness_manifest_sha256": sha256_file(paths["manifest"]),
        "official_command_sha256": canonical_json_sha256(
            inputs["manifest"]["official_public"]
        ),
        "baseline_sha256": sha256_file(paths["baseline"]),
        "problem_model_sha256": sha256_file(paths["problem_model"]),
        "slice_backlog_sha256": sha256_file(paths["slice_backlog"]),
    }
    for field in ("active_context", "active_slice", "slice_evaluation"):
        if field in paths:
            result[f"{field}_sha256"] = sha256_file(paths[field])
    return result


def _classify_exit(kind: str, exit_code: int | None, error: str | None) -> str:
    if error is not None:
        return "INFRA_ERROR"
    if exit_code == 0:
        return "PASS"
    return "INFRA_ERROR" if kind == "environment" else "SUT_FAIL"


def run_once(
    root: Path,
    check_id: str,
    check: dict[str, Any],
    run_dir: Path,
    repetition: int,
    candidate_sha256: str,
    sensitivity_required: bool,
) -> dict[str, Any]:
    cwd = resolve_inside(root, check["cwd"], must_exist=True)
    result_path: Path | None = None
    if check["protocol"] == "json":
        result_path = resolve_inside(root, check["result_file"])
        if result_path.exists():
            result_path.unlink()
    started = utc_now()
    process: subprocess.Popen[str] | None = None
    stdout = ""
    stderr = ""
    error: str | None = None
    exit_code: int | None = None
    try:
        process = subprocess.Popen(
            check["argv"],
            cwd=cwd,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            stdout, stderr = process.communicate(timeout=check["timeout_seconds"])
            exit_code = process.returncode
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()
            error = f"timeout after {check['timeout_seconds']}s"
    except OSError as exc:
        error = str(exc)
    finished = utc_now()
    base = f"{check_id}.{repetition}"
    stdout_path = run_dir / f"{base}.stdout.txt"
    stderr_path = run_dir / f"{base}.stderr.txt"
    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")

    classification = _classify_exit(check["kind"], exit_code, error)
    protocol_evidence: dict[str, Any] = {}
    if check["protocol"] == "json":
        if error is not None:
            classification = "INFRA_ERROR"
        elif result_path is None or not result_path.is_file():
            classification = "TEST_ERROR"
            protocol_evidence["protocol_error"] = "JSON result_file 未生成"
        else:
            try:
                produced = read_json(result_path)
                if not isinstance(produced, dict):
                    raise KernelError("JSON result 顶层不是对象")
                produced_class = produced.get("classification")
                if produced_class not in VALID_CLASSIFICATIONS:
                    raise KernelError("classification 缺失或无效")
                if produced.get("check_id") not in (None, check_id):
                    raise KernelError("result.check_id 与执行检查不一致")
                classification = produced_class
                if produced_class == "PASS" and exit_code != 0:
                    classification = "TEST_ERROR"
                    protocol_evidence["protocol_error"] = (
                        "JSON 声明 PASS 但测试进程退出码非 0"
                    )
                archived_result = run_dir / f"{base}.result.json"
                shutil.copy2(result_path, archived_result)
                protocol_evidence["result_sha256"] = sha256_file(archived_result)
                protocol_evidence["result_file"] = str(
                    archived_result.relative_to(root).as_posix()
                )
            except (KernelError, json.JSONDecodeError) as exc:
                classification = "TEST_ERROR"
                protocol_evidence["protocol_error"] = str(exc)

    sensitivity_evidence: dict[str, Any] | None = None
    if sensitivity_required:
        definition = check["sensitivity"]
        negative_cwd = resolve_inside(root, definition["cwd"], must_exist=True)
        negative_stdout = ""
        negative_stderr = ""
        negative_error: str | None = None
        negative_exit: int | None = None
        negative_process: subprocess.Popen[str] | None = None
        try:
            negative_process = subprocess.Popen(
                definition["negative_control_argv"],
                cwd=negative_cwd,
                shell=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            try:
                negative_stdout, negative_stderr = negative_process.communicate(
                    timeout=definition["timeout_seconds"]
                )
                negative_exit = negative_process.returncode
            except subprocess.TimeoutExpired:
                negative_process.kill()
                negative_stdout, negative_stderr = negative_process.communicate()
                negative_error = (
                    f"negative control timeout after {definition['timeout_seconds']}s"
                )
        except OSError as exc:
            negative_error = str(exc)
        negative_stdout_path = run_dir / f"{base}.negative.stdout.txt"
        negative_stderr_path = run_dir / f"{base}.negative.stderr.txt"
        negative_stdout_path.write_text(negative_stdout, encoding="utf-8")
        negative_stderr_path.write_text(negative_stderr, encoding="utf-8")
        negative_pid = (
            negative_process.pid if negative_process is not None else os.getpid()
        )
        negative_observed = (
            negative_error is None
            and negative_exit is not None
            and negative_exit != 0
            and (process is None or negative_pid != process.pid)
        )
        if negative_error is not None:
            classification = "INFRA_ERROR"
        elif not negative_observed:
            classification = "TEST_ERROR"
            protocol_evidence["protocol_error"] = (
                "Harness 外部负对照未产生预期失败，派生测试敏感性无效"
            )
        sensitivity_evidence = {
            "candidate_control_observed": (
                error is None
                and result_path is not None
                and result_path.is_file()
                and "protocol_error" not in protocol_evidence
            ),
            "negative_control_observed": negative_observed,
            "negative_control_runner_pid": negative_pid,
            "negative_control_exit_code": negative_exit,
            "negative_control_error": negative_error,
            "definition_sha256": canonical_json_sha256(definition),
            "stdout_path": negative_stdout_path.relative_to(root).as_posix(),
            "stdout_sha256": sha256_file(negative_stdout_path),
            "stderr_path": negative_stderr_path.relative_to(root).as_posix(),
            "stderr_sha256": sha256_file(negative_stderr_path),
        }

    record = {
        "schema_version": 3,
        "check_id": check_id,
        "classification": classification,
        "kind": check["kind"],
        "protocol": check["protocol"],
        "requirement_ids": check["requirement_ids"],
        "candidate_sha256": candidate_sha256,
        "test_sha256": canonical_json_sha256(check),
        "oracle_source": (
            "official public command"
            if check["kind"] == "official"
            else check.get("oracle_source", f"registered {check['kind']} check")
        ),
        "fresh_process": {
            "runner_pid": process.pid if process is not None else os.getpid(),
            "started_at": started,
            "finished_at": finished,
            "cleanup_ok": process is None or process.poll() is not None,
        },
        "exit_code": exit_code,
        "error": error,
        "stdout_path": stdout_path.relative_to(root).as_posix(),
        "stderr_path": stderr_path.relative_to(root).as_posix(),
        "stdout_sha256": sha256_file(stdout_path),
        "stderr_sha256": sha256_file(stderr_path),
        "sensitivity": sensitivity_evidence,
        **protocol_evidence,
    }
    validate("test-result", {key: record[key] for key in (
        "schema_version", "check_id", "classification", "requirement_ids",
        "candidate_sha256", "test_sha256", "oracle_source", "fresh_process"
    )})
    return record


def load_findings(root: Path, findings_dir: Path) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    errors: list[str] = []
    if not findings_dir.exists():
        return findings, errors
    for path in sorted(findings_dir.glob("*.json")):
        try:
            item = read_json(path)
            validate("finding", item)
            item = copy.deepcopy(item)
            item["_path"] = path.relative_to(root).as_posix()
            findings.append(item)
        except KernelError as exc:
            errors.append(f"{path.relative_to(root).as_posix()}: {exc}")
    return findings, errors


def run_level(
    root: Path,
    level: str,
    config_path: str,
    manifest_path: str,
    output_path: str | None = None,
) -> tuple[dict[str, Any], Path]:
    inputs = load_inputs(
        root,
        config_path,
        manifest_path,
        gate_ready=level == "candidate",
        require_active=level in {"focused", "candidate"},
        require_evaluation=level == "candidate",
    )
    run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    run_dir = root / "workbench" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    checks = inputs["manifest"]["levels"][level]
    sensitivity_ids = set(inputs["manifest"]["sensitivity_required_for"])
    results: list[dict] = []
    for check_id in checks:
        check = inputs["config"]["checks"][check_id]
        repetitions = check["repetitions"]
        if level == "candidate":
            repetitions = max(
                repetitions, inputs["manifest"]["fresh_process_repetitions"]
            )
        records = [
            run_once(
                root,
                check_id,
                check,
                run_dir,
                index,
                inputs["candidate_sha256"],
                check_id in sensitivity_ids,
            )
            for index in range(1, repetitions + 1)
        ]
        pids = [item["fresh_process"]["runner_pid"] for item in records]
        all_fresh_pids = list(pids)
        if check_id in sensitivity_ids:
            all_fresh_pids.extend(
                item.get("sensitivity", {}).get("negative_control_runner_pid")
                for item in records
            )
        fresh_distinct = (
            None not in all_fresh_pids
            and len(set(all_fresh_pids)) == len(all_fresh_pids)
        )
        classifications = sorted({item["classification"] for item in records})
        aggregate = "PASS" if classifications == ["PASS"] and fresh_distinct else (
            "INFRA_ERROR" if not fresh_distinct else classifications[0]
        )
        results.append(
            {
                "check_id": check_id,
                "classification": aggregate,
                "fresh_process_distinct": fresh_distinct,
                "runner_pids": pids,
                "repetitions": records,
            }
        )
    after_files = enumerate_scope_files(root, inputs["scope"])
    after_sha = tree_sha256(root, after_files)
    drift = (
        after_files != inputs["candidate_files"]
        or after_sha != inputs["candidate_sha256"]
    )
    findings, finding_errors = load_findings(root, inputs["paths"]["findings"])
    open_findings = [
        item["_path"] for item in findings if item.get("status") == "OPEN"
    ]
    all_pass = all(item["classification"] == "PASS" for item in results)
    gate_eligible = (
        level == "candidate"
        and all_pass
        and not drift
        and not open_findings
        and not finding_errors
        and not blocking_contract_issues(inputs["contract"])
        and all(
            repetition["fresh_process"]["cleanup_ok"]
            for result in results
            for repetition in result["repetitions"]
        )
    )
    report: dict[str, Any] = {
        "schema_version": 3,
        "report_id": run_id,
        "level": level,
        "candidate_sha256": inputs["candidate_sha256"],
        "candidate_files": inputs["candidate_files"],
        "bindings": bindings(inputs),
        "results": results,
        "candidate_drift": drift,
        "open_findings": open_findings,
        "finding_errors": finding_errors,
        "blocking_contract_issues": blocking_contract_issues(inputs["contract"]),
        "gate_eligible": gate_eligible,
        "submittable": False,
        "created_at": utc_now(),
        "run_dir": run_dir.relative_to(root).as_posix(),
    }
    integrity_payload = copy.deepcopy(report)
    report["integrity_sha256"] = canonical_json_sha256(integrity_payload)
    validate("verification-report", report)
    output = (
        resolve_inside(root, output_path)
        if output_path
        else run_dir / "verification-report.json"
    )
    write_json_atomic(output, report)
    return report, output


def gate(
    root: Path,
    report_path: str,
    config_path: str,
    manifest_path: str,
) -> tuple[bool, list[str], dict[str, Any]]:
    issues: list[str] = []
    try:
        inputs = load_inputs(
            root,
            config_path,
            manifest_path,
            gate_ready=True,
            require_active=True,
            require_evaluation=True,
        )
        report_file = resolve_inside(root, report_path, must_exist=True)
        report = read_json(report_file)
        validate("verification-report", report)
    except KernelError as exc:
        return False, [str(exc)], {}
    payload = copy.deepcopy(report)
    stated_integrity = payload.pop("integrity_sha256", None)
    if stated_integrity != canonical_json_sha256(payload):
        issues.append("verification report integrity 失败")
    if report["level"] != "candidate":
        issues.append("报告不是 candidate 级别")
    if report["candidate_sha256"] != inputs["candidate_sha256"]:
        issues.append("候选哈希已变化")
    if report.get("candidate_files") != inputs["candidate_files"]:
        issues.append("候选文件集合已变化")
    if report.get("bindings") != bindings(inputs):
        issues.append("合同/Scope/Capabilities/工具包/Harness 绑定已变化")
    if report.get("candidate_drift") is not False:
        issues.append("验证过程中候选发生漂移")
    expected_ids = inputs["manifest"]["levels"]["candidate"]
    observed = {item.get("check_id"): item for item in report.get("results", [])}
    if set(observed) != set(expected_ids):
        issues.append("candidate 强制检查集合不完整")
    for check_id in expected_ids:
        result = observed.get(check_id, {})
        if result.get("classification") != "PASS":
            issues.append(f"{check_id}={result.get('classification')}")
        repetitions = result.get("repetitions", [])
        if len(repetitions) < inputs["manifest"]["fresh_process_repetitions"]:
            issues.append(f"{check_id} fresh-process 次数不足")
        pids = [item.get("fresh_process", {}).get("runner_pid") for item in repetitions]
        if not pids or None in pids or len(pids) != len(set(pids)):
            issues.append(f"{check_id} fresh-process PID 证据无效")
        if check_id in set(inputs["manifest"]["sensitivity_required_for"]):
            all_pids = pids + [
                item.get("sensitivity", {}).get("negative_control_runner_pid")
                for item in repetitions
            ]
            if None in all_pids or len(all_pids) != len(set(all_pids)):
                issues.append(f"{check_id} 主检查与负对照 PID 未全部隔离")
        expected_test_sha = canonical_json_sha256(inputs["config"]["checks"][check_id])
        for repetition in repetitions:
            if repetition.get("candidate_sha256") != inputs["candidate_sha256"]:
                issues.append(f"{check_id} repetition 候选哈希不一致")
            if repetition.get("test_sha256") != expected_test_sha:
                issues.append(f"{check_id} 测试定义哈希不一致")
            if repetition.get("classification") != "PASS":
                issues.append(f"{check_id} repetition 非 PASS")
            if repetition.get("fresh_process", {}).get("cleanup_ok") is not True:
                issues.append(f"{check_id} fresh-process cleanup 未完成")
            for prefix in ("stdout", "stderr"):
                evidence_path = repetition.get(f"{prefix}_path")
                evidence_sha = repetition.get(f"{prefix}_sha256")
                try:
                    evidence_file = resolve_inside(root, evidence_path, must_exist=True)
                    if sha256_file(evidence_file) != evidence_sha:
                        issues.append(f"{check_id} {prefix} 证据已变化")
                except (KernelError, TypeError):
                    issues.append(f"{check_id} {prefix} 证据无效")
            if inputs["config"]["checks"][check_id]["protocol"] == "json":
                try:
                    result_file = resolve_inside(
                        root, repetition.get("result_file"), must_exist=True
                    )
                    if sha256_file(result_file) != repetition.get("result_sha256"):
                        issues.append(f"{check_id} JSON 结果证据已变化")
                except (KernelError, TypeError):
                    issues.append(f"{check_id} JSON 结果证据无效")
            if check_id in set(inputs["manifest"]["sensitivity_required_for"]):
                sensitivity = repetition.get("sensitivity")
                if not isinstance(sensitivity, dict) or not (
                    sensitivity.get("candidate_control_observed") is True
                    and sensitivity.get("negative_control_observed") is True
                ):
                    issues.append(f"{check_id} 外部负对照证据无效")
                else:
                    expected_definition = canonical_json_sha256(
                        inputs["config"]["checks"][check_id]["sensitivity"]
                    )
                    if sensitivity.get("definition_sha256") != expected_definition:
                        issues.append(f"{check_id} 负对照定义哈希不一致")
                    negative_pid = sensitivity.get("negative_control_runner_pid")
                    main_pid = repetition.get("fresh_process", {}).get("runner_pid")
                    if (
                        not isinstance(negative_pid, int)
                        or negative_pid < 1
                        or negative_pid == main_pid
                    ):
                        issues.append(f"{check_id} 负对照 fresh-process PID 无效")
                    for prefix in ("stdout", "stderr"):
                        try:
                            evidence_file = resolve_inside(
                                root,
                                sensitivity.get(f"{prefix}_path"),
                                must_exist=True,
                            )
                            if sha256_file(evidence_file) != sensitivity.get(
                                f"{prefix}_sha256"
                            ):
                                issues.append(
                                    f"{check_id} 负对照 {prefix} 证据已变化"
                                )
                        except (KernelError, TypeError):
                            issues.append(f"{check_id} 负对照 {prefix} 证据无效")
    findings, finding_errors = load_findings(root, inputs["paths"]["findings"])
    if finding_errors:
        issues.extend("Finding 无效: " + item for item in finding_errors)
    open_findings = [item["_path"] for item in findings if item["status"] == "OPEN"]
    if open_findings:
        issues.append("存在 OPEN Finding: " + ", ".join(open_findings))
    if report.get("open_findings") != open_findings:
        issues.append("报告 Finding 快照与当前状态不一致")
    if blocking_contract_issues(inputs["contract"]):
        issues.append("合同仍有阻断项")
    if report.get("submittable") is not False:
        issues.append("非 Gate 报告不得声明 submittable")
    return not issues, issues, {"inputs": inputs, "report": report, "report_file": report_file}


def write_gate_decision(
    root: Path,
    report_path: str,
    config_path: str,
    manifest_path: str,
    output_path: str = "workbench/runs/latest-gate-decision.json",
) -> tuple[dict[str, Any], Path]:
    ok, issues, state = gate(root, report_path, config_path, manifest_path)
    report_file = resolve_inside(root, report_path, must_exist=True)
    report = state.get("report", {})
    decision = {
        "schema_version": 3,
        "decision_id": f"GATE-{report.get('report_id', uuid.uuid4().hex[:8])}",
        "verification_report": report_file.relative_to(root).as_posix(),
        "verification_report_sha256": sha256_file(report_file),
        "candidate_sha256": report.get("candidate_sha256", "0" * 64),
        "bindings": report.get("bindings", {}),
        "issues": issues,
        "submittable": ok,
        "evaluated_at": utc_now(),
    }
    validate("gate-decision", decision)
    output = resolve_inside(root, output_path)
    write_json_atomic(output, decision)
    return decision, output


def freeze(
    root: Path,
    report_path: str,
    config_path: str,
    manifest_path: str,
    output_path: str,
) -> dict[str, Any]:
    decision, decision_file = write_gate_decision(
        root, report_path, config_path, manifest_path
    )
    if not decision["submittable"]:
        raise KernelError("Freeze 被 Gate 阻止: " + "; ".join(decision["issues"]))
    inputs = load_inputs(
        root,
        config_path,
        manifest_path,
        gate_ready=True,
        require_active=True,
        require_evaluation=True,
    )
    report_file = resolve_inside(root, report_path, must_exist=True)
    manifest = {
        "schema_version": 3,
        "candidate_sha256": inputs["candidate_sha256"],
        "candidate_files": inputs["candidate_files"],
        "contract_sha256": sha256_file(inputs["paths"]["contract"]),
        "scope_sha256": sha256_file(inputs["paths"]["scope"]),
        "toolkit_sha256": inputs["toolkit_manifest"]["toolkit_sha256"],
        "harness_config_sha256": sha256_file(inputs["paths"]["config"]),
        "harness_manifest_sha256": sha256_file(inputs["paths"]["manifest"]),
        "verification_report_sha256": sha256_file(report_file),
        "gate_decision_sha256": sha256_file(decision_file),
        "baseline_sha256": sha256_file(inputs["paths"]["baseline"]),
        "problem_model_sha256": sha256_file(inputs["paths"]["problem_model"]),
        "slice_backlog_sha256": sha256_file(inputs["paths"]["slice_backlog"]),
        "active_context_sha256": sha256_file(inputs["paths"]["active_context"]),
        "active_slice_sha256": sha256_file(inputs["paths"]["active_slice"]),
        "slice_evaluation_sha256": sha256_file(
            inputs["paths"]["slice_evaluation"]
        ),
        "predecessor_candidate_sha256": inputs["slice"][
            "predecessor_candidate_sha256"
        ],
        "frozen_at": utc_now(),
    }
    validate("candidate-manifest", manifest)
    write_json_atomic(resolve_inside(root, output_path), manifest)
    return manifest


def checkpoint(
    root: Path,
    report_path: str,
    config_path: str,
    manifest_path: str,
    output_path: str,
) -> dict[str, Any]:
    decision, decision_file = write_gate_decision(
        root, report_path, config_path, manifest_path
    )
    if not decision["submittable"]:
        raise KernelError(
            "Last Green 保存被 Gate 阻止: " + "; ".join(decision["issues"])
        )
    inputs = load_inputs(
        root,
        config_path,
        manifest_path,
        gate_ready=True,
        require_active=True,
        require_evaluation=True,
    )
    report_file = resolve_inside(root, report_path, must_exist=True)
    evidence_dir = root / "workbench" / "candidates" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence_stem = (
        f"{inputs['slice']['slice_id']}-"
        f"{decision['decision_id'].replace('/', '_').replace(':', '_')}-"
        f"{inputs['candidate_sha256'][:12]}"
    )
    archived_report = evidence_dir / f"{evidence_stem}-report.json"
    archived_decision = evidence_dir / f"{evidence_stem}-gate.json"
    archived_snapshot = evidence_dir / f"{evidence_stem}-snapshot"
    if (
        archived_report.exists()
        or archived_decision.exists()
        or archived_snapshot.exists()
    ):
        raise KernelError("Last Green 不可变证据目标已存在")
    shutil.copy2(report_file, archived_report)
    shutil.copy2(decision_file, archived_decision)
    archived_snapshot.mkdir(parents=True, exist_ok=False)
    for relative in inputs["candidate_files"]:
        source = resolve_inside(root, relative, must_exist=True)
        destination = archived_snapshot / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    if (
        tree_sha256(archived_snapshot, inputs["candidate_files"])
        != inputs["candidate_sha256"]
    ):
        raise KernelError("Last Green 源码快照复核失败")
    green_point = {
        "schema_version": 3,
        "green_point_id": (
            f"GREEN-{inputs['slice']['slice_id']}-{inputs['candidate_sha256'][:12]}"
        ),
        "candidate_sha256": inputs["candidate_sha256"],
        "candidate_files": inputs["candidate_files"],
        "snapshot_dir": archived_snapshot.relative_to(root).as_posix(),
        "predecessor_candidate_sha256": inputs["slice"][
            "predecessor_candidate_sha256"
        ],
        "bindings": bindings(inputs),
        "verification_report": archived_report.relative_to(root).as_posix(),
        "verification_report_sha256": sha256_file(archived_report),
        "gate_decision": archived_decision.relative_to(root).as_posix(),
        "gate_decision_sha256": sha256_file(archived_decision),
        "created_at": utc_now(),
    }
    validate("green-point", green_point)
    write_json_atomic(resolve_inside(root, output_path), green_point)
    return green_point


def main() -> int:
    parser = argparse.ArgumentParser(description="V3 deterministic verification harness.")
    parser.add_argument(
        "action",
        choices=["inspect", "run", "gate", "checkpoint", "freeze", "status"],
    )
    parser.add_argument("--level", choices=["focused", "task", "candidate"], default="candidate")
    parser.add_argument("--config", default="workbench/harness/config.json")
    parser.add_argument("--manifest", default="workbench/harness/manifest.json")
    parser.add_argument("--report", default="workbench/runs/latest-verification-report.json")
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        root = workspace_root()
        if args.action in {"inspect", "status"}:
            inputs = load_inputs(root, args.config, args.manifest, gate_ready=False)
            print(
                json.dumps(
                    {
                        "problem_id": inputs["manifest"]["problem_id"],
                        "candidate_files": inputs["candidate_files"],
                        "candidate_sha256": inputs["candidate_sha256"],
                        "bindings": bindings(inputs),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if args.action == "run":
            report, output = run_level(
                root, args.level, args.config, args.manifest, args.output
            )
            if not args.output:
                latest = root / "workbench" / "runs" / "latest-verification-report.json"
                shutil.copy2(output, latest)
            print(
                f"VERIFICATION_{'PASS' if all(i['classification']=='PASS' for i in report['results']) else 'FAIL'} "
                f"level={args.level} report={output.relative_to(root).as_posix()} "
                f"GATE_ELIGIBLE={str(report['gate_eligible']).lower()} "
                "SUBMITTABLE=false"
            )
            return 0 if all(i["classification"] == "PASS" for i in report["results"]) else 2
        if args.action == "gate":
            decision, output = write_gate_decision(
                root, args.report, args.config, args.manifest, args.output or
                "workbench/runs/latest-gate-decision.json"
            )
            if decision["submittable"]:
                print(
                    "GATE_PASS SUBMITTABLE=true "
                    f"decision={output.relative_to(root).as_posix()}"
                )
                return 0
            print("GATE_BLOCKED SUBMITTABLE=false", file=sys.stderr)
            for issue in decision["issues"]:
                print(f"- {issue}", file=sys.stderr)
            return 2
        if args.action == "checkpoint":
            output = args.output or "workbench/candidates/last-green.json"
            green_point = checkpoint(
                root, args.report, args.config, args.manifest, output
            )
            print(
                "LAST_GREEN_SAVED "
                f"candidate_sha256={green_point['candidate_sha256']} "
                f"output={output}"
            )
            return 0
        output = args.output or "workbench/candidates/candidate-manifest.json"
        manifest = freeze(root, args.report, args.config, args.manifest, output)
        print(
            f"CANDIDATE_FROZEN candidate_sha256={manifest['candidate_sha256']} "
            f"output={output}"
        )
        return 0
    except (KernelError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"HARNESS_ERROR: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
