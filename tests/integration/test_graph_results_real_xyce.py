"""Every run of a compiled circuit gives its results by the node keys of the circuit."""
import math

import pytest

from xyce_py import CircuitGraph, OptionsDirective, ParameterDirective, PrintDirective, Resistor, VoltageSource

pytestmark = pytest.mark.xyce

OUT = ("plane", 3)


def divider(**source):
    graph = CircuitGraph()
    graph.add_node("g", is_ground=True)
    graph.add_directive(ParameterDirective("RTOP", 9000))
    graph.add_branch("in", "g", [VoltageSource("s", 10, **source)])
    graph.add_branch("in", OUT, [Resistor("top", "{RTOP}")])
    graph.add_branch(OUT, "g", [Resistor("bottom", 1000)])
    return graph


def test_sweep_of_a_compiled_circuit():
    project = divider().compile_body().to_project([".OP", lambda n: PrintDirective("DC", [f"V({n[OUT]})"])])
    assert project.run().node_voltages()[OUT] == pytest.approx(1)
    points = list(project.sweep([{"RTOP": 1000}, {"RTOP": 3000}]))
    assert [point.result.node_voltages()[OUT] for point in points] == pytest.approx([5, 2.5])
    assert list(points[0].result.translated_waveforms()) == [f"V({OUT})"]


def test_harmonic_balance_of_a_compiled_circuit():
    body = divider(transient="SIN(0 10 1e6)").compile_body()
    result = body.to_project([
        ".HB 1e6", OptionsDirective("HBINT", {"NUMFREQ": 3}),
        lambda n: PrintDirective("HB_FD", [f"V({n['in']})", f"V({n[OUT]})"], name="spectrum"),
    ]).run()
    table = result.outputs["spectrum"]
    row = table.index[table.FREQ == 1e6][0]
    # Half of a 10 V sine at +f, divided by ten.
    assert result.node_voltages(row=row, name="spectrum") == {"in": pytest.approx(-5j), OUT: pytest.approx(-0.5j)}
    assert f"Re(V({OUT}))" in result.translated_waveforms("spectrum")


def test_series_element_sees_the_current_of_its_branch():
    graph = divider()
    graph.add_branch("in", "g", [Resistor("a", 300), Resistor("b", 200)])
    result = graph.simulate(".OP", print_vars=["I(R_a)", "I(R_b)"])
    assert result.waveforms.iloc[0].tolist() == pytest.approx([10 / 500] * 2)
    assert math.isclose(graph.simulate(".OP").node_voltages()["in"], 10)
