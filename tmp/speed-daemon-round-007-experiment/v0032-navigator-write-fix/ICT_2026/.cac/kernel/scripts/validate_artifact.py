from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from kernel_common import (
    KernelError,
    ensure_hex64,
    ensure_keys,
    normalize_rel,
    read_json,
)


REQ_RE = re.compile(r"^R-[0-9]{3,}$")
CLASSIFICATIONS = {
    "PASS",
    "SUT_FAIL",
    "TEST_ERROR",
    "INFRA_ERROR",
    "SCOPE_FAIL",
    "UNKNOWN",
}

REQUIRED: dict[str, tuple[str, ...]] = {
    "capabilities": (
        "schema_version",
        "problem_id",
        "commands",
        "candidate_paths",
        "unknowns",
    ),
    "scope": (
        "schema_version",
        "problem_id",
        "candidate_files",
        "candidate_roots",
        "protected_paths",
        "derived_test_roots",
        "official_material_paths",
    ),
    "contract": (
        "schema_version",
        "problem_id",
        "requirements",
        "conflicts",
        "unknowns",
    ),
    "baseline": (
        "schema_version",
        "problem_id",
        "status",
        "candidate_sha256",
        "candidate_files",
        "snapshot_dir",
        "official_command_sha256",
        "verification_report",
        "verification_report_sha256",
        "results",
        "recorded_at",
    ),
    "problem-model": (
        "schema_version",
        "problem_id",
        "project_mode",
        "status",
        "scope_sha256",
        "baseline_sha256",
        "contract_sha256",
        "modules",
        "dependencies",
        "interfaces",
        "state_machines",
        "transaction_boundaries",
        "event_chains",
        "business_chains",
        "architecture",
        "public_coverage",
        "risks",
        "unknowns",
    ),
    "slice-backlog": (
        "schema_version",
        "problem_id",
        "status",
        "contract_sha256",
        "baseline_sha256",
        "problem_model_sha256",
        "items",
        "unknowns",
    ),
    "context-pack": (
        "schema_version",
        "task_id",
        "contract_sha256",
        "baseline_sha256",
        "problem_model_sha256",
        "slice_backlog_sha256",
        "backlog_item_id",
        "goal",
        "requirement_ids",
        "module_ids",
        "business_chain_ids",
        "interface_ids",
        "state_machine_ids",
        "transaction_boundary_ids",
        "event_chain_ids",
        "risk_ids",
        "predecessor_green_point",
        "acceptance",
        "owns",
        "must_not_change",
        "context_files",
        "allowed_check_ids",
        "unknowns",
        "budget",
    ),
    "slice": (
        "schema_version",
        "slice_id",
        "role",
        "contract_sha256",
        "baseline_sha256",
        "problem_model_sha256",
        "slice_backlog_sha256",
        "backlog_item_id",
        "predecessor_candidate_sha256",
        "context_pack",
        "context_pack_sha256",
        "requirement_ids",
        "module_ids",
        "business_chain_ids",
        "forbidden_requirement_ids",
        "allowed_read_paths",
        "allowed_write_paths",
        "allowed_check_ids",
        "focused_check_ids",
        "regression_check_ids",
        "behavior_delta",
        "diff_budget",
    ),
    "slice-evaluation": (
        "schema_version",
        "classification",
        "slice_id",
        "slice_sha256",
        "candidate_sha256",
        "predecessor_candidate_sha256",
        "issues",
        "changed_files",
        "totals",
        "behavior_changed_check_ids",
    ),
    "finding": (
        "schema_version",
        "finding_id",
        "requirement_id",
        "classification",
        "status",
        "preconditions",
        "minimal_input",
        "expected",
        "actual",
        "oracle_source",
        "replay_check_id",
        "candidate_sha256",
        "test_sha256",
        "evidence_paths",
    ),
    "test-result": (
        "schema_version",
        "check_id",
        "classification",
        "requirement_ids",
        "candidate_sha256",
        "test_sha256",
        "oracle_source",
        "fresh_process",
    ),
    "runtime-policy": (
        "schema_version",
        "phase_id",
        "role",
        "role_names",
        "slice_sha256",
        "allowed_read_paths",
        "allowed_write_paths",
        "allowed_check_ids",
        "max_read_events",
        "protected_paths",
    ),
    "verification-report": (
        "schema_version",
        "report_id",
        "level",
        "candidate_sha256",
        "bindings",
        "results",
        "candidate_drift",
        "submittable",
    ),
    "candidate-manifest": (
        "schema_version",
        "candidate_sha256",
        "candidate_files",
        "contract_sha256",
        "scope_sha256",
        "toolkit_sha256",
        "harness_config_sha256",
        "harness_manifest_sha256",
        "verification_report_sha256",
        "gate_decision_sha256",
        "baseline_sha256",
        "problem_model_sha256",
        "slice_backlog_sha256",
        "active_context_sha256",
        "active_slice_sha256",
        "slice_evaluation_sha256",
        "predecessor_candidate_sha256",
        "frozen_at",
    ),
    "gate-decision": (
        "schema_version",
        "decision_id",
        "verification_report",
        "verification_report_sha256",
        "candidate_sha256",
        "bindings",
        "issues",
        "submittable",
        "evaluated_at",
    ),
    "green-point": (
        "schema_version",
        "green_point_id",
        "candidate_sha256",
        "candidate_files",
        "snapshot_dir",
        "predecessor_candidate_sha256",
        "bindings",
        "verification_report",
        "verification_report_sha256",
        "gate_decision",
        "gate_decision_sha256",
        "created_at",
    ),
    "codeagent-rehearsal": (
        "schema_version",
        "rehearsal_id",
        "problem_id",
        "status",
        "project_mode",
        "primary_attempt",
        "fallback_attempt",
        "workspace",
        "architecture",
        "checks",
        "issues",
        "decision",
        "recorded_at",
    ),
    "round-manifest": (
        "schema_version",
        "round_id",
        "problem_id",
        "participant_source_sha256",
        "participant_files",
        "excluded_files",
        "toolkit_sha256",
        "active_layout",
    ),
}


def _list(value: dict[str, Any], key: str, *, nonempty: bool = False) -> list[Any]:
    result = value.get(key)
    if not isinstance(result, list) or (nonempty and not result):
        qualifier = "非空数组" if nonempty else "数组"
        raise KernelError(f"{key} 必须是{qualifier}")
    return result


def _paths(value: dict[str, Any], keys: tuple[str, ...]) -> None:
    for key in keys:
        for item in _list(value, key):
            normalize_rel(item)


def blocking_contract_issues(contract: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    for requirement in contract.get("requirements", []):
        if requirement.get("blocking") and requirement.get("evidence_kind") == "UNKNOWN":
            issues.append(f"{requirement.get('id')}: blocking requirement evidence UNKNOWN")
    for unknown in contract.get("unknowns", []):
        if unknown.get("blocking") and unknown.get("status") != "RESOLVED":
            issues.append(f"{unknown.get('id')}: blocking unknown OPEN")
    for index, conflict in enumerate(contract.get("conflicts", []), 1):
        if conflict.get("status", "OPEN") != "RESOLVED":
            issues.append(f"conflict-{index}: unresolved")
    return issues


def _validate_unknowns(
    value: dict[str, Any], *, label: str, gate_ready: bool
) -> None:
    for unknown in _list(value, "unknowns"):
        ensure_keys(
            unknown,
            ("id", "question", "blocking", "status"),
            f"{label}.unknown",
        )
        if unknown["status"] not in {"OPEN", "RESOLVED"}:
            raise KernelError(f"{label}.unknown.status 无效")
        if not isinstance(unknown["blocking"], bool):
            raise KernelError(f"{label}.unknown.blocking 必须是布尔值")
        if gate_ready and unknown["blocking"] and unknown["status"] != "RESOLVED":
            raise KernelError(f"{label} 仍有 blocking UNKNOWN: {unknown['id']}")


def _unique_object_ids(items: list[Any], label: str) -> set[str]:
    result: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise KernelError(f"{label} 条目必须是对象")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise KernelError(f"{label}.id 无效")
        if item_id in result:
            raise KernelError(f"{label}.id 重复: {item_id}")
        result.add(item_id)
    return result


def validate(kind: str, value: Any, *, gate_ready: bool = False) -> None:
    if kind not in REQUIRED:
        raise KernelError(f"未知 artifact 类型: {kind}")
    if not isinstance(value, dict):
        raise KernelError(f"{kind} 顶层必须是对象")
    ensure_keys(value, REQUIRED[kind], kind)
    if value.get("schema_version") != 3:
        raise KernelError(f"{kind}.schema_version 必须为 3")

    if kind == "capabilities":
        commands = value["commands"]
        if not isinstance(commands, dict) or not commands:
            raise KernelError("commands 必须是非空对象")
        for check_id, command in commands.items():
            ensure_keys(command, ("argv", "cwd", "kind"), f"commands.{check_id}")
            if (
                not isinstance(command["argv"], list)
                or not command["argv"]
                or not all(isinstance(item, str) and item for item in command["argv"])
            ):
                raise KernelError(f"commands.{check_id}.argv 必须是非空字符串数组")
            normalize_rel(command["cwd"])
            if command["kind"] not in {
                "environment",
                "official",
                "focused",
                "derived",
                "audit",
            }:
                raise KernelError(f"commands.{check_id}.kind 无效")
        for path in value["candidate_paths"]:
            normalize_rel(path)

    elif kind == "scope":
        _paths(
            value,
            (
                "candidate_files",
                "candidate_roots",
                "protected_paths",
                "derived_test_roots",
                "official_material_paths",
            ),
        )
        if not value["candidate_files"] and not value["candidate_roots"]:
            raise KernelError("Scope 至少需要一个 candidate_file 或 candidate_root")

    elif kind == "contract":
        requirements = _list(value, "requirements", nonempty=True)
        seen: set[str] = set()
        for req in requirements:
            ensure_keys(
                req,
                (
                    "id",
                    "evidence_kind",
                    "source",
                    "behavior",
                    "blocking",
                    "preconditions",
                    "postconditions",
                    "side_effects",
                    "boundaries",
                    "coverage",
                ),
                "requirement",
            )
            req_id = req["id"]
            if not isinstance(req_id, str) or not REQ_RE.fullmatch(req_id):
                raise KernelError(f"Requirement ID 无效: {req_id!r}")
            if req_id in seen:
                raise KernelError(f"Requirement ID 重复: {req_id}")
            seen.add(req_id)
            if req["evidence_kind"] not in {"SPEC", "OBSERVED", "INFERRED", "UNKNOWN"}:
                raise KernelError(f"{req_id}.evidence_kind 无效")
            if not isinstance(req["blocking"], bool):
                raise KernelError(f"{req_id}.blocking 必须是布尔值")
            for field in ("preconditions", "postconditions", "side_effects", "boundaries"):
                if not isinstance(req[field], list):
                    raise KernelError(f"{req_id}.{field} 必须是数组")
            ensure_keys(
                req["coverage"],
                ("official_check_ids", "derived_check_ids"),
                f"{req_id}.coverage",
            )
        for unknown in _list(value, "unknowns"):
            ensure_keys(unknown, ("id", "question", "blocking", "status"), "unknown")
            if unknown["status"] not in {"OPEN", "RESOLVED"}:
                raise KernelError("unknown.status 无效")
        if gate_ready:
            issues = blocking_contract_issues(value)
            if issues:
                raise KernelError("合同未达到 Gate 条件: " + "; ".join(issues))

    elif kind == "baseline":
        if value["status"] not in {"PENDING", "READY"}:
            raise KernelError("baseline.status 无效")
        for field in (
            "candidate_sha256",
            "official_command_sha256",
            "verification_report_sha256",
        ):
            ensure_hex64(value[field], field)
        normalize_rel(value["verification_report"])
        normalize_rel(value["snapshot_dir"])
        _paths(value, ("candidate_files",))
        results = _list(value, "results")
        for result in results:
            ensure_keys(result, ("check_id", "classification"), "baseline.result")
            if result["classification"] not in {"PASS", "SUT_FAIL"}:
                raise KernelError("Baseline 只接受 PASS/SUT_FAIL")
        if gate_ready and (value["status"] != "READY" or not results):
            raise KernelError("Baseline 尚未 READY")

    elif kind == "problem-model":
        if value["project_mode"] not in {"GREENFIELD", "EXISTING", "HYBRID"}:
            raise KernelError("problem-model.project_mode 无效")
        if value["status"] not in {"DRAFT", "READY"}:
            raise KernelError("problem-model.status 无效")
        for field in ("scope_sha256", "baseline_sha256", "contract_sha256"):
            ensure_hex64(value[field], field)
        modules = _list(value, "modules")
        module_ids = _unique_object_ids(modules, "module")
        for module in modules:
            ensure_keys(
                module,
                ("id", "status", "paths", "responsibility", "depends_on"),
                "module",
            )
            if module["status"] not in {"PLANNED", "EXISTING"}:
                raise KernelError(f"module {module['id']} status 无效")
            for path in _list(module, "paths", nonempty=True):
                normalize_rel(path)
            if not isinstance(module["responsibility"], str) or not module[
                "responsibility"
            ]:
                raise KernelError(f"module {module['id']} responsibility 无效")
            _list(module, "depends_on")
        for module in modules:
            unknown_modules = set(module["depends_on"]) - module_ids
            if unknown_modules:
                raise KernelError(
                    f"module {module['id']} 引用未知依赖: {sorted(unknown_modules)}"
                )
        dependencies = _list(value, "dependencies")
        _unique_object_ids(dependencies, "dependency")
        for dependency in dependencies:
            ensure_keys(
                dependency,
                (
                    "id",
                    "from_module_id",
                    "to_module_id",
                    "kind",
                    "evidence_kind",
                ),
                "dependency",
            )
            if {
                dependency["from_module_id"],
                dependency["to_module_id"],
            } - module_ids:
                raise KernelError(f"dependency {dependency['id']} 引用未知模块")
            if dependency["evidence_kind"] not in {
                "SPEC",
                "OBSERVED",
                "INFERRED",
                "UNKNOWN",
            }:
                raise KernelError(f"dependency {dependency['id']} evidence_kind 无效")
        model_lists = {
            "interfaces": _list(value, "interfaces"),
            "state_machines": _list(value, "state_machines"),
            "transaction_boundaries": _list(value, "transaction_boundaries"),
            "event_chains": _list(value, "event_chains"),
        }
        model_ids = {
            field: _unique_object_ids(items, field)
            for field, items in model_lists.items()
        }
        for interface in model_lists["interfaces"]:
            ensure_keys(
                interface,
                (
                    "id",
                    "name",
                    "provider_module_id",
                    "consumer_module_ids",
                    "contract",
                ),
                "interface",
            )
            if interface["provider_module_id"] not in module_ids or set(
                _list(interface, "consumer_module_ids")
            ) - module_ids:
                raise KernelError(f"interface {interface['id']} 引用未知模块")
        for machine in model_lists["state_machines"]:
            ensure_keys(
                machine,
                ("id", "module_id", "states", "transitions"),
                "state_machine",
            )
            if machine["module_id"] not in module_ids:
                raise KernelError(f"state_machine {machine['id']} 引用未知模块")
            if not _list(machine, "states", nonempty=True):
                raise KernelError(f"state_machine {machine['id']} states 不能为空")
            _list(machine, "transitions")
        for boundary in model_lists["transaction_boundaries"]:
            ensure_keys(
                boundary,
                ("id", "module_ids", "boundary", "invariants"),
                "transaction_boundary",
            )
            if set(_list(boundary, "module_ids", nonempty=True)) - module_ids:
                raise KernelError(
                    f"transaction_boundary {boundary['id']} 引用未知模块"
                )
        for event_chain in model_lists["event_chains"]:
            ensure_keys(
                event_chain,
                ("id", "name", "module_ids", "events"),
                "event_chain",
            )
            if set(_list(event_chain, "module_ids", nonempty=True)) - module_ids:
                raise KernelError(f"event_chain {event_chain['id']} 引用未知模块")
            if not _list(event_chain, "events", nonempty=True):
                raise KernelError(f"event_chain {event_chain['id']} events 不能为空")
        _list(value, "business_chains")
        _list(value, "public_coverage")
        _list(value, "risks")
        chain_ids = _unique_object_ids(value["business_chains"], "business_chain")
        for chain in value["business_chains"]:
            ensure_keys(
                chain,
                (
                    "id",
                    "name",
                    "requirement_ids",
                    "module_ids",
                    "entrypoint",
                    "steps",
                    "acceptance_check_ids",
                ),
                "business_chain",
            )
            if set(chain["module_ids"]) - module_ids:
                raise KernelError(f"business_chain {chain['id']} 引用未知模块")
            for field in (
                "requirement_ids",
                "module_ids",
                "steps",
                "acceptance_check_ids",
            ):
                _list(chain, field, nonempty=True)
            if not chain["steps"]:
                raise KernelError(f"business_chain {chain['id']} steps 不能为空")
        for coverage in value["public_coverage"]:
            ensure_keys(
                coverage,
                (
                    "requirement_id",
                    "business_chain_ids",
                    "check_ids",
                    "status",
                ),
                "public_coverage",
            )
            if set(_list(coverage, "business_chain_ids", nonempty=True)) - chain_ids:
                raise KernelError("public_coverage 引用未知业务链")
            _list(coverage, "check_ids")
            if coverage["status"] not in {"COVERED", "PARTIAL", "UNCOVERED"}:
                raise KernelError("public_coverage.status 无效")
        architecture = value["architecture"]
        ensure_keys(
            architecture,
            (
                "strategy",
                "rationale",
                "directory_plan",
                "dependency_rules",
                "composition_roots",
                "build_order",
                "decisions",
            ),
            "architecture",
        )
        if not isinstance(architecture["strategy"], str) or not architecture[
            "strategy"
        ]:
            raise KernelError("architecture.strategy 无效")
        if not isinstance(architecture["rationale"], str) or not architecture[
            "rationale"
        ]:
            raise KernelError("architecture.rationale 无效")
        directory_plan = _list(architecture, "directory_plan")
        _unique_object_ids(directory_plan, "directory_plan")
        for entry in directory_plan:
            ensure_keys(
                entry,
                (
                    "id",
                    "path",
                    "kind",
                    "status",
                    "purpose",
                    "module_ids",
                    "requirement_ids",
                    "evidence_kind",
                ),
                "directory_plan",
            )
            normalize_rel(entry["path"])
            if entry["kind"] not in {"directory", "file"}:
                raise KernelError(f"directory_plan {entry['id']} kind 无效")
            if entry["status"] not in {"PLANNED", "EXISTING"}:
                raise KernelError(f"directory_plan {entry['id']} status 无效")
            if set(_list(entry, "module_ids", nonempty=True)) - module_ids:
                raise KernelError(f"directory_plan {entry['id']} 引用未知模块")
            requirement_ids = _list(entry, "requirement_ids", nonempty=True)
            if not all(
                isinstance(item, str) and REQ_RE.fullmatch(item)
                for item in requirement_ids
            ):
                raise KernelError(
                    f"directory_plan {entry['id']} requirement_ids 无效"
                )
            if entry["evidence_kind"] not in {
                "SPEC",
                "OBSERVED",
                "INFERRED",
                "UNKNOWN",
            }:
                raise KernelError(
                    f"directory_plan {entry['id']} evidence_kind 无效"
                )
        dependency_rules = _list(architecture, "dependency_rules")
        for rule in dependency_rules:
            ensure_keys(
                rule,
                (
                    "from_module_id",
                    "may_depend_on",
                    "must_not_depend_on",
                    "rationale",
                ),
                "dependency_rule",
            )
            if rule["from_module_id"] not in module_ids:
                raise KernelError("dependency_rule.from_module_id 引用未知模块")
            for field in ("may_depend_on", "must_not_depend_on"):
                if set(_list(rule, field)) - module_ids:
                    raise KernelError(f"dependency_rule.{field} 引用未知模块")
            if set(rule["may_depend_on"]) & set(rule["must_not_depend_on"]):
                raise KernelError("dependency_rule 允许与禁止依赖相交")
        composition_roots = _list(architecture, "composition_roots")
        for composition in composition_roots:
            ensure_keys(
                composition,
                ("path", "module_ids", "responsibility"),
                "composition_root",
            )
            normalize_rel(composition["path"])
            if set(_list(composition, "module_ids", nonempty=True)) - module_ids:
                raise KernelError("composition_root 引用未知模块")
        build_order = _list(architecture, "build_order")
        if set(build_order) != module_ids or len(build_order) != len(module_ids):
            raise KernelError("architecture.build_order 必须恰好覆盖全部模块")
        decisions = _list(architecture, "decisions")
        _unique_object_ids(decisions, "architecture_decision")
        for decision in decisions:
            ensure_keys(
                decision,
                (
                    "id",
                    "decision",
                    "rationale",
                    "requirement_ids",
                    "evidence_kind",
                ),
                "architecture_decision",
            )
            reqs = _list(decision, "requirement_ids", nonempty=True)
            if not all(
                isinstance(item, str) and REQ_RE.fullmatch(item) for item in reqs
            ):
                raise KernelError(
                    f"architecture_decision {decision['id']} requirement_ids 无效"
                )
            if decision["evidence_kind"] not in {
                "SPEC",
                "OBSERVED",
                "INFERRED",
                "UNKNOWN",
            }:
                raise KernelError(
                    f"architecture_decision {decision['id']} evidence_kind 无效"
                )
        _unique_object_ids(value["risks"], "risk")
        for risk in value["risks"]:
            ensure_keys(
                risk,
                (
                    "id",
                    "evidence_kind",
                    "basis",
                    "affected_ids",
                    "mitigation",
                    "blocking",
                ),
                "risk",
            )
            if risk["evidence_kind"] not in {
                "SPEC",
                "OBSERVED",
                "INFERRED",
                "UNKNOWN",
            }:
                raise KernelError(f"risk {risk['id']} evidence_kind 无效")
            if not isinstance(risk["blocking"], bool):
                raise KernelError(f"risk {risk['id']} blocking 必须是布尔值")
            if gate_ready and risk["blocking"] and risk["evidence_kind"] == "UNKNOWN":
                raise KernelError(f"Problem Model 有 blocking UNKNOWN risk: {risk['id']}")
        _validate_unknowns(value, label="Problem Model", gate_ready=gate_ready)
        if gate_ready and (
            value["status"] != "READY"
            or not module_ids
            or not chain_ids
            or not directory_plan
            or not composition_roots
            or not decisions
        ):
            raise KernelError(
                "Problem Model 尚未 READY 或缺少模块/业务链/架构蓝图"
            )

    elif kind == "slice-backlog":
        if value["status"] not in {"DRAFT", "READY"}:
            raise KernelError("slice-backlog.status 无效")
        for field in ("contract_sha256", "baseline_sha256", "problem_model_sha256"):
            ensure_hex64(value[field], field)
        items = _list(value, "items")
        item_ids = _unique_object_ids(items, "backlog_item")
        for item in items:
            ensure_keys(
                item,
                (
                    "id",
                    "title",
                    "status",
                    "requirement_ids",
                    "business_chain_ids",
                    "module_ids",
                    "depends_on",
                    "value",
                    "confidence_percent",
                    "effort",
                    "regression_cost",
                    "blast_radius",
                    "priority",
                    "priority_basis",
                    "acceptance_check_ids",
                    "risk_ids",
                    "unknowns",
                ),
                "backlog_item",
            )
            if item["status"] not in {"READY", "ACTIVE", "DONE", "BLOCKED"}:
                raise KernelError(f"backlog_item {item['id']} status 无效")
            for field in (
                "requirement_ids",
                "business_chain_ids",
                "module_ids",
                "acceptance_check_ids",
            ):
                _list(item, field, nonempty=True)
            for field in ("depends_on", "risk_ids", "unknowns"):
                _list(item, field)
            if set(item["depends_on"]) - item_ids:
                raise KernelError(f"backlog_item {item['id']} 引用未知前置")
            score = item["value"]
            ensure_keys(score, ("evidence_kind", "score_units", "basis"), "value")
            if score["evidence_kind"] not in {
                "SPEC",
                "OBSERVED",
                "INFERRED",
                "UNKNOWN",
            }:
                raise KernelError(f"backlog_item {item['id']} value evidence 无效")
            if score["score_units"] is not None and (
                not isinstance(score["score_units"], int)
                or score["score_units"] < 0
            ):
                raise KernelError(
                    f"backlog_item {item['id']} score_units 无效: "
                    "必须为 null 或非负整数"
                )
            if (
                not isinstance(item["confidence_percent"], int)
                or not 0 <= item["confidence_percent"] <= 100
            ):
                raise KernelError(f"backlog_item {item['id']} confidence 无效")
            if item["effort"] not in {"S", "M", "L"} or item[
                "regression_cost"
            ] not in {"S", "M", "L"}:
                raise KernelError(
                    f"backlog_item {item['id']} 成本枚举无效: "
                    "effort 和 regression_cost 必须为 S、M 或 L"
                )
            if item["blast_radius"] not in {"low", "medium", "high"}:
                raise KernelError(
                    f"backlog_item {item['id']} blast_radius 无效: "
                    "必须为 low、medium 或 high（小写）"
                )
            if not isinstance(item["priority"], int) or item["priority"] < 1:
                raise KernelError(f"backlog_item {item['id']} priority 无效")
        _validate_unknowns(value, label="Slice Backlog", gate_ready=gate_ready)
        if gate_ready and (value["status"] != "READY" or not items):
            raise KernelError("Slice Backlog 尚未 READY")

    elif kind == "context-pack":
        for field in (
            "contract_sha256",
            "baseline_sha256",
            "problem_model_sha256",
            "slice_backlog_sha256",
        ):
            ensure_hex64(value[field], field)
        reqs = _list(value, "requirement_ids", nonempty=True)
        if not all(isinstance(item, str) and REQ_RE.fullmatch(item) for item in reqs):
            raise KernelError("context-pack.requirement_ids 无效")
        context_files = _list(value, "context_files", nonempty=True)
        for item in context_files:
            ensure_keys(item, ("path", "reason", "priority"), "context_file")
            normalize_rel(item["path"])
        _paths(value, ("owns", "must_not_change"))
        budget = value["budget"]
        ensure_keys(budget, ("max_files", "max_bytes", "max_read_events"), "budget")
        if len(context_files) > budget["max_files"]:
            raise KernelError("Context Pack 文件数超过 budget.max_files")
        if any(not isinstance(budget[k], int) or budget[k] < 1 for k in budget):
            raise KernelError("Context Pack budget 必须是正整数")
        for field in (
            "module_ids",
            "business_chain_ids",
            "interface_ids",
            "state_machine_ids",
            "transaction_boundary_ids",
            "event_chain_ids",
            "risk_ids",
        ):
            values = _list(
                value,
                field,
                nonempty=field in {"module_ids", "business_chain_ids"},
            )
            if not all(isinstance(item, str) and item for item in values):
                raise KernelError(f"context-pack.{field} 无效")
        predecessor = value["predecessor_green_point"]
        if predecessor is not None:
            ensure_keys(
                predecessor,
                ("path", "sha256", "candidate_sha256"),
                "predecessor_green_point",
            )
            normalize_rel(predecessor["path"])
            ensure_hex64(predecessor["sha256"], "predecessor_green_point.sha256")
            ensure_hex64(
                predecessor["candidate_sha256"],
                "predecessor_green_point.candidate_sha256",
            )

    elif kind == "slice":
        if value["role"] not in {"navigator", "integrator", "hunter"}:
            raise KernelError("slice.role 无效")
        for field in (
            "contract_sha256",
            "baseline_sha256",
            "problem_model_sha256",
            "slice_backlog_sha256",
            "context_pack_sha256",
        ):
            ensure_hex64(value[field], field)
        if value["predecessor_candidate_sha256"] is not None:
            ensure_hex64(
                value["predecessor_candidate_sha256"],
                "predecessor_candidate_sha256",
            )
        normalize_rel(value["context_pack"])
        for field in ("requirement_ids", "forbidden_requirement_ids"):
            reqs = _list(value, field, nonempty=field == "requirement_ids")
            if not all(isinstance(item, str) and REQ_RE.fullmatch(item) for item in reqs):
                raise KernelError(f"slice.{field} 无效")
        _paths(value, ("allowed_read_paths", "allowed_write_paths"))
        for field in (
            "module_ids",
            "business_chain_ids",
            "focused_check_ids",
            "regression_check_ids",
        ):
            values = _list(value, field, nonempty=True)
            if not all(isinstance(item, str) and item for item in values):
                raise KernelError(f"slice.{field} 无效")
        allowed_checks = set(_list(value, "allowed_check_ids", nonempty=True))
        if set(value["focused_check_ids"]) - allowed_checks:
            raise KernelError("focused_check_ids 超出 allowed_check_ids")
        if set(value["regression_check_ids"]) - allowed_checks:
            raise KernelError("regression_check_ids 超出 allowed_check_ids")
        delta = value["behavior_delta"]
        ensure_keys(
            delta, ("mode", "allowed_change_check_ids", "baseline_file"), "behavior_delta"
        )
        if delta["mode"] not in {"required", "best-effort", "disabled"}:
            raise KernelError(
                "behavior_delta.mode 无效: "
                "必须为 required、best-effort 或 disabled"
            )
        if delta["baseline_file"] is not None:
            normalize_rel(delta["baseline_file"])
        budget = value["diff_budget"]
        ensure_keys(
            budget,
            ("max_files_changed", "max_additions", "max_deletions", "allow_full_rewrite"),
            "diff_budget",
        )
        if budget["allow_full_rewrite"] is not False:
            raise KernelError("allow_full_rewrite 必须为 false")
        for field in ("max_files_changed", "max_additions", "max_deletions"):
            if not isinstance(budget[field], int) or budget[field] < 0:
                raise KernelError(f"diff_budget.{field} 必须是非负整数")

    elif kind == "slice-evaluation":
        if value["classification"] not in {"PASS", "SCOPE_FAIL"}:
            raise KernelError("slice-evaluation.classification 无效")
        for field in (
            "slice_sha256",
            "candidate_sha256",
            "predecessor_candidate_sha256",
        ):
            ensure_hex64(value[field], field)
        _list(value, "issues")
        changed = _list(value, "changed_files")
        for row in changed:
            ensure_keys(
                row,
                ("path", "additions", "deletions", "binary"),
                "changed_file",
            )
            normalize_rel(row["path"])
            if not isinstance(row["binary"], bool):
                raise KernelError("changed_file.binary 必须是布尔值")
        totals = value["totals"]
        ensure_keys(totals, ("files", "additions", "deletions"), "totals")
        if any(
            not isinstance(totals[field], int) or totals[field] < 0
            for field in ("files", "additions", "deletions")
        ):
            raise KernelError("slice-evaluation.totals 无效")
        _list(value, "behavior_changed_check_ids")
        if value["classification"] == "PASS" and value["issues"]:
            raise KernelError("PASS slice-evaluation 不得包含 issues")
        expected_totals = {
            "files": len(changed),
            "additions": sum(row["additions"] or 0 for row in changed),
            "deletions": sum(row["deletions"] or 0 for row in changed),
        }
        if totals != expected_totals:
            raise KernelError("slice-evaluation.totals 与 changed_files 不一致")

    elif kind == "finding":
        if value["classification"] not in CLASSIFICATIONS - {"PASS"}:
            raise KernelError("finding.classification 无效")
        if value["status"] not in {"OPEN", "RESOLVED", "INVALID"}:
            raise KernelError("finding.status 无效")
        if not _list(value, "preconditions", nonempty=True):
            raise KernelError("finding.preconditions 不能为空")
        if not _list(value, "evidence_paths", nonempty=True):
            raise KernelError("finding.evidence_paths 不能为空")
        for field in ("candidate_sha256", "test_sha256"):
            ensure_hex64(value[field], field)

    elif kind == "test-result":
        if value["classification"] not in CLASSIFICATIONS:
            raise KernelError("test-result.classification 无效")
        for field in ("candidate_sha256", "test_sha256"):
            ensure_hex64(value[field], field)
        fresh = value["fresh_process"]
        ensure_keys(
            fresh, ("runner_pid", "started_at", "finished_at", "cleanup_ok"), "fresh_process"
        )
        if not isinstance(fresh["runner_pid"], int) or fresh["runner_pid"] < 1:
            raise KernelError("fresh_process.runner_pid 无效")
        if not isinstance(fresh["cleanup_ok"], bool):
            raise KernelError("fresh_process.cleanup_ok 必须是布尔值")

    elif kind == "runtime-policy":
        if value["role"] not in {"navigator", "integrator", "hunter"}:
            raise KernelError("runtime-policy.role 无效")
        ensure_hex64(value["slice_sha256"], "slice_sha256")
        _paths(value, ("allowed_read_paths", "allowed_write_paths", "protected_paths"))
        if not isinstance(value["max_read_events"], int) or value["max_read_events"] < 1:
            raise KernelError("runtime-policy.max_read_events 无效")

    elif kind == "verification-report":
        ensure_hex64(value["candidate_sha256"], "candidate_sha256")
        if value["level"] not in {"focused", "task", "candidate"}:
            raise KernelError("verification-report.level 无效")
        if not isinstance(value["candidate_drift"], bool):
            raise KernelError("candidate_drift 必须是布尔值")
        if not isinstance(value["submittable"], bool):
            raise KernelError("submittable 必须是布尔值")
        _list(value, "results", nonempty=True)

    elif kind == "candidate-manifest":
        for field in (
            "candidate_sha256",
            "contract_sha256",
            "scope_sha256",
            "toolkit_sha256",
            "harness_config_sha256",
            "harness_manifest_sha256",
            "verification_report_sha256",
            "gate_decision_sha256",
            "baseline_sha256",
            "problem_model_sha256",
            "slice_backlog_sha256",
            "active_context_sha256",
            "active_slice_sha256",
            "slice_evaluation_sha256",
            "predecessor_candidate_sha256",
        ):
            ensure_hex64(value[field], field)
        _list(value, "candidate_files", nonempty=True)

    elif kind == "gate-decision":
        ensure_hex64(value["verification_report_sha256"], "verification_report_sha256")
        ensure_hex64(value["candidate_sha256"], "candidate_sha256")
        normalize_rel(value["verification_report"])
        if not isinstance(value["submittable"], bool):
            raise KernelError("gate-decision.submittable 必须是布尔值")
        _list(value, "issues")

    elif kind == "green-point":
        for field in (
            "candidate_sha256",
            "verification_report_sha256",
            "gate_decision_sha256",
        ):
            ensure_hex64(value[field], field)
        if value["predecessor_candidate_sha256"] is not None:
            ensure_hex64(
                value["predecessor_candidate_sha256"],
                "predecessor_candidate_sha256",
            )
        _paths(value, ("candidate_files",))
        normalize_rel(value["snapshot_dir"])
        normalize_rel(value["verification_report"])
        normalize_rel(value["gate_decision"])
        if not isinstance(value["bindings"], dict) or not value["bindings"]:
            raise KernelError("green-point.bindings 必须是非空对象")
        for field, binding in value["bindings"].items():
            ensure_hex64(binding, f"green-point.bindings.{field}")

    elif kind == "codeagent-rehearsal":
        if value["status"] not in {
            "PASS",
            "PARTIAL_PASS",
            "FAIL",
            "INFRA_ERROR",
        }:
            raise KernelError("codeagent-rehearsal.status 无效")
        if value["project_mode"] not in {"GREENFIELD", "EXISTING", "HYBRID"}:
            raise KernelError("codeagent-rehearsal.project_mode 无效")

        def validate_attempt(attempt: Any, label: str) -> None:
            if not isinstance(attempt, dict):
                raise KernelError(f"{label} 必须是对象")
            ensure_keys(
                attempt,
                (
                    "tool",
                    "version",
                    "model",
                    "status",
                    "exit_code",
                    "prompt_sha256",
                    "stdout_path",
                    "stdout_sha256",
                    "stderr_path",
                    "stderr_sha256",
                    "issues",
                ),
                label,
            )
            if attempt["tool"] not in {"opencode", "claude-code", "codeagent"}:
                raise KernelError(f"{label}.tool 无效")
            if attempt["status"] not in {"PASS", "FAIL", "INFRA_ERROR"}:
                raise KernelError(f"{label}.status 无效")
            if not isinstance(attempt["exit_code"], int):
                raise KernelError(f"{label}.exit_code 必须是整数")
            for field in ("prompt_sha256", "stdout_sha256", "stderr_sha256"):
                ensure_hex64(attempt[field], f"{label}.{field}")
            normalize_rel(attempt["stdout_path"])
            normalize_rel(attempt["stderr_path"])
            _list(attempt, "issues")

        validate_attempt(value["primary_attempt"], "primary_attempt")
        if value["fallback_attempt"] is not None:
            validate_attempt(value["fallback_attempt"], "fallback_attempt")
        elif (
            value["primary_attempt"]["status"] == "INFRA_ERROR"
            and value["status"] != "INFRA_ERROR"
        ):
            raise KernelError("主 CodeAgent 基础设施失败后缺少 fallback_attempt")

        workspace = value["workspace"]
        if not isinstance(workspace, dict):
            raise KernelError("codeagent-rehearsal.workspace 必须是对象")
        ensure_keys(
            workspace,
            (
                "initial_candidate_files",
                "changed_files",
                "protected_changes",
                "unexpected_files",
            ),
            "codeagent-rehearsal.workspace",
        )
        _paths(
            workspace,
            (
                "initial_candidate_files",
                "changed_files",
                "protected_changes",
                "unexpected_files",
            ),
        )

        architecture = value["architecture"]
        if not isinstance(architecture, dict):
            raise KernelError("codeagent-rehearsal.architecture 必须是对象")
        ensure_keys(
            architecture,
            (
                "modules",
                "directory_plan",
                "dependency_rules",
                "composition_roots",
                "build_order",
            ),
            "codeagent-rehearsal.architecture",
        )
        for field in (
            "modules",
            "directory_plan",
            "dependency_rules",
            "composition_roots",
            "build_order",
        ):
            _list(
                architecture,
                field,
                nonempty=value["status"] in {"PASS", "PARTIAL_PASS"},
            )

        checks = value["checks"]
        if not isinstance(checks, dict) or set(checks) != {"public", "derived"}:
            raise KernelError("codeagent-rehearsal.checks 必须仅含 public/derived")
        for check_name, check in checks.items():
            if not isinstance(check, dict):
                raise KernelError(f"checks.{check_name} 必须是对象")
            ensure_keys(
                check,
                ("command", "exit_code", "passed", "total", "status", "evidence_paths"),
                f"checks.{check_name}",
            )
            if check["status"] not in {"PASS", "FAIL", "NOT_RUN"}:
                raise KernelError(f"checks.{check_name}.status 无效")
            if not all(
                isinstance(check[field], int)
                for field in ("exit_code", "passed", "total")
            ):
                raise KernelError(f"checks.{check_name} 计数字段必须是整数")
            _paths(check, ("evidence_paths",))
        _list(value, "issues")

        decision = value["decision"]
        if (
            not isinstance(decision, dict)
            or not {"accepted", "rationale"} <= set(decision)
            or not isinstance(decision["accepted"], bool)
        ):
            raise KernelError("codeagent-rehearsal.decision 无效")
        if value["status"] == "PASS":
            successful_attempt = (
                value["fallback_attempt"]
                if value["fallback_attempt"] is not None
                else value["primary_attempt"]
            )
            if successful_attempt["status"] != "PASS":
                raise KernelError("PASS 缺少成功 CodeAgent attempt")
            if any(checks[name]["status"] != "PASS" for name in ("public", "derived")):
                raise KernelError("PASS 要求 public/derived 均通过")
            if workspace["protected_changes"] or workspace["unexpected_files"]:
                raise KernelError("PASS 不允许保护路径或意外文件变化")
            if not decision["accepted"]:
                raise KernelError("PASS 必须 accepted=true")
        elif decision["accepted"]:
            raise KernelError("非 PASS 的 CodeAgent 演练不得 accepted=true")

    elif kind == "round-manifest":
        ensure_hex64(value["participant_source_sha256"], "participant_source_sha256")
        ensure_hex64(value["toolkit_sha256"], "toolkit_sha256")
        if value["active_layout"] not in {".cac", ".opencode"}:
            raise KernelError("round-manifest.active_layout 无效")


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a V3 trust-kernel artifact.")
    parser.add_argument("--kind", choices=sorted(REQUIRED), required=True)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--gate-ready", action="store_true")
    args = parser.parse_args()
    try:
        value = read_json(args.file)
        validate(args.kind, value, gate_ready=args.gate_ready)
        print(f"VALID kind={args.kind} file={args.file}")
        return 0
    except KernelError as exc:
        print(f"INVALID kind={args.kind}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
