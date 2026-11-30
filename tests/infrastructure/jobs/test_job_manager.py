"""JobManager 生命周期测试 — 用 sys.executable -c 微脚本, 不依赖任何 CLI。"""

import sys
import time
from pathlib import Path

from src.infrastructure.jobs.job_manager import JobManager, JobStatus


def _wait(predicate, timeout: float = 20.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


class TestJobLifecycle:
    def test_success_job_captures_log_and_status(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        job = mgr.submit(job_type="demo", params={"x": 1},
                         argv=_py("print('hello'); print('world')"))
        assert job.status is JobStatus.QUEUED

        assert _wait(lambda: job.status is JobStatus.SUCCEEDED)
        assert job.return_code == 0
        assert job.started_at is not None and job.finished_at is not None
        assert "hello" in list(job.log_tail)
        assert "world" in Path(job.log_path).read_text(encoding="utf-8")

    def test_failure_job_keeps_return_code(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        job = mgr.submit(job_type="demo", params={},
                         argv=_py("import sys; print('boom'); sys.exit(3)"))
        assert _wait(lambda: job.status is JobStatus.FAILED)
        assert job.return_code == 3
        assert "boom" in list(job.log_tail)

    def test_jobs_run_serially_in_submit_order(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        j1 = mgr.submit(job_type="demo", params={},
                        argv=_py("import time; time.sleep(0.4)"))
        j2 = mgr.submit(job_type="demo", params={}, argv=_py("pass"))
        assert _wait(lambda: j2.status is JobStatus.SUCCEEDED)
        assert j1.status is JobStatus.SUCCEEDED
        assert j2.started_at >= j1.finished_at

    def test_to_dict_shape(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        job = mgr.submit(job_type="demo", params={"a": 1}, argv=_py("print('x')"))
        assert _wait(lambda: job.status is JobStatus.SUCCEEDED)
        d = job.to_dict(tail=10)
        assert d["job_id"] == job.job_id
        assert d["job_type"] == "demo"
        assert d["params"] == {"a": 1}
        assert d["status"] == "succeeded"
        assert d["log_tail"] == ["x"]
        assert "log_tail" not in job.to_dict()


class TestCancel:
    def test_cancel_queued_job(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        blocker = mgr.submit(job_type="demo", params={},
                             argv=_py("import time; time.sleep(30)"))
        queued = mgr.submit(job_type="demo", params={}, argv=_py("pass"))
        canceled = mgr.cancel(queued.job_id)
        assert canceled.status is JobStatus.CANCELED
        mgr.cancel(blocker.job_id)
        assert _wait(lambda: blocker.status is JobStatus.CANCELED)
        # 被取消的排队任务永远不会启动
        assert queued.started_at is None

    def test_cancel_running_job_terminates_process(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        job = mgr.submit(job_type="demo", params={},
                         argv=_py("import time; print('started', flush=True); time.sleep(30)"))
        assert _wait(lambda: job.status is JobStatus.RUNNING and "started" in list(job.log_tail))
        mgr.cancel(job.job_id)
        assert _wait(lambda: job.status is JobStatus.CANCELED)
        assert job.finished_at is not None

    def test_cancel_finished_job_raises(self, tmp_path: Path) -> None:
        import pytest

        mgr = JobManager(log_dir=tmp_path)
        job = mgr.submit(job_type="demo", params={}, argv=_py("pass"))
        assert _wait(lambda: job.status is JobStatus.SUCCEEDED)
        with pytest.raises(ValueError):
            mgr.cancel(job.job_id)

    def test_cancel_unknown_job_raises(self, tmp_path: Path) -> None:
        import pytest

        mgr = JobManager(log_dir=tmp_path)
        with pytest.raises(KeyError):
            mgr.cancel("nope")


class TestRegistry:
    def test_list_jobs_newest_first_and_has_active(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        assert mgr.has_active() is False
        j1 = mgr.submit(job_type="a", params={}, argv=_py("pass"))
        j2 = mgr.submit(job_type="b", params={}, argv=_py("pass"))
        assert [j.job_id for j in mgr.list_jobs()] == [j2.job_id, j1.job_id]
        assert _wait(lambda: not mgr.has_active())

    def test_bad_executable_marks_failed(self, tmp_path: Path) -> None:
        mgr = JobManager(log_dir=tmp_path)
        job = mgr.submit(job_type="demo", params={},
                         argv=["definitely-not-a-real-binary-xyz"])
        assert _wait(lambda: job.status is JobStatus.FAILED)
        assert any("启动失败" in line for line in job.log_tail)


class TestWorkerResilience:
    def test_malformed_argv_marks_failed_worker_survives(self, tmp_path: Path) -> None:
        """非法 argv 触发非 OSError 异常 → 护栏标 FAILED; worker 继续处理后续任务。

        故意传 [123]: Windows 下 argv=[] 抛 OSError(WinError 87) 走旧分支,
        命中不了 _run_loop 的 Exception 护栏; [123] 两平台都抛 TypeError。
        """
        mgr = JobManager(log_dir=tmp_path)
        bad_job = mgr.submit(job_type="demo", params={}, argv=[123])  # type: ignore[list-item]
        assert _wait(lambda: bad_job.status is JobStatus.FAILED, timeout=10.0)
        assert bad_job.return_code == -1

        # worker 没有崩溃：继续处理后续任务
        good_job = mgr.submit(job_type="demo", params={}, argv=_py("print('ok')"))
        assert _wait(lambda: good_job.status is JobStatus.SUCCEEDED, timeout=15.0)
        assert "ok" in list(good_job.log_tail)

    def test_chinese_output_captured_in_log_tail(self, tmp_path: Path) -> None:
        """子进程输出中文 → log_tail 能正确捕获（PYTHONUTF8=1 保证 Windows 下不乱码）。"""
        mgr = JobManager(log_dir=tmp_path)
        job = mgr.submit(job_type="demo", params={},
                         argv=_py("print('中文日志')"))
        assert _wait(lambda: job.status is JobStatus.SUCCEEDED, timeout=15.0)
        assert any("中文日志" in line for line in job.log_tail)


class TestJobPersistence:
    def test_restart_restores_finished_jobs_and_disk_log_tail(self, tmp_path: Path) -> None:
        from src.infrastructure.persistence.research_store import ResearchStore

        db_path = tmp_path / "research.db"
        log_dir = tmp_path / "logs"

        store1 = ResearchStore(db_path)
        mgr1 = JobManager(log_dir=log_dir, store=store1)
        j = mgr1.submit(job_type="backtest", params={"s": "dual_ma"},
                        argv=_py("print('line-1'); print('line-2')"))
        assert _wait(lambda: j.status is JobStatus.SUCCEEDED)
        store1.close()

        store2 = ResearchStore(db_path)
        try:
            mgr2 = JobManager(log_dir=log_dir, store=store2)
            restored = mgr2.get(j.job_id)
            assert restored is not None
            assert restored.status is JobStatus.SUCCEEDED
            assert restored.return_code == 0
            assert restored.to_dict(tail=5)["log_tail"] == ["line-1", "line-2"]
        finally:
            store2.close()

    def test_restart_converges_orphaned_running_and_queued_jobs_to_failed(
        self, tmp_path: Path
    ) -> None:
        from src.infrastructure.persistence.research_store import ResearchStore

        db_path = tmp_path / "research.db"
        log_dir = tmp_path / "logs"
        log_dir.mkdir()
        orphan_log = log_dir / "orphan1.log"
        orphan_log.write_text("$ python -m quant\nstep-a\n", encoding="utf-8")

        with ResearchStore(db_path) as seed_store:
            seed_store.save_job({
                "job_id": "orphan1",
                "job_type": "factor_test",
                "params": {"factors": "P0"},
                "argv": ["python", "-m", "quant"],
                "log_path": str(orphan_log),
                "status": "running",
                "created_at": "2026-11-30T10:00:00",
                "started_at": "2026-11-30T10:00:01",
                "finished_at": None,
                "return_code": None,
                "cancel_requested": False,
            })

        with ResearchStore(db_path) as store2:
            mgr = JobManager(log_dir=log_dir, store=store2)
            assert mgr.has_active() is False
            job = mgr.get("orphan1")
            assert job is not None
            assert job.status is JobStatus.FAILED
            assert job.return_code == -1
            assert job.finished_at is not None
            persisted = store2.load_jobs()[0]
            assert persisted["status"] == "failed"
            assert persisted["return_code"] == -1
