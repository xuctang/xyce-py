from __future__ import annotations

from copy import deepcopy
import pickle

import pandas as pd
import pytest

from tests.result_helpers import waveform_result
from xyce_py import XyceProject, read_csv_output


def test_translated_waveforms_leaves_unmapped_voltage_columns_unchanged():
    waveforms = pd.DataFrame({'V(N_1)': [1.0], 'V(N_999)': [2.0]})
    result = waveform_result(waveforms, {'N_1': 'vin'})
    translated = result.translated_waveforms()
    assert list(translated.columns) == ['V(vin)', 'V(N_999)']


def test_node_voltages_select_a_row_and_leave_ground_and_unknown_nodes_out():
    waveforms = pd.DataFrame({'V(N_1)': [10.0, 20.0], 'V(N_2)': [5.0, 6.0], 'V(0)': [0.0, 0.0], 'V(N_999)': [99.0, 99.0], 'I(V_s)': [0.01, 0.02]})
    result = waveform_result(waveforms, {'N_1': 'vin', 'N_2': ('out', 1), '0': 'gnd'})
    assert result.node_voltages() == {'vin': 10.0, ('out', 1): 5.0}
    assert result.node_voltages(row=1) == result.node_voltages(row=-1) == {'vin': 20.0, ('out', 1): 6.0}


@pytest.mark.parametrize('reverse_columns', [False, True])
def test_ac_results_translate_and_combine_complete_complex_pairs(reverse_columns):
    frame = pd.DataFrame({'FREQ': [1, 2], 'V(N_1)': [99, 99], 'Re(V(N_1))': [0.5, 0.25], 'Im(V(N_1))': [-0.5, -0.75], 'Re(V(N_2))': [1, 2], 'Im(V(UNKNOWN))': [3, 4], 'Re(V(0))': [0, 0], 'Im(V(0))': [0, 0]})
    if reverse_columns:
        frame = frame[frame.columns[::-1]]
    result = waveform_result(frame.copy(), {'N_1': 'vout', 'N_2': 'partial', '0': 'gnd'})
    assert set(result.translated_waveforms()) == {
        'FREQ', 'V(vout)', 'Re(V(vout))', 'Im(V(vout))', 'Re(V(partial))', 'Im(V(UNKNOWN))', 'Re(V(gnd))', 'Im(V(gnd))'}
    assert result.node_voltages(row=1) == {'vout': complex(0.25, -0.75)}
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


def test_node_voltages_reject_rows_that_do_not_exist():
    result = waveform_result(pd.DataFrame({'V(N_1)': [1.0]}), {'N_1': 'vin'})
    with pytest.raises(TypeError):
        result.node_voltages(row='0')
    with pytest.raises(IndexError):
        result.node_voltages(row=1)


def test_raw_projects_can_name_their_nodes_in_any_case():
    result = waveform_result(pd.DataFrame({'V(OUT)': [1.0]}), {'out': 'load'})
    assert list(result.translated_waveforms()) == ['V(load)']
    assert result.node_voltages() == {'load': 1.0}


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


def test_node_voltages_ignore_derived_quantities_and_half_pairs():
    frame = pd.DataFrame({
        " vi ( n_1 ) ": [-2], "VR(N_1)": [1],
        "V(N_1,N_2)": [10], "VM(N_2)": [5],
        "VP(N_2)": [1], "VDB(N_2)": [2], "Re(V(N_3))": [3],
    })
    result = waveform_result(frame, {"N_1": "complex", "N_2": "derived", "N_3": "partial"})
    assert result.node_voltages() == {"complex": complex(1, -2)}


def test_repeated_columns_keep_the_labels_of_xyce(tmp_path):
    path = tmp_path / "waves.csv"
    path.write_text("V(N_1),V(N_1),V(N_1).1,V(N_2)\n1,1,3,4\n")
    frame = read_csv_output(path)
    assert list(frame) == ["V(N_1)", "V(N_1)", "V(N_1).1", "V(N_2)"]
    result = waveform_result(frame, {"N_1": "a", "N_2": "b"})
    assert list(result.translated_waveforms()) == ["V(a)", "V(a)", "V(N_1).1", "V(b)"]
    with pytest.raises(ValueError, match="Multiple voltage"):
        result.node_voltages()


def test_only_ascii_letters_are_compared_without_case():
    frame = pd.DataFrame({"V(ß)": [1.0], "V(SS)": [2.0], "V(ä)": [3.0], "V(Ä)": [4.0]})
    result = waveform_result(frame, {"ß": "sharp", "ss": "double", "ä": "low", "Ä": "high"})
    assert list(result.translated_waveforms()) == ["V(sharp)", "V(double)", "V(low)", "V(high)"]
    assert result.node_voltages() == {"sharp": 1, "double": 2, "low": 3, "high": 4}


@pytest.mark.parametrize("names", [{"n1": "a", "N1": "b"}, {"n1": "a", "n2": "a"}, {"n1": 1, "n2": True}])
def test_a_node_has_one_name_and_one_key(names):
    with pytest.raises(ValueError, match="node"):
        XyceProject("* title", node_names=names)


def test_a_result_keeps_the_node_names_of_its_project():
    names = {"N_1": "a", "N_2": "b"}
    result = waveform_result(pd.DataFrame({"V(N_1)": [1.0], "V(N_2)": [2.0]}), names)
    names["N_1"], names["N_2"] = "b", "a"
    assert result.node_voltages() == {"a": 1, "b": 2}
    with pytest.raises(TypeError):
        result.project.node_names["N_1"] = "b"
    assert pickle.loads(pickle.dumps(result.project)) == result.project == deepcopy(result.project)
