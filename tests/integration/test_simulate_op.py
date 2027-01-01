from __future__ import annotations

import pytest

from xyce_py import OutputSpec, XyceProject

from xyce_py import (
    CircuitGraph,
    CurrentSource,
    Diode,
    OptionsDirective,
    ParameterDirective,
    RawTwoTerminalElement,
    Resistor,
    VoltageSource,
)


pytestmark = pytest.mark.xyce


def test_simulate_op_three_node_resistor_network_real_xyce():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 12.0)])
    circuit.add_branch("vin", "n1", [Resistor("r1", 1000)])
    circuit.add_branch("n1", "n2", [Resistor("r2", 1000)])
    circuit.add_branch("n2", "gnd", [Resistor("r3", 1000)])

    translated = circuit.simulate(".OP").translated_waveforms()

    assert translated.iloc[0]["V(vin)"] == pytest.approx(12.0, abs=1e-4)
    assert translated.iloc[0]["V(n1)"] == pytest.approx(8.0, abs=1e-2)
    assert translated.iloc[0]["V(n2)"] == pytest.approx(4.0, abs=1e-2)


def test_simulate_op_current_source_bias_real_xyce():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("gnd", "nout", [CurrentSource("bias", 0.002)])
    circuit.add_branch("nout", "gnd", [Resistor("load", 1000)])

    translated = circuit.simulate(".OP").translated_waveforms()

    assert translated.iloc[0]["V(nout)"] == pytest.approx(2.0, abs=1e-2)


def test_simulate_op_diode_bias_real_xyce():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_directive(".MODEL DFAST D(IS=1e-9)")
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 5.0)])
    circuit.add_branch("vin", "anode", [Resistor("r1", 1000)])
    circuit.add_branch("anode", "gnd", [Diode("d1", "DFAST")])

    translated = circuit.simulate(".OP").translated_waveforms()
    diode_node_voltage = translated.iloc[0]["V(anode)"]

    assert translated.iloc[0]["V(vin)"] == pytest.approx(5.0, abs=1e-4)
    assert 0.0 < diode_node_voltage < 5.0


def test_simulate_op_parameterized_resistor_real_xyce():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_directive(ParameterDirective("RLOAD", "1000"))
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch("vin", "vout", [Resistor("r1", "{RLOAD}")])
    circuit.add_branch("vout", "gnd", [Resistor("r2", "{RLOAD}")])

    translated = circuit.simulate(".OP").translated_waveforms()

    assert translated.iloc[0]["V(vout)"] == pytest.approx(5.0, abs=1e-2)


def test_simulate_op_raw_two_terminal_template_real_xyce():
    circuit = CircuitGraph()
    circuit.add_node("gnd", is_ground=True)
    circuit.add_directive(ParameterDirective("RLOAD", "1000"))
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

    result = circuit.simulate(".OP")

    assert "R_r1 N_1 N_2 {RLOAD}" in result.project.netlist
    assert result.translated_waveforms().iloc[0]["V(vout)"] == pytest.approx(5.0, abs=1e-2)


def test_simulate_op_solver_options_are_emitted_and_accepted_by_real_xyce():
    circuit = CircuitGraph()
    circuit.add_directive(OptionsDirective("NONLIN", {"RELTOL": "1e-4"}))
    circuit.add_node("gnd", is_ground=True)
    circuit.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
    circuit.add_branch("vin", "vout", [Resistor("r1", 1000)])
    circuit.add_branch("vout", "gnd", [Resistor("r2", 1000)])

    result = circuit.simulate(".OP")

    assert ".OPTIONS NONLIN RELTOL=1e-4" in result.project.netlist
    assert "GMIN" not in result.project.netlist
    translated = result.translated_waveforms()
    assert len(result.waveforms) == 1
    assert translated.iloc[0]["V(vin)"] == pytest.approx(10.0, abs=1e-4)
    assert translated.iloc[0]["V(vout)"] == pytest.approx(5.0, abs=1e-2)


@pytest.mark.parametrize("gmin", [None, "1e-8", "0"])
def test_reverse_diode_matches_raw_xyce_with_identical_solver_options(gmin):
    graph = CircuitGraph()
    if gmin is not None:
        graph.add_directive(OptionsDirective("DEVICE", {"GMIN": gmin}))
    graph.add_node("gnd", is_ground=True)
    graph.add_directive(".MODEL DMOD D(IS=1e-14)")
    graph.add_branch("bias", "gnd", [VoltageSource("bias", -1)])
    graph.add_branch("bias", "gnd", [Diode("d", "DMOD")])
    result = graph.simulate(".OP", print_vars=["I(V_bias)"])
    option_line = "" if gmin is None else f".OPTIONS DEVICE GMIN={gmin}\n"
    raw = XyceProject(
        "* raw diode\n.MODEL DMOD D(IS=1e-14)\n" + option_line
        + "V_bias bias 0 DC -1\nD_d bias 0 DMOD\n.OP\n"
        ".PRINT DC FORMAT=CSV FILE=raw.csv I(V_bias)\n.END\n",
        (OutputSpec("current", "raw.csv"),),
    ).run()

    # Same circuit and settings; relative allowance covers CSV decimal precision.
    assert result.waveforms.iloc[0]["I(V_BIAS)"] == pytest.approx(
        raw.outputs["current"].iloc[0]["I(V_BIAS)"], rel=1e-7, abs=0,
    )
    assert result.project.netlist.count("GMIN=") == (0 if gmin is None else 1)
