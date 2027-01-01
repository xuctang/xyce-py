from __future__ import annotations

import pytest

from xyce_py import MeasurementResult, OutputSpec, XyceProject, parse_measurement_records


pytestmark = pytest.mark.unit


def test_records_keep_file_order_repeats_and_reported_text():
    assert parse_measurement_records("* comment\nCOUNT = 1e-6\n\nCOUNT = FAILED\nMAX_OUT = 1.189859e-02\n") == (
        MeasurementResult("COUNT", "1e-6", 1e-6),
        MeasurementResult("COUNT", "FAILED", None),
        MeasurementResult("MAX_OUT", "1.189859e-02", 0.01189859),
    )


@pytest.mark.parametrize("text", ["MAX_OUT 1.0\n", "= 1.0\n", "MAX_OUT = \n"])
def test_malformed_lines_are_rejected(text):
    with pytest.raises(ValueError):
        parse_measurement_records(text)


def test_measurement_result_rejects_non_float_numeric_value():
    with pytest.raises(TypeError, match="value must be a float or None"):
        MeasurementResult("MAX_OUT", "1", 1)


def write_reports(reports):
    return "# title\n" + "".join(f"open({name!r}, 'w').write({text!r})\n" for name, text in reports.items())


def test_measurements_select_a_report_and_step_by_name(python_solver):
    result = XyceProject(write_reports({
        "circuit.cir.mt0": "PEAK = 1", "circuit.cir.mt1": "PEAK = 2", "circuit.cir_edge.mt0": "EDGE = 3\nEDGE = 4",
        "circuit.cir_half.mt0": "HALF = 5",
    }), [
        OutputSpec("measurements", "circuit.cir.mt", "measurements"),
        OutputSpec("edge", "circuit.cir_edge.mt", "measurements"),
        OutputSpec("half", "circuit.cir_half.mt", "measurements"),
    ]).run(xyce_path=python_solver)
    assert [result.measurements(step=i)["PEAK"].value for i in (0, 1)] == [1, 2]
    assert result.measurements("half")["HALF"].value == 5
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        result.measurements()
    with pytest.raises(ValueError, match="repeats"):
        result.measurements("edge")
    assert [record.value for record in result.outputs["edge"][0]] == [3, 4]
    with pytest.raises(KeyError):
        result.measurements(step=2)
