from __future__ import annotations

import pickle
import threading

import numpy as np
import pytest

from xyce_py import CircuitGraph
from xyce_py import BJT, BehavioralSource, Resistor
from xyce_py import OptionsDirective, ParameterDirective, PrintDirective

pytestmark = pytest.mark.unit


def circuit():
    graph = CircuitGraph(xyce_path='Xyce')
    graph.add_node('gnd', is_ground=True)
    graph.add_branch('out', 'gnd', [Resistor('load', 1000)])
    return graph


def test_invalid_ground_and_branch_leave_graph_unchanged():
    graph = circuit()
    before = graph.compile_body().lines
    with pytest.raises(ValueError):
        graph.add_node('other', is_ground=True)
    with pytest.raises(TypeError):
        graph.add_branch('new', 'gnd', [object()])
    assert set(graph.G) == {'gnd', 'out'}
    assert graph.compile_body().lines == before


def test_internal_device_terminal_is_rejected_atomically():
    graph = circuit()
    graph.add_device(BJT('first', 'QMOD'), ['out', 'gnd', 'gnd'])
    before = graph.compile_body().lines
    internal, = [node for node, data in graph.G.nodes(data=True) if data.get("is_device")]
    with pytest.raises(ValueError):
        graph.add_device(BJT('second', 'QMOD'), ['new', internal, 'gnd'])
    assert 'new' not in graph.G
    assert graph.compile_body().lines == before


def test_input_iterables_are_owned_once():
    graph = CircuitGraph()
    graph.add_node('gnd', is_ground=True)
    element = Resistor('load', 1000)
    graph.add_branch('out', 'gnd', iter([element]))
    assert '1000' in '\n'.join(graph.compile_body().lines)


def test_options_are_read_only_case_insensitive_and_owned():
    values = {'nonlin': {'reltol': 1e-4}}
    graph = CircuitGraph(solver_params=values)
    values['nonlin']['reltol'] = 1
    assert graph.solver_params['NONLIN']['RELTOL'] == '0.0001'
    with pytest.raises(TypeError):
        graph.solver_params['NONLIN']['RELTOL'] = '2'
    with pytest.raises(ValueError):
        OptionsDirective('NONLIN', {'RelTol': 1, 'RELTOL': 2})


def test_one_mapping_renders_behavior_measurement_and_project():
    graph = circuit()
    graph.add_branch('copy', 'gnd', [BehavioralSource('copy', lambda n: f"V({n['out']})", 'V')])
    graph.add_measurement('TRAN', 'peak', lambda n: f"MAX V({n['copy']})")
    body = graph.compile_body()
    project = body.to_project('run', ['.TRAN 1u 1m', PrintDirective('TRAN', [f"V({body.user_to_spice_node['out']})"])])
    assert 'B_copy N_2 0 V={V(N_1)}' in project.netlist_content
    assert project.netlist_content.count('.MEASURE TRAN peak MAX V(N_2)') == 1
    assert project.output_specs[0].name == 'waveforms'
    pickle.loads(pickle.dumps(body))


def test_raw_directives_keep_order_and_do_not_guess_graph_names():
    graph = circuit()
    graph.add_directive('.OPTIONS NONLIN RELTOL=1e-4')
    graph.add_directive('.MODEL D D')
    graph.add_directive('.IC V(out)=2')
    lines = graph.compile_body().lines
    assert lines[1:4] == ('.OPTIONS NONLIN RELTOL=1e-4', '.MODEL D D', '.IC V(out)=2')
    with pytest.raises(TypeError, match='render'):
        graph.add_measurement('TRAN', 'peak', 'MAX V(out)')


def test_large_integer_and_numpy_values_do_not_lose_precision():
    large = 2 ** 60 + 1
    assert str(large) in Resistor('r', large).to_spice('a', '0')
    assert ParameterDirective('large', large).to_spice() == f'.PARAM large={large}'
    assert Resistor('r', np.float64(2.5)).to_spice('a', '0').endswith('2.5')


@pytest.mark.parametrize("renderer", [True, False])
def test_graph_print_retains_declared_file(renderer):
    graph = circuit()
    declaration = PrintDirective("TRAN", ["V(N_1)"], file="custom.csv")
    graph.add_directive((lambda mapping: declaration) if renderer else declaration)
    for project in (graph.compile_project("run", [".TRAN 1u 1m"]),
                    graph.compile_body().to_project("run", [".TRAN 1u 1m"])):
        assert project.output_specs == (declaration.output_spec(),)
        assert project.netlist_content.count("custom.csv") == 1


def test_native_block_keeps_indentation():
    graph = circuit()
    block = "  .PARAM R=8\n  .PARAM C=9"
    graph.add_directive(block)
    assert graph.compile_body().lines[1] == block


def test_behavioral_callback_is_resolved_once_per_compilation():
    class Equation:
        def __init__(self):
            self.lock = threading.Lock()
            self.calls = 0

        def __call__(self, nodes):
            with self.lock:
                self.calls += 1
                load.value *= 2
                return f"{self.calls}*V({nodes['out']})"

    graph = circuit()
    load = graph.G.edges["out", "gnd", 0]["elements"][0]
    equation = Equation()
    source = BehavioralSource("b", equation, "V")
    graph.add_branch("copy", "gnd", [source, Resistor("r", 1)])
    body = pickle.loads(pickle.dumps(graph.compile_body()))
    assert equation.calls == 1
    assert source.equation is equation
    next_deck = graph.compile_project("op", [".OP"]).netlist_content
    assert "2*V(N_1)" in next_deck
    assert "R_load N_1 0 2000" in next_deck
    assert "R_load N_1 0 1000" in body.lines
    assert equation.calls == 2
    for snapshot in (body.original_graph, body.expanded_graph):
        assert snapshot.edges["out", "gnd", 0]["elements"][0].value == 1000
        element = next(iter(snapshot.out_edges("copy", data=True)))[2]["elements"][0]
        assert element.equation == "1*V(N_1)"
    assert "1*V(N_1)" in body.to_project("op", [".OP"]).netlist_content
