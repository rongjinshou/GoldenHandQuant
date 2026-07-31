from __future__ import annotations

import hashlib
import itertools
import json
import os
import time
from pathlib import Path, PurePosixPath
from typing import Any, Iterable


HEX64 = set("0123456789abcdef")
_TEMP_COUNTER = itertools.count()


class KernelError(RuntimeError):
    pass


def workspace_root(start: Path | None = None) -> Path:
    current = (start or Path.cwd()).resolve()
    for parent in (current, *current.parents):
        if (parent / "AGENT.md").is_file() and (parent / ".cac").is_dir():
            return parent
    raise KernelError("找不到同时包含 AGENT.md 与 .cac 的工作区根目录")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise KernelError(f"文件不存在: {path}") from exc
    except json.JSONDecodeError as exc:
        raise KernelError(f"JSON 无效: {path}: {exc}") from exc


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.parent / (
        f".{path.name}.{os.getpid()}.{time.time_ns()}."
        f"{next(_TEMP_COUNTER)}.tmp"
    )
    try:
        with temp_path.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()
    except FileNotFoundError as exc:
        raise KernelError(f"哈希目标不存在: {path}") from exc


def canonical_json_sha256(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256_bytes(encoded)


def normalize_rel(path_text: str) -> str:
    if not isinstance(path_text, str) or not path_text.strip():
        raise KernelError("路径必须是非空字符串")
    text = path_text.strip().replace("\\", "/")
    pure = PurePosixPath(text)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise KernelError(f"路径必须是规范的工作区相对路径: {path_text!r}")
    return pure.as_posix()


def resolve_inside(root: Path, path_text: str, *, must_exist: bool = False) -> Path:
    rel = normalize_rel(path_text)
    target = (root / Path(*PurePosixPath(rel).parts)).resolve(strict=False)
    try:
        target.relative_to(root.resolve())
    except ValueError as exc:
        raise KernelError(f"路径越界: {path_text}") from exc
    if must_exist and not target.exists():
        raise KernelError(f"路径不存在: {path_text}")
    return target


def relative_posix(root: Path, path: Path) -> str:
    try:
        return path.resolve(strict=False).relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise KernelError(f"路径不在工作区内: {path}") from exc


def path_matches(path_text: str, exact: Iterable[str], roots: Iterable[str]) -> bool:
    path = normalize_rel(path_text)
    exact_set = {normalize_rel(item) for item in exact}
    if path in exact_set:
        return True
    for root_text in roots:
        root = normalize_rel(root_text).rstrip("/")
        if path == root or path.startswith(root + "/"):
            return True
    return False


def enumerate_scope_files(root: Path, scope: dict[str, Any]) -> list[str]:
    files: set[str] = set()
    for item in scope.get("candidate_files", []):
        rel = normalize_rel(item)
        target = resolve_inside(root, rel)
        if target.is_file():
            files.add(rel)
    for root_text in scope.get("candidate_roots", []):
        candidate_root = resolve_inside(root, root_text)
        if not candidate_root.exists():
            continue
        for path in candidate_root.rglob("*"):
            if (
                path.is_file()
                and ".git" not in path.parts
                and "__pycache__" not in path.parts
                and path.suffix.lower() not in {".pyc", ".pyo"}
            ):
                files.add(relative_posix(root, path))
    return sorted(files)


def tree_sha256(root: Path, files: Iterable[str]) -> str:
    entries: list[dict[str, str]] = []
    for rel in sorted({normalize_rel(item) for item in files}):
        path = resolve_inside(root, rel, must_exist=True)
        if not path.is_file():
            raise KernelError(f"候选条目不是文件: {rel}")
        entries.append({"path": rel, "sha256": sha256_file(path)})
    return canonical_json_sha256(entries)


def ensure_hex64(value: Any, label: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in HEX64 for char in value)
    ):
        raise KernelError(f"{label} 必须是小写 SHA-256")


def ensure_keys(value: dict[str, Any], required: Iterable[str], label: str) -> None:
    missing = sorted(set(required) - set(value))
    if missing:
        raise KernelError(f"{label} 缺少字段: {', '.join(missing)}")


def append_jsonl(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(value, ensure_ascii=False, sort_keys=True)
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(line + "\n")
