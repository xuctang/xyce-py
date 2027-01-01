import pytest
import xyce_py

pytestmark = pytest.mark.unit


def test_top_level_interface():
    expected = set("""NetlistBody
    MeasureDirective OptionsDirective ParameterDirective PrintDirective
    XyceProcessResult XyceRunError run_xyce find_xyce_executable
    CircuitGraph CircuitTopologyError
    MeasurementResult parse_measurement_records
    XyceProject XyceProjectResult
    OutputSpec read_csv_output
    SweepRunResult
    BJT MOSFET BehavioralSource Capacitor CircuitElement CurrentSource Diode Inductor NTerminalDevice RawNTerminalDevice RawTwoTerminalElement Resistor SolveResult Subcircuit VoltageSource""".split())
    assert set(xyce_py.__all__) == expected
    assert all(getattr(xyce_py, name) is not None for name in expected)
