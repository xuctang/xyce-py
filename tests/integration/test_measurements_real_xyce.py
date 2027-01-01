from __future__ import annotations

import pytest

from xyce_py import CircuitGraph, MeasureDirective, OutputSpec, Resistor, VoltageSource, XyceProject


pytestmark = pytest.mark.xyce


def test_xyce_project_extracts_measurements_from_real_xyce_mt0_file(tmp_path):
    project = XyceProject(
        f"""* measurement extraction
V1 in 0 PULSE(0 1 0 1n 1n 5n 10n)
R1 in out 1k
C1 out 0 1n
.TRAN 1n 20n
.PRINT TRAN FORMAT=CSV FILE=waveforms.csv V(out)
{MeasureDirective("TRAN", "max_out", "MAX V(out)").to_spice()}
.END
""",
        outputs=(
            OutputSpec("waveforms", "waveforms.csv"),
            OutputSpec("measurements", "circuit.cir.mt", "measurements"),
        ),
    )

    result = project.run(run_dir=tmp_path / "run")
    measurements = result.measurements()

    assert "MAX_OUT" in measurements
    assert measurements["MAX_OUT"].value is not None
    assert measurements["MAX_OUT"].value > 0.0


def test_measurement_preserves_node_identity_when_generated_names_collide():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("vin", "gnd", [VoltageSource("src", 10)])
    graph.add_branch("vin", "N_1", [Resistor("top", 1000)])
    graph.add_branch("N_1", "gnd", [Resistor("bottom", 1000)])

    result = graph.simulate(".TRAN 1u 2u", directives=[
        lambda n: MeasureDirective("TRAN", "input", f"MAX V({n['vin']})"),
        lambda n: MeasureDirective("TRAN", "output", f"MAX V({n['N_1']})"),
    ])

    assert result.measurements()["INPUT"].value == pytest.approx(10)
    assert result.measurements()["OUTPUT"].value == pytest.approx(5)


def test_fourier_measurement_keeps_its_table_beside_other_measurements():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("in", "gnd", [VoltageSource("src", 0, transient="SIN(0 1 1k)")])
    graph.add_branch("in", "gnd", [Resistor("load", 1000)])

    measurements = graph.simulate(".TRAN 1u 2m", directives=[
        lambda n: MeasureDirective("TRAN", "spectrum", f"FOUR V({n['in']}) AT=1k"),
        lambda n: MeasureDirective("TRAN", "peak", f"MAX V({n['in']})"),
    ]).measurements()

    assert measurements["PEAK"].value == pytest.approx(1, rel=1e-3)
    spectrum = measurements["SPECTRUM"]
    assert spectrum.value is None
    first_harmonic = next(line.split() for line in spectrum.value_text.splitlines() if line.split()[0] == "1")
    assert [float(number) for number in first_harmonic[1:3]] == pytest.approx([1000, 1], rel=1e-2)
