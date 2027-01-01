from __future__ import annotations

from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from xyce_py import (
    BJT, BehavioralSource, Capacitor, CircuitElement, CurrentSource, Diode, Inductor, MOSFET, NTerminalDevice,
    OptionsDirective, ParameterDirective, RawNTerminalDevice, RawTwoTerminalElement, Resistor, Subcircuit,
    VoltageSource,
)


@pytest.mark.parametrize(("element", "expected"), [
    (Resistor("r1", 1), "R_r1 NP NN 1"),
    (Resistor("r1", " 10u "), "R_r1 NP NN  10u "),
    (Capacitor("c1", -2.5), "C_c1 NP NN -2.5"),
    (Capacitor("c1", "1u", parameters={"IC": 0}), "C_c1 NP NN 1u IC=0"),
    (Inductor("l1", 1e-20), "L_l1 NP NN 1e-20"),
    (VoltageSource("v1", -4), "V_v1 NP NN DC -4"),
    (VoltageSource("v1", 0, ac=1, transient="SIN(0 1 1k)"), "V_v1 NP NN DC 0 AC 1 SIN(0 1 1k)"),
    (CurrentSource("i1", 0.125, ac="1 90"), "I_i1 NP NN DC 0.125 AC 1 90"),
    (Diode("d1", "DMOD"), "D_d1 NP NN DMOD"),
    (Diode("d1", "DMOD", parameters={"AREA": 2}), "D_d1 NP NN DMOD AREA=2"),
    (BehavioralSource("b1", "IF(V(c) > 1, SIN(V(o)), {GAIN})", "V"), "B_b1 NP NN V={IF(V(c) > 1, SIN(V(o)), {GAIN})}"),
])
def test_branch_elements_emit_exact_lines(element, expected):
    assert element.to_spice("NP", "NN") == expected


@pytest.mark.parametrize(("device", "nodes", "expected"), [
    (BJT("q1", "QMOD"), ("c", "b", "e"), "Q_q1 c b e QMOD"),
    (MOSFET("m1", "NMOS", parameters={"W": "10u", "L": 1e-6}), ["d", "g", "s", "b"], "M_m1 d g s b NMOS W=10u L=1e-06"),
    (Subcircuit("u1", "AMP", 3), ["in", "out", "vdd"], "X_u1 in out vdd AMP"),
    (Subcircuit("u1", "AMP", 1, parameters={"R": "{RL*2}", "C": "1n"}), ["in"], "X_u1 in AMP PARAMS: R={RL*2} C=1n"),
])
def test_devices_emit_terminals_in_order(device, nodes, expected):
    assert device.to_spice(nodes) == expected


@pytest.mark.parametrize("element", [
    Resistor("r1", 1), VoltageSource("v1", 1), Diode("d1", "DMOD"), BehavioralSource("b1", "V(in)", "I"),
    RawTwoTerminalElement("raw", "R_$name $node_pos $node_neg 1k"),
])
@pytest.mark.parametrize("bad_node", [None, 1, True, "", " \t "])
def test_branch_elements_reject_invalid_node_names(element, bad_node):
    for nodes in ((bad_node, "0"), ("n1", bad_node)):
        with pytest.raises((TypeError, ValueError), match="node"):
            element.to_spice(*nodes)


@pytest.mark.parametrize(("device", "count"), [
    (BJT("q1", "QMOD"), 3), (MOSFET("m1", "NMOS"), 4), (Subcircuit("u1", "AMP", 2), 2),
    (RawNTerminalDevice("raw", "MODEL", 2, "X_$name $n0 $n1 $model_name"), 2),
])
def test_devices_reject_a_wrong_number_of_nodes_and_invalid_names(device, count):
    nodes = [f"n{index}" for index in range(count)]
    device.to_spice(iter(nodes))
    for bad in (nodes[1:], [*nodes, "extra"], ["", *nodes[1:]], [3, *nodes[1:]], "abcd"[:count]):
        with pytest.raises((TypeError, ValueError), match="node"):
            device.to_spice(bad)


def test_subclasses_may_use_their_nodes_in_any_way():
    class Darlington(BJT):
        def to_spice(self, mapped_nodes):
            collector, base, emitter = mapped_nodes
            return f"X_{self.name} {base} {collector} {emitter} PAIR"

    class Shunt(Resistor):
        def to_spice(self, node_pos, node_neg):
            return super().to_spice(node_pos.lower(), {"0": "gnd"}[node_neg])

    assert Darlington("q", "QMOD").to_spice(["c", "b", "e"]) == "X_q b c e PAIR"
    assert Shunt("r", 1).to_spice("N", "0") == "R_r n gnd 1"


@pytest.mark.parametrize(("parameters", "error"), [
    ({"1W": 1}, ValueError), ({"W L": 1}, ValueError), ({"W": ""}, ValueError), ({"W": None}, TypeError), ({1: 1}, TypeError),
])
def test_instance_parameters_are_checked_when_the_element_is_made(parameters, error):
    for make in (lambda p: Resistor("r", 1, parameters=p), lambda p: Diode("d", "D", parameters=p),
                 lambda p: MOSFET("m", "M", parameters=p), lambda p: Subcircuit("x", "S", 1, parameters=p)):
        with pytest.raises(error):
            make(parameters)


@pytest.mark.parametrize("source", [VoltageSource, CurrentSource])
@pytest.mark.parametrize(("arguments", "error"), [
    ({"transient": ""}, ValueError), ({"transient": 3}, TypeError), ({"ac": True}, TypeError), ({"ac": " "}, ValueError),
])
def test_sources_reject_invalid_signals(source, arguments, error):
    with pytest.raises(error):
        source("s", 1, **arguments)


@pytest.mark.parametrize(("terminals", "error"), [(True, TypeError), ("2", TypeError), (0, ValueError)])
def test_raw_device_terminal_count_contract(terminals, error):
    with pytest.raises(error):
        RawNTerminalDevice("raw", "MODEL", terminals, "X_$name $n0 $model_name")


def test_behavioral_source_supports_parentheses_braces_and_nested_functions():
    source = BehavioralSource('b1', 'LIMIT(V(in), 0, 5) + IF(V(ctrl) > 1, SIN(V(out)), {GAIN})', 'V')
    assert source.to_spice('out', '0') == 'B_b1 out 0 V={LIMIT(V(in), 0, 5) + IF(V(ctrl) > 1, SIN(V(out)), {GAIN})}'


def test_raw_two_terminal_element_substitutes_name_and_spice_nodes():
    element = RawTwoTerminalElement('load', 'R_$name $node_pos $node_neg {RLOAD}')
    assert element.to_spice('N_1', '0') == 'R_load N_1 0 {RLOAD}'


def test_raw_n_terminal_device_substitutes_model_and_ordered_spice_nodes():
    device = RawNTerminalDevice('xamp', 'AMP_MODEL', terminals=3, template='X_$name $n0 $n1 $n2 $model_name')
    assert device.expected_terminals == 3
    assert device.to_spice(['IN', 'OUT', '0']) == 'X_xamp IN OUT 0 AMP_MODEL'


@pytest.mark.parametrize('missing_terminal', ['$n10', '$$n1', '$${n1}'])
def test_raw_device_requires_exact_unescaped_terminal_placeholder(missing_terminal):
    terminals = [f'$n{index}' for index in range(11)]
    terminals[1] = missing_terminal
    with pytest.raises(ValueError, match='placeholders: \\$n1$'):
        RawNTerminalDevice('sum', 'SUM', 11, 'X_$name ' + ' '.join(terminals) + ' $model_name')


@pytest.mark.parametrize('placeholder', ['$$node_pos', '$${node_pos}'])
def test_raw_two_terminal_requires_unescaped_placeholders(placeholder):
    with pytest.raises(ValueError, match='placeholders: \\$node_pos$'):
        RawTwoTerminalElement('r', f'R_$name {placeholder} $node_neg 1k')


def test_raw_device_distinguishes_multi_digit_terminals_and_preserves_escapes():
    template = 'X_${name} ' + ' '.join((f'${{n{index}}}' for index in range(11))) + ' $model_name ; $$n1'
    device = RawNTerminalDevice('sum', 'SUM', 11, template)
    nodes = [f'input_{index}' for index in range(11)]
    assert device.to_spice(nodes) == 'X_sum ' + ' '.join(nodes) + ' SUM ; $n1'


@pytest.mark.parametrize('factory', [lambda: RawTwoTerminalElement('bad', 'R_$name $node_pos 0 1k'), lambda: RawTwoTerminalElement('bad', 'R_$name $node_pos $missing 1k'), lambda: RawNTerminalDevice('bad', 'MODEL', terminals=2, template='X_$name $n0 MODEL'), lambda: RawNTerminalDevice('bad', 'MODEL', terminals=2, template='X_$name $n0 $n1 $missing')])
def test_raw_template_models_reject_invalid_templates(factory):
    with pytest.raises(ValueError):
        factory()


def test_abstract_base_classes_cannot_be_instantiated():
    with pytest.raises(TypeError):
        CircuitElement('x1')
    with pytest.raises(TypeError):
        NTerminalDevice('x1', 'MODEL')


@pytest.mark.parametrize('model_cls', [Resistor, Capacitor, Inductor])
@pytest.mark.parametrize('bad_value, error', [
    (None, TypeError), (True, TypeError), (False, TypeError), ('', ValueError), (' \n ', ValueError),
])
def test_passive_models_reject_invalid_value_like_inputs(model_cls, bad_value, error):
    with pytest.raises(error):
        model_cls('x1', bad_value)


@pytest.mark.parametrize('bad_model_name, error', [
    (None, TypeError), ('', ValueError), (' \t ', ValueError),
])
def test_device_model_names_must_be_non_empty_strings(bad_model_name, error):
    with pytest.raises(error):
        BJT('q1', bad_model_name)
    with pytest.raises(error):
        MOSFET('m1', bad_model_name)
    with pytest.raises(error):
        Diode('d1', bad_model_name)


@pytest.mark.parametrize('bad_terminals, error', [
    (None, TypeError), (True, TypeError), (False, TypeError), (0, ValueError), (-1, ValueError), (1.5, TypeError), ('2', TypeError),
])
def test_subcircuit_terminal_count_contract(bad_terminals, error):
    with pytest.raises(error):
        Subcircuit('u1', 'AMP', bad_terminals)


@pytest.mark.parametrize('source_type, error', [
    ('', ValueError), ('v', ValueError), ('i', ValueError), ('P', ValueError), ('VI', ValueError), (1, TypeError),
])
def test_behavioral_source_accepts_only_exact_voltage_or_current_source_type(source_type, error):
    with pytest.raises(error):
        BehavioralSource('b1', 'V(in)', source_type)


@pytest.mark.parametrize("value, token", [
    (2**60 + 1, "1152921504606846977"),
    (np.float64(2.5), "2.5"),
    (np.float16(1.1), "1.099609375"),
    (np.float32(1.2), "1.2000000476837158"),
    (np.uint64(2**64 - 1), "18446744073709551615"),
    (10**350 + 1, str(10**350 + 1)),
    (Fraction(1, 3), "0.3333333333333333"),
    (Fraction(2**60 + 1), "1152921504606846977"),
    ("{VDD}", "{VDD}"),
])
def test_same_scalar_has_one_spice_representation(value, token):
    for model in (VoltageSource, CurrentSource, Capacitor, Inductor, Resistor):
        assert model("x", value).to_spice("n", "0").endswith(f" {token}")
    assert ParameterDirective("ref", value).to_spice() == f".PARAM ref={token}"
    assert OptionsDirective("DEVICE", {"GMIN": value}).to_spice() == f".OPTIONS DEVICE GMIN={token}"


@pytest.mark.parametrize("value", [np.timedelta64(10, "ns"), np.timedelta64(10, "us"), pd.Timedelta("10ns"), pd.Timestamp("2020-01-01")])
def test_time_scalars_cannot_be_implicitly_emitted_as_numbers(value):
    for model in (VoltageSource, CurrentSource, Resistor):
        with pytest.raises(TypeError):
            model("x", value)
    with pytest.raises(TypeError):
        ParameterDirective("ref", value)
    with pytest.raises(TypeError):
        OptionsDirective("DEVICE", {"GMIN": value})


@pytest.mark.parametrize("value, error", [
    (True, TypeError), (np.bool_(False), TypeError), (float("nan"), ValueError),
    (np.float32("-inf"), ValueError), (float("inf"), ValueError),
    (Fraction(1, 10**400), ValueError),
])
def test_invalid_numeric_input_cannot_escape_through_an_edited_model(value, error):
    for model, field in ((VoltageSource, "dc_value"), (CurrentSource, "dc_value"), (Resistor, "value")):
        with pytest.raises(error):
            model("x", value)
        edited = model("x", 1)
        setattr(edited, field, value)
        with pytest.raises(error):
            edited.to_spice("n", "0")
    with pytest.raises(error):
        ParameterDirective("ref", value)
