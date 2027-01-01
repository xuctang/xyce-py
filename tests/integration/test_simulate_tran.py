from __future__ import annotations

import math

import pytest

from xyce_py import Capacitor, CircuitGraph, Inductor, Resistor, VoltageSource


pytestmark = pytest.mark.xyce


def test_simulate_tran_rc_charge_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(
        xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path),
        solver_params={"TIMEINT": {"RELTOL": "1e-7", "ABSTOL": "1e-10"}},
    )
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 0.0, transient="PULSE(0 1 0 1u 1u 10m 20m)")])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Capacitor("c1", "1u")])

    translated = circuit.simulate_transient("1u", "5m").translated_waveforms()

    assert "TIME" in translated.columns
    assert "V(vout)" in translated.columns
    # Finite 1 us source ramp, followed by constant input; tau = R*C = 1 ms.
    # The 10 uV error budget covers numerical integration and printed precision.
    tau, rise = 1e-3, 1e-6
    assert translated["TIME"].iloc[-1] == pytest.approx(5e-3)
    for _, row in translated.iterrows():
        time = row["TIME"]
        if time <= rise:
            expected = (time + tau * math.expm1(-time / tau)) / rise
        else:
            expected = 1 + (tau / rise) * math.expm1(-rise / tau) * math.exp(-(time - rise) / tau)
        assert row["V(vout)"] == pytest.approx(expected, rel=0, abs=1e-5)


def test_simulate_tran_rl_step_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 0.0, transient="PULSE(0 1 0 1u 1u 10u 20u)")])
    circuit.add_branch("vin", "vout", [Inductor("l1", "1m")])
    circuit.add_branch("vout", "gnd", [Resistor("r1", 100)])

    translated = circuit.simulate_transient("1u", "20u").translated_waveforms()

    assert "V(vout)" in translated.columns
    assert translated["V(vout)"].iloc[-1] > translated["V(vout)"].iloc[0]


def test_simulate_tran_pulse_source_with_start_offset_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 0.0, transient="PULSE(0 1 5u 1u 1u 10u 25u)")])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Capacitor("c1", "1n")])

    translated = circuit.simulate_transient("1u", "25u").translated_waveforms()

    assert translated["V(vout)"].iloc[0] == pytest.approx(0.0, abs=1e-3)
    before = translated.loc[translated.TIME < 5e-6, "V(vout)"]
    during = translated.loc[translated.TIME.between(12e-6, 16e-6), "V(vout)"]
    assert not before.empty and before.abs().max() < 1e-3
    assert not during.empty and during.min() > 0.99
    assert translated["V(vout)"].iloc[-1] < 1e-3


def test_simulate_tran_collects_measurement_output_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch(
        "vin",
        "gnd",
        [VoltageSource("pulse", 0.0, transient="PULSE(0 1 0 1n 1n 5n 10n)")],
    )
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Capacitor("c1", "1n")])
    circuit.add_measurement("TRAN", "max_out", lambda n: f"MAX V({n['vout']})")

    result = circuit.simulate_transient(
        "1n",
        "20n",
        keep_run_dir=True,
    )
    measurements = result.measurements()

    assert "MAX_OUT" in measurements
    assert measurements["MAX_OUT"].value is not None
    assert measurements["MAX_OUT"].value == pytest.approx(result.waveforms["V(N_2)"].max(), rel=1e-5)
