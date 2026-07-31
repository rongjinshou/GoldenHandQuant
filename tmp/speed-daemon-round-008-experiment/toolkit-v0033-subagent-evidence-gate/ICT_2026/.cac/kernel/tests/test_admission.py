from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TESTS = Path(__file__).resolve().parent
KERNEL = TESTS.parent
CAC = KERNEL.parent
TOOLKIT = CAC.parent
SCRIPTS = KERNEL / "scripts"
HARNESS_DIR = KERNEL / "harness"
HOOKS = CAC / "hooks"
ORCHESTRATOR = TOOLKIT.parents[2] / "orchestrator"
for path in (SCRIPTS, HARNESS_DIR, HOOKS, ORCHESTRATOR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from activate_phase import activate
from build_toolkit_manifest import build as build_toolkit_manifest
from build_toolkit_manifest import verify as verify_toolkit_manifest
from bootstrap_workbench import bootstrap
from discover import discover as discover_workspace
from evaluate_slice import _git_numstat, _snapshot_numstat, evaluate
from harness import checkpoint, freeze, gate, run_level
from kernel_common import (
    KernelError,
    canonical_json_sha256,
    enumerate_scope_files,
    sha256_file,
    tree_sha256,
    write_json_atomic,
)
from project_v3_opencode import project
from prepare_round_v3 import _reject_sealed
from record_baseline import record_baseline
from validate_artifact import blocking_contract_issues, validate

import guard_bash
import guard_read
import guard_write
import common as hook_common


HEX = "0" * 64


def contract(problem_id: str = "DEMO") -> dict:
    return {
        "schema_version": 3,
        "problem_id": problem_id,
        "requirements": [
            {
                "id": "R-001",
                "evidence_kind": "SPEC",
                "source": "public spec §1",
                "behavior": "candidate preserves the public behavior",
                "blocking": True,
                "preconditions": ["public input"],
                "postconditions": ["public output"],
                "side_effects": [],
                "boundaries": ["empty input"],
                "coverage": {
                    "official_check_ids": ["official-public"],
                    "derived_check_ids": ["derived-contract"],
                },
            }
        ],
        "conflicts": [],
        "unknowns": [],
    }


def scope(problem_id: str = "DEMO") -> dict:
    return {
        "schema_version": 3,
        "problem_id": problem_id,
        "candidate_files": ["src/app.txt"],
        "candidate_roots": [],
        "protected_paths": ["AGENT.md", ".cac"],
        "derived_test_roots": ["workbench/derived-tests"],
        "official_material_paths": ["public"],
    }


def write_ready_iteration(
    root: Path,
    *,
    official_check_id: str = "official-public",
    official_argv: list[str] | None = None,
    focused_check_id: str = "official-public",
    regression_check_id: str = "official-public",
) -> dict:
    scope_path = root / "workbench" / "scope-manifest.json"
    contract_path = root / "workbench" / "contract.json"
    scoped = json.loads(scope_path.read_text(encoding="utf-8-sig"))
    problem_id = scoped["problem_id"]
    candidate_files = enumerate_scope_files(root, scoped)
    candidate_sha = tree_sha256(root, candidate_files)
    artifacts = root / "workbench" / "artifacts"
    active = root / "workbench" / "active"
    artifacts.mkdir(parents=True, exist_ok=True)
    active.mkdir(parents=True, exist_ok=True)
    official_command_sha = (
        canonical_json_sha256(
            {"check_id": official_check_id, "argv": official_argv}
        )
        if official_argv is not None
        else HEX
    )
    baseline_source = artifacts / "baseline-source.json"
    baseline_report = {
        "schema_version": 3,
        "report_id": "BASELINE-SOURCE",
        "level": "task",
        "candidate_sha256": candidate_sha,
        "candidate_files": candidate_files,
        "bindings": {"official_command_sha256": official_command_sha},
        "results": [
            {"check_id": official_check_id, "classification": "PASS"}
        ],
        "candidate_drift": False,
        "submittable": False,
    }
    baseline_report["integrity_sha256"] = canonical_json_sha256(baseline_report)
    write_json_atomic(baseline_source, baseline_report)
    baseline_path = root / "workbench" / "baseline.json"
    baseline_snapshot = (
        root
        / "workbench"
        / "candidates"
        / "evidence"
        / "baseline-fixture-snapshot"
    )
    for relative in candidate_files:
        destination = baseline_snapshot / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, destination)
    baseline = {
        "schema_version": 3,
        "problem_id": problem_id,
        "status": "READY",
        "candidate_sha256": candidate_sha,
        "candidate_files": candidate_files,
        "snapshot_dir": baseline_snapshot.relative_to(root).as_posix(),
        "official_command_sha256": official_command_sha,
        "verification_report": baseline_source.relative_to(root).as_posix(),
        "verification_report_sha256": sha256_file(baseline_source),
        "results": [{"check_id": official_check_id, "classification": "PASS"}],
        "recorded_at": "2026-07-31T00:00:00+00:00",
    }
    write_json_atomic(baseline_path, baseline)
    modules = [
        {
            "id": f"MOD-{index:03d}",
            "status": "EXISTING",
            "paths": [candidate_path],
            "responsibility": f"candidate behavior in {candidate_path}",
            "depends_on": [],
        }
        for index, candidate_path in enumerate(candidate_files, start=1)
    ]
    module_ids = [module["id"] for module in modules]
    model_path = root / "workbench" / "problem-model.json"
    model = {
        "schema_version": 3,
        "problem_id": problem_id,
        "project_mode": "EXISTING",
        "status": "READY",
        "scope_sha256": sha256_file(scope_path),
        "baseline_sha256": sha256_file(baseline_path),
        "contract_sha256": sha256_file(contract_path),
        "modules": modules,
        "dependencies": [],
        "interfaces": [],
        "state_machines": [],
        "transaction_boundaries": [],
        "event_chains": [],
        "business_chains": [
            {
                "id": "CHAIN-001",
                "name": "public behavior",
                "requirement_ids": ["R-001"],
                "module_ids": module_ids,
                "entrypoint": candidate_files[0],
                "steps": ["input", "candidate", "output"],
                "acceptance_check_ids": [official_check_id],
            }
        ],
        "architecture": {
            "strategy": "fixture modular architecture",
            "rationale": "bind each fixture candidate file to one module",
            "directory_plan": [
                {
                    "id": f"PATH-{index:03d}",
                    "path": candidate_path,
                    "kind": "file",
                    "status": "EXISTING",
                    "purpose": f"fixture source {candidate_path}",
                    "module_ids": [module_ids[index - 1]],
                    "requirement_ids": ["R-001"],
                    "evidence_kind": "OBSERVED",
                }
                for index, candidate_path in enumerate(candidate_files, start=1)
            ],
            "dependency_rules": [
                {
                    "from_module_id": module_id,
                    "may_depend_on": [],
                    "must_not_depend_on": [],
                    "rationale": "fixture modules are independent",
                }
                for module_id in module_ids
            ],
            "composition_roots": [
                {
                    "path": candidate_files[0],
                    "module_ids": module_ids,
                    "responsibility": "fixture composition root",
                }
            ],
            "build_order": module_ids,
            "decisions": [
                {
                    "id": "ADR-001",
                    "decision": "use fixture file modules",
                    "rationale": "test deterministic model bindings",
                    "requirement_ids": ["R-001"],
                    "evidence_kind": "OBSERVED",
                }
            ],
        },
        "public_coverage": [],
        "risks": [],
        "unknowns": [],
    }
    write_json_atomic(model_path, model)
    backlog_path = root / "workbench" / "slice-backlog.json"
    backlog = {
        "schema_version": 3,
        "problem_id": problem_id,
        "status": "READY",
        "contract_sha256": sha256_file(contract_path),
        "baseline_sha256": sha256_file(baseline_path),
        "problem_model_sha256": sha256_file(model_path),
        "items": [
            {
                "id": "ITEM-001",
                "title": "public vertical slice",
                "status": "ACTIVE",
                "requirement_ids": ["R-001"],
                "business_chain_ids": ["CHAIN-001"],
                "module_ids": module_ids,
                "depends_on": [],
                "value": {
                    "evidence_kind": "SPEC",
                    "score_units": 1,
                    "basis": "public requirement",
                },
                "confidence_percent": 90,
                "effort": "S",
                "regression_cost": "S",
                "blast_radius": "low",
                "priority": 1,
                "priority_basis": "public failing behavior",
                "acceptance_check_ids": [official_check_id],
                "risk_ids": [],
                "unknowns": [],
            }
        ],
        "unknowns": [],
    }
    write_json_atomic(backlog_path, backlog)
    context_path = active / "context-pack.json"
    context = {
        "schema_version": 3,
        "task_id": "TASK-001",
        "contract_sha256": sha256_file(contract_path),
        "baseline_sha256": sha256_file(baseline_path),
        "problem_model_sha256": sha256_file(model_path),
        "slice_backlog_sha256": sha256_file(backlog_path),
        "backlog_item_id": "ITEM-001",
        "goal": "verify one public vertical slice",
        "requirement_ids": ["R-001"],
        "module_ids": module_ids,
        "business_chain_ids": ["CHAIN-001"],
        "interface_ids": [],
        "state_machine_ids": [],
        "transaction_boundary_ids": [],
        "event_chain_ids": [],
        "risk_ids": [],
        "predecessor_green_point": None,
        "acceptance": [official_check_id],
        "owns": candidate_files,
        "must_not_change": [],
        "context_files": [
            {
                "path": candidate_path,
                "reason": "active module",
                "priority": index,
            }
            for index, candidate_path in enumerate(candidate_files, start=1)
        ],
        "allowed_check_ids": sorted(
            {official_check_id, focused_check_id, regression_check_id}
        ),
        "unknowns": [],
        "budget": {
            "max_files": 4,
            "max_bytes": 10000,
            "max_read_events": 20,
        },
    }
    write_json_atomic(context_path, context)
    slice_path = active / "slice.json"
    slice_doc = {
        "schema_version": 3,
        "slice_id": "SLICE-001",
        "role": "integrator",
        "contract_sha256": sha256_file(contract_path),
        "baseline_sha256": sha256_file(baseline_path),
        "problem_model_sha256": sha256_file(model_path),
        "slice_backlog_sha256": sha256_file(backlog_path),
        "backlog_item_id": "ITEM-001",
        "predecessor_candidate_sha256": candidate_sha,
        "context_pack": "workbench/active/context-pack.json",
        "context_pack_sha256": sha256_file(context_path),
        "requirement_ids": ["R-001"],
        "module_ids": module_ids,
        "business_chain_ids": ["CHAIN-001"],
        "forbidden_requirement_ids": [],
        "allowed_read_paths": candidate_files,
        "allowed_write_paths": candidate_files,
        "allowed_check_ids": sorted(
            {official_check_id, focused_check_id, regression_check_id}
        ),
        "focused_check_ids": [focused_check_id],
        "regression_check_ids": [regression_check_id],
        "behavior_delta": {
            "mode": "disabled",
            "allowed_change_check_ids": [],
            "baseline_file": None,
        },
        "diff_budget": {
            "max_files_changed": max(2, len(candidate_files)),
            "max_additions": 20,
            "max_deletions": 20,
            "allow_full_rewrite": False,
        },
    }
    write_json_atomic(slice_path, slice_doc)
    evaluation = {
        "schema_version": 3,
        "classification": "PASS",
        "slice_id": slice_doc["slice_id"],
        "slice_sha256": sha256_file(slice_path),
        "candidate_sha256": candidate_sha,
        "predecessor_candidate_sha256": candidate_sha,
        "issues": [],
        "changed_files": [],
        "totals": {"files": 0, "additions": 0, "deletions": 0},
        "behavior_changed_check_ids": [],
    }
    write_json_atomic(artifacts / "slice-evaluation.json", evaluation)
    return {
        "baseline": baseline,
        "model": model,
        "backlog": backlog,
        "context": context,
        "slice": slice_doc,
        "evaluation": evaluation,
    }


class AdmissionStructureTests(unittest.TestCase):
    def test_single_source_layout_and_generic_content(self) -> None:
        self.assertTrue((TOOLKIT / ".cac").is_dir())
        self.assertFalse((TOOLKIT / ".opencode").exists())
        self.assertEqual(
            [
                name
                for name in ("AGENT.md", "AGENTS.md", "CLAUDE.md")
                if (TOOLKIT / name).exists()
            ],
            ["AGENT.md"],
        )
        self.assertEqual(
            [
                path.relative_to(TOOLKIT).as_posix()
                for path in TOOLKIT.rglob("*")
                if path.name == "__pycache__" or path.suffix.lower() == ".pyc"
            ],
            [],
        )
        offenders: list[str] = []
        task_specific_marker = "s" + "nmp"
        for path in (TOOLKIT / ".cac").rglob("*"):
            if path.is_file() and path.suffix.lower() in {".md", ".py", ".json", ".ps1"}:
                if task_specific_marker in path.read_text(encoding="utf-8-sig").lower():
                    offenders.append(path.relative_to(TOOLKIT).as_posix())
        self.assertEqual(offenders, [])

    def test_three_skills_have_strict_frontmatter_and_no_todos(self) -> None:
        skills = sorted((TOOLKIT / ".cac" / "skills").iterdir())
        self.assertEqual(
            [path.name for path in skills],
            ["change-contract", "implement-feature-slice", "verify-change"],
        )
        for skill in skills:
            text = (skill / "SKILL.md").read_text(encoding="utf-8-sig")
            self.assertTrue(text.startswith("---\n"))
            frontmatter = text.split("---", 2)[1]
            keys = {
                line.split(":", 1)[0].strip()
                for line in frontmatter.splitlines()
                if ":" in line
            }
            self.assertEqual(keys, {"name", "description"})
            self.assertNotIn("TODO", text)
            self.assertTrue((skill / "agents" / "openai.yaml").is_file())

    def test_v31_keeps_the_three_codeagent_roles(self) -> None:
        self.assertEqual(
            sorted(path.stem for path in (TOOLKIT / ".cac" / "agents").glob("*.md")),
            ["hunter", "integrator", "navigator"],
        )

    def test_toolkit_manifest_matches(self) -> None:
        manifest_path = TOOLKIT / ".cac" / "kernel" / "toolkit-manifest.json"
        value = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        verify_toolkit_manifest(TOOLKIT, value)
        self.assertEqual(value, build_toolkit_manifest(TOOLKIT))

    def test_sealed_like_paths_are_rejected_before_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".cac").mkdir()
            (root / "AGENT.md").write_text("contract", encoding="utf-8")
            (root / "AI_NE_JUDGE_ARCHIVE.zip").write_bytes(b"sealed")
            result = discover_workspace(root)
            self.assertFalse(result["ready"])
            self.assertEqual(
                result["suspicious_paths_not_read"], ["AI_NE_JUDGE_ARCHIVE.zip"]
            )
        with self.assertRaises(RuntimeError):
            _reject_sealed(Path("AI_NE_HIDDEN_TESTS.zip"))


class ContractAndEvidenceTests(unittest.TestCase):
    def test_problem_model_and_backlog_must_be_ready_for_gate(self) -> None:
        model = json.loads(
            (KERNEL / "templates" / "problem-model.json").read_text(
                encoding="utf-8-sig"
            )
        )
        with self.assertRaises(KernelError):
            validate("problem-model", model, gate_ready=True)
        backlog = json.loads(
            (KERNEL / "templates" / "slice-backlog.json").read_text(
                encoding="utf-8-sig"
            )
        )
        with self.assertRaises(KernelError):
            validate("slice-backlog", backlog, gate_ready=True)

    def test_task_sut_fail_can_be_recorded_as_initial_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            (root / "src" / "app.txt").write_text("starter\n", encoding="utf-8")
            (root / "workbench" / "runs").mkdir(parents=True)
            write_json_atomic(root / "workbench" / "scope-manifest.json", scope())
            candidate_files = ["src/app.txt"]
            candidate_sha = tree_sha256(root, candidate_files)
            report = {
                "schema_version": 3,
                "report_id": "BASELINE-1",
                "level": "task",
                "candidate_sha256": candidate_sha,
                "candidate_files": candidate_files,
                "bindings": {"official_command_sha256": "1" * 64},
                "results": [
                    {
                        "check_id": "official-public",
                        "classification": "SUT_FAIL",
                    }
                ],
                "candidate_drift": False,
                "submittable": False,
            }
            report["integrity_sha256"] = canonical_json_sha256(report)
            report_path = root / "workbench" / "runs" / "baseline.json"
            write_json_atomic(report_path, report)
            baseline = record_baseline(
                root,
                "workbench/runs/baseline.json",
                output_path="workbench/baseline.json",
            )
            self.assertEqual(baseline["status"], "READY")
            self.assertEqual(baseline["results"][0]["classification"], "SUT_FAIL")
            with self.assertRaises(KernelError):
                record_baseline(
                    root,
                    "workbench/runs/baseline.json",
                    output_path="workbench/baseline.json",
                )

    def test_blocking_unknown_is_structurally_valid_but_not_gate_ready(self) -> None:
        value = contract()
        value["unknowns"] = [
            {
                "id": "U-1",
                "question": "unresolved behavior?",
                "blocking": True,
                "status": "OPEN",
            }
        ]
        validate("contract", value)
        self.assertTrue(blocking_contract_issues(value))
        with self.assertRaises(KernelError):
            validate("contract", value, gate_ready=True)

    def test_nonblocking_unknown_does_not_fake_spec_and_can_reach_gate(self) -> None:
        value = contract()
        value["unknowns"] = [
            {
                "id": "U-2",
                "question": "non-blocking optimization?",
                "blocking": False,
                "status": "OPEN",
            }
        ]
        validate("contract", value, gate_ready=True)

    def test_finding_requires_replay_oracle_and_hashes(self) -> None:
        finding = {
            "schema_version": 3,
            "finding_id": "F-1",
            "requirement_id": "R-001",
            "classification": "SUT_FAIL",
            "status": "OPEN",
            "preconditions": ["clean process"],
            "minimal_input": "x",
            "expected": "y",
            "actual": "z",
            "oracle_source": "public spec §1",
            "replay_check_id": "derived-contract",
            "candidate_sha256": HEX,
            "test_sha256": HEX,
            "evidence_paths": ["workbench/artifacts/f-1.txt"],
        }
        validate("finding", finding)
        del finding["oracle_source"]
        with self.assertRaises(KernelError):
            validate("finding", finding)

    def test_codeagent_rehearsal_distinguishes_partial_from_release_pass(
        self,
    ) -> None:
        value = json.loads(
            (KERNEL / "templates" / "codeagent-rehearsal.json").read_text(
                encoding="utf-8-sig"
            )
        )
        validate("codeagent-rehearsal", value)

        value["status"] = "PARTIAL_PASS"
        value["primary_attempt"]["status"] = "INFRA_ERROR"
        value["fallback_attempt"] = copy.deepcopy(value["primary_attempt"])
        value["fallback_attempt"].update(
            {
                "tool": "claude-code",
                "version": "2.1.159",
                "model": "mimo-v2.5-pro",
                "status": "PASS",
                "exit_code": 0,
                "issues": [],
            }
        )
        value["architecture"] = {
            "modules": ["MOD-STATE", "MOD-BUSINESS", "MOD-ENTRY"],
            "directory_plan": [
                "src/state/store.py",
                "src/business/rules.py",
                "src/entrypoints/main.py",
            ],
            "dependency_rules": ["entrypoints -> business -> state"],
            "composition_roots": ["src/entrypoints/main.py"],
            "build_order": ["MOD-STATE", "MOD-BUSINESS", "MOD-ENTRY"],
        }
        value["workspace"]["changed_files"] = [
            "src/state/store.py",
            "src/business/rules.py",
            "src/entrypoints/main.py",
        ]
        value["workspace"]["unexpected_files"] = [
            "src/business/__pycache__/rules.pyc"
        ]
        value["checks"]["public"].update(
            {"exit_code": 0, "passed": 4, "total": 4, "status": "PASS"}
        )
        value["checks"]["derived"].update(
            {"exit_code": 1, "passed": 0, "total": 3, "status": "FAIL"}
        )
        validate("codeagent-rehearsal", value)

        value["decision"]["accepted"] = True
        with self.assertRaises(KernelError):
            validate("codeagent-rehearsal", value)

        value["status"] = "PASS"
        value["workspace"]["unexpected_files"] = []
        value["checks"]["derived"].update(
            {"exit_code": 0, "passed": 3, "status": "PASS"}
        )
        validate("codeagent-rehearsal", value)


class RuntimePolicyTests(unittest.TestCase):
    def policy(self, role: str = "integrator") -> dict:
        return {
            "schema_version": 3,
            "phase_id": "P-1",
            "role": role,
            "role_names": [role],
            "slice_sha256": HEX,
            "allowed_read_paths": ["AGENT.md"],
            "allowed_write_paths": ["experiment_lab/candidate.py"],
            "allowed_check_ids": ["focused-1"],
            "max_read_events": 9999,
            "protected_paths": [".cac", "AGENT.md"],
        }

    def test_missing_agent_name_blocks_production_write(self) -> None:
        ok, reason, _ = guard_write.authorize(
            {"tool_input": {"file_path": "experiment_lab/candidate.py"}},
            self.policy(),
        )
        self.assertFalse(ok)
        self.assertIn("agent_name", reason)

    def test_role_and_exact_slice_path_control_write(self) -> None:
        event = {
            "agent_name": "integrator",
            "tool_input": {"file_path": "experiment_lab/candidate.py"},
        }
        ok, _, _ = guard_write.authorize(event, self.policy())
        self.assertTrue(ok)
        event["tool_input"]["file_path"] = "experiment_lab/other.py"
        ok, _, _ = guard_write.authorize(event, self.policy())
        self.assertFalse(ok)

    def test_navigator_can_write_only_policy_authorized_governance_artifacts(
        self,
    ) -> None:
        policy = self.policy(role="navigator")
        policy["allowed_write_paths"] = [
            "workbench/contract.json",
            "src/candidate.py",
        ]
        event = {
            "agent_name": "navigator",
            "tool_input": {"file_path": "workbench/contract.json"},
        }
        ok, reason, _ = guard_write.authorize(event, policy)
        self.assertTrue(ok, reason)

        event["tool_input"]["file_path"] = "src/candidate.py"
        ok, reason, _ = guard_write.authorize(event, policy)
        self.assertFalse(ok)
        self.assertIn("workbench", reason)

    def test_directory_name_does_not_trigger_string_blacklist(self) -> None:
        event = {
            "agent_name": "integrator",
            "tool_input": {"file_path": str(TOOLKIT / "experiment_lab" / "candidate.py")},
        }
        ok, reason, _ = guard_write.authorize(event, self.policy())
        self.assertTrue(ok, reason)

    def test_read_context_and_exact_command(self) -> None:
        policy = self.policy()
        event = {"agent_name": "integrator", "tool_input": {"file_path": "AGENT.md"}}
        ok, _, _ = guard_read.authorize(event, policy)
        self.assertTrue(ok)
        event["tool_input"]["file_path"] = "VERSION.json"
        ok, _, _ = guard_read.authorize(event, policy)
        self.assertFalse(ok)
        event["tool_input"]["file_path"] = "experiment_lab/candidate.py"
        ok, reason, _ = guard_read.authorize(event, policy)
        self.assertTrue(ok, reason)
        bash_event = {
            "agent_name": "integrator",
            "tool_input": {
                "command": "python ./.cac/kernel/scripts/phase_exec.py --id focused-1"
            },
        }
        ok, _, _ = guard_bash.authorize(bash_event, policy)
        self.assertTrue(ok)
        absolute_root = guard_bash.ROOT.resolve().as_posix()
        bash_event["tool_input"]["command"] = (
            f"python -B {absolute_root}/.cac/kernel/scripts/validate_artifact.py "
            f"--kind contract --file {absolute_root}/workbench/contract.json"
        )
        ok, reason, normalized = guard_bash.authorize(bash_event, policy)
        self.assertTrue(ok, reason)
        self.assertEqual(
            normalized,
            "python -B ./.cac/kernel/scripts/validate_artifact.py "
            "--kind contract --file ./workbench/contract.json",
        )
        bash_event["tool_input"]["command"] = (
            f'cd "{absolute_root}" && '
            "python -B ./.cac/kernel/scripts/activate_phase.py "
            "--role integrator --slice workbench/active/slice.json"
        )
        ok, reason, normalized = guard_bash.authorize(bash_event, policy)
        self.assertTrue(ok, reason)
        self.assertEqual(
            normalized,
            "python -B ./.cac/kernel/scripts/activate_phase.py "
            "--role integrator --slice workbench/active/slice.json",
        )
        bash_event["tool_input"]["command"] = (
            f'cd "{absolute_root}/workbench" && '
            "python -B ./.cac/kernel/scripts/activate_phase.py "
            "--role integrator --slice workbench/active/slice.json"
        )
        ok, _, _ = guard_bash.authorize(bash_event, policy)
        self.assertFalse(ok)
        bash_event["tool_input"]["command"] += " ; whoami"
        ok, _, _ = guard_bash.authorize(bash_event, policy)
        self.assertFalse(ok)
        bash_event["tool_input"]["command"] = (
            "python -B C:/outside/.cac/kernel/scripts/validate_artifact.py "
            "--kind contract --file C:/outside/workbench/contract.json"
        )
        ok, _, _ = guard_bash.authorize(bash_event, policy)
        self.assertFalse(ok)
        bash_event["tool_input"]["command"] = (
            "python ./.cac/kernel/scripts/phase_exec.py --id focused-1"
        )
        bash_event["tool_input"]["command"] += " ; whoami"
        ok, _, _ = guard_bash.authorize(bash_event, policy)
        self.assertFalse(ok)

    def test_bootstrap_permissions_are_minimal_and_injection_safe(self) -> None:
        self.assertTrue(
            hook_common.is_bootstrap_bash_allowed(
                "python ./.cac/kernel/scripts/discover.py"
            )
        )
        self.assertTrue(
            hook_common.is_bootstrap_bash_allowed(
                "python ./.cac/kernel/scripts/discover.py "
                "--output workbench/artifacts/discovery.json"
            )
        )
        self.assertTrue(
            hook_common.is_bootstrap_bash_allowed(
                "python ./.cac/kernel/scripts/bootstrap_workbench.py "
                "--request workbench/bootstrap-request.json"
            )
        )
        self.assertTrue(
            hook_common.is_bootstrap_bash_allowed(
                f'cd "{TOOLKIT.as_posix()}" && python -B '
                "./.cac/kernel/scripts/bootstrap_workbench.py "
                "--request workbench/bootstrap-request.json"
            )
        )
        for command in (
            "python ./.cac/kernel/scripts/discover.py ; whoami",
            "python ./.cac/kernel/scripts/bootstrap_workbench.py | more",
            "python ./.cac/kernel/scripts/phase_exec.py --id official-public",
            "python ./.cac/kernel/scripts/bootstrap_workbench.py "
            "--request ../../outside.json",
        ):
            self.assertFalse(hook_common.is_bootstrap_bash_allowed(command))

        self.assertTrue(
            hook_common.is_bootstrap_read_allowed(
                TOOLKIT / ".cac/kernel/templates/bootstrap-request.json"
            )
        )
        self.assertFalse(
            hook_common.is_bootstrap_read_allowed(TOOLKIT / "public/spec.md")
        )
        self.assertTrue(
            hook_common.is_bootstrap_write_allowed(
                TOOLKIT / "workbench/bootstrap-request.json"
            )
        )
        for relative in (
            "workbench/contract.json",
            "workbench/runs/forged.json",
            "src/candidate.py",
            ".cac/settings.json",
        ):
            self.assertFalse(
                hook_common.is_bootstrap_write_allowed(TOOLKIT / relative)
            )

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "toolkit"
            shutil.copytree(TOOLKIT, root)

            def hook(
                script: str, event: dict, *, bom: bool = False
            ) -> subprocess.CompletedProcess[str]:
                payload = json.dumps(event)
                if bom:
                    payload = "\ufeff" + payload
                return subprocess.run(
                    [sys.executable, f".cac/hooks/{script}"],
                    cwd=root,
                    input=payload,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )

            self.assertEqual(
                hook(
                    "guard_read.py",
                    {
                        "tool_input": {
                            "file_path": ".cac/kernel/templates/bootstrap-request.json"
                        }
                    },
                    bom=True,
                ).returncode,
                0,
            )
            self.assertEqual(
                hook(
                    "guard_write.py",
                    {"tool_input": {"file_path": "workbench/bootstrap-request.json"}},
                ).returncode,
                0,
            )
            self.assertEqual(
                hook(
                    "guard_bash.py",
                    {
                        "tool_input": {
                            "command": "python ./.cac/kernel/scripts/discover.py"
                        }
                    },
                ).returncode,
                0,
            )
            self.assertEqual(
                hook(
                    "guard_bash.py",
                    {
                        "tool_input": {
                            "command": (
                                "python ./.cac/kernel/scripts/discover.py ; whoami"
                            )
                        }
                    },
                ).returncode,
                2,
            )
            self.assertEqual(
                hook(
                    "guard_write.py",
                    {"tool_input": {"file_path": "src/candidate.py"}},
                ).returncode,
                2,
            )

            policy = root / "workbench/runtime-policy.json"
            policy.parent.mkdir(parents=True, exist_ok=True)
            policy.write_text("{}\n", encoding="utf-8")
            self.assertEqual(
                hook(
                    "guard_bash.py",
                    {
                        "tool_input": {
                            "command": "python ./.cac/kernel/scripts/discover.py"
                        }
                    },
                ).returncode,
                2,
            )

    def test_bootstrap_activates_bounded_navigator_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("pass\n", encoding="utf-8")
            (root / "public").mkdir()
            (root / "public" / "spec.md").write_text("public", encoding="utf-8")
            request = {
                "schema_version": 3,
                "problem_id": "DEMO",
                "candidate_files": [],
                "candidate_roots": ["src"],
                "protected_paths": [],
                "derived_test_roots": ["workbench/derived-tests"],
                "official_material_paths": ["public"],
                "official_command": {
                    "check_id": "official-public",
                    "argv": [sys.executable, "-c", "raise SystemExit(0)"],
                    "cwd": ".",
                },
            }
            result = bootstrap(root, request)
            self.assertEqual(result["active_phase"], "BOOTSTRAP-NAVIGATION")
            policy = json.loads(
                (root / "workbench" / "runtime-policy.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(policy["role"], "navigator")
            self.assertIn("workbench/active", policy["allowed_write_paths"])
            with self.assertRaises(KernelError):
                validate(
                    "contract",
                    json.loads(
                        (root / "workbench" / "contract.json").read_text(
                            encoding="utf-8"
                        )
                    ),
                    gate_ready=True,
                )

    def test_cold_start_runs_task_then_records_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "cold-start"
            shutil.copytree(TOOLKIT, root)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("starter\n", encoding="utf-8")
            (root / "public").mkdir()
            request = {
                "schema_version": 3,
                "problem_id": "COLD",
                "candidate_files": ["src/app.py"],
                "candidate_roots": [],
                "protected_paths": [],
                "derived_test_roots": ["workbench/derived-tests"],
                "official_material_paths": ["public"],
                "official_command": {
                    "check_id": "official-public",
                    "argv": [sys.executable, "-c", "raise SystemExit(1)"],
                    "cwd": ".",
                },
            }
            bootstrap(root, request)
            report, report_path = run_level(
                root,
                "task",
                "workbench/harness/config.json",
                "workbench/harness/manifest.json",
            )
            self.assertEqual(
                next(
                    item
                    for item in report["results"]
                    if item["check_id"] == "official-public"
                )["classification"],
                "SUT_FAIL",
            )
            baseline = record_baseline(
                root,
                report_path.relative_to(root).as_posix(),
            )
            self.assertEqual(baseline["status"], "READY")

    def test_greenfield_empty_project_builds_planned_multifile_last_green(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "greenfield"
            shutil.copytree(TOOLKIT, root)
            (root / "public").mkdir()
            (root / "public" / "spec.md").write_text(
                "Build a two-module service.\n", encoding="utf-8"
            )
            official_argv = [
                sys.executable,
                "-c",
                (
                    "from pathlib import Path; "
                    "required=['src/core/service.py','src/entrypoints/main.py']; "
                    "raise SystemExit(0 if all(Path(p).is_file() for p in required) else 1)"
                ),
            ]
            request = {
                "schema_version": 3,
                "problem_id": "GREENFIELD",
                "project_mode": "GREENFIELD",
                "candidate_files": [],
                "candidate_roots": ["src"],
                "protected_paths": [],
                "derived_test_roots": ["workbench/derived-tests"],
                "official_material_paths": ["public"],
                "official_command": {
                    "check_id": "official-public",
                    "argv": official_argv,
                    "cwd": ".",
                },
            }
            bootstrap(root, request)
            self.assertFalse((root / "src").exists())
            initial_scope = json.loads(
                (root / "workbench" / "scope-manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(enumerate_scope_files(root, initial_scope), [])
            initial_report, initial_report_path = run_level(
                root,
                "task",
                "workbench/harness/config.json",
                "workbench/harness/manifest.json",
            )
            official_result = next(
                item
                for item in initial_report["results"]
                if item["check_id"] == "official-public"
            )
            self.assertEqual(official_result["classification"], "SUT_FAIL")
            baseline = record_baseline(
                root, initial_report_path.relative_to(root).as_posix()
            )
            self.assertEqual(baseline["candidate_files"], [])
            self.assertTrue((root / baseline["snapshot_dir"]).is_dir())
            self.assertEqual(
                baseline["candidate_sha256"],
                canonical_json_sha256([]),
            )

            contract_path = root / "workbench" / "contract.json"
            scope_path = root / "workbench" / "scope-manifest.json"
            baseline_path = root / "workbench" / "baseline.json"
            model_path = root / "workbench" / "problem-model.json"
            backlog_path = root / "workbench" / "slice-backlog.json"
            contract_doc = contract("GREENFIELD")
            contract_doc["requirements"][0]["coverage"]["derived_check_ids"] = []
            write_json_atomic(contract_path, contract_doc)
            model = {
                "schema_version": 3,
                "problem_id": "GREENFIELD",
                "project_mode": "GREENFIELD",
                "status": "READY",
                "scope_sha256": sha256_file(scope_path),
                "baseline_sha256": sha256_file(baseline_path),
                "contract_sha256": sha256_file(contract_path),
                "modules": [
                    {
                        "id": "MOD-CORE",
                        "status": "PLANNED",
                        "paths": ["src/core"],
                        "responsibility": "core rules",
                        "depends_on": [],
                    },
                    {
                        "id": "MOD-ENTRY",
                        "status": "PLANNED",
                        "paths": ["src/entrypoints"],
                        "responsibility": "composition and public entry",
                        "depends_on": ["MOD-CORE"],
                    },
                ],
                "dependencies": [
                    {
                        "id": "DEP-ENTRY-CORE",
                        "from_module_id": "MOD-ENTRY",
                        "to_module_id": "MOD-CORE",
                        "kind": "calls",
                        "evidence_kind": "INFERRED",
                    }
                ],
                "interfaces": [],
                "state_machines": [],
                "transaction_boundaries": [],
                "event_chains": [],
                "business_chains": [
                    {
                        "id": "CHAIN-001",
                        "name": "public service flow",
                        "requirement_ids": ["R-001"],
                        "module_ids": ["MOD-CORE", "MOD-ENTRY"],
                        "entrypoint": "src/entrypoints/main.py",
                        "steps": ["entry", "core", "result"],
                        "acceptance_check_ids": ["official-public"],
                    }
                ],
                "architecture": {
                    "strategy": "requirements-driven modular architecture",
                    "rationale": "separate core rules from public composition",
                    "directory_plan": [
                        {
                            "id": "DIR-CORE",
                            "path": "src/core",
                            "kind": "directory",
                            "status": "PLANNED",
                            "purpose": "core rules",
                            "module_ids": ["MOD-CORE"],
                            "requirement_ids": ["R-001"],
                            "evidence_kind": "INFERRED",
                        },
                        {
                            "id": "DIR-ENTRY",
                            "path": "src/entrypoints",
                            "kind": "directory",
                            "status": "PLANNED",
                            "purpose": "public composition root",
                            "module_ids": ["MOD-ENTRY"],
                            "requirement_ids": ["R-001"],
                            "evidence_kind": "INFERRED",
                        },
                    ],
                    "dependency_rules": [
                        {
                            "from_module_id": "MOD-CORE",
                            "may_depend_on": [],
                            "must_not_depend_on": ["MOD-ENTRY"],
                            "rationale": "core stays independent",
                        },
                        {
                            "from_module_id": "MOD-ENTRY",
                            "may_depend_on": ["MOD-CORE"],
                            "must_not_depend_on": [],
                            "rationale": "entry composes core",
                        },
                    ],
                    "composition_roots": [
                        {
                            "path": "src/entrypoints/main.py",
                            "module_ids": ["MOD-CORE", "MOD-ENTRY"],
                            "responsibility": "wire the end-to-end flow",
                        }
                    ],
                    "build_order": ["MOD-CORE", "MOD-ENTRY"],
                    "decisions": [
                        {
                            "id": "ADR-001",
                            "decision": "separate core and entry",
                            "rationale": "public flow has one stable rule boundary",
                            "requirement_ids": ["R-001"],
                            "evidence_kind": "INFERRED",
                        }
                    ],
                },
                "public_coverage": [
                    {
                        "requirement_id": "R-001",
                        "business_chain_ids": ["CHAIN-001"],
                        "check_ids": ["official-public"],
                        "status": "PARTIAL",
                    }
                ],
                "risks": [],
                "unknowns": [],
            }
            validate("problem-model", model, gate_ready=True)
            write_json_atomic(model_path, model)
            backlog = {
                "schema_version": 3,
                "problem_id": "GREENFIELD",
                "status": "READY",
                "contract_sha256": sha256_file(contract_path),
                "baseline_sha256": sha256_file(baseline_path),
                "problem_model_sha256": sha256_file(model_path),
                "items": [
                    {
                        "id": "ITEM-001",
                        "title": "first vertical service",
                        "status": "ACTIVE",
                        "requirement_ids": ["R-001"],
                        "business_chain_ids": ["CHAIN-001"],
                        "module_ids": ["MOD-CORE", "MOD-ENTRY"],
                        "depends_on": [],
                        "value": {
                            "evidence_kind": "SPEC",
                            "score_units": 1,
                            "basis": "public behavior",
                        },
                        "confidence_percent": 80,
                        "effort": "M",
                        "regression_cost": "S",
                        "blast_radius": "medium",
                        "priority": 1,
                        "priority_basis": "first executable public chain",
                        "acceptance_check_ids": ["official-public"],
                        "risk_ids": [],
                        "unknowns": [],
                    }
                ],
                "unknowns": [],
            }
            write_json_atomic(backlog_path, backlog)
            context_path = root / "workbench" / "active" / "context-pack.json"
            slice_path = root / "workbench" / "active" / "slice.json"
            planned_files = [
                "src/core/service.py",
                "src/entrypoints/main.py",
            ]
            context_doc = {
                "schema_version": 3,
                "task_id": "TASK-GREEN-001",
                "contract_sha256": sha256_file(contract_path),
                "baseline_sha256": sha256_file(baseline_path),
                "problem_model_sha256": sha256_file(model_path),
                "slice_backlog_sha256": sha256_file(backlog_path),
                "backlog_item_id": "ITEM-001",
                "goal": "create the first executable vertical service",
                "requirement_ids": ["R-001"],
                "module_ids": ["MOD-CORE", "MOD-ENTRY"],
                "business_chain_ids": ["CHAIN-001"],
                "interface_ids": [],
                "state_machine_ids": [],
                "transaction_boundary_ids": [],
                "event_chain_ids": [],
                "risk_ids": [],
                "predecessor_green_point": None,
                "acceptance": ["official-public"],
                "owns": planned_files,
                "must_not_change": [],
                "context_files": [
                    {
                        "path": "public/spec.md",
                        "reason": "public requirement",
                        "priority": 1,
                    }
                ],
                "allowed_check_ids": ["official-public"],
                "unknowns": [],
                "budget": {
                    "max_files": 4,
                    "max_bytes": 10000,
                    "max_read_events": 30,
                },
            }
            write_json_atomic(context_path, context_doc)
            slice_doc = {
                "schema_version": 3,
                "slice_id": "SLICE-GREEN-001",
                "role": "integrator",
                "contract_sha256": sha256_file(contract_path),
                "baseline_sha256": sha256_file(baseline_path),
                "problem_model_sha256": sha256_file(model_path),
                "slice_backlog_sha256": sha256_file(backlog_path),
                "backlog_item_id": "ITEM-001",
                "predecessor_candidate_sha256": baseline["candidate_sha256"],
                "context_pack": "workbench/active/context-pack.json",
                "context_pack_sha256": sha256_file(context_path),
                "requirement_ids": ["R-001"],
                "module_ids": ["MOD-CORE", "MOD-ENTRY"],
                "business_chain_ids": ["CHAIN-001"],
                "forbidden_requirement_ids": [],
                "allowed_read_paths": ["public/spec.md", *planned_files],
                "allowed_write_paths": planned_files,
                "allowed_check_ids": ["official-public"],
                "focused_check_ids": ["official-public"],
                "regression_check_ids": ["official-public"],
                "behavior_delta": {
                    "mode": "disabled",
                    "allowed_change_check_ids": [],
                    "baseline_file": None,
                },
                "diff_budget": {
                    "max_files_changed": 2,
                    "max_additions": 20,
                    "max_deletions": 0,
                    "allow_full_rewrite": False,
                },
            }
            write_json_atomic(slice_path, slice_doc)
            policy = activate(
                root,
                role="integrator",
                slice_path="workbench/active/slice.json",
                contract_path="workbench/contract.json",
                scope_path="workbench/scope-manifest.json",
                capabilities_path="workbench/capabilities.json",
            )
            self.assertEqual(policy["allowed_write_paths"], planned_files)

            (root / "src" / "core").mkdir(parents=True)
            (root / "src" / "entrypoints").mkdir(parents=True)
            (root / planned_files[0]).write_text(
                "def execute():\n    return 'ok'\n", encoding="utf-8"
            )
            (root / planned_files[1]).write_text(
                "from src.core.service import execute\n", encoding="utf-8"
            )
            current_files = enumerate_scope_files(root, initial_scope)
            changes = _snapshot_numstat(
                root,
                root / baseline["snapshot_dir"],
                baseline["candidate_files"],
                current_files,
            )
            self.assertEqual(
                [row["path"] for row in changes],
                planned_files,
            )
            evaluation = evaluate(slice_doc, changes, None, None)
            evaluation.update(
                {
                    "slice_id": slice_doc["slice_id"],
                    "slice_sha256": sha256_file(slice_path),
                    "candidate_sha256": tree_sha256(root, current_files),
                    "predecessor_candidate_sha256": baseline[
                        "candidate_sha256"
                    ],
                }
            )
            validate("slice-evaluation", evaluation)
            write_json_atomic(
                root / "workbench" / "artifacts" / "slice-evaluation.json",
                evaluation,
            )
            report, report_path = run_level(
                root,
                "candidate",
                "workbench/harness/config.json",
                "workbench/harness/manifest.json",
            )
            self.assertTrue(report["gate_eligible"])
            green = checkpoint(
                root,
                report_path.relative_to(root).as_posix(),
                "workbench/harness/config.json",
                "workbench/harness/manifest.json",
                "workbench/candidates/last-green.json",
            )
            self.assertEqual(green["candidate_files"], planned_files)
            self.assertTrue((root / green["snapshot_dir"]).is_dir())

    def test_greenfield_rejects_scope_allowed_but_architecture_unplanned_path(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for folder in ("public", "workbench/active"):
                (root / folder).mkdir(parents=True, exist_ok=True)
            (root / "public" / "spec.md").write_text("spec\n", encoding="utf-8")
            scoped = scope()
            scoped["candidate_files"] = []
            scoped["candidate_roots"] = ["src"]
            write_json_atomic(root / "workbench" / "scope-manifest.json", scoped)
            write_json_atomic(root / "workbench" / "contract.json", contract())
            write_json_atomic(
                root / "workbench" / "capabilities.json",
                {
                    "schema_version": 3,
                    "problem_id": "DEMO",
                    "commands": {
                        "official-public": {
                            "argv": [sys.executable, "-c", "raise SystemExit(1)"],
                            "cwd": ".",
                            "kind": "official",
                        }
                    },
                    "candidate_paths": ["src"],
                    "unknowns": [],
                },
            )
            empty_sha = canonical_json_sha256([])
            snapshot = root / "workbench" / "candidates" / "baseline-empty"
            snapshot.mkdir(parents=True)
            source = root / "workbench" / "artifacts" / "baseline-source.json"
            source.parent.mkdir(parents=True)
            source.write_text("{}\n", encoding="utf-8")
            baseline_path = root / "workbench" / "baseline.json"
            write_json_atomic(
                baseline_path,
                {
                    "schema_version": 3,
                    "problem_id": "DEMO",
                    "status": "READY",
                    "candidate_sha256": empty_sha,
                    "candidate_files": [],
                    "snapshot_dir": snapshot.relative_to(root).as_posix(),
                    "official_command_sha256": "0" * 64,
                    "verification_report": source.relative_to(root).as_posix(),
                    "verification_report_sha256": sha256_file(source),
                    "results": [
                        {
                            "check_id": "official-public",
                            "classification": "SUT_FAIL",
                        }
                    ],
                    "recorded_at": "2026-07-31T00:00:00+00:00",
                },
            )
            model_path = root / "workbench" / "problem-model.json"
            model = {
                "schema_version": 3,
                "problem_id": "DEMO",
                "project_mode": "GREENFIELD",
                "status": "READY",
                "scope_sha256": sha256_file(
                    root / "workbench" / "scope-manifest.json"
                ),
                "baseline_sha256": sha256_file(baseline_path),
                "contract_sha256": sha256_file(
                    root / "workbench" / "contract.json"
                ),
                "modules": [
                    {
                        "id": "MOD-CORE",
                        "status": "PLANNED",
                        "paths": ["src/core"],
                        "responsibility": "core",
                        "depends_on": [],
                    }
                ],
                "dependencies": [],
                "interfaces": [],
                "state_machines": [],
                "transaction_boundaries": [],
                "event_chains": [],
                "business_chains": [
                    {
                        "id": "CHAIN-001",
                        "name": "flow",
                        "requirement_ids": ["R-001"],
                        "module_ids": ["MOD-CORE"],
                        "entrypoint": "src/core/service.py",
                        "steps": ["input", "output"],
                        "acceptance_check_ids": ["official-public"],
                    }
                ],
                "architecture": {
                    "strategy": "planned core",
                    "rationale": "one public rule",
                    "directory_plan": [
                        {
                            "id": "DIR-CORE",
                            "path": "src/core",
                            "kind": "directory",
                            "status": "PLANNED",
                            "purpose": "core",
                            "module_ids": ["MOD-CORE"],
                            "requirement_ids": ["R-001"],
                            "evidence_kind": "INFERRED",
                        }
                    ],
                    "dependency_rules": [
                        {
                            "from_module_id": "MOD-CORE",
                            "may_depend_on": [],
                            "must_not_depend_on": [],
                            "rationale": "standalone",
                        }
                    ],
                    "composition_roots": [
                        {
                            "path": "src/core/service.py",
                            "module_ids": ["MOD-CORE"],
                            "responsibility": "entry",
                        }
                    ],
                    "build_order": ["MOD-CORE"],
                    "decisions": [
                        {
                            "id": "ADR-001",
                            "decision": "core directory",
                            "rationale": "public rule",
                            "requirement_ids": ["R-001"],
                            "evidence_kind": "INFERRED",
                        }
                    ],
                },
                "public_coverage": [],
                "risks": [],
                "unknowns": [],
            }
            write_json_atomic(model_path, model)
            backlog_path = root / "workbench" / "slice-backlog.json"
            write_json_atomic(
                backlog_path,
                {
                    "schema_version": 3,
                    "problem_id": "DEMO",
                    "status": "READY",
                    "contract_sha256": sha256_file(
                        root / "workbench" / "contract.json"
                    ),
                    "baseline_sha256": sha256_file(baseline_path),
                    "problem_model_sha256": sha256_file(model_path),
                    "items": [
                        {
                            "id": "ITEM-001",
                            "title": "core",
                            "status": "ACTIVE",
                            "requirement_ids": ["R-001"],
                            "business_chain_ids": ["CHAIN-001"],
                            "module_ids": ["MOD-CORE"],
                            "depends_on": [],
                            "value": {
                                "evidence_kind": "SPEC",
                                "score_units": 1,
                                "basis": "public",
                            },
                            "confidence_percent": 80,
                            "effort": "S",
                            "regression_cost": "S",
                            "blast_radius": "low",
                            "priority": 1,
                            "priority_basis": "first",
                            "acceptance_check_ids": ["official-public"],
                            "risk_ids": [],
                            "unknowns": [],
                        }
                    ],
                    "unknowns": [],
                },
            )
            context_path = root / "workbench" / "active" / "context-pack.json"
            write_json_atomic(
                context_path,
                {
                    "schema_version": 3,
                    "task_id": "T-ROGUE",
                    "contract_sha256": sha256_file(
                        root / "workbench" / "contract.json"
                    ),
                    "baseline_sha256": sha256_file(baseline_path),
                    "problem_model_sha256": sha256_file(model_path),
                    "slice_backlog_sha256": sha256_file(backlog_path),
                    "backlog_item_id": "ITEM-001",
                    "goal": "attempt unplanned path",
                    "requirement_ids": ["R-001"],
                    "module_ids": ["MOD-CORE"],
                    "business_chain_ids": ["CHAIN-001"],
                    "interface_ids": [],
                    "state_machine_ids": [],
                    "transaction_boundary_ids": [],
                    "event_chain_ids": [],
                    "risk_ids": [],
                    "predecessor_green_point": None,
                    "acceptance": ["official-public"],
                    "owns": ["src/misc.py"],
                    "must_not_change": [],
                    "context_files": [
                        {
                            "path": "public/spec.md",
                            "reason": "public",
                            "priority": 1,
                        }
                    ],
                    "allowed_check_ids": ["official-public"],
                    "unknowns": [],
                    "budget": {
                        "max_files": 2,
                        "max_bytes": 10000,
                        "max_read_events": 20,
                    },
                },
            )
            write_json_atomic(
                root / "workbench" / "active" / "slice.json",
                {
                    "schema_version": 3,
                    "slice_id": "S-ROGUE",
                    "role": "integrator",
                    "contract_sha256": sha256_file(
                        root / "workbench" / "contract.json"
                    ),
                    "baseline_sha256": sha256_file(baseline_path),
                    "problem_model_sha256": sha256_file(model_path),
                    "slice_backlog_sha256": sha256_file(backlog_path),
                    "backlog_item_id": "ITEM-001",
                    "predecessor_candidate_sha256": empty_sha,
                    "context_pack": "workbench/active/context-pack.json",
                    "context_pack_sha256": sha256_file(context_path),
                    "requirement_ids": ["R-001"],
                    "module_ids": ["MOD-CORE"],
                    "business_chain_ids": ["CHAIN-001"],
                    "forbidden_requirement_ids": [],
                    "allowed_read_paths": ["public/spec.md", "src/misc.py"],
                    "allowed_write_paths": ["src/misc.py"],
                    "allowed_check_ids": ["official-public"],
                    "focused_check_ids": ["official-public"],
                    "regression_check_ids": ["official-public"],
                    "behavior_delta": {
                        "mode": "disabled",
                        "allowed_change_check_ids": [],
                        "baseline_file": None,
                    },
                    "diff_budget": {
                        "max_files_changed": 1,
                        "max_additions": 10,
                        "max_deletions": 0,
                        "allow_full_rewrite": False,
                    },
                },
            )
            with self.assertRaisesRegex(KernelError, "目录计划"):
                activate(
                    root,
                    role="integrator",
                    slice_path="workbench/active/slice.json",
                    contract_path="workbench/contract.json",
                    scope_path="workbench/scope-manifest.json",
                    capabilities_path="workbench/capabilities.json",
                )

    def test_activate_enforces_role_write_boundary_and_context_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for folder in ("src", "public", "workbench/active"):
                (root / folder).mkdir(parents=True, exist_ok=True)
            (root / "src" / "app.py").write_text("pass\n", encoding="utf-8")
            (root / "src" / "domain.py").write_text("state = 0\n", encoding="utf-8")
            (root / "public" / "spec.md").write_text("spec\n", encoding="utf-8")
            contract_path = root / "workbench" / "contract.json"
            scope_path = root / "workbench" / "scope-manifest.json"
            caps_path = root / "workbench" / "capabilities.json"
            context_path = root / "workbench" / "active" / "context-pack.json"
            slice_path = root / "workbench" / "active" / "slice.json"
            write_json_atomic(contract_path, contract())
            scoped = scope()
            scoped["candidate_files"] = ["src/app.py", "src/domain.py"]
            write_json_atomic(scope_path, scoped)
            write_json_atomic(
                caps_path,
                {
                    "schema_version": 3,
                    "problem_id": "DEMO",
                    "commands": {
                        "official-public": {
                            "argv": [sys.executable, "-c", "raise SystemExit(0)"],
                            "cwd": ".",
                            "kind": "official",
                        }
                    },
                    "candidate_paths": ["src/app.py", "src/domain.py"],
                    "unknowns": [],
                },
            )
            iteration = write_ready_iteration(
                root,
                focused_check_id="official-public",
                regression_check_id="official-public",
            )
            context_doc = iteration["context"]
            slice_doc = iteration["slice"]
            policy = activate(
                root,
                role="integrator",
                slice_path="workbench/active/slice.json",
                contract_path="workbench/contract.json",
                scope_path="workbench/scope-manifest.json",
                capabilities_path="workbench/capabilities.json",
                output_path="workbench/runtime-policy.json",
            )
            self.assertEqual(
                policy["allowed_write_paths"],
                ["src/app.py", "src/domain.py"],
            )
            slice_doc["role"] = "hunter"
            write_json_atomic(slice_path, slice_doc)
            with self.assertRaises(KernelError):
                activate(
                    root,
                    role="hunter",
                    slice_path="workbench/active/slice.json",
                    contract_path="workbench/contract.json",
                    scope_path="workbench/scope-manifest.json",
                    capabilities_path="workbench/capabilities.json",
                    output_path="workbench/runtime-policy.json",
                )
            slice_doc["role"] = "integrator"
            write_json_atomic(slice_path, slice_doc)
            context_doc["budget"]["max_bytes"] = 1
            write_json_atomic(context_path, context_doc)
            slice_doc["context_pack_sha256"] = sha256_file(context_path)
            write_json_atomic(slice_path, slice_doc)
            with self.assertRaises(KernelError):
                activate(
                    root,
                    role="integrator",
                    slice_path="workbench/active/slice.json",
                    contract_path="workbench/contract.json",
                    scope_path="workbench/scope-manifest.json",
                    capabilities_path="workbench/capabilities.json",
                    output_path="workbench/runtime-policy.json",
                )


class SliceTests(unittest.TestCase):
    def slice_doc(self) -> dict:
        return {
            "schema_version": 3,
            "slice_id": "S-1",
            "role": "integrator",
            "contract_sha256": HEX,
            "baseline_sha256": HEX,
            "problem_model_sha256": HEX,
            "slice_backlog_sha256": HEX,
            "backlog_item_id": "ITEM-001",
            "predecessor_candidate_sha256": HEX,
            "context_pack": "workbench/active/context-pack.json",
            "context_pack_sha256": HEX,
            "requirement_ids": ["R-001"],
            "module_ids": ["MOD-001"],
            "business_chain_ids": ["CHAIN-001"],
            "forbidden_requirement_ids": ["R-002"],
            "allowed_read_paths": ["src/app.py"],
            "allowed_write_paths": ["src/app.py"],
            "allowed_check_ids": ["focused-1", "regression-1"],
            "focused_check_ids": ["focused-1"],
            "regression_check_ids": ["regression-1"],
            "behavior_delta": {
                "mode": "required",
                "allowed_change_check_ids": ["focused-1"],
                "baseline_file": "workbench/artifacts/baseline.json",
            },
            "diff_budget": {
                "max_files_changed": 1,
                "max_additions": 10,
                "max_deletions": 5,
                "allow_full_rewrite": False,
            },
        }

    def test_semantic_scope_catches_unrequested_improvement(self) -> None:
        result = evaluate(
            self.slice_doc(),
            [{"path": "src/app.py", "additions": 4, "deletions": 1, "binary": False}],
            {"focused-1": "FAIL", "regression-1": "PASS"},
            {"focused-1": "PASS", "regression-1": "CHANGED"},
        )
        self.assertEqual(result["classification"], "SCOPE_FAIL")
        self.assertIn("regression-1", " ".join(result["issues"]))

    def test_diff_budget_and_file_scope_are_enforced(self) -> None:
        result = evaluate(
            self.slice_doc(),
            [{"path": "src/other.py", "additions": 11, "deletions": 0, "binary": False}],
            {"focused-1": "FAIL"},
            {"focused-1": "PASS"},
        )
        self.assertEqual(result["classification"], "SCOPE_FAIL")
        self.assertGreaterEqual(len(result["issues"]), 2)

    def test_vertical_slice_can_authorize_multiple_candidate_files(self) -> None:
        slice_doc = self.slice_doc()
        slice_doc["allowed_write_paths"] = ["src/api.py", "src/domain.py"]
        slice_doc["diff_budget"]["max_files_changed"] = 2
        result = evaluate(
            slice_doc,
            [
                {
                    "path": "src/api.py",
                    "additions": 3,
                    "deletions": 0,
                    "binary": False,
                },
                {
                    "path": "src/domain.py",
                    "additions": 4,
                    "deletions": 1,
                    "binary": False,
                },
            ],
            {"focused-1": "FAIL", "regression-1": "PASS"},
            {"focused-1": "PASS", "regression-1": "PASS"},
        )
        self.assertEqual(result["classification"], "PASS")

    def test_untracked_candidate_file_is_included_in_diff_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(
                ["git", "init", "--quiet"],
                cwd=root,
                check=True,
                shell=False,
            )
            (root / "src").mkdir()
            (root / "src" / "new.py").write_text("value = 1\n", encoding="utf-8")
            (root / "workbench").mkdir()
            (root / "workbench" / "evidence.json").write_text(
                "{}\n", encoding="utf-8"
            )
            changes = _git_numstat(root)
            self.assertEqual(
                [row["path"] for row in changes],
                ["src/new.py"],
            )

    def test_slice_diff_is_relative_to_predecessor_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            snapshot = root / "snapshot"
            (root / "src").mkdir(parents=True)
            (snapshot / "src").mkdir(parents=True)
            (snapshot / "src" / "old.py").write_text(
                "stable\nbefore\n", encoding="utf-8"
            )
            (root / "src" / "old.py").write_text(
                "stable\nafter\n", encoding="utf-8"
            )
            (root / "src" / "new.py").write_text("new\n", encoding="utf-8")
            changes = _snapshot_numstat(
                root,
                snapshot,
                ["src/old.py"],
                ["src/new.py", "src/old.py"],
            )
            self.assertEqual(
                [(row["path"], row["additions"], row["deletions"]) for row in changes],
                [("src/new.py", 1, 0), ("src/old.py", 1, 1)],
            )


class HarnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "toolkit"
        shutil.copytree(TOOLKIT, self.root)
        (self.root / "src").mkdir()
        (self.root / "src" / "app.txt").write_text("stable\n", encoding="utf-8")
        for name in (
            "active",
            "artifacts",
            "findings",
            "harness",
            "runs",
            "derived-tests",
        ):
            (self.root / "workbench" / name).mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.root / "workbench" / "scope-manifest.json", scope())
        write_json_atomic(self.root / "workbench" / "contract.json", contract())

        official_argv = [
            sys.executable,
            "-c",
            "import os; print('official', os.getpid())",
        ]
        derived_code = (
            "import json, pathlib; "
            "p=pathlib.Path('workbench/artifacts/derived.json'); "
            "p.parent.mkdir(parents=True, exist_ok=True); "
            "p.write_text(json.dumps({'schema_version':3,'check_id':'derived-contract',"
            "'classification':'PASS','sensitivity':{'negative_control_observed':True,"
            "'candidate_control_observed':True}}), encoding='utf-8')"
        )
        derived_argv = [sys.executable, "-c", derived_code]
        capabilities = {
            "schema_version": 3,
            "problem_id": "DEMO",
            "commands": {
                "environment-python": {
                    "argv": [sys.executable, "--version"],
                    "cwd": ".",
                    "kind": "environment",
                },
                "official-public": {
                    "argv": official_argv,
                    "cwd": ".",
                    "kind": "official",
                },
                "derived-contract": {
                    "argv": derived_argv,
                    "cwd": ".",
                    "kind": "derived",
                },
            },
            "candidate_paths": ["src/app.txt"],
            "unknowns": [],
        }
        write_json_atomic(
            self.root / "workbench" / "capabilities.json", capabilities
        )
        write_ready_iteration(self.root, official_argv=official_argv)
        config = {
            "schema_version": 3,
            "checks": {
                "environment-python": {
                    "kind": "environment",
                    "argv": [sys.executable, "--version"],
                    "cwd": ".",
                    "timeout_seconds": 30,
                    "repetitions": 1,
                    "protocol": "exit-code",
                    "requirement_ids": [],
                },
                "official-public": {
                    "kind": "official",
                    "argv": official_argv,
                    "cwd": ".",
                    "timeout_seconds": 30,
                    "repetitions": 1,
                    "protocol": "exit-code",
                    "requirement_ids": ["R-001"],
                },
                "derived-contract": {
                    "kind": "derived",
                    "argv": derived_argv,
                    "cwd": ".",
                    "timeout_seconds": 30,
                    "repetitions": 1,
                    "protocol": "json",
                    "result_file": "workbench/artifacts/derived.json",
                    "require_sensitivity": True,
                    "sensitivity": {
                        "negative_control_argv": [
                            sys.executable,
                            "-c",
                            "raise SystemExit(1)",
                        ],
                        "cwd": ".",
                        "timeout_seconds": 30,
                        "expected_exit": "nonzero",
                    },
                    "requirement_ids": ["R-001"],
                },
            },
        }
        write_json_atomic(self.root / "workbench" / "harness" / "config.json", config)
        manifest = {
            "schema_version": 3,
            "problem_id": "DEMO",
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
                "toolkit_manifest": ".cac/kernel/toolkit-manifest.json",
            },
            "levels": {
                "focused": ["environment-python"],
                "task": ["environment-python", "official-public"],
                "candidate": [
                    "environment-python",
                    "official-public",
                    "derived-contract",
                ],
            },
            "official_public": {
                "check_id": "official-public",
                "argv": official_argv,
            },
            "fresh_process_repetitions": 2,
            "sensitivity_required_for": ["derived-contract"],
        }
        write_json_atomic(
            self.root / "workbench" / "harness" / "manifest.json", manifest
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_candidate(self) -> tuple[dict, Path]:
        return run_level(
            self.root,
            "candidate",
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
        )

    def test_activate_rejects_baseline_snapshot_as_green_point_file(self) -> None:
        baseline = json.loads(
            (self.root / "workbench" / "baseline.json").read_text(encoding="utf-8")
        )
        context_path = self.root / "workbench" / "active" / "context-pack.json"
        slice_path = self.root / "workbench" / "active" / "slice.json"
        context_doc = json.loads(context_path.read_text(encoding="utf-8"))
        context_doc["predecessor_green_point"] = {
            "path": baseline["snapshot_dir"],
            "sha256": baseline["verification_report_sha256"],
            "candidate_sha256": baseline["candidate_sha256"],
        }
        write_json_atomic(context_path, context_doc)
        slice_doc = json.loads(slice_path.read_text(encoding="utf-8"))
        slice_doc["context_pack_sha256"] = sha256_file(context_path)
        write_json_atomic(slice_path, slice_doc)

        with self.assertRaisesRegex(
            KernelError, "首个 Slice 直接继承 Baseline 时必须设为 null"
        ):
            activate(
                self.root,
                role="integrator",
                slice_path="workbench/active/slice.json",
                contract_path="workbench/contract.json",
                scope_path="workbench/scope-manifest.json",
                capabilities_path="workbench/capabilities.json",
            )

    def test_candidate_gate_and_freeze_bind_everything(self) -> None:
        report, report_path = self.run_candidate()
        self.assertTrue(report["gate_eligible"])
        self.assertFalse(report["submittable"])
        for result in report["results"]:
            self.assertEqual(result["classification"], "PASS")
            self.assertEqual(len(result["runner_pids"]), len(set(result["runner_pids"])))
        rel_report = report_path.relative_to(self.root).as_posix()
        ok, issues, _ = gate(
            self.root,
            rel_report,
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
        )
        self.assertTrue(ok, issues)
        frozen = freeze(
            self.root,
            rel_report,
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
            "workbench/candidates/candidate-manifest.json",
        )
        self.assertEqual(frozen["candidate_sha256"], report["candidate_sha256"])
        self.assertEqual(len(frozen["gate_decision_sha256"]), 64)
        green = checkpoint(
            self.root,
            rel_report,
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
            "workbench/candidates/last-green.json",
        )
        self.assertEqual(green["candidate_sha256"], report["candidate_sha256"])
        baseline = json.loads(
            (self.root / "workbench" / "baseline.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            green["predecessor_candidate_sha256"],
            baseline["candidate_sha256"],
        )
        freeze(
            self.root,
            rel_report,
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
            "workbench/candidates/candidate-manifest-after-green.json",
        )
        green_path = self.root / "workbench" / "candidates" / "last-green.json"
        context_path = self.root / "workbench" / "active" / "context-pack.json"
        slice_path = self.root / "workbench" / "active" / "slice.json"
        context_doc = json.loads(context_path.read_text(encoding="utf-8"))
        context_doc["task_id"] = "TASK-002"
        context_doc["predecessor_green_point"] = {
            "path": green_path.relative_to(self.root).as_posix(),
            "sha256": sha256_file(green_path),
            "candidate_sha256": green["candidate_sha256"],
        }
        write_json_atomic(context_path, context_doc)
        slice_doc = json.loads(slice_path.read_text(encoding="utf-8"))
        slice_doc["slice_id"] = "SLICE-002"
        slice_doc["context_pack_sha256"] = sha256_file(context_path)
        slice_doc["predecessor_candidate_sha256"] = green["candidate_sha256"]
        write_json_atomic(slice_path, slice_doc)
        policy = activate(
            self.root,
            role="integrator",
            slice_path="workbench/active/slice.json",
            contract_path="workbench/contract.json",
            scope_path="workbench/scope-manifest.json",
            capabilities_path="workbench/capabilities.json",
        )
        self.assertEqual(policy["phase_id"], "SLICE-002")

    def test_candidate_or_harness_tamper_blocks_gate(self) -> None:
        _, report_path = self.run_candidate()
        rel_report = report_path.relative_to(self.root).as_posix()
        (self.root / "src" / "app.txt").write_text("tampered\n", encoding="utf-8")
        ok, issues, _ = gate(
            self.root,
            rel_report,
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
        )
        self.assertFalse(ok)
        self.assertTrue(any("候选" in item for item in issues))

    def test_raw_evidence_tamper_blocks_gate(self) -> None:
        report, report_path = self.run_candidate()
        evidence = self.root / report["results"][0]["repetitions"][0]["stdout_path"]
        evidence.write_text("forged output\n", encoding="utf-8")
        ok, issues, _ = gate(
            self.root,
            report_path.relative_to(self.root).as_posix(),
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
        )
        self.assertFalse(ok)
        self.assertTrue(any("stdout 证据已变化" in item for item in issues))

    def test_forged_fresh_process_claim_blocks_with_recomputed_integrity(self) -> None:
        report, report_path = self.run_candidate()
        first = report["results"][0]
        pid = first["repetitions"][0]["fresh_process"]["runner_pid"]
        first["repetitions"][1]["fresh_process"]["runner_pid"] = pid
        first["runner_pids"][1] = pid
        first["fresh_process_distinct"] = True
        report_without_integrity = copy.deepcopy(report)
        report_without_integrity.pop("integrity_sha256")
        report["integrity_sha256"] = canonical_json_sha256(report_without_integrity)
        write_json_atomic(report_path, report)
        ok, issues, _ = gate(
            self.root,
            report_path.relative_to(self.root).as_posix(),
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
        )
        self.assertFalse(ok)
        self.assertTrue(any("PID 证据无效" in item for item in issues))

    def test_official_command_tamper_blocks_gate(self) -> None:
        _, report_path = self.run_candidate()
        config_path = self.root / "workbench" / "harness" / "config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["checks"]["official-public"]["argv"] = [
            sys.executable,
            "-c",
            "raise SystemExit(0)",
        ]
        write_json_atomic(config_path, config)
        ok, issues, _ = gate(
            self.root,
            report_path.relative_to(self.root).as_posix(),
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
        )
        self.assertFalse(ok)
        self.assertTrue(any("官方命令" in item for item in issues))

    def test_open_finding_blocks_gate(self) -> None:
        report, report_path = self.run_candidate()
        finding = {
            "schema_version": 3,
            "finding_id": "F-OPEN",
            "requirement_id": "R-001",
            "classification": "SUT_FAIL",
            "status": "OPEN",
            "preconditions": ["clean"],
            "minimal_input": "x",
            "expected": "y",
            "actual": "z",
            "oracle_source": "public spec §1",
            "replay_check_id": "derived-contract",
            "candidate_sha256": report["candidate_sha256"],
            "test_sha256": "1" * 64,
            "evidence_paths": ["workbench/artifacts/derived.json"],
        }
        write_json_atomic(self.root / "workbench" / "findings" / "open.json", finding)
        ok, issues, _ = gate(
            self.root,
            report_path.relative_to(self.root).as_posix(),
            "workbench/harness/config.json",
            "workbench/harness/manifest.json",
        )
        self.assertFalse(ok)
        self.assertTrue(any("OPEN Finding" in item for item in issues))

    def test_external_negative_control_failure_is_test_error_not_sut_fail(self) -> None:
        config_path = self.root / "workbench" / "harness" / "config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["checks"]["derived-contract"]["sensitivity"][
            "negative_control_argv"
        ] = [sys.executable, "-c", "raise SystemExit(0)"]
        write_json_atomic(config_path, config)
        report, _ = self.run_candidate()
        derived = next(
            item for item in report["results"] if item["check_id"] == "derived-contract"
        )
        self.assertEqual(derived["classification"], "TEST_ERROR")
        self.assertFalse(report["submittable"])


class ProjectionTests(unittest.TestCase):
    def test_claude_roles_expose_agent_and_audit_it(self) -> None:
        for role in ("navigator", "integrator", "hunter"):
            text = (TOOLKIT / ".cac" / "agents" / f"{role}.md").read_text(
                encoding="utf-8"
            )
            self.assertIn("tools: Read, Grep, Glob, Write, Edit, Bash, Agent", text)
        settings = json.loads(
            (TOOLKIT / ".cac" / "settings.json").read_text(encoding="utf-8")
        )
        post = settings["hooks"]["PostToolUse"][0]["matcher"].split("|")
        self.assertIn("Agent", post)

    def test_opencode_projection_has_one_layout_and_project_skills(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp) / "workspace"
            (workspace / "src").mkdir(parents=True)
            (workspace / "src" / "app.py").write_text("pass\n", encoding="utf-8")
            result = project(
                TOOLKIT, workspace, ["src/app.py"], ["workbench/derived-tests"]
            )
            self.assertEqual(result["active_layout"], ".opencode")
            self.assertFalse((workspace / ".cac").exists())
            self.assertTrue((workspace / ".opencode" / "skills" / "verify-change").is_dir())
            self.assertFalse((workspace / ".opencode" / "hooks").exists())
            self.assertEqual(
                [
                    name
                    for name in ("AGENT.md", "AGENTS.md", "CLAUDE.md")
                    if (workspace / name).exists()
                ],
                ["AGENTS.md"],
            )
            config = json.loads(
                (workspace / "opencode.json").read_text(encoding="utf-8")
            )
            self.assertEqual(config["permission"]["external_directory"], "deny")
            self.assertEqual(config["permission"]["task"]["*"], "deny")
            self.assertEqual(
                config["permission"]["bash"][
                    "python ./.opencode/kernel/scripts/record_baseline.py *"
                ],
                "allow",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
