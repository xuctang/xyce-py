from __future__ import annotations

import pytest

from xyce_py import CircuitGraph, Resistor, VoltageSource


pytestmark = pytest.mark.xyce


def test_series_expansion_and_parallel_branches_match_nodal_equations(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("vin", "gnd", [VoltageSource("supply", 10)])
    graph.add_branch("vin", "a", [Resistor("series1", 1000), Resistor("series2", 2000)])
    graph.add_branch("a", "gnd", [Resistor("a_ground", 4000)])
    graph.add_branch("vin", "b", [Resistor("vin_b", 5000)])
    graph.add_branch("b", "gnd", [Resistor("b_ground", 6000)])
    graph.add_branch("a", "b", [Resistor("bridge", 7000)])
    graph.add_branch("a", "b", [Resistor("parallel_bridge", 8000)])
    row = graph.simulate_op().translated_waveforms().iloc[0]

    # Independently solve the two-node conductance system in siemens and amps.
    bridge = 1 / 7000 + 1 / 8000
    gaa, gbb = 1 / 3000 + 1 / 4000 + bridge, 1 / 5000 + 1 / 6000 + bridge
    ia, ib = 10 / 3000, 10 / 5000
    determinant = gaa * gbb - bridge**2
    expected_a = (ia * gbb + bridge * ib) / determinant
    expected_b = (ib * gaa + bridge * ia) / determinant
    va, vb = row["V(a)"], row["V(b)"]
    # Absolute budgets: 0.1 uV for voltage and 0.1 nA for KCL after CSV rounding.
    assert va == pytest.approx(expected_a, rel=0, abs=1e-7)
    assert vb == pytest.approx(expected_b, rel=0, abs=1e-7)
    assert gaa * va - bridge * vb - ia == pytest.approx(0, abs=1e-10)
    assert gbb * vb - bridge * va - ib == pytest.approx(0, abs=1e-10)
