import pandas as pd
import pytest
from hypothesis import given, strategies as st
from pandas.testing import assert_frame_equal

from tests.result_helpers import waveform_result

pytestmark = pytest.mark.property


@given(
    mapped_count=st.integers(min_value=1, max_value=8),
    extra_columns=st.lists(
        st.one_of(
            st.sampled_from(["TIME", "FREQ", "I(V_SRC)", "V(N_999)", "V(_INT_hidden)", "P(Q1)", "PWR(Q1)"]),
            st.integers(min_value=0, max_value=10),
        ),
        max_size=8,
    ),
)
def test_translation_changes_only_mapped_voltage_labels(mapped_count, extra_columns):
    mapping = {f"N_{i}": f"node_{i}" for i in range(1, mapped_count + 1)}
    columns = [*(f"V({key})" for key in mapping), *extra_columns]
    frame = pd.DataFrame([[float(i) for i in range(len(columns))]], columns=columns)
    original = frame.copy()
    result = waveform_result(frame, mapping)
    expected = original.copy()
    expected.columns = [*(f"V({label})" for label in mapping.values()), *extra_columns]
    assert_frame_equal(result.translated_waveforms(), expected)
    assert_frame_equal(frame, original)
