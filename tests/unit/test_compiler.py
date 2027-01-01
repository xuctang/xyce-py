from __future__ import annotations

import re

import pytest

from xyce_py import (
    BJT, Capacitor, CircuitGraph, MeasureDirective, NetlistBody, OptionsDirective, OutputSpec, PrintDirective,
    RawNTerminalDevice, RawTwoTerminalElement, Resistor, VoltageSource,
)


def series(count=3):
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("out", "gnd", (Resistor(f"r{i}", i + 1) for i in range(count)))
    return graph


@pytest.mark.parametrize("count", [1, 2, 4, 10])
def test_series_elements_join_through_nodes_of_their_own(count):
    graph = series(count)
    graph.add_branch("out", "gnd", [Capacitor("c", "1u"), Resistor("r", 2)])
    body = graph.compile_body()
    assert isinstance(body, NetlistBody)
    chain = [line.split()[1:3] for line in body.lines if re.match(r"R_r\d", line)]
    assert [end for _, end in chain[:-1]] == [start for start, _ in chain[1:]]
    assert chain[0][0] == "N_1" and chain[-1][1] == "0"
    inner = {node for line in body.lines[1:] for node in line.split()[1:3]} - {"N_1", "0"}
    assert len(inner) == count
    assert not inner & set(body.user_to_spice_node.values())
    assert graph.compile_body() == body
    assert len(graph.G.edges) == 2


def test_expanded_graph_shows_every_junction_of_the_netlist():
    graph = series(3)
    graph.add_node("_INT_N_1_0_0_step1")
    graph.add_branch("out", "gnd", [Capacitor("c", "1u")])
    graph.add_device(BJT("q", "QMOD"), ("out", "gnd", "gnd"))
    graph.G.graph["title"] = "chain"
    graph.G.nodes["out"]["position"] = (1, 2)
    before = graph.compile_body(), list(graph.G.nodes), graph.G.number_of_edges()
    expanded = graph.expanded_graph()
    assert type(expanded) is type(graph.G) and expanded.graph == {"title": "chain"}
    assert expanded.nodes["out"]["position"] == (1, 2)
    hidden = {node: data["spice_name"] for node, data in expanded.nodes(data=True) if data.get("is_hidden")}
    assert len(hidden) == 2 and set(expanded) - set(hidden) == set(graph.G)
    names = {**before[0].user_to_spice_node, **hidden}
    branches = {data["elements"][0].name: (names[a], names[b], len(data["elements"]))
                for a, b, data in expanded.edges(data=True) if "elements" in data}
    lines = {line.split()[0][2:]: (*line.split()[1:3], 1) for line in before[0].lines[1:-1]}
    assert branches == lines
    assert sum("is_device_link" in data for *_, data in expanded.edges(data=True)) == 3
    with pytest.raises(ValueError):
        graph.add_node(next(iter(hidden)))
    expanded.nodes["out"]["position"] = None
    assert (graph.compile_body(), list(graph.G.nodes), graph.G.number_of_edges()) == before
    assert graph.G.nodes["out"]["position"] == (1, 2)


def test_mapping_keys_preserve_integer_string_and_native_looking_node_names():
    graph = series(1)
    for i, node in enumerate([1, "1", "N_1"]):
        graph.add_branch(node, "gnd", [Resistor(f"extra{i}", 1)])
    body = graph.compile_body()
    assert list(body.user_to_spice_node) == ["gnd", "out", 1, "1", "N_1"]
    assert list(body.user_to_spice_node.values()) == ["0", "N_1", "N_2", "N_3", "N_4"]
    assert body.to_project([".OP"]).node_names == {v: k for k, v in body.user_to_spice_node.items()}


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
        OutputSpec("measurements", "circuit.cir.mt", "measurements"), OutputSpec("wave", "wave.csv", exclusive=True),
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


@pytest.mark.parametrize("name", ["./out", "OUT", "Out", "o\u0308ut", "other"])
def test_print_files_are_compared_as_the_volume_of_the_run_does(xyce_stub, tmp_path, name):
    first = "\u00f6ut" if "\u0308" in name else "out"
    graph = series(1)
    graph.add_branch("out", "gnd", [VoltageSource("src", 3)])
    graph.add_directive(PrintDirective("DC", ["V(N_1)"], name=first))
    project = graph.compile_body().to_project([".OP", PrintDirective("DC", ["V(x)"], name=name)])
    (tmp_path / f"{first}.csv").touch()
    if (tmp_path / f"{name}.csv").exists():
        with pytest.raises(ValueError, match="same file"):
            project.run(run_dir=tmp_path / "run")
        assert list((tmp_path / "run").iterdir()) == []
    else:
        outputs = project.run(run_dir=tmp_path / "run").outputs
        assert [outputs[key].iloc[0, 0] for key in (first, name)] == [3, 1.5]


def test_one_print_name_is_used_once():
    graph = series(1)
    graph.add_directive(PrintDirective("DC", ["V(N_1)"]))
    with pytest.raises(ValueError, match="Duplicate"):
        graph.compile_body().to_project([".OP", PrintDirective("DC", ["V(N_1)"])])


def test_output_names_are_unique():
    with pytest.raises(ValueError, match="Duplicate"):
        series(1).compile_body().to_project(
            [".OP", PrintDirective("DC", ["V(N_1)"])], [OutputSpec("waveforms", "other.csv")])
