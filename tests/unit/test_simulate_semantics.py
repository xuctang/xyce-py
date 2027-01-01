from __future__ import annotations

import pickle

import pytest

from xyce_py import (
    BehavioralSource, CircuitGraph, MeasureDirective, OutputSpec, Resistor, VoltageSource, XyceRunError,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def graph(xyce_stub, monkeypatch):
    monkeypatch.setattr("xyce_py.project._resolve_xyce_executable", lambda path: xyce_stub)
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("vin", "gnd", [VoltageSource("src", 10)])
    graph.add_branch("vin", "out", [Resistor("r1", 1000)])
    graph.add_branch("out", "gnd", [Resistor("r2", 1000)])
    return graph


@pytest.mark.parametrize("command, print_type", [
    (".OP", "DC"), (".TRAN 1u 1m", "TRAN"),
    (".AC DEC 10 1 1e6", "AC"), (".NOISE V(N_1) V_src DEC 10 1 1e6", "NOISE"), (".DC V_src 1 3 1", "DC"),
    ("  .op  ", "DC"),
])
def test_simulation_uses_project_and_loads_declared_waveforms(graph, command, print_type):
    result = graph.simulate(command)
    assert f".PRINT {print_type} FORMAT=CSV FILE=waveforms.csv V(N_1) V(N_2)" in result.project.netlist
    assert result.project.netlist.count(".PRINT") == 1
    assert result.project.netlist.count("\n.END\n") == 1
    assert result.waveforms.iloc[0].tolist()[:2] == [10, 5]
    assert result.stdout.strip() == "solver stdout"
    assert result.stderr.strip() == "solver stderr"
    assert result.run_dir is None
    assert result.outputs["waveforms"] is result.waveforms


def test_optional_attachments_are_loaded_before_cleanup(graph):
    result = graph.simulate(".OP", outputs=[OutputSpec("notes", "notes.txt", "text")])
    assert result.outputs["notes"] == "attached diagnostics"


def test_run_directory_is_passed_to_the_project(graph, tmp_path):
    result = graph.simulate(".OP", run_dir=tmp_path / "run")
    assert (result.run_dir / "circuit.cir").read_text() == result.project.netlist


def test_same_mapping_renders_print_behavior_measurement_and_initial_condition(graph):
    graph.add_branch("behavior", "gnd", [
        BehavioralSource("b", lambda n: f"V({n['out']})", "V"),
    ])
    graph.add_directive(lambda n: f".IC V({n['out']})=0")
    result = graph.simulate(
        ".TRAN 1u 1m", print_vars=lambda n: iter([f"V({n['out']})", f"V({n['vin']},{n['out']})"]),
        directives=[lambda n: MeasureDirective("TRAN", "peak", f"MAX V({n['out']})")],
    )
    assert "B_b N_3 0 V={V(N_2)}" in result.project.netlist
    assert ".IC V(N_2)=0" in result.project.netlist
    assert result.project.netlist.count(".MEASURE TRAN peak MAX V(N_2)") == 1
    assert list(result.waveforms.columns) == ["V(N_2)", "V(N_1,N_2)"]
    assert result.measurements()["peak"].value == 0.5
    restored = pickle.loads(pickle.dumps(result))
    assert restored.project.netlist == result.project.netlist
    assert restored.waveforms.equals(result.waveforms)


def test_results_keep_the_circuit_that_was_solved(graph):
    source = graph.G.edges["vin", "gnd", 0]["elements"][0]
    source.dc_value = 2
    first = graph.simulate(".OP")
    source.dc_value = 8
    second = graph.simulate(".OP", print_vars=lambda n: [f"V({n['vin']})"])
    assert first.node_voltages() == {"vin": 2, "out": 1}
    assert second.node_voltages() == {"vin": 8}
    assert "DC 2" in first.project.netlist


def test_failure_keeps_evidence(graph):
    graph.add_directive(".FAIL")
    with pytest.raises(XyceRunError) as caught:
        graph.simulate(".OP")
    assert caught.value.returncode == 3
    assert caught.value.run_dir.exists()
    assert "solver stdout" in caught.value.stdout


@pytest.mark.parametrize("command", ["OP", ".HB 1e9", "", " "])
def test_invalid_analysis_does_not_launch(graph, command, monkeypatch):
    monkeypatch.setattr("xyce_py.project.run_xyce", lambda *a, **k: pytest.fail("launched"))
    with pytest.raises((TypeError, ValueError)):
        graph.simulate(command)


@pytest.mark.parametrize("variables", [
    [], (), "V(N_1)", [3], [""], lambda n: ["FILTER = 10", f"V({n['out']})"],
])
def test_invalid_print_variables_fail_before_launch(graph, variables, monkeypatch):
    monkeypatch.setattr("xyce_py.project.run_xyce", lambda *a, **k: pytest.fail("launched"))
    with pytest.raises((TypeError, ValueError)):
        graph.simulate(".OP", print_vars=variables)


@pytest.mark.parametrize("command,analysis", [
    (".OP", "DC"), (".TRAN 1u 1m 1n", "TRAN"), (".AC LIN 5 1 10", "AC"), (".DC V_src 1 3 1", "DC"),
])
def test_directives_of_a_run_do_not_stay_on_the_graph(graph, command, analysis):
    result = graph.simulate(command, precision=16, directives=[MeasureDirective(analysis, "peak", "MAX V(N_2)")])
    assert "FILE=waveforms.csv PRECISION=16 V(N_1)" in result.project.netlist
    assert result.measurements()["peak"].value == 0.5
    assert ".MEASURE" not in graph.simulate(command).project.netlist


def test_noise_prints_the_noise_densities_with_the_node_voltages(graph):
    assert "V(N_1) V(N_2) ONOISE INOISE" in graph.simulate(".NOISE V(N_2) V_src DEC 10 1 1e6").project.netlist
