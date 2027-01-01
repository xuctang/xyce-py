"""Output noise of an RC low pass against the thermal noise formula."""
import math

import pytest

from xyce_py import Capacitor, CircuitGraph, OutputSpec, Resistor, VoltageSource, XyceProject

pytestmark = pytest.mark.xyce

BOLTZMANN, KELVIN = 1.380649e-23, 300.15


def test_noise_of_rc_low_pass_matches_theory_and_a_deck_written_by_hand():
    graph = CircuitGraph()
    graph.add_node("g", is_ground=True)
    graph.add_branch("in", "g", [VoltageSource("s", 0, ac=1)])
    graph.add_branch("in", "out", [Resistor("r", 1000)])
    graph.add_branch("out", "g", [Capacitor("c", "1u")])
    command = ".NOISE V({}) V_s DEC 2 1 1k"
    result = graph.simulate(command.format("N_2"), precision=12)
    frame = result.translated_waveforms()
    gain = 1 / (1 + 1j * 2 * math.pi * frame.FREQ.to_numpy() * 1e-3)
    # Xyce's Boltzmann constant has fewer digits than the exact one.
    assert frame.ONOISE.to_numpy() == pytest.approx(4 * BOLTZMANN * KELVIN * 1000 * abs(gain) ** 2, rel=1e-4, abs=0)
    assert frame.INOISE.to_numpy() == pytest.approx(4 * BOLTZMANN * KELVIN * 1000, rel=1e-4, abs=0)
    assert frame["Re(V(out))"].to_numpy() == pytest.approx(gain.real)

    by_hand = XyceProject("* by hand\nV_s a 0 DC 0 AC 1\nR_r a b 1000\nC_c b 0 1u\n" + command.format("b")
                          + "\n.PRINT NOISE FORMAT=CSV FILE=n.csv PRECISION=12 V(a) V(b) ONOISE INOISE\n.END\n",
                          [OutputSpec("noise", "n.csv")]).run().outputs["noise"]
    assert by_hand.to_numpy().tolist() == result.waveforms.to_numpy().tolist()
