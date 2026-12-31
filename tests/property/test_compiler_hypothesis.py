import string

import pytest
from hypothesis import given, strategies as st

from xyce_py import Capacitor, CircuitGraph, Resistor, VoltageSource

pytestmark = pytest.mark.property
NODE_NAMES = st.text(alphabet=string.ascii_letters + string.digits + "_", min_size=1, max_size=12).filter(
    lambda value: value != "gnd"
)


@given(branch_lengths=st.lists(st.integers(min_value=1, max_value=6), min_size=1, max_size=8))
def test_series_branches_expand_without_changing_user_nodes(branch_lengths):
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    for branch, length in enumerate(branch_lengths):
        elements = [
            Resistor(f"r{branch}_{i}", i + 1) if i % 2 == 0 else Capacitor(f"c{branch}_{i}", f"{i}u")
            for i in range(length)
        ]
        circuit.add_branch(f"n{branch}", "gnd", elements)
    body = circuit.compile_body()
    hidden = [key for key, data in body.expanded_graph.nodes(data=True) if data.get("is_hidden")]
    assert len("\n".join(body.lines).splitlines()) == 1 + sum(branch_lengths)
    assert len(body.user_to_spice_node) == len(branch_lengths) + 1
    assert len(set(hidden)) == len(hidden) == sum(branch_lengths) - len(branch_lengths)
    assert body.expanded_graph.number_of_edges() == sum(branch_lengths)
    assert all(len(data["elements"]) == 1 for _, _, data in body.expanded_graph.edges(data=True))
    assert set(body.user_to_spice_node) == set(circuit.G)
    assert set(body.spice_to_user_node.values()) == set(circuit.G)
    assert body.user_to_spice_node["gnd"] == "0"
    assert list(body.user_to_spice_node.values()).count("0") == 1


@given(node_names=st.lists(NODE_NAMES, min_size=1, max_size=10, unique=True))
def test_compiler_maps_each_user_node_to_one_spice_node(node_names):
    circuit = CircuitGraph()
    circuit.add_node('gnd', is_ground=True)
    circuit.add_branch(node_names[0], 'gnd', [VoltageSource('src', 1.0)])
    for index, node_name in enumerate(node_names):
        circuit.add_branch(node_name, 'gnd', [Resistor(f'r{index}', index + 1)])
    compiler = circuit.compile_body()
    assert set(compiler.user_to_spice_node) == set(circuit.G.nodes)
    assert set(compiler.spice_to_user_node.values()) == set(circuit.G.nodes)
    assert len(compiler.user_to_spice_node) == len(compiler.spice_to_user_node)
    assert compiler.user_to_spice_node['gnd'] == '0'
