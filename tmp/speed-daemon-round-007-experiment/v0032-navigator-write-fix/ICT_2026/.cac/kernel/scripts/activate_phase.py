from __future__ import annotations

import argparse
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
    write_json_atomic,
)
from validate_artifact import validate


ROLE_NAMES = {
    "navigator": ["navigator", "导航员"],
    "integrator": ["integrator", "集成员"],
    "hunter": ["hunter", "猎手"],
}

FIXED_READS = [
    "AGENT.md",
    "VERSION.json",
    ".cac/settings.json",
    ".cac/agents/navigator.md",
    ".cac/agents/integrator.md",
    ".cac/agents/hunter.md",
    ".cac/skills/implement-feature-slice/SKILL.md",
    ".cac/skills/verify-change/SKILL.md",
    ".cac/skills/change-contract/SKILL.md",
]

FIXED_PROTECTED = [
    "AGENT.md",
    "VERSION.json",
    ".cac",
    "workbench/runtime-policy.json",
    "workbench/runs",
    "workbench/candidates",
    "workbench/submit",
]

NAVIGATOR_WRITE_FILES = [
    "workbench/contract.json",
    "workbench/scope-manifest.json",
    "workbench/capabilities.json",
    "workbench/problem-model.json",
    "workbench/slice-backlog.json",
]
NAVIGATOR_WRITE_ROOTS = ["workbench/active"]
HUNTER_WRITE_ROOTS = ["workbench/derived-tests", "workbench/findings"]


def activate(
    root: Path,
    *,
    role: str,
    slice_path: str,
    contract_path: str,
    scope_path: str,
    capabilities_path: str,
    baseline_path: str = "workbench/baseline.json",
    problem_model_path: str = "workbench/problem-model.json",
    slice_backlog_path: str = "workbench/slice-backlog.json",
    output_path: str = "workbench/runtime-policy.json",
) -> dict:
    files = {
        "slice": resolve_inside(root, slice_path, must_exist=True),
        "contract": resolve_inside(root, contract_path, must_exist=True),
        "scope": resolve_inside(root, scope_path, must_exist=True),
        "capabilities": resolve_inside(root, capabilities_path, must_exist=True),
        "baseline": resolve_inside(root, baseline_path, must_exist=True),
        "problem_model": resolve_inside(root, problem_model_path, must_exist=True),
        "slice_backlog": resolve_inside(root, slice_backlog_path, must_exist=True),
    }
    artifacts = {name: read_json(path) for name, path in files.items()}
    validate("slice", artifacts["slice"])
    validate("contract", artifacts["contract"])
    validate("scope", artifacts["scope"])
    validate("capabilities", artifacts["capabilities"])
    validate("baseline", artifacts["baseline"], gate_ready=True)
    validate("problem-model", artifacts["problem_model"], gate_ready=True)
    validate("slice-backlog", artifacts["slice_backlog"], gate_ready=True)

    slice_doc = artifacts["slice"]
    contract = artifacts["contract"]
    scope = artifacts["scope"]
    capabilities = artifacts["capabilities"]
    baseline = artifacts["baseline"]
    problem_model = artifacts["problem_model"]
    slice_backlog = artifacts["slice_backlog"]
    problem_ids = {
        contract["problem_id"],
        scope["problem_id"],
        capabilities["problem_id"],
        baseline["problem_id"],
        problem_model["problem_id"],
        slice_backlog["problem_id"],
    }
    if len(problem_ids) != 1:
        raise KernelError("激活产物 problem_id 不一致")
    if slice_doc["role"] != role:
        raise KernelError(f"Role 不匹配: slice={slice_doc['role']} requested={role}")
    contract_sha256 = sha256_file(files["contract"])
    if slice_doc["contract_sha256"] != contract_sha256:
        raise KernelError(
            "Slice 的 contract_sha256 与当前合同不一致: "
            f"expected={contract_sha256} actual={slice_doc['contract_sha256']}"
        )
    artifact_hashes = {
        "baseline_sha256": sha256_file(files["baseline"]),
        "problem_model_sha256": sha256_file(files["problem_model"]),
        "slice_backlog_sha256": sha256_file(files["slice_backlog"]),
    }
    for field, expected in artifact_hashes.items():
        if slice_doc[field] != expected:
            raise KernelError(
                f"Slice 的 {field} 与当前产物不一致: "
                f"expected={expected} actual={slice_doc[field]}"
            )
    scope_sha256 = sha256_file(files["scope"])
    if problem_model["scope_sha256"] != scope_sha256:
        raise KernelError(
            "Problem Model 未绑定当前 Scope: "
            f"expected={scope_sha256} actual={problem_model['scope_sha256']}"
        )
    if problem_model["baseline_sha256"] != artifact_hashes["baseline_sha256"]:
        raise KernelError(
            "Problem Model 未绑定当前 Baseline: "
            f"expected={artifact_hashes['baseline_sha256']} "
            f"actual={problem_model['baseline_sha256']}"
        )
    if problem_model["contract_sha256"] != slice_doc["contract_sha256"]:
        raise KernelError(
            "Problem Model 未绑定当前合同: "
            f"expected={slice_doc['contract_sha256']} "
            f"actual={problem_model['contract_sha256']}"
        )
    if slice_backlog["contract_sha256"] != slice_doc["contract_sha256"]:
        raise KernelError(
            "Slice Backlog 未绑定当前合同: "
            f"expected={slice_doc['contract_sha256']} "
            f"actual={slice_backlog['contract_sha256']}"
        )
    if slice_backlog["baseline_sha256"] != artifact_hashes["baseline_sha256"]:
        raise KernelError(
            "Slice Backlog 未绑定当前 Baseline: "
            f"expected={artifact_hashes['baseline_sha256']} "
            f"actual={slice_backlog['baseline_sha256']}"
        )
    if (
        slice_backlog["problem_model_sha256"]
        != artifact_hashes["problem_model_sha256"]
    ):
        raise KernelError(
            "Slice Backlog 未绑定当前 Problem Model: "
            f"expected={artifact_hashes['problem_model_sha256']} "
            f"actual={slice_backlog['problem_model_sha256']}"
        )
    context_path = resolve_inside(root, slice_doc["context_pack"], must_exist=True)
    context = read_json(context_path)
    validate("context-pack", context)
    context_pack_sha256 = sha256_file(context_path)
    if slice_doc["context_pack_sha256"] != context_pack_sha256:
        raise KernelError(
            "Slice 的 context_pack_sha256 与当前 Context Pack 不一致: "
            f"expected={context_pack_sha256} "
            f"actual={slice_doc['context_pack_sha256']}"
        )
    if context["contract_sha256"] != slice_doc["contract_sha256"]:
        raise KernelError("Context Pack 与 Slice 绑定的合同不一致")
    for field, expected in artifact_hashes.items():
        if context[field] != expected or slice_doc[field] != expected:
            raise KernelError(f"Context Pack/Slice 的 {field} 不一致")
    if context["backlog_item_id"] != slice_doc["backlog_item_id"]:
        raise KernelError("Context Pack 与 Slice 的 Backlog Item 不一致")
    backlog_items = {item["id"]: item for item in slice_backlog["items"]}
    backlog_item = backlog_items.get(slice_doc["backlog_item_id"])
    if backlog_item is None or backlog_item["status"] not in {"READY", "ACTIVE"}:
        raise KernelError("Slice 引用了不可执行的 Backlog Item")
    unmet = [
        dependency
        for dependency in backlog_item["depends_on"]
        if backlog_items[dependency]["status"] != "DONE"
    ]
    if unmet:
        raise KernelError(f"Slice 的 Backlog 前置未完成: {unmet}")
    if set(slice_doc["requirement_ids"]) - set(backlog_item["requirement_ids"]):
        raise KernelError("Slice Requirement 超出 Backlog Item")
    if set(slice_doc["module_ids"]) - set(backlog_item["module_ids"]):
        raise KernelError("Slice 模块超出 Backlog Item")
    if set(slice_doc["business_chain_ids"]) - set(
        backlog_item["business_chain_ids"]
    ):
        raise KernelError("Slice 业务链超出 Backlog Item")
    model_module_ids = {item["id"] for item in problem_model["modules"]}
    model_chains = {item["id"]: item for item in problem_model["business_chains"]}
    model_chain_ids = set(model_chains)
    if set(slice_doc["module_ids"]) - model_module_ids:
        raise KernelError("Slice 引用了 Problem Model 未知模块")
    if set(slice_doc["business_chain_ids"]) - model_chain_ids:
        raise KernelError("Slice 引用了 Problem Model 未知业务链")
    if set(context["module_ids"]) != set(slice_doc["module_ids"]):
        raise KernelError("Context Pack 与 Slice 模块集合不一致")
    if set(context["business_chain_ids"]) != set(slice_doc["business_chain_ids"]):
        raise KernelError("Context Pack 与 Slice 业务链集合不一致")
    if set(context["requirement_ids"]) != set(slice_doc["requirement_ids"]):
        raise KernelError("Context Pack 与 Slice Requirement 集合不一致")
    reference_fields = {
        "interface_ids": "interfaces",
        "state_machine_ids": "state_machines",
        "transaction_boundary_ids": "transaction_boundaries",
        "event_chain_ids": "event_chains",
        "risk_ids": "risks",
    }
    selected_modules = set(slice_doc["module_ids"])
    for context_field, model_field in reference_fields.items():
        known_ids = {item["id"] for item in problem_model[model_field]}
        unknown_ids = set(context[context_field]) - known_ids
        if unknown_ids:
            raise KernelError(
                f"Context Pack 的 {context_field} 引用未知 ID: {sorted(unknown_ids)}"
            )
    selected_chains = [
        model_chains[item] for item in slice_doc["business_chain_ids"]
    ]
    if set(slice_doc["requirement_ids"]) - {
        req for chain in selected_chains for req in chain["requirement_ids"]
    }:
        raise KernelError("Slice Requirement 未被所选端到端业务链覆盖")
    if selected_modules - {
        module for chain in selected_chains for module in chain["module_ids"]
    }:
        raise KernelError("Slice 模块未被所选端到端业务链覆盖")
    interfaces = {
        item["id"]: item for item in problem_model["interfaces"]
    }
    for interface_id in context["interface_ids"]:
        interface = interfaces[interface_id]
        involved = {interface["provider_module_id"], *interface["consumer_module_ids"]}
        if involved - selected_modules:
            raise KernelError(f"接口 {interface_id} 的关联模块未完整进入 Slice")
    state_machines = {
        item["id"]: item for item in problem_model["state_machines"]
    }
    for machine_id in context["state_machine_ids"]:
        if state_machines[machine_id]["module_id"] not in selected_modules:
            raise KernelError(f"状态机 {machine_id} 的模块未进入 Slice")
    for model_field, context_field in (
        ("transaction_boundaries", "transaction_boundary_ids"),
        ("event_chains", "event_chain_ids"),
    ):
        indexed = {item["id"]: item for item in problem_model[model_field]}
        for item_id in context[context_field]:
            if set(indexed[item_id]["module_ids"]) - selected_modules:
                raise KernelError(f"{context_field} 中 {item_id} 的模块未完整进入 Slice")
    if set(context["risk_ids"]) - set(backlog_item["risk_ids"]):
        raise KernelError("Context Pack 风险超出 Backlog Item")
    if set(slice_doc["focused_check_ids"]) - set(
        backlog_item["acceptance_check_ids"]
    ):
        raise KernelError("Slice focused 检查未被 Backlog Item 验收覆盖")
    context_file_count = 0
    context_bytes = 0
    for item in context["context_files"]:
        target = resolve_inside(root, item["path"], must_exist=False)
        if not target.exists():
            if (
                item["path"] in set(context["owns"])
                and item["path"] in set(slice_doc["allowed_write_paths"])
            ):
                # A greenfield Slice may own and create a planned production
                # file. All read-only/context-only materials remain mandatory.
                continue
            raise KernelError(f"路径不存在: {item['path']}")
        paths = [target] if target.is_file() else [path for path in target.rglob("*") if path.is_file()]
        for path in paths:
            if any(
                marker in part.lower()
                for part in path.parts
                for marker in (
                    "judge",
                    "hidden",
                    "reference_solution",
                    "reference-solution",
                )
            ):
                raise KernelError(f"Context Pack 包含禁止材料路径: {path}")
            context_file_count += 1
            context_bytes += path.stat().st_size
    if context_file_count > context["budget"]["max_files"]:
        raise KernelError(
            f"Context Pack 实际文件数 {context_file_count} 超过预算 "
            f"{context['budget']['max_files']}"
        )
    if context_bytes > context["budget"]["max_bytes"]:
        raise KernelError(
            f"Context Pack 实际字节数 {context_bytes} 超过预算 "
            f"{context['budget']['max_bytes']}"
        )

    known_requirements = {item["id"] for item in contract["requirements"]}
    requested = set(slice_doc["requirement_ids"])
    if not requested <= known_requirements:
        raise KernelError(f"Slice 引用了未知 Requirement: {sorted(requested-known_requirements)}")
    if requested & set(slice_doc["forbidden_requirement_ids"]):
        raise KernelError("Slice 的允许与禁止 Requirement 相交")
    if set(slice_doc["allowed_check_ids"]) - set(capabilities["commands"]):
        raise KernelError("Slice 引用了未注册 check-id")
    if set(slice_doc["allowed_check_ids"]) - set(context["allowed_check_ids"]):
        raise KernelError("Slice 检查未包含在 Context Pack 中")
    if not set(slice_doc["regression_check_ids"]) <= set(
        slice_doc["allowed_check_ids"]
    ):
        raise KernelError("Slice 回归检查未包含在允许检查中")

    current_candidate_sha = tree_sha256(
        root, enumerate_scope_files(root, scope)
    )
    predecessor = context["predecessor_green_point"]
    expected_predecessor = baseline["candidate_sha256"]
    baseline_snapshot = resolve_inside(
        root, baseline["snapshot_dir"], must_exist=True
    )
    if (
        tree_sha256(baseline_snapshot, baseline["candidate_files"])
        != baseline["candidate_sha256"]
    ):
        raise KernelError("Baseline 源码快照已变化")
    if predecessor is not None:
        predecessor_path = resolve_inside(
            root, predecessor["path"], must_exist=True
        )
        if not predecessor_path.is_file():
            raise KernelError(
                "predecessor_green_point.path 必须指向 Green Point JSON 文件；"
                "首个 Slice 直接继承 Baseline 时必须设为 null，不能填写 Baseline 快照目录"
            )
        if sha256_file(predecessor_path) != predecessor["sha256"]:
            raise KernelError("Predecessor Green Point 哈希已变化")
        green_point = read_json(predecessor_path)
        validate("green-point", green_point)
        if green_point["candidate_sha256"] != predecessor["candidate_sha256"]:
            raise KernelError("Predecessor Green Point 候选绑定不一致")
        report_path = resolve_inside(
            root, green_point["verification_report"], must_exist=True
        )
        decision_path = resolve_inside(
            root, green_point["gate_decision"], must_exist=True
        )
        if sha256_file(report_path) != green_point["verification_report_sha256"]:
            raise KernelError("Predecessor Green Point 报告证据已变化")
        if sha256_file(decision_path) != green_point["gate_decision_sha256"]:
            raise KernelError("Predecessor Green Point Gate 证据已变化")
        report = read_json(report_path)
        decision = read_json(decision_path)
        validate("verification-report", report)
        validate("gate-decision", decision)
        if (
            decision["submittable"] is not True
            or decision["candidate_sha256"] != green_point["candidate_sha256"]
            or decision["bindings"] != green_point["bindings"]
            or report["candidate_sha256"] != green_point["candidate_sha256"]
            or report["bindings"] != green_point["bindings"]
        ):
            raise KernelError("Predecessor Green Point 不具备一致的绿色证据")
        green_snapshot = resolve_inside(
            root, green_point["snapshot_dir"], must_exist=True
        )
        if (
            tree_sha256(green_snapshot, green_point["candidate_files"])
            != green_point["candidate_sha256"]
        ):
            raise KernelError("Predecessor Green Point 源码快照已变化")
        expected_predecessor = green_point["candidate_sha256"]
    if slice_doc["predecessor_candidate_sha256"] != expected_predecessor:
        raise KernelError("Slice predecessor_candidate_sha256 不正确")
    if current_candidate_sha != expected_predecessor:
        raise KernelError("当前候选不是 Baseline/Last Green，拒绝在红色候选上继续")

    context_paths = {normalize_rel(item["path"]) for item in context["context_files"]}
    slice_reads = {normalize_rel(item) for item in slice_doc["allowed_read_paths"]}
    planned_slice_writes = {
        normalize_rel(item) for item in slice_doc["allowed_write_paths"]
    }
    if not slice_reads <= context_paths | planned_slice_writes | set(FIXED_READS) | {
        normalize_rel(contract_path),
        normalize_rel(scope_path),
        normalize_rel(capabilities_path),
        normalize_rel(baseline_path),
        normalize_rel(problem_model_path),
        normalize_rel(slice_backlog_path),
        normalize_rel(slice_path),
        normalize_rel(slice_doc["context_pack"]),
    }:
        raise KernelError("Slice allowed_read_paths 超出 Context Pack")

    candidate_files = scope["candidate_files"]
    candidate_roots = scope["candidate_roots"]
    derived_roots = scope["derived_test_roots"]
    writes = [normalize_rel(item) for item in slice_doc["allowed_write_paths"]]
    owns = {normalize_rel(item) for item in context["owns"]}
    must_not_change = {
        normalize_rel(item) for item in context["must_not_change"]
    }
    if set(writes) - owns:
        raise KernelError("Slice 允许写集超出 Context Pack owns")
    if set(writes) & must_not_change:
        raise KernelError("Slice 允许写集与 must_not_change 相交")
    directory_plan = problem_model["architecture"]["directory_plan"]
    slice_requirement_ids = set(slice_doc["requirement_ids"])
    for write_path in writes:
        matching_plan = [
            entry
            for entry in directory_plan
            if set(entry["module_ids"]) & selected_modules
            and set(entry["requirement_ids"]) & slice_requirement_ids
            and path_matches(
                write_path,
                [entry["path"]] if entry["kind"] == "file" else [],
                [entry["path"]] if entry["kind"] == "directory" else [],
            )
        ]
        if not matching_plan:
            raise KernelError(
                f"Slice 写路径未被所选模块的目录计划授权: {write_path}"
            )
    if role == "navigator":
        for item in writes:
            if not path_matches(item, NAVIGATOR_WRITE_FILES, NAVIGATOR_WRITE_ROOTS):
                raise KernelError(f"Navigator 写集超出合同/Context 治理范围: {item}")
    if role == "integrator":
        for item in writes:
            if not path_matches(item, candidate_files, candidate_roots):
                raise KernelError(f"Integrator 写集超出候选 Scope: {item}")
    if role == "hunter":
        for item in writes:
            if not path_matches(
                item, [], sorted(set(derived_roots + HUNTER_WRITE_ROOTS))
            ):
                raise KernelError(
                    f"Hunter 写集只能位于 derived-test 或 findings 范围: {item}"
                )

    fixed_artifacts = [
        normalize_rel(contract_path),
        normalize_rel(scope_path),
        normalize_rel(capabilities_path),
        normalize_rel(baseline_path),
        normalize_rel(problem_model_path),
        normalize_rel(slice_backlog_path),
        normalize_rel(slice_path),
        normalize_rel(slice_doc["context_pack"]),
    ]
    allowed_reads = sorted(set(FIXED_READS + fixed_artifacts + list(slice_reads)))
    protected = sorted(set(FIXED_PROTECTED + scope["protected_paths"]))
    policy = {
        "schema_version": 3,
        "phase_id": slice_doc["slice_id"],
        "role": role,
        "role_names": ROLE_NAMES[role],
        "slice_sha256": sha256_file(files["slice"]),
        "allowed_read_paths": allowed_reads,
        "allowed_write_paths": writes,
        "allowed_check_ids": sorted(set(slice_doc["allowed_check_ids"])),
        "max_read_events": context["budget"]["max_read_events"],
        "protected_paths": protected,
    }
    validate("runtime-policy", policy)
    output = resolve_inside(root, output_path)
    write_json_atomic(output, policy)
    return policy


def main() -> int:
    parser = argparse.ArgumentParser(description="Activate one Role/Slice runtime policy.")
    parser.add_argument("--role", choices=sorted(ROLE_NAMES), required=True)
    parser.add_argument("--slice", default="workbench/active/slice.json")
    parser.add_argument("--contract", default="workbench/contract.json")
    parser.add_argument("--scope", default="workbench/scope-manifest.json")
    parser.add_argument("--capabilities", default="workbench/capabilities.json")
    parser.add_argument("--baseline", default="workbench/baseline.json")
    parser.add_argument("--problem-model", default="workbench/problem-model.json")
    parser.add_argument("--slice-backlog", default="workbench/slice-backlog.json")
    parser.add_argument("--output", default="workbench/runtime-policy.json")
    args = parser.parse_args()
    try:
        root = workspace_root()
        policy = activate(
            root,
            role=args.role,
            slice_path=args.slice,
            contract_path=args.contract,
            scope_path=args.scope,
            capabilities_path=args.capabilities,
            baseline_path=args.baseline,
            problem_model_path=args.problem_model,
            slice_backlog_path=args.slice_backlog,
            output_path=args.output,
        )
        print(
            "PHASE_ACTIVE "
            f"phase={policy['phase_id']} role={policy['role']} "
            f"read_budget={policy['max_read_events']}"
        )
        return 0
    except KernelError as exc:
        print(f"PHASE_BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
