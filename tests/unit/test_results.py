from __future__ import annotations

import networkx as nx
import pandas as pd
import pytest

from tests.result_helpers import waveform_result
from xyce_py import read_csv_output

pytestmark = pytest.mark.unit


def test_translated_waveforms_leaves_unmapped_voltage_columns_unchanged():
    waveforms = pd.DataFrame({'V(N_1)': [1.0], 'V(N_999)': [2.0]})
    result = waveform_result(waveforms, {'N_1': 'vin'})
    translated = result.translated_waveforms()
    assert list(translated.columns) == ['V(vin)', 'V(N_999)']


def test_solved_graph_returns_copy_with_node_voltage_annotations():
    original_graph = nx.MultiDiGraph()
    original_graph.add_node('gnd', is_ground=True)
    original_graph.add_node('vin')
    original_graph.add_node('vout')
    waveforms = pd.DataFrame({'V(N_1)': [10.0], 'V(N_2)': [5.0], 'V(0)': [0.0], 'V(N_999)': [99.0], 'I(V_supply)': [0.01]})
    result = waveform_result(waveforms, {'N_1': 'vin', 'N_2': 'vout', '0': 'gnd'}, original_graph)
    solved_graph = result.solved_graph()
    assert solved_graph is not original_graph
    assert solved_graph.nodes['vin']['solved_voltage'] == 10.0
    assert solved_graph.nodes['vout']['solved_voltage'] == 5.0
    assert 'solved_voltage' not in solved_graph.nodes['gnd']
    assert 'solved_voltage' not in original_graph.nodes['vin']


def test_solved_graph_uses_selected_waveform_row():
    original_graph = nx.MultiDiGraph()
    original_graph.add_node('vout')
    result = waveform_result(pd.DataFrame({'TIME': [0.0, 1.0], 'V(N_1)': [1.0, 2.0]}), {'N_1': 'vout'}, original_graph)
    solved_graph = result.solved_graph(row=1)
    assert solved_graph.nodes['vout']['solved_voltage'] == 2.0


@pytest.mark.parametrize('reverse_columns', [False, True])
def test_ac_results_translate_and_project_complete_complex_pairs(reverse_columns):
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(['vout', 'partial', 'gnd'])
    frame = pd.DataFrame({'FREQ': [1, 2], 'V(N_1)': [99, 99], 'Re(V(N_1))': [0.5, 0.25], 'Im(V(N_1))': [-0.5, -0.75], 'Re(V(N_2))': [1, 2], 'Im(V(UNKNOWN))': [3, 4], 'Re(V(0))': [0, 0], 'Im(V(0))': [0, 0]})
    if reverse_columns:
        frame = frame[frame.columns[::-1]]
    result = waveform_result(frame.copy(), {'N_1': 'vout', 'N_2': 'partial', '0': 'gnd'}, graph)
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


def test_translated_waveforms_preserves_data_and_original_frame_after_data_mutation():
    original = pd.DataFrame({'V(N_1)': [1.0], 'TIME': [0.0]})
    result = waveform_result(original, {'N_1': 'vin'})
    translated = result.translated_waveforms()
    translated.loc[0, 'V(vin)'] = 99.0
    assert original.loc[0, 'V(N_1)'] == 1.0
    assert list(original.columns) == ['V(N_1)', 'TIME']


def test_translated_waveforms_handles_non_string_and_duplicate_columns():
    original = pd.DataFrame([[1.0, 2.0, 3.0]], columns=['V(N_1)', 'V(N_1)', 7])
    result = waveform_result(original, {'N_1': 'vin'})
    translated = result.translated_waveforms()
    assert list(translated.columns) == ['V(vin)', 'V(vin)', 7]
    assert list(original.columns) == ['V(N_1)', 'V(N_1)', 7]


@pytest.mark.parametrize('row', [True, '0', 0.0])
def test_solved_graph_rejects_invalid_row_type(row):
    result = waveform_result(pd.DataFrame({'V(N_1)': [1.0]}), {'N_1': 'vin'})
    with pytest.raises(TypeError, match='row must be an integer'):
        result.solved_graph(row=row)


@pytest.mark.parametrize('row', [-1, 1])
def test_solved_graph_rejects_out_of_range_row(row):
    result = waveform_result(pd.DataFrame({'V(N_1)': [1.0]}), {'N_1': 'vin'})
    with pytest.raises(IndexError, match='row is out of range'):
        result.solved_graph(row=row)


def test_solved_graph_rejects_existing_solved_voltage_attribute():
    original_graph = nx.MultiDiGraph()
    original_graph.add_node('vin', solved_voltage=3.0)
    result = waveform_result(pd.DataFrame({'V(N_1)': [1.0]}), {'N_1': 'vin'}, original_graph)
    with pytest.raises(RuntimeError, match="Attribute 'solved_voltage' already exists"):
        result.solved_graph()


def test_solve_result_measurements_rejects_non_text_output():
    result = waveform_result(pd.DataFrame({'V(N_1)': [1.0]}), {'N_1': 'vin'})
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
    result = waveform_result(pd.DataFrame({column: [1]}), {"N_1": "in", "N_2": "out"})
    assert list(result.translated_waveforms().columns) == [expected]
    assert list(result.waveforms.columns) == [column]


def test_translation_rejects_integer_string_label_ambiguity():
    result = waveform_result(pd.DataFrame({"V(N_1)": [1], "V(N_2)": [2]}), {"N_1": 1, "N_2": "1"})
    with pytest.raises(ValueError, match="Ambiguous.*original waveforms"):
        result.translated_waveforms()
    assert result.waveforms.iloc[0].tolist() == [1, 2]


def test_projection_uses_complete_native_complex_pairs_and_ignores_derived_quantities():
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(["complex", "derived", "partial"])
    frame = pd.DataFrame({
        " vi ( n_1 ) ": [-2], "VR(N_1)": [1],
        "V(N_1,N_2)": [10], "VM(N_2)": [5],
        "VP(N_2)": [1], "VDB(N_2)": [2], "Re(V(N_3))": [3],
    })
    result = waveform_result(frame, {"N_1": "complex", "N_2": "derived", "N_3": "partial"}, graph)
    solved = result.solved_graph()
    assert solved.nodes["complex"]["solved_voltage"] == complex(1, -2)
    assert "solved_voltage" not in solved.nodes["derived"]
    assert "solved_voltage" not in solved.nodes["partial"]


def test_duplicate_header_identity_survives_column_selection_and_reordering(tmp_path):
    path = tmp_path / "waves.csv"
    path.write_text("V(N_1),V(N_1),V(N_1).1,V(N_2)\n1,2,3,4\n")
    frame = read_csv_output(path)
    assert list(frame) == ["V(N_1)", "V(N_1).2", "V(N_1).1", "V(N_2)"]
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(["a", "b"])
    result = waveform_result(frame, {"N_1": "a", "N_2": "b"}, graph)
    assert list(result.translated_waveforms()) == ["V(a)", "V(a).2", "V(N_1).1", "V(b)"]
    with pytest.raises(ValueError, match="Multiple voltage"):
        result.solved_graph()
    selected = frame.iloc[:, [3, 2, 1]]
    result = waveform_result(selected, result.spice_to_user_node, graph)
    assert list(result.translated_waveforms()) == ["V(b)", "V(N_1).1", "V(a).2"]
    assert result.solved_graph().nodes["a"]["solved_voltage"] == 2
