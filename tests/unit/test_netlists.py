from __future__ import annotations

import pickle
import sys

import pytest

from xyce_py import OutputSpec, XyceProcessResult, XyceProject, XyceRunError
import xyce_py.netlists as netlists

pytestmark = pytest.mark.unit
NETLIST = "* native project\n.END\n"


def install_solver(monkeypatch, *, files=None, returncode=0, content=NETLIST):
    calls = []
    def execute(args, *, xyce_path, cwd, timeout):
        calls.append((args, xyce_path, cwd, timeout))
        assert (cwd / "circuit.cir").read_text() == content
        for name, text in (files or {}).items():
            path = cwd / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return XyceProcessResult((xyce_path, *args), cwd, returncode, "out", "err", 0.25)
    monkeypatch.setattr(netlists, "run_xyce", execute)
    return calls


@pytest.mark.parametrize("text", ["", "   "])
def test_project_requires_nonempty_netlist(text):
    with pytest.raises(ValueError):
        XyceProject("native", text)


def test_from_file_reads_exact_text_and_owns_output_sequence(tmp_path):
    path = tmp_path / "physical.cir"
    path.write_text(NETLIST)
    specs = [OutputSpec.text("report", "report.txt", required=False)]
    project = XyceProject.from_file(path, output_specs=iter(specs))
    specs.clear()
    assert project.name == "physical"
    assert project.netlist_content.encode() == path.read_bytes()
    assert len(project.output_specs) == 1


def test_project_without_csv_does_not_invent_output(monkeypatch, tmp_path):
    calls = install_solver(monkeypatch)
    result = XyceProject("native", NETLIST).run(xyce_path=sys.executable, base_out_dir=tmp_path, timeout=2)
    assert dict(result.outputs) == {}
    assert result.netlist_path.read_text() == NETLIST
    assert result.stdout == "out" and result.stderr == "err"
    assert result.elapsed_sec == 0.25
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


@pytest.mark.parametrize("run_name", [None, "named"])
def test_invalid_outputs_do_not_leave_new_run_directories(tmp_path, run_name):
    project = XyceProject("bad", NETLIST, (OutputSpec.text("report", "circuit.cir"),))
    with pytest.raises(ValueError, match="overwrite"):
        project.run(xyce_path=sys.executable, base_out_dir=tmp_path, run_name=run_name)
    assert not list(tmp_path.iterdir())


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
    assert error.elapsed_sec == 0.25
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


def test_conflicting_run_destinations_fail_before_creating_files(tmp_path):
    with pytest.raises(ValueError, match="run_name.*target_dir"):
        XyceProject("native", NETLIST).run(
            xyce_path=sys.executable, run_name="nested", target_dir=tmp_path / "exact")
    assert not list(tmp_path.iterdir())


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


@pytest.mark.parametrize("prefix", [".END\n", "* native\n  .END\n", "* native\n.SUBCKT x a\n.END\n.ENDS\n"])
def test_only_active_top_level_end_stops_report_protection(prefix, tmp_path, monkeypatch):
    existing = tmp_path / "circuit.cir.mt0"
    existing.write_text("prior")
    measure = ".MEAS TRAN peak MAX V(1)"
    calls = install_solver(monkeypatch)
    with pytest.raises(FileExistsError):
        XyceProject("native", prefix + measure).run(xyce_path=sys.executable, target_dir=tmp_path)
    assert not calls and existing.read_text() == "prior"


def test_ignored_measurement_after_end_does_not_block_run(tmp_path, monkeypatch):
    text = "* native\n.OP\n.end; comment\n.MEAS TRAN peak MAX V(1)"
    existing = tmp_path / "circuit.cir.mt0"
    existing.write_text("prior")
    install_solver(monkeypatch, content=text)
    XyceProject("native", text).run(xyce_path=sys.executable, target_dir=tmp_path, keep_run_dir=False)
    assert existing.read_text() == "prior"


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


@pytest.mark.parametrize("source", ["compiled", "rebuilt", "file", "sweep"])
@pytest.mark.parametrize("selected", [False, True])
def test_existing_measurements_are_never_reused_or_removed(
    tmp_path, measuring_graph, monkeypatch, source, selected,
):
    from xyce_py import XyceParameterSweep

    calls = install_solver(monkeypatch)
    outputs = [OutputSpec.text("last", "circuit.cir.mt1")] if selected else []
    project = measuring_graph.compile_project("native", [".TRAN 1u 2u"], outputs)
    if source == "rebuilt":
        project = XyceProject(project.name, project.netlist_content, project.output_specs)
    if source in ("file", "sweep"):
        path = tmp_path / "source.cir"
        path.write_text(project.netlist_content)
        project = XyceProject.from_file(path, output_specs=project.output_specs)
    target = tmp_path / "case_0000"
    target.mkdir()
    existing = target / ("circuit.cir.mt0" if selected else "circuit.cir.mt3")
    existing.write_bytes(b"PEAK = 42")
    with pytest.raises(FileExistsError, match=existing.name):
        if source == "sweep":
            XyceParameterSweep(project, [{"x": 1}]).run(
                xyce_path=sys.executable, base_out_dir=tmp_path, run_name="case", keep_run_dirs=False,
            )
        else:
            project.run(xyce_path=sys.executable, target_dir=target, keep_run_dir=False)
    assert not calls and list(target.iterdir()) == [existing]
    assert existing.read_bytes() == b"PEAK = 42"


def test_reused_auto_reader_protects_reports_without_local_writer(tmp_path, monkeypatch, measuring_graph):
    calls = install_solver(monkeypatch)
    project = measuring_graph.compile_project("native", [".TRAN 1u 2u"])
    existing = tmp_path / "circuit.cir.mt3"
    existing.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        XyceProject("reader", NETLIST, project.output_specs).run(
            xyce_path=sys.executable, target_dir=tmp_path, keep_run_dir=False)
    assert not calls and existing.read_bytes() == b"old"


@pytest.mark.parametrize("mode, suffix", [
    ("TRAN", ".mt"), ("TR", ".mt"), ("FFT", ".mt"), ("AC", ".ma"), ("DC", ".ms"),
    ("NOISE", ".ma"), ("NOISE_CONT", "_peak.ma"),
    ("TRAN_CONT", "_peak.mt"), ("AC_CONT", "_peak.ma"), ("DC_CONT", "_peak.ms"),
])
@pytest.mark.parametrize("placement", ["body", "tail"])
def test_typed_writers_protect_unselected_steps(tmp_path, monkeypatch, mode, suffix, placement):
    from xyce_py import CircuitGraph, MeasureDirective

    calls = install_solver(monkeypatch)
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    measure = MeasureDirective(mode, "Peak", "MAX V(1)")
    directives = [".STEP PARAM x LIST 1 2", "." + mode.split("_")[0]]
    if placement == "body":
        graph.add_directive(measure)
    else:
        directives.append(measure)
    prefix = "circuit.cir" + suffix
    project = graph.compile_project("typed", directives, [OutputSpec.text("first", prefix + "0")])
    existing = tmp_path / (prefix + "1")
    existing.write_bytes(b"original")
    with pytest.raises(FileExistsError):
        project.run(xyce_path=sys.executable, target_dir=tmp_path, keep_run_dir=False)
    assert not calls and existing.read_bytes() == b"original"


@pytest.mark.parametrize("name", ["last", "measurements"])
@pytest.mark.parametrize("present", [False, True])
def test_explicit_alias_selection_depends_on_target_volume(
    monkeypatch, tmp_path, measuring_graph, name, present,
):
    probe = tmp_path / "probe"
    probe.touch()
    insensitive = (tmp_path / "PROBE").exists()
    spec = OutputSpec.text(name, "CIRCUIT.CIR.MT1", required=False)
    project = measuring_graph.compile_project("native", [".TRAN 1u 2u"], [spec])
    files = {"circuit.cir.mt0": "PEAK = 1"}
    if present:
        files["circuit.cir.mt1"] = "PEAK = 2"
    calls = install_solver(monkeypatch, files=files, content=project.netlist_content)
    if not insensitive and name == "measurements":
        with pytest.raises(ValueError, match="Duplicate"):
            project.run(xyce_path=sys.executable, target_dir=tmp_path)
        assert not calls
        return
    result = project.run(xyce_path=sys.executable, target_dir=tmp_path)
    if insensitive:
        assert list(result.outputs) == [name]
        assert result.output(name).text == ("PEAK = 2" if present else None)
    else:
        assert not result.output(name).exists
        assert len(result.outputs) == 1 + len(files)


@pytest.mark.parametrize("extra", [False, True])
def test_named_cleanup_removes_only_empty_directories_it_created(tmp_path, monkeypatch, extra):
    files = {"sub/report.txt": "text"}
    if extra:
        files["sub/other"] = "preserved"
    install_solver(monkeypatch, files=files)
    project = XyceProject("native", NETLIST, (OutputSpec.text("report", "sub/report.txt"),))
    result = project.run(xyce_path=sys.executable, base_out_dir=tmp_path,
                         run_name="named", keep_run_dir=False)
    if extra:
        assert (result.run_dir / "sub/other").read_text() == "preserved"
        assert not result.output("report").path.exists()
    else:
        assert not result.run_dir.exists()


@pytest.mark.parametrize("child_finishes_first", [True, False])
def test_named_cleanup_preserves_nested_run(monkeypatch, tmp_path, child_finishes_first):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, captured, release = Event(), Event(), Event()
    def execute(args, *, xyce_path, cwd, timeout):
        if cwd.name == "outer":
            started.set()
            assert captured.wait(5)
        else:
            (cwd / "result.txt").write_text("child")
            if not child_finishes_first:
                captured.set()
                assert release.wait(5)
        return XyceProcessResult((xyce_path, *args), cwd, 0, "", "", 0.1)

    monkeypatch.setattr(netlists, "run_xyce", execute)
    parent = XyceProject("outer", NETLIST)
    child = XyceProject("child", NETLIST, (OutputSpec.text("report", "result.txt"),))
    with ThreadPoolExecutor(2) as pool:
        outer = pool.submit(parent.run, xyce_path=sys.executable, base_out_dir=tmp_path,
                            run_name="outer", keep_run_dir=False)
        assert started.wait(5)
        inner = pool.submit(child.run, xyce_path=sys.executable, base_out_dir=tmp_path,
                            run_name="outer/child")
        try:
            if child_finishes_first:
                inner.result()
                captured.set()
            assert not outer.result().netlist_path.exists()
        finally:
            release.set()
        result = inner.result()
    assert result.netlist_path.read_text() == NETLIST
    assert result.output("report").path.read_text() == "child"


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
