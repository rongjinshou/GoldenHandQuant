"""影子盘脚本装配：外部步骤超时必须收口，运行状态写入必须可解析。"""

import json
import subprocess
from pathlib import Path

from scripts.shadow_tuesday import _build_status_publisher, _run_step


def test_run_step_timeout_returns_failed_result(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd=["PY", "slow.py"],
            timeout=7200,
            output="partial stdout",
            stderr="partial stderr",
        )

    monkeypatch.setattr(subprocess, "run", timeout)
    result = _run_step("slow", ["PY", "slow.py"])
    assert result.ok is False
    assert "超时" in result.output_tail
    assert "partial stdout" in result.output_tail


def test_status_publisher_writes_atomic_json(tmp_path: Path):
    path = tmp_path / "shadow_runtime.json"
    publish = _build_status_publisher(path)
    publish("morning", "waiting_qmt", "QMT 未上线，继续等待")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["stage"] == "morning"
    assert payload["state"] == "waiting_qmt"
    assert payload["detail"] == "QMT 未上线，继续等待"
    assert isinstance(payload["pid"], int)
