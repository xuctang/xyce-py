from __future__ import annotations

import pytest

from xyce_py import (
    MonteCarloParameter,
    OutputSpec,
    SweepParameter,
    UniformDistribution,
    XyceMonteCarloSweep,
    XyceParameterSweep,
)


pytestmark = pytest.mark.xyce


@pytest.mark.parametrize("monte_carlo", [False, True])
@pytest.mark.parametrize("nested", [False, True])
def test_swept_top_level_parameter_coexists_with_local_parameter(tmp_path, xyce_path_or_skip, monte_carlo, nested):
    local = ".SUBCKT load a b\n.PARAM OTHER=1\n* continuation\n+ RLOAD=1000\nRLOCAL a b {RLOAD}\n.ENDS load"
    if nested:
        local = ".SUBCKT outer a b\n" + local + "\nXLOCAL a b load\n.ENDS outer"
    subcircuit = "outer" if nested else "load"
    netlist = f"""* independent top-level and local parameter
 .PARAM RLOAD=ignored_comment
.PARAM OTHER=1 ; RLOAD=ignored_comment
V1 1 0 DC 10
R1 1 2 {{RLOAD}}
X1 2 0 {subcircuit}
{local}
.OP
.PRINT DC FORMAT=CSV FILE=out.csv V(2)
.END
"""
    outputs = (OutputSpec.csv("waveforms", "out.csv"),)
    if monte_carlo:
        sweep = XyceMonteCarloSweep("scope", netlist,
            parameters=(MonteCarloParameter("RLOAD", UniformDistribution(1000, 3000)),),
            samples=2, seed=11, output_specs=outputs)
    else:
        sweep = XyceParameterSweep("scope", netlist, (SweepParameter("RLOAD", [1000, 3000]),), output_specs=outputs)
    result = sweep.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert len(result.runs) == 2
    for run in result.runs:
        expected = 10 * 1000 / (float(run.point.parameters["RLOAD"]) + 1000)
        assert run.result.output("waveforms").frame.iloc[0]["V(2)"] == pytest.approx(expected, rel=1e-7)


def test_parameter_sweep_runs_parametric_raw_netlist_with_real_xyce(tmp_path, xyce_path_or_skip):
    sweep = XyceParameterSweep(
        "divider-sweep",
        """* sweep divider
V1 1 0 DC 10
R1 1 2 {RLOAD}
R2 2 0 1000
.OP
.PRINT DC FORMAT=CSV FILE=out.csv V(2)
.END
""",
        parameters=(SweepParameter("RLOAD", [1000, 3000]),),
        output_specs=(OutputSpec.csv("waveforms", "out.csv"),),
    )

    result = sweep.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    first_vout = result.run(0).result.output("waveforms").frame.iloc[0]["V(2)"]
    second_vout = result.run(1).result.output("waveforms").frame.iloc[0]["V(2)"]

    assert first_vout == pytest.approx(5.0, abs=1e-3)
    assert second_vout == pytest.approx(2.5, abs=1e-3)


def test_monte_carlo_sweep_runs_sampled_raw_netlist_with_real_xyce(tmp_path, xyce_path_or_skip):
    sweep = XyceMonteCarloSweep(
        "divider-monte-carlo",
        """* monte carlo divider
V1 1 0 DC 10
R1 1 2 {RLOAD}
R2 2 0 1000
.OP
.PRINT DC FORMAT=CSV FILE=out.csv V(2)
.END
""",
        parameters=(MonteCarloParameter("RLOAD", UniformDistribution(1000, 3000)),),
        samples=2,
        seed=11,
        output_specs=(OutputSpec.csv("waveforms", "out.csv"),),
    )

    result = sweep.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)

    for sweep_run in result.runs:
        rload = float(sweep_run.point.parameters["RLOAD"])
        expected_vout = 10.0 * 1000.0 / (rload + 1000.0)
        observed_vout = sweep_run.result.output("waveforms").frame.iloc[0]["V(2)"]
        assert observed_vout == pytest.approx(expected_vout, abs=1e-3)
