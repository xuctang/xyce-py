from __future__ import annotations

import pytest

from xyce_py import OutputSpec, XyceProject

from xyce_py.graph import CircuitGraph
from xyce_py.models import (
    CurrentSource,
    Diode,
    RawTwoTerminalElement,
    Resistor,
    VoltageSource,
)


pytestmark = pytest.mark.xyce


def test_simulate_op_voltage_divider_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Resistor("r2", 1000)])

    result = circuit.simulate_op()
    translated = result.translated_waveforms()

    assert len(result.waveforms) == 1
    assert translated.iloc[0]["V(vin)"] == pytest.approx(10.0, abs=1e-4)
    assert translated.iloc[0]["V(vout)"] == pytest.approx(5.0, abs=1e-2)


def test_simulate_op_three_node_resistor_network_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 12.0)])
    circuit.add_branch("vin", "n1", [Resistor("r1", 1000)])
    circuit.add_branch("n1", "n2", [Resistor("r2", 1000)])
    circuit.add_branch("n2", "gnd", [Resistor("r3", 1000)])

    translated = circuit.simulate_op().translated_waveforms()

    assert translated.iloc[0]["V(vin)"] == pytest.approx(12.0, abs=1e-4)
    assert translated.iloc[0]["V(n1)"] == pytest.approx(8.0, abs=1e-2)
    assert translated.iloc[0]["V(n2)"] == pytest.approx(4.0, abs=1e-2)


def test_simulate_op_current_source_bias_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("gnd", "nout", [CurrentSource("bias", 0.002)])
    circuit.add_branch("nout", "gnd", [Resistor("load", 1000)])

    translated = circuit.simulate_op().translated_waveforms()

    assert translated.iloc[0]["V(nout)"] == pytest.approx(2.0, abs=1e-2)


def test_simulate_op_diode_bias_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_directive(".MODEL DFAST D(IS=1e-9)")
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 5.0)])
    circuit.add_branch("vin", "anode", [Resistor("r1", 1000)])
    circuit.add_branch("anode", "gnd", [Diode("d1", "DFAST")])

    translated = circuit.simulate_op().translated_waveforms()
    diode_node_voltage = translated.iloc[0]["V(anode)"]

    assert translated.iloc[0]["V(vin)"] == pytest.approx(5.0, abs=1e-4)
    assert 0.0 < diode_node_voltage < 5.0


def test_simulate_op_parameterized_resistor_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_parameter("RLOAD", "1000")
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch("vin", "vout", [Resistor("r1", "{RLOAD}")])
    circuit.add_branch("vout", "gnd", [Resistor("r2", "{RLOAD}")])

    translated = circuit.simulate_op().translated_waveforms()

    assert translated.iloc[0]["V(vout)"] == pytest.approx(5.0, abs=1e-2)


def test_simulate_op_raw_two_terminal_template_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_parameter("RLOAD", "1000")
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch(
        "vin",
        "vout",
        [RawTwoTerminalElement("r1", "R_$name $node_pos $node_neg {RLOAD}")],
    )
    circuit.add_branch(
        "vout",
        "gnd",
        [RawTwoTerminalElement("r2", "R_$name $node_pos $node_neg {RLOAD}")],
    )

    result = circuit.simulate_op()

    assert "R_r1 N_1 N_2 {RLOAD}" in result.netlist
    assert result.translated_waveforms().iloc[0]["V(vout)"] == pytest.approx(5.0, abs=1e-2)


def test_simulate_op_solver_params_are_emitted_and_accepted_by_real_xyce(tmp_path, xyce_path_or_skip):
    circuit = CircuitGraph(
        xyce_path=xyce_path_or_skip,
        base_out_dir=str(tmp_path),
        solver_params={"NONLIN": {"RELTOL": "1e-4"}},
    )
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Resistor("r2", 1000)])

    result = circuit.simulate_op()

    assert ".OPTIONS NONLIN RELTOL=1e-4" in result.netlist
    assert "GMIN" not in result.netlist
    assert result.translated_waveforms().iloc[0]["V(vout)"] == pytest.approx(5.0, abs=1e-2)


@pytest.mark.parametrize("gmin", [None, "1e-8", "0"])
def test_reverse_diode_matches_raw_xyce_with_identical_solver_options(tmp_path, xyce_path_or_skip, gmin):
    options = {} if gmin is None else {"DEVICE": {"GMIN": gmin}}
    graph = CircuitGraph(
        xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path), solver_params=options,
    )
    graph.add_node("gnd", is_ground=True)
    graph.add_directive(".MODEL DMOD D(IS=1e-14)")
    graph.add_branch("bias", "gnd", [VoltageSource("bias", -1)])
    graph.add_branch("bias", "gnd", [Diode("d", "DMOD")])
    result = graph.simulate_op(print_vars=["I(V_bias)"])
    option_line = "" if gmin is None else f".OPTIONS DEVICE GMIN={gmin}\n"
    raw = XyceProject(
        "diode",
        "* raw diode\n.MODEL DMOD D(IS=1e-14)\n" + option_line
        + "V_bias bias 0 DC -1\nD_d bias 0 DMOD\n.OP\n"
        ".PRINT DC FORMAT=CSV FILE=raw.csv I(V_bias)\n.END\n",
        (OutputSpec.csv("current", "raw.csv"),),
    ).run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)

    # Same circuit and settings; relative allowance covers CSV decimal precision.
    assert result.waveforms.iloc[0]["I(V_BIAS)"] == pytest.approx(
        raw.output("current").frame.iloc[0]["I(V_BIAS)"], rel=1e-7, abs=0,
    )
    assert result.netlist.count("GMIN=") == (0 if gmin is None else 1)
