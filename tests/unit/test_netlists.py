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


def test_native_end_requires_active_top_level_statement():
    for text in [".END\n", "* native\n  .END\n", "* native\n.SUBCKT x a\n.END\n.ENDS\n"]:
        with pytest.raises(ValueError, match="END"):
            XyceProject("native", text)
    XyceProject("native", "* native\n.end; comment\n")


def test_named_run_rejects_external_alias_before_creating_directories(monkeypatch, tmp_path):
    calls = install_solver(monkeypatch)
    base = tmp_path / "runs"
    outside = tmp_path / "user"
    base.mkdir()
    outside.mkdir()
    try:
        (base / "alias").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="escapes"):
        XyceProject("native", NETLIST).run(
            xyce_path=sys.executable, base_out_dir=base, run_name="alias/child")
    assert not calls and not list(outside.iterdir())


def test_cleanup_keeps_caller_prn_and_shares_read_aliases(monkeypatch, tmp_path):
    install_solver(monkeypatch, files={"data.csv": "V(1)\n1\n"})
    existing = tmp_path / "data.prn"
    existing.write_text("caller")
    project = XyceProject("native", NETLIST, (
        OutputSpec.csv("a", "data.csv"), OutputSpec.csv("b", "./data.csv")))
    result = project.run(xyce_path=sys.executable, base_out_dir=tmp_path.parent,
                         run_name=tmp_path.name, keep_run_dir=False)
    assert result.output("a").frame is result.output("b").frame
    assert existing.read_text() == "caller"
    assert not (tmp_path / "data.csv").exists()


@pytest.mark.parametrize("alias", ["CIRCUIT.CIR", "OUT.CSV", "./out.csv"])
def test_output_aliases_follow_target_filesystem(monkeypatch, tmp_path, alias):
    from xyce_py import PrintDirective

    probe = tmp_path / "probe"
    probe.touch()
    insensitive = (tmp_path / "PROBE").exists()
    files = {alias: "V(1)\n1\n", "out.csv": "I(V1)\n2\n"}
    calls = install_solver(monkeypatch, files=files)
    specs = (PrintDirective("DC", ["I(V1)"], file="out.csv").output_spec(),
             PrintDirective("DC", ["V(1)"], file=alias, name="v").output_spec())
    project = XyceProject("native", NETLIST, specs)
    if insensitive or alias == "./out.csv":
        with pytest.raises(ValueError):
            project.run(xyce_path=sys.executable, target_dir=tmp_path)
        assert not calls
        assert list(tmp_path.iterdir()) == [probe]
    else:
        result = project.run(xyce_path=sys.executable, target_dir=tmp_path)
        assert result.netlist_path.read_text() == NETLIST
        assert result.output("v").frame.iloc[0, 0] == 1


@pytest.fixture
def measuring_graph():
    from xyce_py import CircuitGraph, VoltageSource

    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("a", "gnd", [VoltageSource("s", 1)])
    graph.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['a']})")
    return graph


def test_existing_auto_measurements_are_never_reused_or_removed(tmp_path, measuring_graph):
    project = measuring_graph.compile_project("native", [".TRAN 1u 2u"])
    existing = tmp_path / "circuit.cir.mt3"
    existing.write_text("PEAK = 42")
    with pytest.raises(FileExistsError, match="mt3"):
        project.run(xyce_path=sys.executable, target_dir=tmp_path, keep_run_dir=False)
    assert existing.read_text() == "PEAK = 42"
    assert not (tmp_path / "circuit.cir").exists()


@pytest.mark.parametrize("indices", [(2,), (0, 2)])
def test_auto_reports_load_before_caller_directory_cleanup(monkeypatch, tmp_path, indices, measuring_graph):
    project = measuring_graph.compile_project("native", [".TRAN 1u 2u"])

    def execute(args, *, xyce_path, cwd, timeout):
        for index in indices:
            (cwd / f"circuit.cir.mt{index}").write_text(f"PEAK = {index}")
        return XyceProcessResult((xyce_path, *args), cwd, 0, "out", "err", 0.25)

    monkeypatch.setattr(netlists, "run_xyce", execute)
    result = project.run(xyce_path=sys.executable, target_dir=tmp_path, keep_run_dir=False)
    assert tmp_path.is_dir() and not list(tmp_path.iterdir())
    assert result.measurements("measurements[2]")["PEAK"].value == 2
    if len(indices) == 1:
        assert result.measurements()["PEAK"].value == 2
    else:
        with pytest.raises(ValueError, match=r"measurements\[0\].*measurements\[2\]"):
            result.measurements()


def test_print_writer_cannot_overwrite_auto_report(tmp_path, measuring_graph):
    from xyce_py import PrintDirective

    writer = PrintDirective("TRAN", ["V(1)"], file="circuit.cir.mt1")
    project = measuring_graph.compile_project("native", [".TRAN 1u 2u", writer])
    with pytest.raises(ValueError, match="mt1"):
        project.run(xyce_path=sys.executable, target_dir=tmp_path)
    assert not list(tmp_path.iterdir())


def test_output_parent_aliases_rollback_only_new_directories(tmp_path, monkeypatch):
    calls = install_solver(monkeypatch)
    nested = tmp_path / "caller"
    nested.mkdir()
    if not (tmp_path / "CALLER").exists():
        pytest.skip("case-sensitive filesystem")
    project = XyceProject("native", NETLIST, (
        OutputSpec.text("report", "caller/results.csv"),
        OutputSpec.text("nested", "caller/RESULTS.CSV/sub/data")))
    with pytest.raises(ValueError, match="parent"):
        project.run(xyce_path=sys.executable, target_dir=tmp_path)
    assert not calls
    assert not list(nested.iterdir())
    assert not (tmp_path / "circuit.cir").exists()


@pytest.mark.parametrize("occupied", ["file", "writer"])
def test_explicit_report_subset_still_protects_other_steps(tmp_path, measuring_graph, monkeypatch, occupied):
    from xyce_py import PrintDirective

    calls = install_solver(monkeypatch)
    directives = [".STEP V_s 1 2 1", ".TRAN 1u 2u"]
    first = tmp_path / "circuit.cir.mt0"
    if occupied == "file":
        first.write_text("previous")
    else:
        directives.append(PrintDirective("TRAN", ["V(N_1)"], file=first.name))
    project = measuring_graph.compile_project(
        "subset", directives, [OutputSpec.text("second", "circuit.cir.mt1")]
    )
    with pytest.raises((FileExistsError, ValueError), match="mt0"):
        project.run(xyce_path=sys.executable, target_dir=tmp_path)
    assert not calls
    assert not (tmp_path / "circuit.cir").exists()
    if occupied == "file":
        assert first.read_text() == "previous"
    else:
        assert not first.exists()
