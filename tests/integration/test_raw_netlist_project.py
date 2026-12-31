from __future__ import annotations

import pytest

from xyce_py import OutputSpec, XyceProject, run_xyce


pytestmark = pytest.mark.xyce


@pytest.mark.parametrize("ending", ["\n.END\n", ""])
def test_raw_netlist_project_runs_exact_netlist_with_real_xyce(tmp_path, xyce_path_or_skip, ending):
    project = XyceProject(
        "raw-voltage-divider",
        """* raw voltage divider
V1 1 0 DC 10
R1 1 2 1000
R2 2 0 1000
.OP
.PRINT DC FORMAT=CSV FILE=raw.csv V(1) V(2)""" + ending,
        output_specs=(OutputSpec.csv("waveforms", "raw.csv"),),
    )

    result = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)

    assert result.netlist_path.read_bytes() == project.netlist_content.encode()
    frame = result.outputs["waveforms"].frame
    assert len(frame) == 1
    assert frame.iloc[0]["V(1)"] == pytest.approx(10.0, abs=1e-4)
    assert frame.iloc[0]["V(2)"] == pytest.approx(5.0, abs=1e-2)


def test_graph_compile_project_runs_generated_raw_project_with_real_xyce(tmp_path, xyce_path_or_skip):
    from xyce_py import CircuitGraph, Resistor, VoltageSource

    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Resistor("r2", 1000)])
    body = circuit.compile_body()

    project = circuit.compile_project(
        "compiled-graph-project",
        [
            ".OP",
            f".PRINT DC FORMAT=CSV FILE=compiled.csv V({body.user_to_spice_node['vout']})",
        ],
        output_specs=(OutputSpec.csv("waveforms", "compiled.csv"),),
    )

    result = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)

    frame = result.output("waveforms").frame
    assert len(frame) == 1
    assert frame.iloc[0]["V(N_2)"] == pytest.approx(5.0, abs=1e-2)


def test_native_project_without_declared_csv_runs_successfully(tmp_path, xyce_path_or_skip):
    project = XyceProject("native-op", "* native OP\nV1 1 0 2\nR1 1 0 1k\n.OP\n.END\n")
    result = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert result.execution.returncode == 0
    assert dict(result.outputs) == {}
    assert result.netlist_path.exists()


def test_direct_native_file_keeps_filename_and_relative_include_context(tmp_path, xyce_path_or_skip):
    (tmp_path / "model.inc").write_text("R1 1 0 1k\n")
    physical = tmp_path / "physical.cir"
    text = '* direct physical circuit\nV1 1 0 2\n.INCLUDE "model.inc"\n.OP\n.PRINT DC FORMAT=CSV FILE=physical.csv V(1)\n.END\n'
    physical.write_text(text)
    result = run_xyce([physical.name], xyce_path=xyce_path_or_skip, cwd=tmp_path)
    assert result.returncode == 0
    assert physical.read_text() == text
    assert (tmp_path / "physical.csv").exists()
    assert not (tmp_path / "circuit.cir").exists()
