import cmath
import math

import pytest

from xyce_py import CircuitGraph, CurrentSource, Diode, MOSFET, Resistor, Subcircuit, VoltageSource

pytestmark = pytest.mark.xyce


@pytest.fixture
def graph(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("gnd", is_ground=True)
    return graph


def test_mosfet_size_sets_the_saturation_current(graph):
    graph.add_branch("d", "gnd", [VoltageSource("d", 5)])
    graph.add_branch("g", "gnd", [VoltageSource("g", 2)])
    graph.add_device(MOSFET("m", "NM", parameters={"W": "30u", "L": "2u"}), ["d", "g", "gnd", "gnd"])
    graph.add_directive(".MODEL NM NMOS (LEVEL=1 VTO=0.5 KP=1e-4)")
    current = graph.simulate_op(print_vars=["I(V_d)"], precision=12).waveforms.iloc[0, 0]
    assert current == pytest.approx(-1e-4 / 2 * (30 / 2) * (2 - 0.5) ** 2, rel=1e-5)


def test_subcircuit_parameters_replace_their_defaults(graph):
    graph.add_branch("in", "gnd", [VoltageSource("s", 10)])
    graph.add_directive(".SUBCKT DIV a b c PARAMS: TOP=1k BOTTOM=1k\nR1 a b {TOP}\nR2 b c {BOTTOM}\n.ENDS")
    graph.add_device(Subcircuit("given", "DIV", 3, parameters={"TOP": 3000}), ["in", "x", "gnd"])
    graph.add_device(Subcircuit("default", "DIV", 3), ["in", "y", "gnd"])
    nodes = graph.simulate_op(precision=12).solved_graph().nodes
    assert nodes["x"]["solved_voltage"] == pytest.approx(2.5)
    assert nodes["y"]["solved_voltage"] == pytest.approx(5)


def test_diode_area_shifts_the_junction_voltage(graph):
    for name, area in (("small", 1), ("large", 8)):
        graph.add_branch("gnd", name, [CurrentSource(name, 1e-3)])
        graph.add_branch(name, "gnd", [Diode(name, "DM", parameters={"AREA": area})])
    graph.add_directive(".MODEL DM D (IS=1e-14 N=1)")
    nodes = graph.simulate_op(precision=12).solved_graph().nodes
    shift = nodes["small"]["solved_voltage"] - nodes["large"]["solved_voltage"]
    thermal_voltage = 1.380649e-23 * 300.15 / 1.602176634e-19
    assert shift == pytest.approx(thermal_voltage * math.log(8), rel=1e-4)


def test_ac_signal_accepts_magnitude_and_phase(graph):
    graph.add_branch("gnd", "out", [CurrentSource("s", 0, ac="2m 30")])
    graph.add_branch("out", "gnd", [Resistor("r", 1000)])
    voltage = graph.simulate_ac("LIN", "1", "1", "1", precision=12).solved_graph().nodes["out"]["solved_voltage"]
    assert voltage == pytest.approx(2 * cmath.exp(1j * math.pi / 6))
