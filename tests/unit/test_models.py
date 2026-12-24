from __future__ import annotations
from fractions import Fraction
from pathlib import Path

import numpy as np
from xyce_py import OptionsDirective, ParameterDirective, read_csv_output
from xyce_py import OutputArtifact, OutputSpec, XyceProjectResult, XyceProcessResult
from dataclasses import asdict
import networkx as nx
import pandas as pd
import pytest
from xyce_py import BJT, BehavioralSource, Capacitor, CircuitElement, CurrentSource, Inductor, MOSFET, NTerminalDevice, RawNTerminalDevice, RawTwoTerminalElement, Resistor, Subcircuit, VoltageSource, Diode, SolveResult
pytestmark = pytest.mark.unit

def test_resistor_value_like_formats_numeric_and_engineering_inputs():
    assert Resistor('r_int', 10).to_spice('n1', '0') == 'R_r_int n1 0 10'
    assert Resistor('r_float', 10.5).to_spice('n1', '0') == 'R_r_float n1 0 10.5'
    assert Resistor('r_eng', '10u').to_spice('n1', '0') == 'R_r_eng n1 0 10u'

def test_capacitor_value_like_accepts_scientific_notation_strings_verbatim():
    capacitor = Capacitor('c1', '1e-9')
    assert capacitor.to_spice('n1', '0') == 'C_c1 n1 0 1e-9'

def test_inductor_value_like_rejects_boolean_inputs():
    with pytest.raises(TypeError):
        Inductor('l1', True)

def test_passive_value_policy_for_zero_and_negative_values():
    assert Resistor('r_zero', 0).to_spice('n1', '0') == 'R_r_zero n1 0 0'
    assert Capacitor('c_neg', -1.5).to_spice('n1', '0') == 'C_c_neg n1 0 -1.5'

def test_passive_value_policy_for_extreme_magnitudes():
    assert Resistor('r_huge', 1e+20).to_spice('n1', '0') == 'R_r_huge n1 0 1e+20'
    assert Inductor('l_tiny', 1e-20).to_spice('n1', '0') == 'L_l_tiny n1 0 1e-20'

def test_passive_value_string_whitespace_policy():
    assert Resistor('r_space', ' 10u ').to_spice('n1', '0') == 'R_r_space n1 0  10u '

def test_sources_preserve_transient_expressions_with_spaces():
    voltage = VoltageSource('pulse', 5.0, 'PULSE(0 5 0 1n 1n 10n 20n)')
    current = CurrentSource('sine', -0.5, 'SIN(0 0.5 1k)')
    assert voltage.to_spice('vin', '0') == 'V_pulse vin 0 DC 5.0 PULSE(0 5 0 1n 1n 10n 20n)'
    assert current.to_spice('iin', '0') == 'I_sine iin 0 DC -0.5 SIN(0 0.5 1k)'

def test_sources_reject_empty_transient_expression():
    with pytest.raises(ValueError):
        VoltageSource('v1', 1.0, '   ')

def test_sources_reject_boolean_dc_values():
    with pytest.raises(TypeError):
        VoltageSource('v_bool', True)
    with pytest.raises(TypeError):
        CurrentSource('i_bool', False)

def test_behavioral_source_supports_parentheses_braces_and_nested_functions():
    source = BehavioralSource('b1', 'LIMIT(V(in), 0, 5) + IF(V(ctrl) > 1, SIN(V(out)), {GAIN})', 'V')
    assert source.to_spice('out', '0') == 'B_b1 out 0 V={LIMIT(V(in), 0, 5) + IF(V(ctrl) > 1, SIN(V(out)), {GAIN})}'

def test_behavioral_source_rejects_lowercase_source_type():
    with pytest.raises(ValueError):
        BehavioralSource('b1', 'V(in)', 'v')

def test_bjt_terminal_order_is_preserved():
    transistor = BJT('amp', 'QMOD')
    assert transistor.to_spice(['collector', 'base', 'emitter']) == 'Q_amp collector base emitter QMOD'

def test_mosfet_terminal_order_is_preserved():
    transistor = MOSFET('sw', 'NMOS')
    assert transistor.to_spice(['drain', 'gate', 'source', 'bulk']) == 'M_sw drain gate source bulk NMOS'

def test_subcircuit_terminal_order_and_model_name_are_preserved():
    device = Subcircuit('u1', 'LOWPASS_MODEL', terminals=4)
    assert device.to_spice(['n1', 'n2', 'n3', 'n4']) == 'X_u1 n1 n2 n3 n4 LOWPASS_MODEL'

def test_raw_two_terminal_element_substitutes_name_and_spice_nodes():
    element = RawTwoTerminalElement('load', 'R_$name $node_pos $node_neg {RLOAD}')
    assert element.to_spice('N_1', '0') == 'R_load N_1 0 {RLOAD}'

def test_raw_n_terminal_device_substitutes_model_and_ordered_spice_nodes():
    device = RawNTerminalDevice('xamp', 'AMP_MODEL', terminals=3, template='X_$name $n0 $n1 $n2 $model_name')
    assert device.expected_terminals == 3
    assert device.to_spice(['IN', 'OUT', '0']) == 'X_xamp IN OUT 0 AMP_MODEL'

@pytest.mark.parametrize('missing_terminal', ['$n10', '$$n1', '$${n1}'])
def test_raw_device_requires_exact_unescaped_terminal_placeholder(missing_terminal):
    terminals = [f'$n{index}' for index in range(11)]
    terminals[1] = missing_terminal
    with pytest.raises(ValueError, match='placeholders: \\$n1$'):
        RawNTerminalDevice('sum', 'SUM', 11, 'X_$name ' + ' '.join(terminals) + ' $model_name')

@pytest.mark.parametrize('placeholder', ['$$node_pos', '$${node_pos}'])
def test_raw_two_terminal_requires_unescaped_placeholders(placeholder):
    with pytest.raises(ValueError, match='placeholders: \\$node_pos$'):
        RawTwoTerminalElement('r', f'R_$name {placeholder} $node_neg 1k')

def test_raw_device_distinguishes_multi_digit_terminals_and_preserves_escapes():
    template = 'X_${name} ' + ' '.join((f'${{n{index}}}' for index in range(11))) + ' $model_name ; $$n1'
    device = RawNTerminalDevice('sum', 'SUM', 11, template)
    nodes = [f'input_{index}' for index in range(11)]
    assert device.to_spice(nodes) == 'X_sum ' + ' '.join(nodes) + ' SUM ; $n1'

@pytest.mark.parametrize('factory', [lambda: RawTwoTerminalElement('bad', 'R_$name $node_pos 0 1k'), lambda: RawTwoTerminalElement('bad', 'R_$name $node_pos $missing 1k'), lambda: RawNTerminalDevice('bad', 'MODEL', terminals=2, template='X_$name $n0 MODEL'), lambda: RawNTerminalDevice('bad', 'MODEL', terminals=2, template='X_$name $n0 $n1 $missing')])
def test_raw_template_models_reject_invalid_templates(factory):
    with pytest.raises(ValueError):
        factory()

def test_to_spice_does_not_mutate_model_instances():
    voltage = VoltageSource('src', 5, 'PULSE(0 5 0 1n 1n 5n 10n)')
    resistor = Resistor('r1', '1k')
    before_voltage = asdict(voltage)
    before_resistor = asdict(resistor)
    voltage.to_spice('vin', '0')
    resistor.to_spice('vin', 'vout')
    assert asdict(voltage) == before_voltage
    assert asdict(resistor) == before_resistor

def test_model_validation_rejects_empty_strings_and_invalid_terminal_shapes():
    with pytest.raises(ValueError):
        Resistor('r1', '   ')
    with pytest.raises(TypeError):
        Diode('d1', None)
    assert BJT('amp', 'QMOD').to_spice(('collector', 'base', 'emitter')) == 'Q_amp collector base emitter QMOD'
    with pytest.raises(ValueError):
        MOSFET('sw', 'NMOS').to_spice(['d', 'g', 's'])

def test_diode_formats_and_validates_model_name():
    diode = Diode('rect', 'DMOD')
    assert diode.to_spice('anode', 'cathode') == 'D_rect anode cathode DMOD'
    with pytest.raises(ValueError):
        Diode('rect', '   ')

def test_subcircuit_rejects_invalid_terminal_count_values():
    with pytest.raises(TypeError):
        Subcircuit('u1', 'AMP', terminals=True)
    with pytest.raises(ValueError):
        Subcircuit('u1', 'AMP', terminals=0)

def test_translated_waveforms_leaves_unmapped_voltage_columns_unchanged():
    waveforms = pd.DataFrame({'V(N_1)': [1.0], 'V(N_999)': [2.0]})
    result = SolveResult(original_graph=nx.MultiDiGraph(), expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin'}, project_result=_project_result(waveforms, '', 0.0, None))
    translated = result.translated_waveforms()
    assert list(translated.columns) == ['V(vin)', 'V(N_999)']

def test_solved_graph_returns_copy_with_node_voltage_annotations():
    original_graph = nx.MultiDiGraph()
    original_graph.add_node('gnd', is_ground=True)
    original_graph.add_node('vin')
    original_graph.add_node('vout')
    waveforms = pd.DataFrame({'V(N_1)': [10.0], 'V(N_2)': [5.0], 'V(0)': [0.0], 'V(N_999)': [99.0], 'I(V_supply)': [0.01]})
    result = SolveResult(original_graph=original_graph, expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin', 'N_2': 'vout', '0': 'gnd'}, project_result=_project_result(waveforms, '', 0.0, None))
    solved_graph = result.solved_graph()
    assert solved_graph is not original_graph
    assert solved_graph.nodes['vin']['solved_voltage'] == 10.0
    assert solved_graph.nodes['vout']['solved_voltage'] == 5.0
    assert 'solved_voltage' not in solved_graph.nodes['gnd']
    assert 'solved_voltage' not in original_graph.nodes['vin']

def test_solved_graph_uses_selected_waveform_row():
    original_graph = nx.MultiDiGraph()
    original_graph.add_node('vout')
    result = SolveResult(original_graph=original_graph, expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vout'}, project_result=_project_result(pd.DataFrame({'TIME': [0.0, 1.0], 'V(N_1)': [1.0, 2.0]}), '', 0.0, None))
    solved_graph = result.solved_graph(row=1)
    assert solved_graph.nodes['vout']['solved_voltage'] == 2.0

def test_abstract_base_classes_cannot_be_instantiated():
    with pytest.raises(TypeError):
        CircuitElement('x1')
    with pytest.raises(TypeError):
        NTerminalDevice('x1', 'MODEL')

@pytest.mark.parametrize('reverse_columns', [False, True])
def test_ac_results_translate_and_project_complete_complex_pairs(reverse_columns):
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(['vout', 'partial', 'gnd'])
    frame = pd.DataFrame({'FREQ': [1, 2], 'V(N_1)': [99, 99], 'Re(V(N_1))': [0.5, 0.25], 'Im(V(N_1))': [-0.5, -0.75], 'Re(V(N_2))': [1, 2], 'Im(V(UNKNOWN))': [3, 4], 'Re(V(0))': [0, 0], 'Im(V(0))': [0, 0]})
    if reverse_columns:
        frame = frame[frame.columns[::-1]]
    result = SolveResult(original_graph=graph, expanded_graph=graph.copy(), netlist='', spice_to_user_node={'N_1': 'vout', 'N_2': 'partial', '0': 'gnd'}, project_result=_project_result(frame.copy(), '', 0, None))
    translated = result.translated_waveforms()
    solved = result.solved_graph(row=1)
    assert 'Re(V(vout))' in translated
    assert 'Im(V(vout))' in translated
    assert 'Re(V(partial))' in translated
    assert 'Im(V(UNKNOWN))' in translated
    assert solved.nodes['vout']['solved_voltage'] == complex(0.25, -0.75)
    assert 'solved_voltage' not in solved.nodes['partial']
    assert 'solved_voltage' not in solved.nodes['gnd']
    assert 'solved_voltage' not in graph.nodes['vout']
    pd.testing.assert_frame_equal(result.waveforms, frame)

def _project_result(frame, stdout="", solve_time_sec=0.0, outputs=None):
    artifact = OutputArtifact(OutputSpec.csv("waveforms", "output.csv"), Path("output.csv"), True, frame=frame)
    return XyceProjectResult(
        XyceProcessResult((), Path("."), 0, stdout, "", solve_time_sec),
        {"waveforms": artifact, **(outputs or {})},
    )

@pytest.mark.parametrize(('element', 'expected'), [(Resistor('r1', 1), 'R_r1 NP NN 1'), (Capacitor('c1', 2.5), 'C_c1 NP NN 2.5'), (Inductor('l1', '3u'), 'L_l1 NP NN 3u'), (VoltageSource('v1', -4), 'V_v1 NP NN DC -4'), (CurrentSource('i1', 0.125), 'I_i1 NP NN DC 0.125'), (Diode('d1', 'DMOD'), 'D_d1 NP NN DMOD'), (BehavioralSource('b1', 'V(in) + 1', 'V'), 'B_b1 NP NN V={V(in) + 1}')])
def test_two_terminal_models_emit_exact_spice_prefixes_and_values(element, expected):
    assert element.to_spice('NP', 'NN') == expected

@pytest.mark.parametrize('element', [Resistor('r1', 1), Capacitor('c1', 1), Inductor('l1', 1), VoltageSource('v1', 1), CurrentSource('i1', 1), Diode('d1', 'DMOD'), BehavioralSource('b1', 'V(in)', 'I')])
@pytest.mark.parametrize('bad_node', [None, 1, True, '', ' \t '])
def test_two_terminal_models_reject_invalid_spice_node_names(element, bad_node):
    with pytest.raises((TypeError, ValueError)):
        element.to_spice(bad_node, '0')
    with pytest.raises((TypeError, ValueError)):
        element.to_spice('n1', bad_node)

@pytest.mark.parametrize('model_cls', [Resistor, Capacitor, Inductor])
@pytest.mark.parametrize('bad_value', [None, True, False, '', ' \n '])
def test_passive_models_reject_invalid_value_like_inputs(model_cls, bad_value):
    with pytest.raises((TypeError, ValueError)):
        model_cls('x1', bad_value)

@pytest.mark.parametrize('source_cls', [VoltageSource, CurrentSource])
@pytest.mark.parametrize('bad_dc_value', [None, True, False, object()])
def test_source_models_reject_unsupported_dc_values(source_cls, bad_dc_value):
    with pytest.raises(TypeError):
        source_cls('src', bad_dc_value)

@pytest.mark.parametrize('source_cls', [VoltageSource, CurrentSource])
@pytest.mark.parametrize('bad_transient', ['', '   ', 3, True])
def test_source_models_reject_invalid_transient_expressions(source_cls, bad_transient):
    with pytest.raises((TypeError, ValueError)):
        source_cls('src', 1.0, bad_transient)

@pytest.mark.parametrize(('device', 'nodes', 'expected'), [(BJT('q1', 'QMOD'), ['c', 'b', 'e'], 'Q_q1 c b e QMOD'), (MOSFET('m1', 'NMOS'), ['d', 'g', 's', 'bulk'], 'M_m1 d g s bulk NMOS'), (Subcircuit('u1', 'AMP', 3), ['in', 'out', 'vdd'], 'X_u1 in out vdd AMP')])
def test_multi_terminal_devices_emit_exact_spice_with_terminal_order(device, nodes, expected):
    assert device.to_spice(nodes) == expected

@pytest.mark.parametrize(('device', 'bad_nodes', 'error_type'), [(BJT('q1', 'QMOD'), ['c', 'b'], ValueError), (MOSFET('m1', 'NMOS'), ['d', 'g', 's'], ValueError), (MOSFET('m1', 'NMOS'), ['d', 'g', 's', ''], ValueError), (Subcircuit('u1', 'AMP', 2), ['in', 3], TypeError)])
def test_multi_terminal_devices_reject_invalid_mapped_nodes(device, bad_nodes, error_type):
    with pytest.raises(error_type):
        device.to_spice(bad_nodes)

@pytest.mark.parametrize('bad_model_name', [None, '', ' \t '])
def test_device_model_names_must_be_non_empty_strings(bad_model_name):
    with pytest.raises((TypeError, ValueError)):
        BJT('q1', bad_model_name)
    with pytest.raises((TypeError, ValueError)):
        MOSFET('m1', bad_model_name)
    with pytest.raises((TypeError, ValueError)):
        Diode('d1', bad_model_name)

@pytest.mark.parametrize('bad_terminals', [None, True, False, 0, -1, 1.5, '2'])
def test_subcircuit_terminal_count_contract(bad_terminals):
    with pytest.raises((TypeError, ValueError)):
        Subcircuit('u1', 'AMP', bad_terminals)

@pytest.mark.parametrize('source_type', ['', 'v', 'i', 'P', 'VI', 1])
def test_behavioral_source_accepts_only_exact_voltage_or_current_source_type(source_type):
    with pytest.raises((TypeError, ValueError)):
        BehavioralSource('b1', 'V(in)', source_type)

def test_raw_two_terminal_element_reuses_spice_node_validation():
    element = RawTwoTerminalElement('raw', 'R_$name $node_pos $node_neg 1k')
    with pytest.raises(TypeError, match='node_pos must be a string'):
        element.to_spice(1, '0')

def test_raw_n_terminal_device_reuses_terminal_arity_validation():
    device = RawNTerminalDevice('raw', 'MODEL', terminals=2, template='X_$name $n0 $n1 $model_name')
    with pytest.raises(ValueError, match='exactly 2 node names'):
        device.to_spice(['N_1'])

@pytest.mark.parametrize('terminals', [0, -1, True, '2'])
def test_raw_n_terminal_device_rejects_invalid_terminal_counts(terminals):
    with pytest.raises((TypeError, ValueError)):
        RawNTerminalDevice('raw', 'MODEL', terminals=terminals, template='X_$name $n0 $model_name')

def test_abstract_base_methods_raise_when_called_by_concrete_subclasses():

    class ConcreteElement(CircuitElement):

        def to_spice(self, node_pos: str, node_neg: str) -> str:
            return super().to_spice(node_pos, node_neg)

    class ConcreteDevice(NTerminalDevice):

        @property
        def expected_terminals(self) -> int:
            return super().expected_terminals

        def to_spice(self, mapped_nodes: list[str]) -> str:
            return super().to_spice(mapped_nodes)
    with pytest.raises(NotImplementedError):
        ConcreteElement('base').to_spice('n1', '0')
    with pytest.raises(NotImplementedError):
        ConcreteDevice('base', 'MODEL').expected_terminals
    with pytest.raises(NotImplementedError):
        ConcreteDevice('base', 'MODEL').to_spice(['n1'])

def test_to_spice_calls_do_not_mutate_model_dataclass_state():
    models = [Resistor('r1', '1k'), Capacitor('c1', '1u'), Inductor('l1', '1m'), VoltageSource('v1', 5, 'PULSE(0 5 0 1n 1n 5n 10n)'), CurrentSource('i1', -1, 'SIN(0 1 1k)'), Diode('d1', 'DMOD'), BehavioralSource('b1', 'V(in)', 'V')]
    before = [asdict(model) for model in models]
    for model in models:
        model.to_spice('n1', '0')
    assert [asdict(model) for model in models] == before

def test_translated_waveforms_preserves_data_and_original_frame_after_data_mutation():
    original = pd.DataFrame({'V(N_1)': [1.0], 'TIME': [0.0]})
    result = SolveResult(original_graph=nx.MultiDiGraph(), expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin'}, project_result=_project_result(original, '', 0.0, None))
    translated = result.translated_waveforms()
    translated.loc[0, 'V(vin)'] = 99.0
    assert original.loc[0, 'V(N_1)'] == 1.0
    assert list(original.columns) == ['V(N_1)', 'TIME']

def test_translated_waveforms_handles_non_string_and_duplicate_columns():
    original = pd.DataFrame([[1.0, 2.0, 3.0]], columns=['V(N_1)', 'V(N_1)', 7])
    result = SolveResult(original_graph=nx.MultiDiGraph(), expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin'}, project_result=_project_result(original, '', 0.0, None))
    translated = result.translated_waveforms()
    assert list(translated.columns) == ['V(vin)', 'V(vin)', 7]
    assert list(original.columns) == ['V(N_1)', 'V(N_1)', 7]

@pytest.mark.parametrize('row', [True, '0', 0.0])
def test_solved_graph_rejects_invalid_row_type(row):
    result = SolveResult(original_graph=nx.MultiDiGraph(), expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin'}, project_result=_project_result(pd.DataFrame({'V(N_1)': [1.0]}), '', 0.0, None))
    with pytest.raises(TypeError, match='row must be an integer'):
        result.solved_graph(row=row)

@pytest.mark.parametrize('row', [-1, 1])
def test_solved_graph_rejects_out_of_range_row(row):
    result = SolveResult(original_graph=nx.MultiDiGraph(), expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin'}, project_result=_project_result(pd.DataFrame({'V(N_1)': [1.0]}), '', 0.0, None))
    with pytest.raises(IndexError, match='row is out of range'):
        result.solved_graph(row=row)

def test_solved_graph_rejects_existing_solved_voltage_attribute():
    original_graph = nx.MultiDiGraph()
    original_graph.add_node('vin', solved_voltage=3.0)
    result = SolveResult(original_graph=original_graph, expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin'}, project_result=_project_result(pd.DataFrame({'V(N_1)': [1.0]}), '', 0.0, None))
    with pytest.raises(RuntimeError, match="Attribute 'solved_voltage' already exists"):
        result.solved_graph()

def test_solve_result_measurements_rejects_non_text_output(tmp_path):
    result = SolveResult(original_graph=nx.MultiDiGraph(), expanded_graph=nx.MultiDiGraph(), netlist='* test\n.END\n', spice_to_user_node={'N_1': 'vin'}, project_result=_project_result(pd.DataFrame({'V(N_1)': [1.0]}), '', 0.0, {'waveforms': OutputArtifact(spec=OutputSpec.csv('waveforms', 'output.csv'), path=tmp_path / 'output.csv', exists=True, frame=pd.DataFrame({'V(N_1)': [1.0]}))}))
    with pytest.raises(TypeError, match='is not a text output artifact'):
        result.measurements('waveforms')


@pytest.mark.parametrize("column, expected", [
    (" v ( n_1 , N_2 ) ", "V(in,out)"),
    (" vr ( n_1 ) ", "VR(in)"),
    ("VI(N_1)", "VI(in)"),
    ("VM(N_1)", "VM(in)"),
    ("VP(N_1)", "VP(in)"),
    ("VDB(N_1)", "VDB(in)"),
    (" Re ( V ( n_1 ) ) ", "Re(V(in))"),
    (" im ( v ( N_2 ) ) ", "Im(V(out))"),
])
def test_voltage_translation_handles_differential_components_case_and_spaces(column, expected):
    result = SolveResult(
        nx.MultiDiGraph(), nx.MultiDiGraph(), "", {"N_1": "in", "N_2": "out"},
        _project_result(pd.DataFrame({column: [1]})),
    )
    assert list(result.translated_waveforms().columns) == [expected]
    assert list(result.waveforms.columns) == [column]


def test_translation_rejects_integer_string_label_ambiguity():
    result = SolveResult(
        nx.MultiDiGraph(), nx.MultiDiGraph(), "", {"N_1": 1, "N_2": "1"},
        _project_result(pd.DataFrame({"V(N_1)": [1], "V(N_2)": [2]})),
    )
    with pytest.raises(ValueError, match="Ambiguous.*original waveforms"):
        result.translated_waveforms()
    assert result.waveforms.iloc[0].tolist() == [1, 2]


def test_projection_uses_complete_native_complex_pairs_and_ignores_derived_quantities():
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(["complex", "derived", "partial"])
    result = SolveResult(graph, graph.copy(), "", {
        "N_1": "complex", "N_2": "derived", "N_3": "partial",
    }, _project_result(pd.DataFrame({
        " vi ( n_1 ) ": [-2], "VR(N_1)": [1],
        "V(N_1,N_2)": [10], "VM(N_2)": [5],
        "VP(N_2)": [1], "VDB(N_2)": [2], "Re(V(N_3))": [3],
    })))
    solved = result.solved_graph()
    assert solved.nodes["complex"]["solved_voltage"] == complex(1, -2)
    assert "solved_voltage" not in solved.nodes["derived"]
    assert "solved_voltage" not in solved.nodes["partial"]


@pytest.mark.parametrize("value, token", [
    (np.float16(1.1), "1.099609375"),
    (np.float32(1.2), "1.2000000476837158"),
    (np.uint64(2**64 - 1), "18446744073709551615"),
    (10**350 + 1, str(10**350 + 1)),
    (Fraction(1, 3), "0.3333333333333333"),
    (Fraction(2**60 + 1), "1152921504606846977"),
    ("{VDD}", "{VDD}"),
])
def test_same_scalar_has_one_spice_representation(value, token):
    for model in (VoltageSource, CurrentSource, Capacitor, Inductor, Resistor):
        assert model("x", value).to_spice("n", "0").endswith(f" {token}")
    assert ParameterDirective("ref", value).to_spice() == f".PARAM ref={token}"
    assert OptionsDirective("DEVICE", {"GMIN": value}).to_spice() == f".OPTIONS DEVICE GMIN={token}"


@pytest.mark.parametrize("value", [np.timedelta64(10, "ns"), np.timedelta64(10, "us"), pd.Timedelta("10ns"), pd.Timestamp("2020-01-01")])
def test_time_scalars_cannot_be_implicitly_emitted_as_numbers(value):
    for model in (VoltageSource, CurrentSource, Resistor):
        with pytest.raises(TypeError):
            model("x", value)
    with pytest.raises(TypeError):
        ParameterDirective("ref", value)
    with pytest.raises(TypeError):
        OptionsDirective("DEVICE", {"GMIN": value})


@pytest.mark.parametrize("value, error", [
    (True, TypeError), (np.bool_(False), TypeError), (float("nan"), ValueError),
    (np.float32("-inf"), ValueError), (float("inf"), ValueError),
    (Fraction(1, 10**400), ValueError),
])
def test_invalid_numeric_input_cannot_escape_through_an_edited_model(value, error):
    for model, field in ((VoltageSource, "dc_value"), (CurrentSource, "dc_value"), (Resistor, "value")):
        with pytest.raises(error):
            model("x", value)
        edited = model("x", 1)
        setattr(edited, field, value)
        with pytest.raises(error):
            edited.to_spice("n", "0")
    with pytest.raises(error):
        ParameterDirective("ref", value)


def test_duplicate_header_identity_survives_column_selection_and_reordering(tmp_path):
    path = tmp_path / "waves.csv"
    path.write_text("V(N_1),V(N_1),V(N_1).1,V(N_2)\n1,2,3,4\n")
    frame = read_csv_output(path)
    assert list(frame) == ["V(N_1)", "V(N_1).2", "V(N_1).1", "V(N_2)"]
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(["a", "b"])
    result = SolveResult(graph, graph.copy(), "", {"N_1": "a", "N_2": "b"}, _project_result(frame))
    assert list(result.translated_waveforms()) == ["V(a)", "V(a).2", "V(N_1).1", "V(b)"]
    with pytest.raises(ValueError, match="Multiple voltage"):
        result.solved_graph()
    selected = frame.iloc[:, [3, 2, 1]]
    result = SolveResult(graph, graph.copy(), "", result.spice_to_user_node, _project_result(selected))
    assert list(result.translated_waveforms()) == ["V(b)", "V(N_1).1", "V(a).2"]
    assert result.solved_graph().nodes["a"]["solved_voltage"] == 2
