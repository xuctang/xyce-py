from __future__ import annotations

import pickle
import sys

import pytest

from xyce_py import OutputSpec, XyceProcessResult, XyceProject, XyceRunError
import xyce_py.netlists as netlists

pytestmark = pytest.mark.unit
NETLIST = "* native project\n.END\n"


def install_solver(monkeypatch, *, files=None, returncode=0):
    calls = []
    def execute(args, *, xyce_path, cwd, timeout):
        calls.append((args, xyce_path, cwd, timeout))
        assert (cwd / "circuit.cir").read_text() == NETLIST
        for name, text in (files or {}).items():
            path = cwd / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return XyceProcessResult((xyce_path, *args), cwd, returncode, "out", "err", 0.25)
    monkeypatch.setattr(netlists, "run_xyce", execute)
    return calls


@pytest.mark.parametrize("text", ["", "   ", "* .END\n", ".SUBCKT a 1\n.ENDS\n"])
def test_project_requires_complete_native_netlist(text):
    with pytest.raises(ValueError):
        XyceProject("native", text)


def test_from_file_reads_exact_text_and_owns_output_sequence(tmp_path):
    path = tmp_path / "physical.cir"
    path.write_text(NETLIST)
    specs = [OutputSpec.text("report", "report.txt", required=False)]
    project = XyceProject.from_file(path, output_specs=iter(specs))
    specs.clear()
    assert project.name == "physical"
    assert project.netlist_content == NETLIST
    assert len(project.output_specs) == 1


def test_project_without_csv_does_not_invent_output(monkeypatch, tmp_path):
    calls = install_solver(monkeypatch)
    result = XyceProject("native", NETLIST).run(xyce_path=sys.executable, base_out_dir=tmp_path, timeout=2)
    assert dict(result.outputs) == {}
    assert result.netlist_path.read_text() == NETLIST
    assert result.stdout == "out" and result.stderr == "err"
    assert result.solve_time_sec == 0.25
    assert calls[0][0] == ["circuit.cir"]
    assert calls[0][3] == 2


def test_project_loads_all_outputs_before_cleaning_owned_directory(monkeypatch, tmp_path):
    install_solver(monkeypatch, files={"nested/wave.csv": "TIME,V(1)\n0,1\n", "report.txt": "GAIN = 0.5\n"})
    project = XyceProject("native", NETLIST, (
        OutputSpec.csv("waveforms", "nested/wave.csv"),
        OutputSpec.text("measurements", "report.txt"),
    ))
    result = project.run(xyce_path=sys.executable, base_out_dir=tmp_path, keep_run_dir=False)
    assert not result.run_dir.exists()
    assert result.output("waveforms").frame.iloc[0]["V(1)"] == 1
    assert result.measurements()["GAIN"].value == 0.5
    with pytest.raises(TypeError):
        result.outputs["other"] = result.output("waveforms")
    copied = pickle.loads(pickle.dumps(result))
    assert copied.output("waveforms").frame.equals(result.output("waveforms").frame)


def test_caller_directory_and_unrelated_files_survive_cleanup(monkeypatch, tmp_path):
    install_solver(monkeypatch, files={"report.txt": "report"})
    target = tmp_path / "caller"
    target.mkdir()
    (target / "model.lib").write_text("user input")
    result = XyceProject("native", NETLIST, (OutputSpec.text("report", "report.txt"),)).run(
        xyce_path=sys.executable, target_dir=target, keep_run_dir=False)
    assert target.is_dir()
    assert (target / "model.lib").read_text() == "user input"
    assert not result.netlist_path.exists()
    assert not (target / "report.txt").exists()


@pytest.mark.parametrize("existing", ["circuit.cir", "report.txt", "nested/wave.csv"])
def test_existing_managed_files_fail_without_overwriting(monkeypatch, tmp_path, existing):
    install_solver(monkeypatch)
    target = tmp_path / "caller"
    old = target / existing
    old.parent.mkdir(parents=True)
    old.write_text("original")
    project = XyceProject("native", NETLIST, (
        OutputSpec.text("report", "report.txt"), OutputSpec.csv("waveforms", "nested/wave.csv")))
    with pytest.raises(FileExistsError):
        project.run(xyce_path=sys.executable, target_dir=target)
    assert old.read_text() == "original"
    if existing != "circuit.cir":
        assert not (target / "circuit.cir").exists()


def test_failure_retains_process_evidence_and_files(monkeypatch, tmp_path):
    install_solver(monkeypatch, returncode=7, files={"partial.txt": "partial"})
    with pytest.raises(XyceRunError) as caught:
        XyceProject("native", NETLIST).run(
            xyce_path=sys.executable, base_out_dir=tmp_path, keep_run_dir=False)
    error = caught.value
    assert error.returncode == 7 and error.stdout == "out" and error.stderr == "err"
    assert error.netlist_path.read_text() == NETLIST
    assert (error.run_dir / "partial.txt").exists()


def test_parse_failure_keeps_success_exit_code_logs_and_original_cause(monkeypatch, tmp_path):
    install_solver(monkeypatch)
    with pytest.raises(XyceRunError) as caught:
        XyceProject("native", NETLIST, (OutputSpec.csv("waveforms", "missing.csv"),)).run(
            xyce_path=sys.executable, base_out_dir=tmp_path, keep_run_dir=False)
    error = caught.value
    assert error.returncode == 0
    assert error.stdout == "out" and error.stderr == "err"
    assert error.solve_time_sec == 0.25
    assert isinstance(error.__cause__, FileNotFoundError)
    assert error.cause is error.__cause__
    assert error.netlist_path.exists()


def test_present_corrupt_optional_output_is_an_error(monkeypatch, tmp_path):
    install_solver(monkeypatch, files={"broken.csv": 'TIME,V(1)\n0,"unterminated\n'})
    with pytest.raises(XyceRunError) as caught:
        XyceProject("native", NETLIST, (OutputSpec.csv("waveforms", "broken.csv", required=False),)).run(
            xyce_path=sys.executable, base_out_dir=tmp_path, keep_run_dir=False)
    assert caught.value.returncode == 0
    assert caught.value.netlist_path.exists()


def test_project_timeout_enriches_existing_error_without_losing_cause(monkeypatch, tmp_path):
    original = TimeoutError("deadline")
    error = XyceRunError("timed out", stdout="partial", cause=original)
    def timeout(*args, **kwargs):
        raise error
    monkeypatch.setattr(netlists, "run_xyce", timeout)
    with pytest.raises(XyceRunError) as caught:
        XyceProject("native", NETLIST).run(xyce_path=sys.executable, base_out_dir=tmp_path)
    assert caught.value is error
    assert error.cause is original
    assert error.netlist_path.exists()


def test_optional_missing_output_is_explicit(monkeypatch, tmp_path):
    install_solver(monkeypatch)
    result = XyceProject("native", NETLIST, (OutputSpec.csv("waveforms", "missing.csv", required=False),)).run(
        xyce_path=sys.executable, base_out_dir=tmp_path)
    assert result.output("waveforms").exists is False


def test_explicit_relative_executable_resolves_before_directory_changes(monkeypatch, tmp_path):
    import os
    if os.name == "nt":
        pytest.skip("POSIX executable script")
    exe = tmp_path / "bin" / "Xyce"
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\nprintf 'native output'\n")
    exe.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    result = XyceProject("native", NETLIST).run(xyce_path="./bin/Xyce", base_out_dir="runs")
    assert result.stdout == "native output"
    assert result.execution.command[0] == str(exe)


def test_invalid_executable_fails_before_creating_run_directory(tmp_path):
    with pytest.raises(FileNotFoundError):
        XyceProject("native", NETLIST).run(xyce_path=str(tmp_path / "missing"), base_out_dir=tmp_path / "runs")
    assert not (tmp_path / "runs").exists()


def test_nested_symlink_cannot_write_outside_target(monkeypatch, tmp_path):
    install_solver(monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    target = tmp_path / "caller"
    target.mkdir()
    try:
        (target / "nested").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="escapes"):
        XyceProject("native", NETLIST, (OutputSpec.csv("waveforms", "nested/out.csv"),)).run(
            xyce_path=sys.executable, target_dir=target)
    assert list(outside.iterdir()) == []
    assert not (target / "circuit.cir").exists()


def test_default_runs_use_distinct_directories(monkeypatch, tmp_path):
    install_solver(monkeypatch)
    project = XyceProject("native", NETLIST)
    first = project.run(xyce_path=sys.executable, base_out_dir=tmp_path)
    second = project.run(xyce_path=sys.executable, base_out_dir=tmp_path)
    assert first.run_dir != second.run_dir
