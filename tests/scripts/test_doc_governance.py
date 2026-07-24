"""文档治理目录与派生索引测试。"""

from datetime import date
from pathlib import Path

import yaml

from scripts.build_docs_index import render_index
from scripts.check_docs import validate_repository


def _write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _seed_repo(root: Path, *, legacy: bool = True) -> None:
    entrypoint = "docs/feat/0101-sample/2026-01-01-sample-design.md"
    catalog = {
        "schema_version": 1,
        "reviewed": date(2026, 7, 24),
        "statuses": [
            "draft", "accepted", "active", "implemented", "superseded", "archived",
        ],
        "features": [{
            "id": "0101-sample",
            "status": "active",
            "authority": "working",
            "entrypoint": entrypoint,
            "reviewed": date(2026, 7, 24),
            "legacy": legacy,
            "note": "示例",
        }],
    }
    _write(root / "docs/catalog.yaml", yaml.safe_dump(catalog, allow_unicode=True))
    _write(root / entrypoint, "# Sample\n")
    _write(root / "AGENTS.md", "docs/README.md\nPLANS.md\ndocs/catalog.yaml\n")
    _write(root / "PLANS.md", "# Plans\n")
    _write(root / "docs/README.md", "# Docs\n")
    _write(root / "docs/rules/document-governance.md", "# Rule\n")
    _write(root / ".agents/skills/ghq-doc-governance/SKILL.md", "# Skill\n")
    _write(root / "docs/INDEX.md", render_index(catalog))


def test_render_index_groups_entries_by_lifecycle():
    catalog = {
        "reviewed": date(2026, 7, 24),
        "features": [
            {
                "id": "a",
                "status": "active",
                "authority": "working",
                "entrypoint": "docs/feat/a/a.md",
                "note": "当前",
            },
            {
                "id": "b",
                "status": "archived",
                "authority": "historical",
                "entrypoint": "docs/feat/b/b.md",
                "note": "历史",
            },
        ],
    }

    result = render_index(catalog)

    assert "## 当前活跃" in result
    assert "## 历史归档" in result
    assert "[入口](feat/a/a.md)" in result


def test_validate_rejects_unregistered_topic_and_retired_active_instruction(tmp_path):
    _seed_repo(tmp_path)
    _write(tmp_path / "docs/feat/0202-unregistered/old.md", "# Old\n")
    entrypoint = tmp_path / "docs/feat/0101-sample/2026-01-01-sample-design.md"
    entrypoint.write_text("Use superpowers:executing-plans\n", encoding="utf-8")

    issues = validate_repository(
        tmp_path,
        require_git_tracking=False,
        today=date(2026, 7, 24),
    )

    messages = [issue.message for issue in issues]
    assert any("专题目录未登记 catalog: 0202-unregistered" in item for item in messages)
    assert any("退役执行指令 superpowers:" in item for item in messages)


def test_validate_requires_frontmatter_for_new_governed_topic(tmp_path):
    _seed_repo(tmp_path, legacy=False)

    issues = validate_repository(
        tmp_path,
        require_git_tracking=False,
        today=date(2026, 7, 24),
    )

    assert any("新格式入口缺 YAML frontmatter" in issue.message for issue in issues)
