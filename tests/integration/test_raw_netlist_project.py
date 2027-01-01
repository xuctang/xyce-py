from __future__ import annotations

import pytest

from xyce_py import OutputSpec, XyceProject, run_xyce


pytestmark = pytest.mark.xyce


@pytest.mark.parametrize("ending", ["\n.END\n", ""])
def test_raw_netlist_project_runs_exact_netlist_with_real_xyce(tmp_path, ending):
    project = XyceProject(
        """* raw voltage divider
V1 1 0 DC 10
R1 1 2 1000
R2 2 0 1000
.OP
.PRINT DC FORMAT=CSV FILE=raw.csv V(1) V(2)""" + ending,
        outputs=(OutputSpec("waveforms", "raw.csv"),),
    )

    result = project.run(run_dir=tmp_path / "run")

    assert (result.run_dir / "circuit.cir").read_bytes() == project.netlist.encode()
    frame = result.outputs["waveforms"].frame
    assert len(frame) == 1
    assert frame.iloc[0]["V(1)"] == pytest.approx(10.0, abs=1e-4)
    assert frame.iloc[0]["V(2)"] == pytest.approx(5.0, abs=1e-2)


def test_graph_compile_project_runs_generated_raw_project_with_real_xyce():
    from xyce_py import CircuitGraph, Resistor, VoltageSource

    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Resistor("r2", 1000)])
    body = circuit.compile_body()

    project = circuit.compile_project(
        [
            ".OP",
            f".PRINT DC FORMAT=CSV FILE=compiled.csv V({body.user_to_spice_node['vout']})",
        ],
        outputs=(OutputSpec("waveforms", "compiled.csv"),),
    )

    result = project.run()

    frame = result.output("waveforms").frame
    assert len(frame) == 1
    assert frame.iloc[0]["V(N_2)"] == pytest.approx(5.0, abs=1e-2)


def test_native_project_without_declared_csv_runs_successfully():
    project = XyceProject("* native OP\nV1 1 0 2\nR1 1 0 1k\n.OP\n.END\n")
    result = project.run()
    assert result.execution.returncode == 0
    assert dict(result.outputs) == {}
    assert result.run_dir is None


def test_direct_native_file_keeps_filename_and_relative_include_context(tmp_path):
    (tmp_path / "model.inc").write_text("R1 1 0 1k\n")
    physical = tmp_path / "physical.cir"
    text = '* direct physical circuit\nV1 1 0 2\n.INCLUDE "model.inc"\n.OP\n.PRINT DC FORMAT=CSV FILE=physical.csv V(1)\n.END\n'
    physical.write_text(text)
    result = run_xyce([physical.name], cwd=tmp_path)
    assert result.returncode == 0
    assert physical.read_text() == text
    assert (tmp_path / "physical.csv").exists()
    assert not (tmp_path / "circuit.cir").exists()
