from __future__ import annotations

from enum import Enum

import pickle

import pytest

from xyce_py import BJT, MOSFET, CircuitGraph, CircuitTopologyError, Resistor, VoltageSource

pytestmark = pytest.mark.unit


def test_nodes_can_be_enum_integer_string_and_existing_ground():
    class Node(Enum):
        OUT = "out"
    graph = CircuitGraph()
    graph.add_node("gnd")
    graph.add_node("gnd", is_ground=True)
    graph.add_node("gnd", is_ground=True)
    for index, node in enumerate([Node.OUT, 1, "1"]):
        graph.add_branch(node, "gnd", [Resistor(f"r{index}", 1)])
    body = graph.compile_body()
    assert set(body.user_to_spice_node) == {"gnd", Node.OUT, 1, "1"}
    assert body.user_to_spice_node["gnd"] == "0"


@pytest.mark.parametrize("bad_node", [[], {}, None])
def test_null_and_unhashable_nodes_are_rejected_before_changes(bad_node):
    graph = CircuitGraph()
    for operation in [
        lambda: graph.add_node(bad_node),
        lambda: graph.add_branch("new", bad_node, [Resistor("r", 1)]),
        lambda: graph.add_device(BJT("q", "QMOD"), ["new", bad_node, "gnd"]),
    ]:
        with pytest.raises((TypeError, ValueError)):
            operation()
        assert len(graph.G) == 0


@pytest.mark.parametrize("elements", ["R", None, [], [object()], [Resistor("r", 1), object()]])
def test_invalid_branches_are_atomic(elements):
    graph = CircuitGraph()
    with pytest.raises((TypeError, ValueError)):
        graph.add_branch("a", "b", elements)
    assert not graph.G


def test_series_sequence_is_copied_and_live_element_values_remain_editable():
    graph = CircuitGraph()
    source = VoltageSource("src", 2)
    elements = [source]
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("out", "gnd", iter(elements))
    elements.clear()
    first = graph.compile_body()
    source.dc_value = 8
    assert first.lines[-1] == "V_src N_1 0 DC 2"
    assert graph.compile_body().lines[-1] == "V_src N_1 0 DC 8"


def test_self_ground_and_parallel_branches_are_supported():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("gnd", "gnd", [Resistor("ground", 1)])
    graph.add_branch("out", "out", [Resistor("self", 1)])
    graph.add_branch("out", "gnd", [Resistor("a", 1), Resistor("b", 2)])
    graph.add_branch("out", "gnd", [Resistor("c", 3)])
    assert len(graph.G.edges) == 4
    assert len(graph.compile_body().expanded_graph.edges) == 5


@pytest.mark.parametrize("nodes", [[], ["c", "b"], ["c", "b", "gnd", "extra"], "abc"])
def test_device_terminal_arity_is_validated_atomically(nodes):
    graph = CircuitGraph()
    with pytest.raises((TypeError, ValueError)):
        graph.add_device(BJT("q", "QMOD"), nodes)
    assert not graph.G


def test_devices_own_ordered_terminals_and_preserve_repeated_terminals():
    graph = CircuitGraph()
    nodes = ["gnd", "out", "gnd"]
    graph.add_node("gnd", is_ground=True)
    device = BJT("q", "QMOD")
    graph.add_device(device, iter(nodes))
    nodes[0] = "changed"
    device.model_name = "changed"
    key, = [node for node, data in graph.G.nodes(data=True) if data.get("is_device")]
    assert graph.G.nodes[key]["ordered_nodes"] == ["gnd", "out", "gnd"]
    assert graph.compile_body().lines[-1] == "Q_q 0 N_1 0 QMOD"
    assert len(list(graph.G.edges(key))) == 3
    with pytest.raises(ValueError, match="already exists"):
        graph.add_device(BJT("Q", "QMOD"), ["x", "y", "z"])
    assert "x" not in graph.G


def test_mosfet_device_only_circuit_is_connected_through_device_links():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_device(MOSFET("m", "NMOS"), ["d", "g", "s", "gnd"])
    assert graph.compile_body().lines[-1] == "M_m N_1 N_2 N_3 0 NMOS"
    assert all(data["is_device_link"] for _, _, data in graph.G.edges(data=True))


@pytest.mark.parametrize("state", ["empty", "multiple"])
def test_topology_rejects_absent_or_multiple_grounds(state):
    graph = CircuitGraph()
    if state != "empty":
        graph.add_node("gnd", is_ground=True)
        graph.add_node("floating")
        if state == "multiple":
            graph.G.nodes["floating"]["is_ground"] = True
    with pytest.raises(CircuitTopologyError):
        graph.compile_body()


def test_direction_reversed_paths_are_connected():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("gnd", "input", [VoltageSource("src", 1)])
    graph.add_branch("out", "input", [Resistor("r", 1)])
    graph.validate_connectivity()


def test_disconnected_graph_can_be_completed_with_native_elements():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("a", "b", [Resistor("r", 1000)])
    graph.add_directive(lambda n: f"V1 {n['a']} 0 2\nR2 {n['b']} 0 1k")
    with pytest.raises(CircuitTopologyError):
        graph.validate_connectivity()
    assert "V1 N_1 0 2\nR2 N_2 0 1k" in graph.compile_body().lines


def test_device_and_hidden_keys_are_separate_from_user_strings():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("_DEV_amp", "gnd", [Resistor("a", 1), Resistor("b", 2)])
    graph.add_node("_INT_N_1_0_0_step1")
    graph.add_device(BJT("amp", "QMOD"), ["_DEV_amp", "gnd", "gnd"])
    graph.add_device(MOSFET("amp", "MMOD"), ["_DEV_amp", "gnd", "gnd", "gnd"])
    body = graph.compile_body()
    assert body.lines[-2:] == ("Q_amp N_1 0 0 QMOD", "M_amp N_1 0 0 0 MMOD")
    assert set(body.user_to_spice_node) == {"gnd", "_DEV_amp", "_INT_N_1_0_0_step1"}
    internal = set(body.expanded_graph) - set(body.user_to_spice_node)
    assert len(internal) == 3
    assert set(pickle.loads(pickle.dumps(body)).expanded_graph) == set(body.expanded_graph)
    for key in internal:
        with pytest.raises(ValueError):
            graph.add_node(key)


@pytest.mark.parametrize("bad_params", [[("NONLIN", {"RELTOL": 1})], {"RELTOL": 1}, {"NONLIN": {}}, {"NONLIN": {"": 1}}, {"NONLIN": {"RELTOL": True}}])
def test_invalid_solver_option_shapes_are_rejected(bad_params):
    with pytest.raises((TypeError, ValueError)):
        CircuitGraph(solver_params=bad_params)


def test_duplicate_option_packages_are_case_insensitive():
    with pytest.raises(ValueError, match="Duplicate"):
        CircuitGraph(solver_params={"nonlin": {"RELTOL": 1}, "NONLIN": {"ABSTOL": 2}})


def test_measurement_renderer_preserves_native_text_and_validates_names():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("out", "gnd", [Resistor("r", 1)])
    with pytest.raises(ValueError):
        graph.add_measurement(".TRAN", "peak", lambda n: "MAX V(1)")
    with pytest.raises(TypeError, match="renderer"):
        graph.add_measurement("TRAN", "peak", "MAX V(out)")
    graph.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['out']})")
    assert ".MEASURE TRAN peak MAX V(N_1)" in graph.compile_body().lines


def test_two_point_ground_conflict_is_atomic():
    graph = CircuitGraph()
    graph.add_node("gnd", is_ground=True)
    with pytest.raises(ValueError):
        graph.add_node("other", is_ground=True)
    assert set(graph.G) == {"gnd"}
