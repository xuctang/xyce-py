from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import pickle
from pathlib import Path
import subprocess
import sys

import pytest

from xyce_py import XyceProcessResult, XyceRunError, find_xyce_executable, run_xyce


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


def test_unusable_working_directory_is_named_on_every_system(tmp_path):
    # subprocess on Windows calls a missing directory NotADirectoryError.
    file = tmp_path / "file"
    file.touch()
    for cwd, error in [(tmp_path / "missing", FileNotFoundError), (file, NotADirectoryError)]:
        with pytest.raises(error, match=cwd.name):
            run_xyce(["-V"], xyce_path=sys.executable, cwd=cwd)


def test_direct_execution_rejects_string_arguments():
    with pytest.raises(TypeError, match="args"):
        run_xyce("-v", xyce_path=sys.executable)


def test_path_search_skips_the_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    install = tmp_path / "solver bin"
    install.mkdir()
    name = "Xyce.exe" if os.name == "nt" else "Xyce"
    for directory in (tmp_path, install):
        exe = directory / name
        exe.touch()
        exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(install))
    assert Path(find_xyce_executable()) == install / name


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
    assert run_xyce([], xyce_path="./Xyce", cwd=stage).stdout == str(alias)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert run_xyce([], cwd=stage).stdout == str(alias)


@pytest.mark.skipif(os.name == "nt", reason="POSIX path traversal errors")
def test_invalid_paths_are_not_normalized_into_valid_launches(tmp_path):
    def outcome(launch):
        try:
            return launch().returncode
        except OSError as error:
            return type(error)

    # The path reaches the system as written. Most refuse the slash, but macOS 15 on Intel launches the program.
    program = sys.executable + "/"
    assert outcome(lambda: run_xyce(["-V"], xyce_path=program)) == outcome(lambda: subprocess.run([program, "-V"]))
    with pytest.raises(FileNotFoundError):
        run_xyce(["-V"], xyce_path=sys.executable, cwd=tmp_path / "missing" / "..")
    with pytest.raises(FileNotFoundError):
        run_xyce(["-V"], xyce_path=sys.executable, cwd="")


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable permissions")
def test_non_executable_path_preserves_permission_error(tmp_path):
    exe = tmp_path / "Xyce"
    exe.write_text("not executable")
    with pytest.raises(PermissionError):
        run_xyce([], xyce_path=str(exe))


# A launcher whose child must not outlive it.
TREE = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', sys.argv[1]]); print('started', flush=True); exec(sys.argv[1])"


def test_timeout_stops_the_solver_and_its_children(processes):
    with pytest.raises(XyceRunError, match="timed out") as caught:
        run_xyce(["-c", TREE, processes.hold], xyce_path=sys.executable, timeout=2)
    assert "started" in caught.value.stdout
    processes.wait_for(2)
    processes.assert_ended()


@pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")
@pytest.mark.parametrize("launcher_exits", [True, False])
def test_timeout_stops_every_process_group_of_the_session(processes, launcher_exits):
    tree = TREE.replace("sys.argv[1]])", "sys.argv[1]], process_group=0)")
    if launcher_exits:
        tree = tree.removesuffix("; exec(sys.argv[1])")
    with pytest.raises(XyceRunError, match="timed out"):
        run_xyce(["-c", tree, processes.hold], xyce_path=sys.executable, timeout=2)
    processes.wait_for(1 if launcher_exits else 2)
    processes.assert_ended()


def test_keyboard_interrupt_stops_the_solver_and_its_children(processes, press_ctrl_c):
    def interrupt():
        processes.wait_for(2)
        press_ctrl_c()

    with ThreadPoolExecutor() as pool:
        pool.submit(interrupt)
        with pytest.raises(KeyboardInterrupt):
            run_xyce(["-c", TREE, processes.hold], xyce_path=sys.executable)
    processes.assert_ended()


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), -1.0])
def test_invalid_timeout_is_refused(timeout):
    with pytest.raises(ValueError, match="finite"):
        run_xyce(["-V"], xyce_path=sys.executable, timeout=timeout)
