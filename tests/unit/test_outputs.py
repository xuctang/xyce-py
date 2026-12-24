from __future__ import annotations

import math

import pandas as pd
from xyce_py import CircuitGraph, PrintDirective, Resistor
import pytest
from pandas.testing import assert_frame_equal

from xyce_py.outputs import (
    OutputArtifact,
    OutputSpec,
    collect_output_artifacts,
    load_output_artifact,
    normalize_output_specs,
    read_csv_output,
)


pytestmark = pytest.mark.unit


def test_output_spec_csv_and_text_constructors_preserve_contract_fields():
    csv_spec = OutputSpec.csv("waveforms", "nested/output.csv", required=False)
    text_spec = OutputSpec.text("measurements", "measurements.txt")

    assert PrintDirective("TRAN", ["V(1)"]).output_spec() == OutputSpec.csv("waveforms", "output.csv")
    assert csv_spec == OutputSpec("waveforms", "nested/output.csv", "csv", False)
    assert text_spec == OutputSpec("measurements", "measurements.txt", "text", True)


@pytest.mark.parametrize("bad_name", ["", " \t ", None, 3])
def test_output_spec_rejects_invalid_names(bad_name):
    with pytest.raises((TypeError, ValueError)):
        OutputSpec.csv(bad_name, "output.csv")


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        " \t ",
        ".",
        "/tmp/output.csv",
        "C:/tmp/output.csv",
        r"\tmp\output.csv",
        "../output.csv",
        "a/../b.csv",
        r"a\..\b.csv",
        None,
        3,
    ],
)
def test_output_spec_rejects_invalid_paths(bad_path):
    with pytest.raises((TypeError, ValueError)):
        OutputSpec.csv("waveforms", bad_path)


def test_output_spec_rejects_unknown_kind_and_non_boolean_required():
    with pytest.raises(ValueError, match="kind must be exactly 'csv' or 'text'"):
        OutputSpec("waveforms", "output.csv", "json")

    with pytest.raises(TypeError, match="required must be a boolean"):
        OutputSpec("waveforms", "output.csv", required="yes")


def test_normalize_output_specs_rejects_non_specs_and_duplicate_names():
    with pytest.raises(TypeError, match="output_specs must contain only OutputSpec"):
        normalize_output_specs([OutputSpec.csv("waveforms", "output.csv"), "output.csv"])

    with pytest.raises(ValueError, match="Duplicate output spec name"):
        normalize_output_specs(
            [
                OutputSpec.csv("waveforms", "one.csv"),
                OutputSpec.text("waveforms", "two.txt"),
            ]
        )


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


def test_load_output_artifact_reads_csv_and_text_outputs(tmp_path):
    csv_path = tmp_path / "output.csv"
    csv_path.write_text("TIME,V(1)\n0.0,5.0\n")
    text_path = tmp_path / "measure.txt"
    text_path.write_text("rise_time = 1.5e-6\n")

    csv_artifact = load_output_artifact(tmp_path, OutputSpec.csv("waveforms", "output.csv"))
    text_artifact = load_output_artifact(tmp_path, OutputSpec.text("measurements", "measure.txt"))

    assert_frame_equal(csv_artifact.frame, pd.DataFrame({"TIME": [0.0], "V(1)": [5.0]}))
    assert csv_artifact.text is None
    assert text_artifact.text == "rise_time = 1.5e-6\n"
    assert text_artifact.frame is None


def test_load_output_artifact_rejects_non_output_spec(tmp_path):
    with pytest.raises(TypeError, match="spec must be an OutputSpec instance"):
        load_output_artifact(tmp_path, "output.csv")


def test_load_output_artifact_fails_for_missing_required_output(tmp_path):
    with pytest.raises(FileNotFoundError, match="Required Xyce output 'waveforms' was not produced"):
        load_output_artifact(tmp_path, OutputSpec.csv("waveforms", "missing.csv"))


def test_load_output_artifact_records_missing_optional_output(tmp_path):
    artifact = load_output_artifact(tmp_path, OutputSpec.csv("waveforms", "missing.csv", required=False))

    assert artifact == OutputArtifact(
        spec=OutputSpec.csv("waveforms", "missing.csv", required=False),
        path=tmp_path / "missing.csv",
        exists=False,
    )


def test_aliases_share_one_table(tmp_path):
    (tmp_path / "output.csv").write_text("TIME,V(1)\n0.0,5.0\n")
    specs = [OutputSpec.csv(key, "output.csv") for key in ("a", "b")]
    artifacts = collect_output_artifacts(tmp_path, specs)
    assert artifacts["a"].frame is artifacts["b"].frame


def test_load_output_artifact_propagates_csv_parser_errors(tmp_path):
    csv_path = tmp_path / "malformed.csv"
    csv_path.write_text('TIME,V(1)\n0.0,"unterminated\n')

    with pytest.raises(pd.errors.ParserError):
        load_output_artifact(tmp_path, OutputSpec.csv("waveforms", "malformed.csv"))


@pytest.mark.parametrize("data", ["1.0e-", "NA", "NULL", "True", "1\0bad", '"3\0bad"', "1k"])
def test_invalid_numeric_waveform_cells_fail_loading(tmp_path, data):
    path = tmp_path / "output.csv"
    path.write_text(f"TIME,V(N_1)\n0,2\n1,{data}\n")
    with pytest.raises(ValueError):
        load_output_artifact(tmp_path, OutputSpec.csv("waves", path.name))


def test_numeric_waveforms_retain_native_nonfinite_markers_and_precision(tmp_path):
    path = tmp_path / "wave.csv"
    path.write_text("TIME,A,B,C,D\n1.2000000476837158,nan,-nan,inf,-inf\n")
    row = read_csv_output(path).iloc[0]
    assert row["TIME"] == 1.2000000476837158
    assert math.isnan(row["A"]) and math.isnan(row["B"])
    assert row["C"] == math.inf and row["D"] == -math.inf


def test_aliases_of_the_same_file_preserve_declared_paths_and_share_data(tmp_path):
    wave = tmp_path / "out.csv"
    wave.write_text("A\n1\n")
    (tmp_path / "alias.csv").hardlink_to(wave)
    outputs = collect_output_artifacts(tmp_path, [
        OutputSpec.csv("a", wave.name), OutputSpec.csv("b", "alias.csv"),
    ])
    assert outputs["a"].frame is outputs["b"].frame
    assert outputs["b"].path == tmp_path / "alias.csv"


@pytest.mark.parametrize("analysis, suffix", [("TRAN", "mt"), ("AC", "ma"), ("DC", "ms")])
def test_automatic_measurements_discover_only_the_declared_numbered_family(tmp_path, analysis, suffix):
    graph = CircuitGraph()
    graph.add_node("0", is_ground=True)
    graph.add_branch("out", "0", [Resistor("load", 100)])
    graph.add_measurement(analysis, "peak", lambda n: f"MAX V({n['out']})")
    project = graph.compile_project("test", [f".{analysis}"])
    prefix = f"circuit.cir.{suffix}"
    (tmp_path / (prefix + "2")).write_text("peak = 2")
    assert list(collect_output_artifacts(tmp_path, project.output_specs)) == ["measurements[2]"]
    for name in (prefix + "10", prefix + "0.bak", "circuit.cir_count.mt0"):
        (tmp_path / name).write_text("peak = " + name[-1])
    reports = collect_output_artifacts(tmp_path, project.output_specs)
    assert list(reports) == ["measurements[2]", "measurements[10]"]
    assert reports["measurements[2]"].text == "peak = 2"
    assert reports["measurements[10]"].spec.path == prefix + "10"
    concrete = reports["measurements[10]"].spec
    (tmp_path / (prefix + "12")).write_text("peak = 12")
    assert list(collect_output_artifacts(tmp_path, [concrete])) == ["measurements[10]"]
    selected = collect_output_artifacts(tmp_path, [OutputSpec.text("only", prefix + "2")])
    assert list(selected) == ["only"]
    with pytest.raises(ValueError, match="Duplicate output spec name"):
        collect_output_artifacts(tmp_path, [
            *project.output_specs, OutputSpec.text("measurements[2]", prefix + "10"),
        ])
