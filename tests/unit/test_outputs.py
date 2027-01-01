from __future__ import annotations

import math

import pandas as pd
import pytest

from xyce_py import OutputSpec, read_csv_output
from xyce_py.project import _load_outputs

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("arguments", [
    ("", "a.csv"), (" \t ", "a.csv"), (None, "a.csv"), (3, "a.csv"),
    *(("a", path) for path in ("", " \t ", ".", "/tmp/output.csv", "../output.csv", "a/../b.csv", None, 3)),
    ("a", "a.csv", "json"), ("a", "a.csv", "csv", "yes"),
])
def test_invalid_output_declarations_are_rejected(arguments):
    with pytest.raises((TypeError, ValueError)):
        OutputSpec(*arguments)


@pytest.mark.parametrize("data", ["", "A,B\n", "A,B\n1,2,3\n", "A,B\n1,2\n3\n",
                                  "A,B\n1,\n", "V(a,b\n1\n", '"V(a)\0x",B\n1,2\n',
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
    assert list(df) == ["TIME", "Re(V(A,B))", "Im(V(A,B))", "V(X,Y)", "V(A)", "V(A).1"]
    assert list(df.iloc[0]) == [0, 1, 2, 3, 4, 5]


@pytest.mark.parametrize("data", ["1.0e-", "NA", "NULL", "True", "1\0bad", '"3\0bad"', "1k"])
def test_invalid_numeric_waveform_cells_fail_loading(tmp_path, data):
    path = tmp_path / "output.csv"
    path.write_text(f"TIME,V(N_1)\n0,2\n1,{data}\n")
    with pytest.raises(ValueError):
        read_csv_output(path)


def test_unterminated_quote_is_a_parser_error(tmp_path):
    path = tmp_path / "malformed.csv"
    path.write_text('TIME,V(1)\n0.0,"unterminated\n')
    with pytest.raises(pd.errors.ParserError):
        read_csv_output(path)


def test_numeric_waveforms_retain_native_nonfinite_markers_and_precision(tmp_path):
    path = tmp_path / "wave.csv"
    path.write_text("TIME,A,B,C,D\n1.2000000476837158,nan,-nan,inf,-inf\n")
    row = read_csv_output(path).iloc[0]
    assert row["TIME"] == 1.2000000476837158
    assert math.isnan(row["A"]) and math.isnan(row["B"])
    assert row["C"] == math.inf and row["D"] == -math.inf


def test_each_kind_is_loaded_under_its_name(tmp_path):
    (tmp_path / "wave.csv").write_text("TIME,V(1)\n0.0,5.0\n")
    (tmp_path / "log.txt").write_text("rise\n")
    (tmp_path / "circuit.cir.mt0").write_text("PEAK = 2\n")
    outputs = _load_outputs(tmp_path, [
        OutputSpec("wave", "wave.csv"), OutputSpec("again", "wave.csv"), OutputSpec("log", "log.txt", "text"),
        OutputSpec("measurements", "circuit.cir.mt", "measurements"),
        *(OutputSpec("missing " + kind, "missing", kind, required=False) for kind in ("csv", "text", "measurements")),
    ])
    assert list(outputs) == ["wave", "again", "log", "measurements"]
    assert outputs["wave"].iloc[0].tolist() == outputs["again"].iloc[0].tolist() == [0, 5]
    assert outputs["log"] == "rise\n"
    assert outputs["measurements"][0][0].value == 2


@pytest.mark.parametrize("kind", ["csv", "text", "measurements"])
def test_missing_required_output_is_named(tmp_path, kind):
    with pytest.raises(FileNotFoundError, match="'waves' was not produced"):
        _load_outputs(tmp_path, [OutputSpec("waves", "missing", kind)])


def test_measurements_hold_every_step_of_their_own_report(tmp_path):
    for name, value in {"circuit.cir.mt10": 10, "circuit.cir.mt2": 2, "circuit.cir.mt0.bak": 0,
                        "circuit.cir_edge.mt1": 1, "circuit.cir.ma3": 3}.items():
        (tmp_path / name).write_text(f"PEAK = {value}\n")
    outputs = _load_outputs(tmp_path, [
        OutputSpec("measurements", "circuit.cir.mt", "measurements"),
        OutputSpec("edge", "circuit.cir_edge.mt", "measurements"),
    ])
    assert {step: records[0].value for step, records in outputs["measurements"].items()} == {2: 2, 10: 10}
    assert list(outputs["measurements"]) == [2, 10]
    assert list(outputs["edge"]) == [1]
