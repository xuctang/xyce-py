from __future__ import annotations

import pickle

import pytest

from xyce_py import (
    BJT, Capacitor, CircuitGraph, NetlistBody, OutputSpec, PrintDirective,
    RawNTerminalDevice, RawTwoTerminalElement, Resistor, VoltageSource,
)

pytestmark = pytest.mark.unit


def series(count=3):
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("out", "gnd", (Resistor(f"r{i}", i + 1) for i in range(count)))
    return graph


@pytest.mark.parametrize("count", [1, 2, 4, 10])
def test_series_expansion_and_repeat_compilation(count):
    graph = series(count)
    first = graph.compile_body()
    second = graph.compile_body()
    assert isinstance(first, NetlistBody)
    hidden = [node for node, data in first.expanded_graph.nodes(data=True) if data.get("is_hidden")]
    assert len(hidden) == count - 1
    assert len(set(hidden)) == len(hidden)
    assert first.lines == second.lines
    assert list(first.expanded_graph.edges) == list(second.expanded_graph.edges)
    assert len(first.expanded_graph.edges) == count
    assert len(graph.G.edges) == 1
    assert ".END" not in first.lines


def test_parallel_hidden_node_names_do_not_collide():
    graph = series(3)
    graph.add_branch("out", "gnd", [Capacitor("c", "1u"), Resistor("r", 2)])
    body = graph.compile_body()
    hidden = [node for node, data in body.expanded_graph.nodes(data=True) if data.get("is_hidden")]
    assert len(hidden) == len(set(hidden)) == 3


def test_mapping_keys_preserve_integer_string_and_native_looking_node_names():
    graph = series(1)
    for i, node in enumerate([1, "1", "N_1"]):
        graph.add_branch(node, "gnd", [Resistor(f"extra{i}", 1)])
    body = graph.compile_body()
    assert len(set(body.user_to_spice_node.values())) == 5
    assert body.user_to_spice_node[1] != body.user_to_spice_node["1"]
    for node, native in body.user_to_spice_node.items():
        assert body.spice_to_user_node[native] == node
    with pytest.raises(TypeError):
        body.user_to_spice_node["out"] = "other"


def test_elements_devices_and_raw_templates_share_the_mapping():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_directive(".MODEL QMOD NPN")
    graph.add_branch("vin", "gnd", [VoltageSource("src", 5)])
    graph.add_branch("vin", "out", [
        RawTwoTerminalElement("r", "R_$name $node_pos $node_neg 1k"),
        Capacitor("c", "1u"),
    ])
    graph.add_device(BJT("q", "QMOD"), ("out", "vin", "gnd"))
    graph.add_device(RawNTerminalDevice("x", "AMP", 2, "X_$name $n0 $n1 $model_name"), ["vin", "out"])
    body = graph.compile_body()
    assert "V_src N_1 0 DC 5" in body.lines
    assert "Q_q N_2 N_1 0 QMOD" in body.lines
    assert "X_x N_1 N_2 AMP" in body.lines
    assert "_DEV_q" not in body.user_to_spice_node
    assert len([1 for _, _, data in body.expanded_graph.edges(data=True) if data.get("is_device_link")]) == 5


def test_body_snapshot_owns_nested_metadata_and_elements():
    graph = series(2)
    graph.G.graph["nested"] = {"values": [1]}
    graph.G.nodes["out"]["nested"] = [2]
    body = graph.compile_body()
    graph.G.graph["nested"]["values"].append(3)
    graph.G.nodes["out"]["nested"].append(4)
    graph.G.edges["out", "gnd", 0]["elements"][0].value = 99
    assert body.original_graph.graph["nested"]["values"] == [1]
    assert body.original_graph.nodes["out"]["nested"] == [2]
    assert body.original_graph.edges["out", "gnd", 0]["elements"][0].value == 1


def test_body_project_collects_print_and_preserves_directive_order():
    graph = series(1)
    graph.add_directive(".options NONLIN RELTOL=1e-4")
    graph.add_directive(".MODEL DFAST D")
    body = graph.compile_body()
    project = body.to_project("stage", [
        ".TRAN 1u 1m",
        PrintDirective("TRAN", iter(["V(N_1)"]), file="wave.csv", precision=17),
        ".OPTIONS TIMEINT METHOD=gear",
    ], [OutputSpec.text("log", "diagnostics.txt", required=False)])
    assert project.netlist_content.index(".options") < project.netlist_content.index(".MODEL")
    assert project.netlist_content.index(".TRAN") < project.netlist_content.index(".PRINT") < project.netlist_content.index(".OPTIONS TIMEINT")
    assert project.netlist_content.endswith(".END\n")
    assert project.netlist_content.count("\n.END\n") == 1
    assert OutputSpec.csv("waveforms", "wave.csv") in project.output_specs
    assert "PRECISION=17" in project.netlist_content
    assert pickle.loads(pickle.dumps(body)).lines == body.lines


@pytest.mark.parametrize("directives", [".OP", [], [".OP", ".END"], [".OP", "* comment\n.end"], [object()]])
def test_project_rejects_invalid_composition(directives):
    with pytest.raises((TypeError, ValueError)):
        series(1).compile_project("invalid", directives)


def test_parameter_validation_keeps_subcircuit_and_global_scopes_separate():
    graph = series(1)
    graph.add_parameter("gain", 1)
    graph.add_directive(".GLOBAL_PARAM GAIN=2")
    graph.add_directive(".SUBCKT amp in out\n.PARAM gain=3\nR1 in out {gain}\n.ENDS")
    body = graph.compile_body()
    with pytest.raises(ValueError, match="Duplicate"):
        graph.add_parameter("GAIN", 4)
    with pytest.raises(ValueError, match="Duplicate"):
        body.to_project("invalid", [".PARAM Gain=4", ".OP"])
    assert graph.compile_body().lines == body.lines


def test_unknown_rendered_key_fails_during_compilation():
    graph = series(1)
    graph.add_directive(lambda nodes: f".IC V({nodes['missing']})=1")
    with pytest.raises(KeyError):
        graph.compile_body()


def test_stepped_graph_measurements_require_explicit_outputs():
    graph = series(1)
    graph.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['out']})")
    body = graph.compile_body()
    with pytest.raises(ValueError, match="STEP"):
        body.to_project("step", [".STEP PARAM x LIST 1 2", ".TRAN 1u 1m"])
    project = body.to_project("step", [".STEP PARAM x LIST 1 2", ".TRAN 1u 1m"], [
        OutputSpec.text("first_step", "circuit.cir.mt0"),
        OutputSpec.text("second_step", "circuit.cir.mt1"),
    ])
    assert [spec.name for spec in project.output_specs] == ["first_step", "second_step"]
