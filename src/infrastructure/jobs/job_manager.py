"""Web 触发的后台任务执行器 — 子进程复用 CLI（设计 DD-1/DD-2 + 1130-storage-split）。

单 worker 线程串行消费队列；可选注入 ResearchStore 将任务状态落盘至 data/research.db，
服务重启后自动恢复历史任务列表、按磁盘日志文件回读 log_tail，并将异常中断遗留的
queued/running 任务诚实收敛为 failed。
"""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.infrastructure.persistence.research_store import ResearchStore

logger = logging.getLogger(__name__)

_LOG_TAIL_LINES = 400
_TERMINATE_GRACE_SECONDS = 5.0


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


def _read_disk_tail(log_path: str, tail: int) -> list[str]:
    """历史恢复任务的内存 log_tail 为空时，按需回读磁盘日志末尾行。"""
    p = Path(log_path)
    if tail <= 0 or not p.is_file():
        return []
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if lines and lines[0].startswith("$ "):
        lines = lines[1:]
    return lines[-tail:]


@dataclass(slots=True, kw_only=True)
class Job:
    job_id: str
    job_type: str
    params: dict
    argv: list[str]
    log_path: str
    status: JobStatus = JobStatus.QUEUED
    created_at: datetime = field(default_factory=datetime.now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    return_code: int | None = None
    log_tail: deque[str] = field(default_factory=lambda: deque(maxlen=_LOG_TAIL_LINES))
    cancel_requested: bool = False
    proc: subprocess.Popen | None = None

    def to_dict(self, *, tail: int = 0) -> dict:
        d: dict = {
            "job_id": self.job_id,
            "job_type": self.job_type,
            "params": self.params,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(timespec="seconds"),
            "started_at": self.started_at.isoformat(timespec="seconds") if self.started_at else None,
            "finished_at": self.finished_at.isoformat(timespec="seconds") if self.finished_at else None,
            "return_code": self.return_code,
            "log_path": self.log_path,
        }
        if tail:
            mem_lines = list(self.log_tail)
            d["log_tail"] = mem_lines[-tail:] if mem_lines else _read_disk_tail(self.log_path, tail)
        return d

    def to_store_row(self) -> dict:
        return {
            "job_id": self.job_id,
            "job_type": self.job_type,
            "params": self.params,
            "argv": [str(a) for a in self.argv],
            "log_path": self.log_path,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(timespec="microseconds"),
            "started_at": self.started_at.isoformat(timespec="microseconds") if self.started_at else None,
            "finished_at": self.finished_at.isoformat(timespec="microseconds") if self.finished_at else None,
            "return_code": self.return_code,
            "cancel_requested": self.cancel_requested,
        }


class JobManager:
    """白名单 argv 子进程执行器。线程安全; worker 为 daemon 线程。"""

    def __init__(
        self,
        *,
        log_dir: Path | str,
        store: ResearchStore | None = None,
    ) -> None:
        self._log_dir = Path(log_dir)
        self._log_dir.mkdir(parents=True, exist_ok=True)
        self._store = store
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._restore_from_store()
        self._worker = threading.Thread(
            target=self._run_loop, name="job-manager-worker", daemon=True)
        self._worker.start()

    def _persist(self, job: Job) -> None:
        if self._store is None:
            return
        try:
            self._store.save_job(job.to_store_row())
        except Exception as exc:
            logger.warning("任务状态持久化失败 (%s): %s", job.job_id, exc)

    def _restore_from_store(self) -> None:
        if self._store is None:
            return
        try:
            rows = self._store.load_jobs()
        except Exception as exc:
            logger.warning("恢复历史任务列表失败: %s", exc)
            return

        now = datetime.now()
        for r in rows:
            try:
                status = JobStatus(r["status"])
            except ValueError:
                status = JobStatus.FAILED
            created_at = datetime.fromisoformat(r["created_at"])
            started_at = datetime.fromisoformat(r["started_at"]) if r.get("started_at") else None
            finished_at = datetime.fromisoformat(r["finished_at"]) if r.get("finished_at") else None
            return_code = r.get("return_code")
            orphaned = status in (JobStatus.QUEUED, JobStatus.RUNNING)
            if orphaned:
                status = JobStatus.FAILED
                finished_at = now
                return_code = -1

            job = Job(
                job_id=r["job_id"],
                job_type=r["job_type"],
                params=r["params"],
                argv=r["argv"],
                log_path=r["log_path"],
                status=status,
                created_at=created_at,
                started_at=started_at,
                finished_at=finished_at,
                return_code=return_code,
                cancel_requested=bool(r.get("cancel_requested", False)),
            )
            if orphaned:
                note = "[job] 服务重启，上次未结束的任务已收敛为 failed"
                job.log_tail.append(note)
                try:
                    with open(job.log_path, "a", encoding="utf-8") as logf:
                        logf.write(note + "\n")
                except OSError:
                    pass
                self._persist(job)

            self._jobs[job.job_id] = job
            self._order.append(job.job_id)

    # ---- 对外接口 ----

    def submit(self, *, job_type: str, params: dict, argv: list[str]) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(job_id=job_id, job_type=job_type, params=dict(params), argv=list(argv),
                  log_path=str(self._log_dir / f"{job_id}.log"))
        with self._lock:
            self._jobs[job_id] = job
            self._order.append(job_id)
            self._persist(job)
        self._queue.put(job_id)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[Job]:
        with self._lock:
            return [self._jobs[jid] for jid in reversed(self._order)]

    def has_active(self) -> bool:
        with self._lock:
            return any(j.status in (JobStatus.QUEUED, JobStatus.RUNNING)
                       for j in self._jobs.values())

    def cancel(self, job_id: str) -> Job:
        """取消任务。

        Raises:
            KeyError: 未知 job_id（路由映射 404）。
            ValueError: 任务已结束，无法取消（路由映射 409）。
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(f"unknown job: {job_id}")
            match job.status:
                case JobStatus.QUEUED:
                    job.cancel_requested = True
                    job.status = JobStatus.CANCELED
                    job.finished_at = datetime.now()
                    self._persist(job)
                    return job
                case JobStatus.RUNNING:
                    job.cancel_requested = True
                    self._persist(job)
                    proc = job.proc
                case _:
                    raise ValueError(f"job already finished: {job_id}")
        if proc is not None:
            proc.terminate()
            # 若子进程无视 SIGTERM 且不关管道，宽限期后强杀，防 worker 永久阻塞
            def _force_kill() -> None:
                try:
                    proc.kill()
                except (ProcessLookupError, OSError):
                    pass  # 进程已退出，忽略

            killer = threading.Timer(_TERMINATE_GRACE_SECONDS, _force_kill)
            killer.daemon = True  # 防止未触发的计时器阻塞解释器关停
            killer.start()
        return job

    # ---- worker ----

    def _run_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            job = self.get(job_id)
            if job is None or job.status is not JobStatus.QUEUED:
                continue  # 排队期被取消
            try:
                self._execute(job)
            except Exception as exc:
                # 兜住 _execute 内一切未预期异常，防 worker 线程死亡
                with self._lock:
                    job.log_tail.append(f"[job] 执行异常: {exc}")
                    job.return_code = -1
                    job.finished_at = datetime.now()
                    job.proc = None
                    job.status = JobStatus.FAILED
                    self._persist(job)

    def _execute(self, job: Job) -> None:
        # CAS 守卫：取消后不再执行（QUEUED→RUNNING 原子检查）
        with self._lock:
            if job.status is not JobStatus.QUEUED:
                return
            job.status = JobStatus.RUNNING
            job.started_at = datetime.now()
            self._persist(job)
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
        rc: int
        try:
            with open(job.log_path, "w", encoding="utf-8") as logf:
                logf.write("$ " + " ".join(job.argv) + "\n")
                job.proc = subprocess.Popen(
                    job.argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", env=env,
                )
                # Popen 成功后检查 cancel_requested（修"cancel 时 proc 还是 None"的窗口）
                with self._lock:
                    if job.cancel_requested:
                        job.proc.terminate()
                assert job.proc.stdout is not None
                for raw in job.proc.stdout:
                    line = raw.rstrip("\n")
                    job.log_tail.append(line)
                    logf.write(line + "\n")
                    logf.flush()
                try:
                    rc = job.proc.wait(timeout=_TERMINATE_GRACE_SECONDS)
                except subprocess.TimeoutExpired:
                    job.proc.kill()
                    rc = job.proc.wait()
        except OSError as exc:  # 可执行文件不存在等启动失败
            job.log_tail.append(f"[job] 启动失败: {exc}")
            if job.proc is not None:
                try:
                    job.proc.kill()
                    job.proc.wait()
                except (ProcessLookupError, OSError):
                    pass  # 进程已退出
            rc = -1
        with self._lock:
            job.return_code = rc
            job.finished_at = datetime.now()
            job.proc = None
            if job.cancel_requested:
                job.status = JobStatus.CANCELED
            elif rc == 0:
                job.status = JobStatus.SUCCEEDED
            else:
                job.status = JobStatus.FAILED
            self._persist(job)
