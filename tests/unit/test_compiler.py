from __future__ import annotations

import pickle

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
    assert [(spec.name, spec.path, spec.kind) for spec in project.output_specs] == [
        ("log", "diagnostics.txt", "text"), ("waveforms", "wave.csv", "csv"),
    ]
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
    graph.add_directive(".SUBCKT amp in out")
    graph.add_parameter("GAIN", 3)
    graph.add_directive("R1 in out {gain}\n.ENDS")
    body = graph.compile_body()
    graph.add_parameter("GAIN", 4)
    with pytest.raises(ValueError, match="Duplicate"):
        graph.compile_body()
    with pytest.raises(ValueError, match="Duplicate"):
        body.to_project("invalid", [".PARAM Gain=4", ".OP"])
    assert ".PARAM GAIN=3" in body.lines


def test_unknown_rendered_key_fails_during_compilation():
    graph = series(1)
    graph.add_directive(lambda nodes: f".IC V({nodes['missing']})=1")
    with pytest.raises(KeyError):
        graph.compile_body()


def test_stepped_graph_measurements_allow_auto_collection_or_explicit_subset():
    graph = series(1)
    graph.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['out']})")
    body = graph.compile_body()
    directives = [".STEP PARAM x LIST 1 2", ".TRAN 1u 1m"]
    project = body.to_project("step", directives)
    assert [spec.name for spec in project.output_specs] == ["measurements"]
    second = OutputSpec.text("second_step", "./circuit.cir.mt1")
    assert body.to_project("step", directives, [second]).output_specs == (second,)


@pytest.mark.parametrize("analysis,suffix", [("TRAN", "mt"), ("AC", "ma"), ("DC", "ms"), ("NOISE", "ma")])
def test_graph_measurements_select_each_report_independently(analysis, suffix):
    graph = series(1)
    graph.add_measurement(analysis, "peak", lambda n: "MAX V(1)")
    for name in ("Fall", "Rise"):
        graph.add_measurement(analysis + "_CONT", name, lambda n: f"WHEN V({n['out']})=1")
    body = graph.compile_body(analysis_type=analysis)
    assert body.measurement_analyses == (analysis,)
    assert f".MEASURE {analysis}_CONT Rise WHEN V({body.user_to_spice_node['out']})=1" in body.lines
    last = OutputSpec.text("last", f"circuit.cir_fall.{suffix}1")
    p = body.to_project("steps", ["." + analysis], [last])
    assert {spec.name: spec.path for spec in p.output_specs} == {
        "last": last.path, "measurements": f"circuit.cir.{suffix}0",
        "measurements.rise": f"circuit.cir_rise.{suffix}0",
    }


def test_managed_declarations_follow_call_order_with_explicit_analysis():
    graph = CircuitGraph(solver_params={"device": {"gmin": "1e-12"}})
    graph.add_node("gnd", is_ground=True)
    graph.add_measurement("TRAN", "peak", lambda n: pytest.fail("unselected renderer"))
    graph.add_measurement("DC", "peak", lambda n: "MAX V(1)")
    graph.add_directive("* separator")
    graph.add_directive(MeasureDirective("dc", "low", "MIN V(1)"))
    graph.add_parameter("gain", 2)
    assert len(graph.spice_directives) == 5
    with pytest.raises(ValueError, match="analysis_type"):
        graph.compile_body()
    with pytest.raises(ValueError, match="analysis_type"):
        graph.compile_project("run", [".OP"])
    body = graph.compile_body(analysis_type="OP")
    assert body.lines[1:] == (
        ".OPTIONS DEVICE GMIN=1e-12", ".MEASURE DC peak MAX V(1)", "* separator",
        ".MEASURE DC low MIN V(1)", ".PARAM gain=2",
    )
    direct = graph.compile_project("run", [".OP"], analysis_type="dc")
    assert direct == body.to_project("run", [".OP"])
    assert [spec.path for spec in direct.output_specs] == ["circuit.cir.ms0"]


@pytest.mark.parametrize("graph_first", [True, False])
def test_measurement_names_are_unique_across_managed_declarations_and_tail(graph_first):
    graph = series(1)
    native = MeasureDirective("TRAN", "peak", "MAX V(1)")

    def mapped():
        graph.add_measurement("tran", "PEAK", lambda n: "MAX V(2)")

    def literal():
        graph.add_directive(native)

    first, second = (mapped, literal) if graph_first else (literal, mapped)
    first()
    body = graph.compile_body()
    second()
    with pytest.raises(ValueError, match="Duplicate"):
        graph.compile_body()
    if not graph_first:
        assert not body.to_project("run", [".TRAN 1u 1m"]).output_specs
    with pytest.raises(ValueError, match="Duplicate"):
        body.to_project("run", [".TRAN 1u 1m", lambda n: native])


@pytest.mark.parametrize("other", [
    ".MeAs TRAN PEAK MIN V(1)",
    ".MEAS TR PEAK MIN V(1)",
    ".MEAS FFT PEAK FIND V(1) AT=0",
    ".measure tran\n+ Peak MIN V(1)",
    MeasureDirective("TRAN_CONT", "Peak", "WHEN V(1)=1"),
])
def test_managed_names_conflict_with_native_and_continuous_in_body_or_tail(other):
    graph = series(1)
    graph.add_measurement("TRAN", "peak", lambda n: "MAX V(2)")
    with pytest.raises(ValueError, match="Duplicate"):
        graph.compile_project("run", [".TRAN 1u 1m", other])
    graph.add_directive(other)
    with pytest.raises(ValueError, match="Duplicate"):
        graph.compile_body()


@pytest.mark.parametrize("analysis", ["AC", "TRAN", "DC"])
def test_continuous_modes_select_by_family_without_automatic_collection(analysis):
    graph = series(1)
    for kind in ("AC", "TRAN", "DC"):
        graph.add_directive(MeasureDirective(kind + "_CONT", "event", "WHEN V(1)=1"))
    with pytest.raises(ValueError, match="analysis_type"):
        graph.compile_body()
    body = graph.compile_body(analysis_type="OP" if analysis == "DC" else analysis)
    assert [line for line in body.lines if line.startswith(".MEASURE")] == [
        f".MEASURE {analysis}_CONT event WHEN V(1)=1",
    ]
    assert not body.measurement_analyses


def test_solver_options_cannot_be_silently_redefined():
    graph = CircuitGraph(solver_params={"DEVICE": {"GMIN": 1e-12}})
    graph.add_node("gnd", is_ground=True)
    body = graph.compile_body()
    conflict = OptionsDirective("device", {"gmin": 0.001})
    with pytest.raises(ValueError, match="GMIN"):
        body.to_project("run", [".OP", conflict])
    graph.add_directive(lambda n: conflict)
    with pytest.raises(ValueError, match="GMIN"):
        graph.compile_body()


def test_print_writer_conflicts_are_distinct_from_read_aliases():
    graph = series(1)
    graph.add_directive(PrintDirective("DC", ["V(N_1)"], file="./output.csv"))
    body = graph.compile_body()
    with pytest.raises(ValueError, match="output.csv"):
        body.to_project("run", [".OP", PrintDirective("DC", ["I(V1)"], name="current")])
    project = body.to_project("run", [".OP"], [
        OutputSpec.csv("alias", "output.csv"), OutputSpec.csv("waveforms", "output.csv"),
    ])
    assert [spec.name for spec in project.output_specs] == ["alias", "waveforms"]


@pytest.mark.parametrize("extra", [".END; hidden tail", ".PARAM duplicate=1"])
def test_multiline_native_templates_share_project_directive_checks(extra):
    graph = series(1)
    template = "R_$name $node_pos $node_neg 10\n" + extra
    graph.add_branch("out", "gnd", [RawTwoTerminalElement("raw", template)])
    with pytest.raises(ValueError, match=r"END|Duplicate"):
        graph.compile_project("run", [".PARAM DUPLICATE=2", ".OP"])


def test_raw_parameter_conflicts_checked_at_composition():
    graph = series(1)
    graph.add_directive(".PARAM A=1,B=2")
    graph.add_parameter("b", 3)
    with pytest.raises(ValueError, match="Duplicate"):
        graph.compile_body()
