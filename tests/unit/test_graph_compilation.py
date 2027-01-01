from __future__ import annotations

import pickle

import pytest

from xyce_py import CircuitGraph
from xyce_py import BJT, BehavioralSource, Resistor
from xyce_py import MeasureDirective, PrintDirective

pytestmark = pytest.mark.unit


def circuit():
    graph = CircuitGraph()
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


def test_one_mapping_renders_behavior_measurement_and_project():
    graph = circuit()
    graph.add_branch('copy', 'gnd', [BehavioralSource('copy', lambda n: f"V({n['out']})", 'V')])
    body = graph.compile_body()
    project = body.to_project(['.TRAN 1u 1m', lambda n: PrintDirective('TRAN', [f"V({n['out']})"]),
                               lambda n: MeasureDirective('TRAN', 'peak', f"MAX V({n['copy']})")])
    assert 'B_copy N_2 0 V={V(N_1)}' in project.netlist
    assert '.PRINT TRAN FORMAT=CSV FILE=waveforms.csv V(N_1)\n.MEASURE TRAN peak MAX V(N_2)\n.END\n' in project.netlist
    assert [spec.name for spec in project.outputs] == ['waveforms', 'measurements']
    pickle.loads(pickle.dumps(body))


def test_raw_directives_keep_order_and_do_not_guess_graph_names():
    graph = circuit()
    graph.add_directive('.OPTIONS NONLIN RELTOL=1e-4')
    graph.add_directive('.MODEL D D')
    graph.add_directive('.IC V(out)=2')
    lines = graph.compile_body().lines
    assert lines[1:4] == ('.OPTIONS NONLIN RELTOL=1e-4', '.MODEL D D', '.IC V(out)=2')


@pytest.mark.parametrize("renderer", [True, False])
def test_graph_print_retains_declared_file(renderer):
    graph = circuit()
    declaration = PrintDirective("TRAN", ["V(N_1)"], name="custom")
    graph.add_directive((lambda mapping: declaration) if renderer else declaration)
    project = graph.compile_body().to_project([".TRAN 1u 1m"])
    assert project.outputs == (declaration.output_spec(),)
    assert project.netlist.count("custom.csv") == 1


def test_native_block_keeps_indentation():
    graph = circuit()
    block = "  .PARAM R=8\n  .PARAM C=9"
    graph.add_directive(block)
    assert graph.compile_body().lines[1] == block


def test_functions_run_once_per_compilation_and_stay_on_the_element():
    calls = []
    source = BehavioralSource("b", lambda n: calls.append(1) or f"{len(calls)}*V({n['out']})", "V")
    graph = circuit()
    graph.add_branch("copy", "gnd", [source])
    first, second = graph.compile_body(), graph.compile_body()
    assert [body.lines[-1] for body in (first, second)] == ["B_b N_2 0 V={1*V(N_1)}", "B_b N_2 0 V={2*V(N_1)}"]
    assert callable(source.equation)
    assert pickle.loads(pickle.dumps(first)) == first
