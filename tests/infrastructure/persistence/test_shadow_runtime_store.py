"""shadow_runtime_store 断电 fsync 顺序契约与多形态损坏自愈测试。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.infrastructure.persistence import shadow_runtime_store
from src.infrastructure.persistence.shadow_runtime_store import (
    read_shadow_runtime,
    write_shadow_runtime,
)


def _sample_payload() -> dict[str, object]:
    return {
        "stage": "morning",
        "state": "waiting_qmt",
        "updated_at": "2026-12-09T09:20:00",
        "pid": 4321,
        "detail": "QMT 未上线，继续等待",
    }


class TestWriteShadowRuntime:
    def test_roundtrip_and_fsync_precedes_replace(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        events: list[str] = []
        real_fsync = os.fsync
        real_replace = os.replace

        def spy_fsync(fd: int) -> None:
            events.append("fsync")
            real_fsync(fd)

        def spy_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
            events.append("replace")
            real_replace(src, dst)

        monkeypatch.setattr(shadow_runtime_store.os, "fsync", spy_fsync)
        monkeypatch.setattr(shadow_runtime_store.os, "replace", spy_replace)

        target = tmp_path / "nested" / "shadow_runtime.json"
        payload = _sample_payload()
        write_shadow_runtime(target, payload)

        assert events == ["fsync", "replace"]
        assert read_shadow_runtime(target) == payload
        assert not list(target.parent.glob(".*.tmp"))

    def test_cleans_up_tmp_file_when_fsync_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom_fsync(_fd: int) -> None:
            raise OSError("disk full during fsync")

        monkeypatch.setattr(shadow_runtime_store.os, "fsync", boom_fsync)
        target = tmp_path / "shadow_runtime.json"

        with pytest.raises(OSError, match="disk full"):
            write_shadow_runtime(target, _sample_payload())

        assert not target.exists()
        assert not list(tmp_path.glob(".*.tmp"))


class TestReadShadowRuntimeResilience:
    @pytest.mark.parametrize(
        "corrupt_bytes",
        [
            b"",
            b"\x00" * 160,  # 2026-12-08 真实断电全零簇复现
            b"\xff\xfe\xfd\x80",  # 非法 UTF-8 字节序列
            b'{"stage": "morning", ',  # 断尾 JSON
            b'{"stage": "morning"}',  # 缺必填键
            b'["not-a-dict"]',
        ],
    )
    def test_corrupt_file_returns_none_and_repairs_when_requested(
        self, tmp_path: Path, corrupt_bytes: bytes
    ) -> None:
        target = tmp_path / "shadow_runtime.json"
        target.write_bytes(corrupt_bytes)

        # 默认只读探测不删文件
        assert read_shadow_runtime(target, repair_corrupt=False) is None
        assert target.exists()

        # 开启自愈后自动清理损坏文件
        assert read_shadow_runtime(target, repair_corrupt=True) is None
        assert not target.exists()
