from __future__ import annotations

import pytest

from xyce_py import OutputSpec, XyceParameterSweep, XyceProject

pytestmark = pytest.mark.xyce


@pytest.mark.parametrize("workers", [1, 2])
@pytest.mark.parametrize("definitions", ["", ".GLOBAL_PARAM RLOAD=9000",
    ".SUBCKT load a b\n.PARAM RLOAD=1000\nRLOCAL a b {RLOAD}\n.ENDS load"])
def test_sweep_parameter_scopes_and_independent_runs(tmp_path, xyce_path_or_skip, workers, definitions):
    load = "X1 2 0 load" if "SUBCKT" in definitions else "R2 2 0 1000"
    project = XyceProject("divider", f"""* local parameter precedence
{definitions}
V1 1 0 DC 10
R1 1 2 {{RLOAD}}
{load}
.OP
.PRINT DC FORMAT=CSV FILE=out.csv V(2)
.END
""", (OutputSpec.csv("waveforms", "out.csv"),))
    result = XyceParameterSweep(project, [{"RLOAD": 1000}, {"RLOAD": 3000}]).run(
        xyce_path=xyce_path_or_skip, base_out_dir=tmp_path, max_workers=workers)
    assert len({run.result.run_dir for run in result.runs}) == 2
    assert [run.index for run in result.runs] == [0, 1]
    for run, expected in zip(result.runs, [5.0, 2.5]):
        assert run.result.output("waveforms").frame.iloc[0]["V(2)"] == pytest.approx(expected, rel=1e-7)


def test_nonzero_dc_start_preserves_point_indices(tmp_path, xyce_path_or_skip):
    project = XyceProject("dc", """* nonzero DC start
V1 1 0 0
R1 1 2 {RLOAD}
R2 2 0 1000
.DC V1 2 4 1
.PRINT DC FORMAT=CSV FILE=out.csv V(2)
.END
""", (OutputSpec.csv("waveforms", "out.csv"),))
    result = XyceParameterSweep.from_product(project, {"RLOAD": [1000, 3000]}).run(
        xyce_path=xyce_path_or_skip, base_out_dir=tmp_path, max_workers=2)
    assert [run.index for run in result.runs] == [0, 1]
    for run, factor in zip(result.runs, [0.5, 0.25]):
        frame = run.result.output("waveforms").frame
        assert frame["V(2)"].tolist() == pytest.approx([2 * factor, 3 * factor, 4 * factor], rel=1e-7)


@pytest.mark.parametrize("workers", [1, 2])
def test_failed_point_does_not_stop_next_point(tmp_path, xyce_path_or_skip, workers):
    project = XyceProject("failure", """* point failure
V1 1 0 1
R1 1 0 {RLOAD}
.OP
.PRINT DC FORMAT=CSV FILE=out.csv V(1)
.END
""", (OutputSpec.csv("waveforms", "out.csv"),))
    result = XyceParameterSweep(project, [{"RLOAD": "undefined_name"}, {"RLOAD": 1000}]).run(
        xyce_path=xyce_path_or_skip, base_out_dir=tmp_path, max_workers=workers)
    assert result.run(0).error is not None
    assert result.run(0).error.run_dir.exists()
    assert result.run(1).result.output("waveforms").frame.iloc[0]["V(1)"] == pytest.approx(1.0)


def test_comma_separated_parameter_cannot_be_replaced(tmp_path, xyce_path_or_skip):
    project = XyceProject("native", """* existing declaration
.PARAM A=1,RLOAD=9000
V1 1 0 10
R1 1 2 {RLOAD}
R2 2 0 1000
.OP
.PRINT DC FORMAT=CSV FILE=out.csv V(2)
.END
""", (OutputSpec.csv("v", "out.csv"),))
    original = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert original.output("v").frame.iloc[0, 0] == pytest.approx(1)
    with pytest.raises(ValueError, match="top-level"):
        XyceParameterSweep(project, [{"rload": 1000}]).run(
            xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert list(tmp_path.iterdir()) == [original.run_dir]
