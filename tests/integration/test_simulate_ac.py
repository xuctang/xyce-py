from __future__ import annotations

import math

import pytest

from xyce_py import Capacitor, CircuitGraph, Resistor, VoltageSource


pytestmark = pytest.mark.xyce


def test_simulate_ac_rc_low_pass_real_xyce():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 0.0, ac=1)])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Capacitor("c1", "1u")])

    result = circuit.simulate(".AC DEC 10 1 1e6")

    assert len(result.waveforms) > 1
    assert any(column.upper().startswith("FREQ") for column in result.waveforms.columns)
    translated = result.translated_waveforms()
    for row_index, row in translated.iterrows():
        expected = 1 / (1 + 1j * 2 * math.pi * row["FREQ"] * 1e-3)
        observed = complex(row["Re(V(vout))"], row["Im(V(vout))"])
        # Linear circuit, with an allowance for the CSV's decimal precision.
        assert observed == pytest.approx(expected, rel=1e-7, abs=0)
        assert result.solved_graph(row=int(row_index)).nodes["vout"]["solved_voltage"] == observed


def test_simulate_ac_returns_frequency_and_requested_voltage_columns():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 0.0, ac=1)])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Capacitor("c1", "1u")])

    result = circuit.simulate(".AC DEC 5 1 1e3", print_vars=["V(N_2)"])

    assert any(column.upper().startswith("FREQ") for column in result.waveforms.columns)
    assert any("N_2" in column.upper() for column in result.waveforms.columns)


def test_ac_cutoff_voltage_has_expected_real_and_imaginary_components():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 0, ac=1)])
    circuit.add_branch("vin", "vout", [Resistor("r", 1000)])
    circuit.add_branch("vout", "gnd", [Capacitor("c", 1e-6)])
    cutoff = str(1 / (2 * math.pi * 1e-3))
    result = circuit.simulate(f".AC LIN 1 {cutoff} {cutoff}")
    assert result.solved_graph().nodes["vout"]["solved_voltage"] == pytest.approx(0.5 - 0.5j)
