from __future__ import annotations

import math

import pytest

from xyce_py import MeasurementResult, OutputSpec, XyceProject, XyceRunError, read_csv_output


@pytest.mark.parametrize("arguments", [
    ("", "a.csv"), (" \t ", "a.csv"), (None, "a.csv"), (3, "a.csv"),
    *(("a", path) for path in ("", " \t ", ".", "/tmp/output.csv", "../output.csv", "a/../b.csv", None, 3)),
    ("a", "a.csv", "json"), ("a", "a.csv", "csv", "yes"),
])
def test_invalid_output_declarations_are_rejected(arguments):
    with pytest.raises((TypeError, ValueError)):
        OutputSpec(*arguments)


@pytest.mark.parametrize("data", ["", "A,B\n", "A,B\n1,2,3\n", "A,B\n1,2\n3\n",
                                  "A,B\n1,\n", "A,B\n1,2", 'A,B\n1,"2\n', "V(a,b\n1\n", '"V(a)\0x",B\n1,2\n',
                                  'A,""\n1,2\n'])
def test_incomplete_csv_never_becomes_a_waveform(tmp_path, data):
    path = tmp_path / "output.csv"
    path.write_text(data)
    with pytest.raises(ValueError):
        read_csv_output(path)


def test_nested_differential_and_quoted_headers(tmp_path):
    path = tmp_path / "output.csv"
    path.write_text('TIME,Re(V(A,B)),Im(V(A,B)),"V(X,Y)",V(A),V(A)\n0,1,2,3,4,5\n')
    df = read_csv_output(path)
    assert list(df) == ["TIME", "Re(V(A,B))", "Im(V(A,B))", "V(X,Y)", "V(A)", "V(A)"]
    assert list(df.iloc[0]) == [0, 1, 2, 3, 4, 5]


@pytest.mark.parametrize("data", ["1.0e-", "NA", "NULL", "True", "1\0bad", '"3\0bad"', "1k"])
def test_invalid_numeric_waveform_cells_fail_loading(tmp_path, data):
    path = tmp_path / "output.csv"
    path.write_text(f"TIME,V(N_1)\n0,2\n1,{data}\n")
    with pytest.raises(ValueError):
        read_csv_output(path)


def test_numeric_waveforms_retain_native_nonfinite_markers_and_precision(tmp_path):
    path = tmp_path / "wave.csv"
    path.write_text("TIME,A,B,C,D\n1.2000000476837158,nan,-nan,inf,-inf\n")
    row = read_csv_output(path).iloc[0]
    assert row["TIME"] == 1.2000000476837158
    assert math.isnan(row["A"]) and math.isnan(row["B"])
    assert row["C"] == math.inf and row["D"] == -math.inf


def test_each_kind_is_loaded_under_its_name(python_solver):
    files = {"wave.csv": "TIME,V(1)\n0.0,5.0\n", "log.txt": "rise\n", "circuit.cir.mt0": "PEAK = 2\n"}
    deck = "# title\n" + "".join(f"open({name!r}, 'w').write({text!r})\n" for name, text in files.items())
    outputs = XyceProject(deck, [
        OutputSpec("wave", "wave.csv"), OutputSpec("again", "./wave.csv"), OutputSpec("log", "log.txt", "text"),
        OutputSpec("measurements", "circuit.cir.mt", "measurements"),
        *(OutputSpec("missing " + kind, "missing", kind, required=False) for kind in ("csv", "text", "measurements")),
    ]).run(xyce_path=python_solver).outputs
    assert list(outputs) == ["wave", "again", "log", "measurements"]
    assert outputs["wave"].iloc[0].tolist() == outputs["again"].iloc[0].tolist() == [0, 5]
    assert outputs["log"] == "rise\n"
    assert outputs["measurements"] == {0: (MeasurementResult("PEAK", "2", 2.0),)}


@pytest.mark.parametrize("path", ["circuit.cir", "./circuit.cir", "CIRCUIT.CIR"])
@pytest.mark.parametrize("kind", ["csv", "text"])
def test_the_netlist_of_the_run_is_not_an_output(python_solver, tmp_path, path, kind):
    project = XyceProject("# title\npass\n", [OutputSpec("deck", path, kind)])
    (tmp_path / "circuit.cir").touch()
    with pytest.raises(ValueError if (tmp_path / path).exists() else XyceRunError, match="netlist|not produced"):
        project.run(xyce_path=python_solver, run_dir=tmp_path / "run")
