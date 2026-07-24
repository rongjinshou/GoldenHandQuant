"""GoldenHandQuant 文档治理门禁。"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

try:
    from .build_docs_index import load_catalog, render_index
except ImportError:  # 直接运行 python scripts/check_docs.py
    from build_docs_index import load_catalog, render_index

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "docs" / "catalog.yaml"

ALLOWED_AUTHORITIES = {"working", "decision-record", "historical"}
AUTHORITY_BY_STATUS = {
    "draft": "working",
    "accepted": "working",
    "active": "working",
    "implemented": "decision-record",
    "superseded": "historical",
    "archived": "historical",
}
REQUIRED_FILES = (
    "AGENTS.md",
    "PLANS.md",
    "docs/README.md",
    "docs/catalog.yaml",
    "docs/rules/document-governance.md",
    ".agents/skills/ghq-doc-governance/SKILL.md",
)
LINK_CHECK_FILES = (
    "docs/README.md",
    "PLANS.md",
    "docs/rules/document-governance.md",
)
BANNED_ACTIVE_PATTERNS = ("superpowers:", "docs/superpowers")
LINK_RE = re.compile(r"\[[^\]]*]\(([^)]+)\)")


@dataclass(slots=True, frozen=True)
class Issue:
    level: str
    message: str


def _frontmatter(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end < 0:
        return None
    data = yaml.safe_load(text[4:end])
    return data if isinstance(data, dict) else None


def _check_links(root: Path, relative_path: str) -> list[Issue]:
    path = root / relative_path
    if not path.exists():
        return []
    issues: list[Issue] = []
    for target in LINK_RE.findall(path.read_text(encoding="utf-8")):
        target = target.strip().strip("<>")
        if (
            not target
            or target.startswith(("#", "http://", "https://", "mailto:"))
        ):
            continue
        clean = target.split("#", 1)[0]
        candidate = (path.parent / clean).resolve()
        if not candidate.exists():
            issues.append(Issue(
                "ERROR",
                f"{relative_path}: 本地链接不存在: {target}",
            ))
    return issues


def _is_git_tracked(root: Path, path: str) -> bool:
    proc = subprocess.run(
        ["git", "ls-files", "--error-unmatch", path],
        cwd=root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return proc.returncode == 0


def validate_repository(
    root: Path = ROOT,
    *,
    require_git_tracking: bool = True,
    today: date | None = None,
) -> list[Issue]:
    issues: list[Issue] = []
    catalog_path = root / "docs" / "catalog.yaml"
    try:
        catalog = load_catalog(catalog_path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [Issue("ERROR", f"无法读取 catalog: {exc}")]

    allowed_statuses = set(catalog.get("statuses", []))
    entries = catalog.get("features", [])
    if not isinstance(entries, list):
        return [Issue("ERROR", "catalog.features 必须是列表")]

    actual_dirs = {
        item.name for item in (root / "docs" / "feat").iterdir() if item.is_dir()
    }
    ids = [str(item.get("id", "")) for item in entries]
    catalog_ids = set(ids)
    if len(ids) != len(catalog_ids):
        issues.append(Issue("ERROR", "catalog 存在重复专题 id"))
    for missing in sorted(actual_dirs - catalog_ids):
        issues.append(Issue("ERROR", f"专题目录未登记 catalog: {missing}"))
    for stale in sorted(catalog_ids - actual_dirs):
        issues.append(Issue("ERROR", f"catalog 指向不存在的专题目录: {stale}"))

    check_day = today or date.today()
    for entry in entries:
        topic_id = str(entry.get("id", ""))
        status = str(entry.get("status", ""))
        authority = str(entry.get("authority", ""))
        entrypoint = root / str(entry.get("entrypoint", ""))

        if status not in allowed_statuses:
            issues.append(Issue("ERROR", f"{topic_id}: 非法 status={status}"))
        if authority not in ALLOWED_AUTHORITIES:
            issues.append(Issue("ERROR", f"{topic_id}: 非法 authority={authority}"))
        expected_authority = AUTHORITY_BY_STATUS.get(status)
        if expected_authority and authority != expected_authority:
            issues.append(Issue(
                "ERROR",
                f"{topic_id}: {status} 应使用 authority={expected_authority}",
            ))
        expected_dir = (root / "docs" / "feat" / topic_id).resolve()
        if not entrypoint.exists():
            issues.append(Issue("ERROR", f"{topic_id}: entrypoint 不存在"))
        elif expected_dir not in entrypoint.resolve().parents:
            issues.append(Issue("ERROR", f"{topic_id}: entrypoint 不在专题目录内"))

        if status == "superseded":
            replacement = str(entry.get("superseded_by", ""))
            if not replacement or replacement not in catalog_ids:
                issues.append(Issue(
                    "ERROR",
                    f"{topic_id}: superseded_by 缺失或未登记",
                ))

        reviewed = entry.get("reviewed")
        if isinstance(reviewed, date):
            age = (check_day - reviewed).days
            if status in {"active", "accepted", "draft"} and age > 60:
                issues.append(Issue(
                    "WARN",
                    f"{topic_id}: 活跃专题已 {age} 天未复核",
                ))
        else:
            issues.append(Issue("ERROR", f"{topic_id}: reviewed 不是日期"))

        if entrypoint.exists() and status in {"active", "accepted", "draft"}:
            text = entrypoint.read_text(encoding="utf-8").lower()
            for pattern in BANNED_ACTIVE_PATTERNS:
                if pattern in text:
                    issues.append(Issue(
                        "ERROR",
                        f"{topic_id}: active 入口引用退役执行指令 {pattern}",
                    ))

        if entrypoint.exists() and not entry.get("legacy", False):
            metadata = _frontmatter(entrypoint)
            if metadata is None:
                issues.append(Issue("ERROR", f"{topic_id}: 新格式入口缺 YAML frontmatter"))
            elif metadata.get("status") != status:
                issues.append(Issue(
                    "ERROR",
                    f"{topic_id}: frontmatter status 与 catalog 不一致",
                ))

    for relative_path in REQUIRED_FILES:
        if not (root / relative_path).exists():
            issues.append(Issue("ERROR", f"缺少治理文件: {relative_path}"))

    agents = root / "AGENTS.md"
    if agents.exists():
        text = agents.read_text(encoding="utf-8")
        for required_route in ("docs/README.md", "PLANS.md", "docs/catalog.yaml"):
            if required_route not in text:
                issues.append(Issue(
                    "ERROR",
                    f"AGENTS.md 未路由到 {required_route}",
                ))
    if require_git_tracking and not _is_git_tracked(root, "AGENTS.md"):
        issues.append(Issue("ERROR", "AGENTS.md 尚未进入 Git 索引"))

    for relative_path in LINK_CHECK_FILES:
        issues.extend(_check_links(root, relative_path))

    expected_index = render_index(catalog)
    index_path = root / "docs" / "INDEX.md"
    actual_index = index_path.read_text(encoding="utf-8") if index_path.exists() else ""
    if actual_index != expected_index:
        issues.append(Issue(
            "ERROR",
            "docs/INDEX.md 已漂移；运行 scripts/build_docs_index.py",
        ))

    return issues


def main() -> int:
    issues = validate_repository()
    for issue in issues:
        marker = "✗" if issue.level == "ERROR" else "⚠"
        print(f"{marker} [{issue.level}] {issue.message}")
    failures = [issue for issue in issues if issue.level == "ERROR"]
    if failures:
        print(f"✗ 文档治理门禁失败: {len(failures)} 项")
        return 1
    warnings = len(issues)
    print(f"✓ 文档治理门禁通过 ({warnings} 项告警)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
