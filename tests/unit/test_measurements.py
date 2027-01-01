from __future__ import annotations

import pytest

from xyce_py import MeasurementResult, OutputSpec, XyceProject, XyceRunError, parse_measurement_records


def test_records_keep_file_order_repeats_and_reported_text():
    assert parse_measurement_records("* comment\nCOUNT = 1e-6\n\nCOUNT = FAILED\nMAX_OUT = 1.189859e-02\n") == (
        MeasurementResult("COUNT", "1e-6", 1e-6),
        MeasurementResult("COUNT", "FAILED", None),
        MeasurementResult("MAX_OUT", "1.189859e-02", 0.01189859),
    )


FOURIER = """F:  No. Harmonics: 3, THD: 1.697691e-06, Gridsize: 200, Interpolation Type: Cubic Spline
  Harmonic       Frequency       Magnitude           Phase       Norm. Mag     Norm. Phase
         0    0.000000e+00    2.264840e-09    0.000000e+00    0.000000e+00    0.000000e+00
         1    1.000000e+03    5.000000e-01    8.593508e-07    1.000000e+00    0.000000e+00
         2    2.000000e+03    8.488456e-09    8.974540e+01             nan    8.974540e+01
"""


def test_a_fourier_measurement_is_its_whole_table_or_failed():
    fourier, failed, peak = parse_measurement_records(FOURIER + "LATE: FAILED\nPEAK = 1\n")
    assert fourier == MeasurementResult("F", FOURIER[4:].rstrip("\n"), None)
    assert (failed.name, failed.value_text, failed.value) == ("LATE", "FAILED", None)
    assert peak.value == 1


@pytest.mark.parametrize("text", [
    "MAX_OUT 1.0\n", "= 1.0\n", "MAX_OUT = \n", "MAX_OUT = 1.0e-", "MAX_OUT = FAIL", "MAX_OUT = 1 2\n",
    "F: No", "F:  No. Harmonics: 3, THD: 1",
    *("".join(FOURIER.splitlines(True)[:count]) + end for count in range(1, 5) for end in ("", "PEAK = 1\n")),
    FOURIER[:FOURIER.rindex("nan")], FOURIER.replace("         1 ", "         2 "),
])
def test_incomplete_entries_are_rejected(text):
    with pytest.raises(ValueError):
        parse_measurement_records(text)


@pytest.mark.parametrize(("report", "required", "complete"), [
    ("PEAK = 1.000000e-01\n", True, True), ("PEAK = FAILED\n", True, True), (FOURIER, True, True),
    ("PEAK = 1.000000e-0", True, False), ("PEAK = 1.000000e-0", False, False), (FOURIER[:-2], True, False),
    ("", True, False), ("* title\n", True, False),
    # A measurement with PRINT=NONE leaves an empty report.
    ("", False, True),
])
def test_only_complete_reports_are_accepted(python_solver, report, required, complete):
    project = XyceProject(write_reports({"circuit.cir.mt0": report}),
                          [OutputSpec("measurements", "circuit.cir.mt", "measurements", required)])
    if complete:
        assert len(project.run(xyce_path=python_solver).measurements()) == bool(report)
    else:
        with pytest.raises(XyceRunError) as caught:
            project.run(xyce_path=python_solver)
        assert isinstance(caught.value.cause, ValueError)


def write_reports(reports):
    return "# title\n" + "".join(f"open({name!r}, 'w').write({text!r})\n" for name, text in reports.items())


def test_measurements_select_a_report_and_step_by_name(python_solver):
    result = XyceProject(write_reports({
        "circuit.cir.mt0": "PEAK = 1\n", "circuit.cir.mt1": "PEAK = 2\n", "circuit.cir_edge.mt0": "EDGE = 3\nEDGE = 4\n",
        "circuit.cir_half.mt0": "HALF = 5\n",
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
