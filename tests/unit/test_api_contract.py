import pytest
import xyce_py

pytestmark = pytest.mark.unit


def test_top_level_interface():
    expected = set("""NetlistBody
    MeasureDirective OptionsDirective ParameterDirective PrintDirective
    XyceProcessResult XyceRunError run_xyce find_xyce_executable
    CircuitGraph CircuitTopologyError
    MeasurementResult parse_measurements parse_measurement_records
    XyceProject XyceProjectResult
    OutputArtifact OutputSpec read_csv_output
    SweepRunResult XyceParameterSweep XyceParameterSweepResult
    BJT MOSFET BehavioralSource Capacitor CircuitElement CurrentSource Diode Inductor NTerminalDevice RawNTerminalDevice RawTwoTerminalElement Resistor SolveResult Subcircuit VoltageSource""".split())
    assert set(xyce_py.__all__) == expected
    assert all(getattr(xyce_py, name) is not None for name in expected)


def test_old_simulation_signatures_are_rejected():
    graph = xyce_py.CircuitGraph()
    with pytest.raises(TypeError):
        graph.simulate("OP", ".OP")
    with pytest.raises(TypeError):
        graph.simulate_op(inplace=True)
