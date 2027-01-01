"""A sweep point replaces the top-level value of its parameter, checked against closed forms."""
from __future__ import annotations

import pytest

from xyce_py import OutputSpec, XyceProject, XyceRunError

pytestmark = pytest.mark.xyce

OUT = (OutputSpec("out", "out.csv"),)


def divider(definitions, *, load="R2 2 0 1000", newline="\n"):
    deck = f"""* 10 V across RTOP and a load
{definitions}
V1 1 0 DC 10
R1 1 2 {{RTOP}}
{load}
.OP
.PRINT DC FORMAT=CSV PRECISION=12 FILE=out.csv V(2)
.END
"""
    return XyceProject(deck.replace("\n", newline), OUT)


def voltages(project, points, **options):
    return [run.result.outputs["out"].iloc[0, 0] for run in project.sweep(points, **options)]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("definitions", [
    "", ".PARAM RTOP=9000", ".param rtop = 9000", ".PARAM A=1, RTOP=9000", ".PARAM A=1\n+ RTOP=9000",
    ".GLOBAL_PARAM RTOP=9000", ".PARAM RTOP=9000\n.GLOBAL_PARAM RTOP=8000",
])
def test_point_replaces_the_definition_of_the_deck(definitions, newline):
    project = divider(definitions, newline=newline)
    # V(2) = 10 * 1000 / (RTOP + 1000).
    assert voltages(project, [{"RTOP": 1000}, {"rtop": "3k"}]) == pytest.approx([5, 2.5])
    if definitions and definitions.count("RTOP") < 2:
        assert project.run().outputs["out"].iloc[0, 0] == pytest.approx(1)
    alone = XyceProject(project.netlist_for_point({"RTOP": 1000}), OUT)
    assert alone.run().outputs["out"].iloc[0, 0] == pytest.approx(5)


@pytest.mark.parametrize("keyword", [".PARAM", ".GLOBAL_PARAM"])
def test_point_replaces_the_definition_of_an_included_file(tmp_path, keyword):
    (tmp_path / "values.inc").write_text(f"{keyword} RTOP=9000\n")
    project = divider(f'.INCLUDE "{tmp_path / "values.inc"}"')
    assert project.run().outputs["out"].iloc[0, 0] == pytest.approx(1)
    assert voltages(project, [{"RTOP": 1000}, {"RTOP": 3000}]) == pytest.approx([5, 2.5])


def test_dependent_parameters_follow_the_point():
    project = divider(".PARAM BASE=4500\n.PARAM RTOP={2*BASE}")
    assert project.run().outputs["out"].iloc[0, 0] == pytest.approx(1)
    assert voltages(project, [{"BASE": 500}, {"BASE": 1500}]) == pytest.approx([5, 2.5])


def test_parameter_of_a_subcircuit_keeps_its_scope():
    subcircuit = ".SUBCKT LOAD a b\n.PARAM RTOP=1000\nRLOCAL a b {RTOP}\n.ENDS LOAD"
    project = divider(f".PARAM RTOP=9000\n{subcircuit}", load="X1 2 0 LOAD")
    assert project.run().outputs["out"].iloc[0, 0] == pytest.approx(1)
    # The load stays at its local 1000 ohm. With the point's value, V(2) would be 5 throughout.
    assert voltages(project, [{"RTOP": 1000}, {"RTOP": 3000}], max_workers=2) == pytest.approx([5, 2.5])


def test_points_of_a_native_dc_sweep():
    project = XyceProject("""* nonzero DC start
V1 1 0 0
R1 1 2 {RTOP}
R2 2 0 1000
.DC V1 2 4 1
.PRINT DC FORMAT=CSV FILE=out.csv V(2)
.END
""", OUT)
    runs = list(project.sweep([{"RTOP": 1000}, {"RTOP": 3000}], max_workers=2))
    for run, factor in zip(runs, [0.5, 0.25], strict=True):
        assert run.result.outputs["out"]["V(2)"].tolist() == pytest.approx([2 * factor, 3 * factor, 4 * factor])


@pytest.mark.parametrize("workers", [1, 2])
def test_failed_point_keeps_its_files_and_the_next_point_runs(tmp_path, workers):
    runs = list(divider("").sweep([{"RTOP": "undefined_name"}, {"RTOP": 1000}],
                                  run_dir=tmp_path / "sweep", max_workers=workers))
    assert isinstance(runs[0].error, XyceRunError)
    assert ".PARAM RTOP=undefined_name" in (tmp_path / "sweep" / "0" / "circuit.cir").read_text()
    assert runs[1].result.outputs["out"].iloc[0, 0] == pytest.approx(5)
