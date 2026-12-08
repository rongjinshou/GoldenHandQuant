"""验收入口的命令、隔离目录与失败语义；不实际启动任何子进程。"""

import subprocess
from pathlib import Path

import pytest

from scripts import verify_all


@pytest.fixture
def verification(monkeypatch, tmp_path):
    root = tmp_path / "repo with spaces"
    root.mkdir()
    monkeypatch.setattr(verify_all, "ROOT", root)
    calls = []
    failures = set()

    def fake_step(name, cmd, *, cwd=None):
        calls.append((name, cmd, cwd))
        if name == "pytest":
            base = Path(cmd[cmd.index("--basetemp") + 1])
            assert base.is_absolute()
            assert base.parent.parent == root
            assert base.name == "pytest"
            base.mkdir()
            (base / "test-output.txt").touch()
        return name, name not in failures, 0.1

    monkeypatch.setattr(verify_all, "run_step", fake_step)

    def run(*args):
        monkeypatch.setattr(verify_all.sys, "argv", ["verify_all.py", *args])
        return verify_all.main()

    return root, calls, failures, run


@pytest.mark.parametrize("flag", ["--offline", "--skip-data"])
def test_offline_alias_runs_all_engineering_checks_without_data(verification, capsys, flag):
    _, calls, _, run = verification

    assert run(flag) == 0

    assert [name for name, _, _ in calls] == [
        "dependencies", "ruff", "ty", "doc-governance", "pytest", "frontend-fresh",
    ]
    assert all(cmd[:2] == [verify_all.sys.executable, "-s"] for _, cmd, _ in calls)
    ty_cmd = next(cmd for name, cmd, _ in calls if name == "ty")
    assert ty_cmd[-5:] == ["-m", "ty", "check", "--python", verify_all.sys.executable] or ty_cmd[-6:] == [
        "-m", "ty", "check", "--python", verify_all.sys.executable, "src/",
    ]
    pytest_cmd = next(cmd for name, cmd, _ in calls if name == "pytest")
    assert "tests/" in pytest_cmd
    assert not any(arg.startswith("--ignore") for arg in pytest_cmd)
    assert "工程验收通过；生产数据未验证" in capsys.readouterr().out


@pytest.mark.parametrize("data_ok", [True, False])
def test_default_mode_requires_and_reports_data_quality(verification, capsys, data_ok):
    root, calls, failures, run = verification
    (root / "data").mkdir()
    (root / "data" / "market.duckdb").touch()
    if not data_ok:
        failures.add("data-quality")

    assert run() == (0 if data_ok else 1)

    cmd = next(cmd for name, cmd, _ in calls if name == "data-quality")
    assert cmd[-5:] == ["-m", "src.interfaces.cli.quant", "data", "status", "--check"]
    output = capsys.readouterr().out
    assert "工程验收通过" in output
    assert ("数据质量门禁通过" if data_ok else "数据质量门禁失败") in output


def test_missing_database_fails_but_continues_frontend(verification, monkeypatch, capsys):
    root, calls, _, run = verification
    monkeypatch.setattr(verify_all.sys, "platform", "win32")

    assert run("--frontend") == 1

    assert "data-quality" not in [name for name, _, _ in calls]
    assert calls[-2:] == [
        ("vitest", ["powershell.exe", "-NoProfile", "-Command", "npm.cmd run test"], root / "frontend"),
        ("typecheck", ["powershell.exe", "-NoProfile", "-Command", "npm.cmd run typecheck"], root / "frontend"),
    ]
    output = capsys.readouterr().out
    assert "不存在" in output
    assert "数据质量门禁失败" in output


@pytest.mark.parametrize(
    "failed_step",
    ["dependencies", "ruff", "ty", "doc-governance", "pytest", "frontend-fresh"],
)
def test_offline_engineering_failure_is_nonzero_and_does_not_stop_later_steps(verification, failed_step):
    _, calls, failures, run = verification
    failures.add(failed_step)

    assert run("--offline") == 1

    assert calls[-1][0] == "frontend-fresh"


@pytest.mark.parametrize("pytest_ok", [True, False])
def test_pytest_temp_directories_are_unique_and_cleaned_even_on_failure(verification, pytest_ok):
    root, calls, failures, run = verification
    if not pytest_ok:
        failures.add("pytest")

    for _ in range(2):
        assert run("--offline") == (0 if pytest_ok else 1)

    paths = [Path(cmd[cmd.index("--basetemp") + 1]) for name, cmd, _ in calls if name == "pytest"]
    assert len(set(paths)) == 2
    assert all(not path.parent.exists() for path in paths)
    assert not list(root.glob(".pytest_tmp_verify_*"))


def test_non_windows_frontend_is_failure_without_running_npm(verification, monkeypatch, capsys):
    _, calls, _, run = verification
    monkeypatch.setattr(verify_all.sys, "platform", "linux")

    assert run("--offline", "--frontend") == 1

    assert not any(name in {"vitest", "typecheck"} for name, _, _ in calls)
    assert "Windows" in capsys.readouterr().out


@pytest.mark.parametrize("error", [FileNotFoundError("missing tool"), PermissionError("denied")])
def test_run_step_catches_os_errors_and_uses_current_root(monkeypatch, tmp_path, error):
    calls = []
    monkeypatch.setattr(verify_all, "ROOT", tmp_path)

    def fail_start(cmd, *, cwd):
        calls.append((cmd, cwd))
        raise error

    monkeypatch.setattr(subprocess, "run", fail_start)

    name, ok, elapsed = verify_all.run_step("test-tool", ["missing"])

    assert name == "test-tool"
    assert not ok
    assert elapsed >= 0
    assert calls == [(["missing"], tmp_path)]


@pytest.mark.parametrize("fail_on", ["create", "cleanup"])
def test_temp_directory_os_error_fails_and_keeps_summary(verification, monkeypatch, capsys, fail_on):
    _, calls, _, run = verification
    original = verify_all.tempfile.TemporaryDirectory

    class FaultyTemporaryDirectory:
        def __enter__(self):
            if fail_on == "create":
                raise PermissionError("cannot create test temp")
            self.real = original(prefix=".pytest_tmp_verify_", dir=verify_all.ROOT)
            return self.real.__enter__()

        def __exit__(self, *args):
            self.real.__exit__(*args)
            raise PermissionError("cannot clean test temp")

    monkeypatch.setattr(verify_all.tempfile, "TemporaryDirectory", lambda **_: FaultyTemporaryDirectory())

    assert run("--offline") == 1

    assert calls[-1][0] == "frontend-fresh"
    assert "验收链汇总" in capsys.readouterr().out


@pytest.mark.parametrize("returncode", [0, 7])
def test_run_step_uses_process_returncode(monkeypatch, tmp_path, returncode):
    def finished(cmd, *, cwd):
        assert cwd == tmp_path
        return subprocess.CompletedProcess(cmd, returncode)

    monkeypatch.setattr(subprocess, "run", finished)

    name, ok, elapsed = verify_all.run_step("test-tool", ["tool"], cwd=tmp_path)

    assert name == "test-tool"
    assert ok is (returncode == 0)
    assert elapsed >= 0
