from __future__ import annotations

import os
import pickle
from pathlib import Path
import subprocess
import sys
import time

import pytest

from xyce_py import XyceProcessResult, XyceRunError, run_xyce
import xyce_py.engine as engine

pytestmark = pytest.mark.unit


def test_direct_execution_preserves_arguments_files_and_nonzero_exit(tmp_path):
    original = tmp_path / "physical.cir"
    original.write_text("unchanged")
    result = run_xyce(
        ["-c", "import os,sys; print(os.getcwd()); print(sys.argv[1]); print('warning', file=sys.stderr); sys.exit(7)", "physical.cir"],
        xyce_path=sys.executable, cwd=tmp_path,
    )
    assert isinstance(result, XyceProcessResult)
    assert result.command[-1] == "physical.cir"
    assert result.cwd == tmp_path
    assert result.returncode == 7
    assert str(tmp_path) in result.stdout
    assert "physical.cir" in result.stdout
    assert result.stderr == "warning" + os.linesep
    assert result.elapsed_sec >= 0
    assert list(tmp_path.iterdir()) == [original]
    assert original.read_text() == "unchanged"
    assert pickle.loads(pickle.dumps(result)) == result


def test_direct_execution_decodes_bad_utf8_in_both_streams(tmp_path):
    result = run_xyce(["-c", "import os; os.write(1, b'out\\xff'); os.write(2, b'err\\xfe')"],
                      xyce_path=sys.executable, cwd=tmp_path)
    assert result.stdout == "out\ufffd"
    assert result.stderr == "err\ufffd"


def test_timeout_retains_logs_directory_elapsed_and_cause(tmp_path):
    with pytest.raises(XyceRunError, match="timed out") as caught:
        run_xyce(["-c", "import time,sys; print('out', flush=True); print('err', file=sys.stderr, flush=True); time.sleep(10)"],
                 xyce_path=sys.executable, cwd=tmp_path, timeout=0.3)
    error = caught.value
    assert error.returncode is None
    assert error.run_dir == tmp_path
    assert error.stdout == "out" + os.linesep
    assert error.stderr == "err" + os.linesep
    assert error.elapsed_sec >= 0.3
    assert isinstance(error.__cause__, subprocess.TimeoutExpired)
    copied = pickle.loads(pickle.dumps(error))
    assert copied.command == error.command
    assert copied.stdout == error.stdout


def test_missing_explicit_executable_does_not_fall_back(tmp_path):
    with pytest.raises(FileNotFoundError):
        run_xyce([], xyce_path=str(tmp_path / "missing"))


def test_native_launch_errors_propagate(tmp_path):
    missing = tmp_path / "missing"
    with pytest.raises(OSError) as native:
        subprocess.run([sys.executable, "-V"], cwd=missing, check=True)
    with pytest.raises(type(native.value)):
        run_xyce(["-V"], xyce_path=sys.executable, cwd=missing)


def test_direct_execution_rejects_string_arguments():
    with pytest.raises(TypeError, match="sequence"):
        run_xyce("-v", xyce_path=sys.executable)


def test_path_search_uses_installed_executable_even_when_cwd_has_one(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    install = tmp_path / "solver bin"
    install.mkdir()
    name = "Xyce.exe" if os.name == "nt" else "Xyce"
    for directory in (tmp_path, install):
        exe = directory / name
        exe.touch()
        exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(install))
    monkeypatch.setenv("PATHEXT", ".exe")
    monkeypatch.setattr(engine, "_candidate_xyce_paths", lambda: pytest.fail("PATH was found"))
    assert Path(engine.find_xyce_executable()) == install / name


def test_missing_discovery_fails_immediately(monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(engine, "_candidate_xyce_paths", lambda: ())
    with pytest.raises(FileNotFoundError):
        engine.find_xyce_executable()


@pytest.mark.skipif(os.name == "nt", reason="POSIX script and symlink semantics")
def test_solver_alias_survives_path_lookup_and_working_directory_change(monkeypatch, tmp_path):
    launcher = tmp_path / "launcher"
    launcher.write_text('#!/bin/sh\nprintf "%s" "$0"\n')
    launcher.chmod(0o755)
    alias = tmp_path / "Xyce"
    alias.symlink_to(launcher)
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "")
    with pytest.raises(FileNotFoundError):
        run_xyce([], xyce_path="Xyce", cwd=stage)
    assert run_xyce([], xyce_path=Path("Xyce"), cwd=stage).stdout == str(alias)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert run_xyce([], cwd=stage).stdout == str(alias)


@pytest.mark.skipif(os.name == "nt", reason="POSIX path traversal errors")
def test_invalid_paths_are_not_normalized_into_valid_launches(tmp_path):
    with pytest.raises(NotADirectoryError):
        run_xyce(["-V"], xyce_path=sys.executable + "/")
    with pytest.raises(FileNotFoundError):
        run_xyce(["-V"], xyce_path=sys.executable, cwd=tmp_path / "missing" / "..")
    with pytest.raises(FileNotFoundError):
        run_xyce(["-V"], xyce_path=sys.executable, cwd="")


def test_windows_discovery_uses_newest_version_in_program_files(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    for version in ("7.9", "7.10"):
        exe = tmp_path / f"Xyce {version}" / "bin" / "Xyce.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        exe.chmod(0o755)
    assert Path(engine.find_xyce_executable()) == tmp_path / "Xyce 7.10" / "bin" / "Xyce.exe"


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable permissions")
def test_non_executable_path_preserves_permission_error(tmp_path):
    exe = tmp_path / "Xyce"
    exe.write_text("not executable")
    with pytest.raises(PermissionError):
        run_xyce([], xyce_path=str(exe))


def test_keyboard_interrupt_cleans_up_and_propagates(monkeypatch, tmp_path):
    original = engine.subprocess.Popen.communicate
    first = True

    def communicate(self, *args, **kwargs):
        nonlocal first
        if first:
            first = False
            raise KeyboardInterrupt
        return original(self, *args, **kwargs)

    monkeypatch.setattr(engine.subprocess.Popen, "communicate", communicate)
    with pytest.raises(KeyboardInterrupt):
        run_xyce(["-c", "import time; time.sleep(10)"], xyce_path=sys.executable, cwd=tmp_path)


def test_timeout_stops_descendants_even_after_parent_exits(tmp_path, wait_for_solver_exit):
    marker = tmp_path / "child-survived"
    child = "import pathlib,time; time.sleep(0.8); pathlib.Path(" + repr(str(marker)) + ").write_text('alive')"
    parent = "import subprocess,sys; subprocess.Popen([sys.executable, '-c', " + repr(child) + "]); print('parent-exit', flush=True)"
    with pytest.raises(XyceRunError) as caught:
        run_xyce(["-c", parent], xyce_path=sys.executable, cwd=tmp_path, timeout=0.2)
    assert "parent-exit" in caught.value.stdout
    wait_for_solver_exit()
    assert not marker.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX TimeoutExpired contains captured bytes")
def test_timeout_does_not_wait_for_inherited_pipes_again(monkeypatch):
    def timeout_at_exit(process, *, timeout):
        # Simulate a deadline after the launcher exits but before pipe EOF.
        output = process.stdout.readline()
        raise subprocess.TimeoutExpired(process.args, timeout, output=output)

    monkeypatch.setattr(subprocess.Popen, "communicate", timeout_at_exit)
    with pytest.raises(XyceRunError) as caught:
        run_xyce(["-c", "print('partial')"], xyce_path=sys.executable, timeout=1)
    assert caught.value.stdout == "partial\n"
    assert caught.value.stderr == ""


@pytest.mark.parametrize("failure", [KeyboardInterrupt, OSError])
def test_interrupt_stops_descendants(monkeypatch, tmp_path, failure, wait_for_solver_exit):
    import xyce_py.engine as engine

    marker = tmp_path / "started"
    survivor = tmp_path / "survived"
    child = "import pathlib,time; pathlib.Path(" + repr(str(marker)) + ").write_text('started'); time.sleep(0.8); pathlib.Path(" + repr(str(survivor)) + ").write_text('alive')"
    parent = "import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', " + repr(child) + "]); time.sleep(10)"
    original = engine.subprocess.Popen.communicate
    first = True

    def communicate(self, *args, **kwargs):
        nonlocal first
        if first:
            first = False
            deadline = time.monotonic() + 3
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert marker.exists()
            raise failure
        return original(self, *args, **kwargs)

    monkeypatch.setattr(engine.subprocess.Popen, "communicate", communicate)
    with pytest.raises(failure):
        run_xyce(["-c", parent], xyce_path=sys.executable, cwd=tmp_path)
    wait_for_solver_exit()
    assert not survivor.exists()


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_timeout_fails_before_launch(timeout, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected launch"))
    with pytest.raises(ValueError, match="finite"):
        run_xyce([], xyce_path=sys.executable, timeout=timeout)
