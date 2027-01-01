from __future__ import annotations

import pytest

from xyce_py import (
    BJT, Capacitor, CircuitGraph, MeasureDirective, NetlistBody, OptionsDirective, OutputSpec, PrintDirective,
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
    assert set(body.user_to_spice_node) == {"vin", "out", "gnd"}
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


def test_project_appends_directives_in_order_and_collects_their_outputs():
    graph = series(1)
    graph.add_directive(".options NONLIN RELTOL=1e-4")
    graph.add_directive(MeasureDirective("TRAN", "low", "MIN V(N_1)"))
    body = graph.compile_body()
    log = OutputSpec("log", "diagnostics.txt", "text", required=False)
    project = body.to_project([
        ".TRAN 1u 1m", PrintDirective("TRAN", iter(["V(N_1)"]), name="wave"),
        MeasureDirective("TRAN", "peak", "MAX V(N_1)"), OptionsDirective("TIMEINT", {"METHOD": "gear"}),
        *(MeasureDirective("TRAN_CONT", name, "WHEN V(N_1)=1") for name in ("Fall", "Rise")),
    ], [log])
    assert project.netlist.splitlines() == [
        "* Generated Circuit", ".options NONLIN RELTOL=1e-4", ".MEASURE TRAN low MIN V(N_1)", "R_r0 N_1 0 1",
        ".TRAN 1u 1m", ".PRINT TRAN FORMAT=CSV FILE=wave.csv V(N_1)", ".MEASURE TRAN peak MAX V(N_1)",
        ".OPTIONS TIMEINT METHOD=gear", ".MEASURE TRAN_CONT Fall WHEN V(N_1)=1",
        ".MEASURE TRAN_CONT Rise WHEN V(N_1)=1", ".END",
    ]
    assert project.outputs == (
        OutputSpec("measurements", "circuit.cir.mt", "measurements"), OutputSpec("wave", "wave.csv"),
        OutputSpec("fall", "circuit.cir_fall.mt", "measurements"),
        OutputSpec("rise", "circuit.cir_rise.mt", "measurements"), log,
    )


def test_directive_objects_of_the_caller_can_declare_an_output():
    class Save:
        def to_spice(self):
            return ".SAVE TYPE=IC FILE=state.ic"

        def output_spec(self):
            return OutputSpec("state", "state.ic", "text")

    assert series(1).compile_body().to_project([".OP", Save()]).outputs == (OutputSpec("state", "state.ic", "text"),)


@pytest.mark.parametrize("directives", [
    ".OP", [], [".OP", ".END"], [".OP", "* comment\n.end"], [".OP", ".END; hidden"], [object()], [".OP", " "],
])
def test_project_rejects_invalid_composition(directives):
    with pytest.raises((TypeError, ValueError)):
        series(1).compile_body().to_project(directives)


def test_raw_template_cannot_cut_the_circuit_off():
    graph = series(1)
    graph.add_branch("out", "gnd", [RawTwoTerminalElement("raw", "R_$name $node_pos $node_neg 10\n.END; hidden")])
    with pytest.raises(ValueError, match="END"):
        graph.compile_body().to_project([".OP"])


def test_subcircuits_and_indented_text_are_not_an_end():
    graph = series(1)
    graph.add_directive(".SUBCKT amp in out\n.ENDS\n .END")
    assert graph.compile_body().to_project([".OP"]).netlist.endswith("\n.OP\n.END\n")


def test_unknown_rendered_key_fails_during_compilation():
    graph = series(1)
    graph.add_directive(lambda nodes: f".IC V({nodes['missing']})=1")
    with pytest.raises(KeyError):
        graph.compile_body()


@pytest.mark.parametrize("names", [("waveforms", "waveforms"), ("a", "A")])
def test_each_print_needs_a_file_of_its_own(names):
    graph = series(1)
    graph.add_directive(PrintDirective("DC", ["V(N_1)"], name=names[0]))
    with pytest.raises(ValueError, match="name of its own"):
        graph.compile_body().to_project([".OP", PrintDirective("DC", ["I(V1)"], name=names[1])])


def test_output_names_are_unique():
    with pytest.raises(ValueError, match="Duplicate"):
        series(1).compile_body().to_project(
            [".OP", PrintDirective("DC", ["V(N_1)"])], [OutputSpec("waveforms", "other.csv")])
