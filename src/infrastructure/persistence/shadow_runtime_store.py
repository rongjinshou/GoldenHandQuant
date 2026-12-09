"""影子盘编排器运行状态原子持久化（断电 fsync 韧性 + 损坏自愈）。

背景：Windows NTFS 延迟分配下，若临时文件写入后未执行 `os.fsync` 即调用 `os.replace`，
主机异常掉电或强制重启会导致元数据长度已提交而数据簇全零填充（实测 `shadow_runtime.json`
出现 160 字节全 `\\x00`）。本模块收口状态文件的落盘同步与抗损读取。
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

REQUIRED_RUNTIME_KEYS: frozenset[str] = frozenset(
    {"stage", "state", "updated_at", "pid", "detail"}
)


def write_shadow_runtime(path: Path, payload: Mapping[str, Any]) -> None:
    """将影子盘运行态以 flush + fsync + replace 原子落盘。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    encoded = (json.dumps(dict(payload), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        with open(tmp, "wb") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def read_shadow_runtime(
    path: Path,
    *,
    repair_corrupt: bool = False,
) -> dict[str, Any] | None:
    """安全读取影子盘运行态；遇全零字节、非法 UTF-8、断尾 JSON 或缺字段时降级为 None。

    Args:
        path: 状态文件路径。
        repair_corrupt: 为 True 时自动清理已确认损坏的文件，实现自愈。
    """
    if not path.exists():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None

    corrupt_reason: str | None = None
    payload: Any = None
    if not raw:
        corrupt_reason = "empty_file"
    elif b"\x00" in raw:
        corrupt_reason = "nul_bytes"
    else:
        try:
            text = raw.decode("utf-8")
            payload = json.loads(text)
        except UnicodeDecodeError:
            corrupt_reason = "invalid_utf8"
        except json.JSONDecodeError:
            corrupt_reason = "invalid_json"

    if corrupt_reason is None and (
        not isinstance(payload, dict) or not (REQUIRED_RUNTIME_KEYS <= payload.keys())
    ):
        corrupt_reason = "invalid_schema"

    if corrupt_reason is not None:
        logger.warning(
            "影子盘运行状态文件损坏 (%s: %s), 降级为空态%s",
            path,
            corrupt_reason,
            "并自动清理" if repair_corrupt else "",
        )
        if repair_corrupt:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        return None

    return payload
