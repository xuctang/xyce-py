from __future__ import annotations

import pytest

from xyce_py import CircuitGraph, MeasureDirective, OutputSpec, Resistor, VoltageSource, XyceProject


pytestmark = pytest.mark.xyce


def test_xyce_project_extracts_measurements_from_real_xyce_mt0_file(tmp_path, xyce_path_or_skip):
    project = XyceProject(
        "measurements",
        f"""* measurement extraction
V1 in 0 PULSE(0 1 0 1n 1n 5n 10n)
R1 in out 1k
C1 out 0 1n
.TRAN 1n 20n
.PRINT TRAN FORMAT=CSV FILE=waveforms.csv V(out)
{MeasureDirective("TRAN", "max_out", "MAX V(out)").to_spice()}
.END
""",
        output_specs=(
            OutputSpec.csv("waveforms", "waveforms.csv"),
            OutputSpec.text("measurements", "circuit.cir.mt0"),
        ),
    )

    result = project.run(xyce_path=xyce_path_or_skip, target_dir=tmp_path / "run")
    measurements = result.measurements()

    assert "MAX_OUT" in measurements
    assert measurements["MAX_OUT"].value is not None
    assert measurements["MAX_OUT"].value > 0.0


def test_measurement_preserves_node_identity_when_generated_names_collide(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("vin", "gnd", [VoltageSource("src", 10)])
    graph.add_branch("vin", "N_1", [Resistor("top", 1000)])
    graph.add_branch("N_1", "gnd", [Resistor("bottom", 1000)])
    graph.add_measurement("TRAN", "input", "MAX V(vin)")
    graph.add_measurement("TRAN", "output", "MAX V(N_1)")

    result = graph.simulate_transient(
        "1u", "2u", keep_run_dir=True,
        output_specs=[OutputSpec.text("measurements", "circuit.cir.mt0")],
    )

    assert result.measurements()["INPUT"].value == pytest.approx(10)
    assert result.measurements()["OUTPUT"].value == pytest.approx(5)
