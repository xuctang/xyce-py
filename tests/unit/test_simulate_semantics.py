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
    (".AC DEC 10 1 1e6", "AC"), (".DC V_src 1 3 1", "DC"),
    ("  .op  ", "DC"),
])
def test_simulation_uses_project_and_loads_declared_waveforms(graph, command, print_type):
    result = graph.simulate(command)
    assert f".PRINT {print_type} FORMAT=CSV FILE=output.csv V(N_1) V(N_2)" in result.netlist
    assert result.netlist.count(".PRINT") == 1
    assert result.netlist.count("\n.END\n") == 1
    assert result.waveforms.iloc[0].tolist() == [10, 5]
    assert result.stdout.strip() == "solver stdout"
    assert result.stderr.strip() == "solver stderr"
    assert result.run_dir is None
    assert result.output("waveforms").frame is result.waveforms


def test_optional_attachments_are_loaded_before_cleanup(graph):
    result = graph.simulate(".OP", outputs=[OutputSpec("notes", "notes.txt", "text")])
    assert result.output("notes").text == "attached diagnostics"


def test_run_directory_is_passed_to_the_project(graph, tmp_path):
    result = graph.simulate(".OP", run_dir=tmp_path / "run")
    assert (result.run_dir / "circuit.cir").read_text() == result.netlist


def test_same_mapping_renders_print_behavior_measurement_and_initial_condition(graph):
    graph.add_branch("behavior", "gnd", [
        BehavioralSource("b", lambda n: f"V({n['out']})", "V"),
    ])
    graph.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['out']})")
    graph.add_directive(lambda n: f".IC V({n['out']})=0")
    result = graph.simulate(
        ".TRAN 1u 1m", print_vars=lambda n: iter([f"V({n['out']})", f"V({n['vin']},{n['out']})"])
    )
    assert "B_b N_3 0 V={V(N_2)}" in result.netlist
    assert ".IC V(N_2)=0" in result.netlist
    assert result.netlist.count(".MEASURE TRAN peak MAX V(N_2)") == 1
    assert list(result.waveforms.columns) == ["V(N_2)", "V(N_1,N_2)"]
    assert result.measurements()["peak"].value == 0.5
    restored = pickle.loads(pickle.dumps(result))
    assert restored.netlist == result.netlist
    assert restored.waveforms.equals(result.waveforms)


def test_repeat_solves_preserve_historical_graphs_and_unsampled_nodes(graph):
    source = graph.G.edges["vin", "gnd", 0]["elements"][0]
    source.dc_value = 2
    first = graph.simulate(".OP")
    source.dc_value = 8
    second = graph.simulate(".OP", print_vars=lambda n: [f"V({n['vin']})"])
    assert first.solved_graph().nodes["vin"]["solved_voltage"] == 2
    assert second.solved_graph().nodes["vin"]["solved_voltage"] == 8
    assert "solved_voltage" not in second.solved_graph().nodes["out"]
    assert first.original_graph.edges["vin", "gnd", 0]["elements"][0].dc_value == 2
    assert "DC 2" in first.netlist
    assert all("solved_voltage" not in data for _, data in graph.G.nodes(data=True))


def test_result_graphs_and_project_outputs_are_isolated(graph):
    result = graph.simulate(".OP")
    graph.G.edges["vin", "gnd", 0]["elements"][0].dc_value = 99
    assert result.original_graph.edges["vin", "gnd", 0]["elements"][0].dc_value == 10
    result.expanded_graph.edges["vin", "gnd", 0]["elements"][0].dc_value = 7
    assert result.original_graph.edges["vin", "gnd", 0]["elements"][0].dc_value == 10


def test_project_failure_keeps_evidence_without_graph_updates(graph):
    graph.add_directive(".FAIL")
    with pytest.raises(XyceRunError) as caught:
        graph.simulate(".OP")
    error = caught.value
    assert error.returncode == 3
    assert error.run_dir.exists()
    assert "solver stdout" in error.stdout
    assert all("solved_voltage" not in data for _, data in graph.G.nodes(data=True))


@pytest.mark.parametrize("command", ["OP", ".NOISE V(N_1) V_src DEC 10 1 1e6", "", " "])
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


@pytest.mark.parametrize("command,analysis,suffix", [
    (".OP", "DC", "ms0"), (".TRAN 1u 1m 1n", "TRAN", "mt0"),
    (".AC LIN 5 1 10", "AC", "ma0"), (".DC V_src 1 3 1", "DC", "ms0"),
])
def test_analysis_selects_measurements_and_print_precision(graph, command, analysis, suffix):
    for kind in ("TRAN", "AC", "DC"):
        graph.add_measurement(kind, "peak", lambda n: f"MAX V({n['out']})")
        graph.add_directive(MeasureDirective(kind, "low", "MIN V(N_1)"))
    result = graph.simulate(command, precision=16)
    assert "FILE=output.csv PRECISION=16 V(N_1)" in result.netlist
    assert result.netlist.count(".MEASURE") == 2
    assert f".MEASURE {analysis} peak MAX V(N_2)" in result.netlist
    assert f".MEASURE {analysis} low MIN V(N_1)" in result.netlist
    assert result.output("measurements").path.name == f"circuit.cir.{suffix}"


def test_projection_rejects_stale_unsampled_voltage(graph):
    graph.G.nodes["out"]["solved_voltage"] = 8
    result = graph.simulate(".OP", print_vars=lambda n: [f"V({n['vin']})"])
    with pytest.raises(RuntimeError, match="solved_voltage"):
        result.solved_graph()
