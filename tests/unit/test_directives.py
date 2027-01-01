from __future__ import annotations
from collections.abc import Mapping
import pytest
from xyce_py import MeasureDirective, OptionsDirective, ParameterDirective, PrintDirective
from xyce_py import CircuitGraph, XyceProject, XyceParameterSweep
from xyce_py import Resistor, VoltageSource
pytestmark = pytest.mark.unit


@pytest.mark.parametrize("file", ["output.csv ", "out.csv;memo", "out file.csv", 'out".csv', "out{a}.csv", "out.csv,other"])
def test_print_file_must_be_one_lossless_native_token(file):
    with pytest.raises(ValueError, match="token"):
        PrintDirective("DC", ["V(1)"], file=file)


@pytest.mark.parametrize("variables", [
    ["FILTER=10", "V(1)"], ["delimiter = TAB"], ["INDEX", "=", "1"],
    ["FILE=safe"], ["V(1)", "FORMAT", "=RAW"], ["PRECISION", "=1"], ["V(1)\n.FILE other"],
])
def test_print_variables_cannot_reassign_managed_controls(variables):
    with pytest.raises(ValueError):
        PrintDirective("DC", variables)


def test_managed_tokens_preserve_expression_punctuation():
    for expression in ("{IF(V(a)==0, V(a), V(b));0}", "'a=1'", "{a=1}"):
        assert expression in PrintDirective("TRAN", [expression]).to_spice()
    for value in ("{IF(1,2,3)}", "'1 ; 2'"):
        assert OptionsDirective("DEVICE", {"GMIN": value}).to_spice().endswith(f"GMIN={value}")


@pytest.mark.parametrize("value", ["1 ; comment", "1\n+ OTHER=2", "1 OTHER=2", "1,OTHER=2", "1 2", "{1} {2}", "'1' 2"])
def test_option_value_cannot_change_following_settings(value):
    with pytest.raises(ValueError):
        OptionsDirective("DEVICE", {"GMIN": value, "OTHER": 12})


@pytest.mark.parametrize("directive", [PrintDirective, MeasureDirective])
def test_analysis_type_is_one_normalized_marker(directive):
    args = (["V(1)"],) if directive is PrintDirective else ("peak", "MAX V(1)")
    assert directive(" tran_cont ", *args).analysis_type == "TRAN_CONT"
    with pytest.raises(ValueError):
        directive("TRAN FILE=other", *args)


def test_parameter_directive_emits_exact_param_line_for_numeric_and_string_values():
    assert ParameterDirective('RLOAD', 1000).to_spice() == '.PARAM RLOAD=1000'
    assert ParameterDirective('tau_1', '1u').to_spice() == '.PARAM tau_1=1u'

@pytest.mark.parametrize('bad_name', ['', ' ', '1bad', 'bad-name', 'bad.name', None, 3])
def test_parameter_directive_rejects_invalid_names(bad_name):
    with pytest.raises((TypeError, ValueError)):
        ParameterDirective(bad_name, 1)

@pytest.mark.parametrize('bad_value', ['', ' ', None, True, object()])
def test_parameter_directive_rejects_invalid_values(bad_value):
    with pytest.raises((TypeError, ValueError)):
        ParameterDirective('RLOAD', bad_value)

def test_options_directive_emits_exact_options_line_for_package_scoped_values():
    directive = OptionsDirective('NONLIN', {'RELTOL': 0.0001, 'ABSTOL': '1e-12'})
    assert directive.to_spice() == '.OPTIONS NONLIN RELTOL=0.0001 ABSTOL=1e-12'

@pytest.mark.parametrize('bad_package', ['', ' ', '1bad', 'bad-name', None, 3])
def test_options_directive_rejects_invalid_packages(bad_package):
    with pytest.raises((TypeError, ValueError)):
        OptionsDirective(bad_package, {'RELTOL': 0.0001})

@pytest.mark.parametrize('bad_values', [{}, [], {'': 1}, {'RELTOL': ''}, {'RELTOL': True}])
def test_options_directive_rejects_invalid_value_mappings(bad_values):
    with pytest.raises((TypeError, ValueError)):
        OptionsDirective('NONLIN', bad_values)

def test_options_directive_rejects_duplicate_names_from_mapping_items():

    class DuplicateOptionMapping(Mapping):

        def __getitem__(self, key):
            return 1

        def __iter__(self):
            return iter(['RELTOL'])

        def __len__(self):
            return 2

        def items(self):
            return iter([('RELTOL', 1), ('RELTOL', 2)])
    with pytest.raises(ValueError, match='Duplicate option name'):
        OptionsDirective('NONLIN', DuplicateOptionMapping())

def test_print_directive_emits_csv_file_print_line():
    directive = PrintDirective('dc', ['V(1)', 'I(V1)'], file='nested/output.csv')
    assert directive.to_spice() == '.PRINT DC FORMAT=CSV FILE=nested/output.csv V(1) I(V1)'

@pytest.mark.parametrize('analysis_type', ['', ' ', '.DC', None, 3])
def test_print_directive_rejects_invalid_analysis_types(analysis_type):
    with pytest.raises((TypeError, ValueError)):
        PrintDirective(analysis_type, ['V(1)'])

@pytest.mark.parametrize('variables', [[], (), 'V(1)', ['V(1)', ''], ['V(1)', 3]])
def test_print_directive_rejects_invalid_variables(variables):
    with pytest.raises((TypeError, ValueError)):
        PrintDirective('DC', variables)

@pytest.mark.parametrize('bad_file', ['', ' ', '.', '../output.csv', '/tmp/output.csv', 'C:/tmp/output.csv', '\\tmp\\output.csv', 'a\\..\\b.csv'])
def test_print_directive_rejects_invalid_output_file_paths(bad_file):
    with pytest.raises(ValueError):
        PrintDirective('DC', ['V(1)'], file=bad_file)

def test_measure_directive_preserves_expression_text():
    directive = MeasureDirective('tran', 'rise_time', 'TRIG V(out) VAL=0.1 RISE=1 TARG V(out) VAL=0.9 RISE=1')
    assert directive.to_spice() == '.MEASURE TRAN rise_time TRIG V(out) VAL=0.1 RISE=1 TARG V(out) VAL=0.9 RISE=1'

@pytest.mark.parametrize('bad_expression', ['', ' ', None, 3])
def test_measure_directive_rejects_invalid_expression(bad_expression):
    with pytest.raises((TypeError, ValueError)):
        MeasureDirective('TRAN', 'rise_time', bad_expression)

def test_circuit_graph_add_parameter_appends_param_directive_before_compiled_elements():
    circuit = CircuitGraph(xyce_path='Xyce')
    circuit.add_node('gnd', is_ground=True)
    circuit.add_parameter('RLOAD', '1k')
    circuit.add_branch('vin', 'gnd', [VoltageSource('src', 5.0)])
    circuit.add_branch('vin', 'gnd', [Resistor('load', '{RLOAD}')])
    netlist = '\n'.join(circuit.compile_body().lines)
    assert '.PARAM RLOAD=1k' in netlist
    assert netlist.index('.PARAM RLOAD=1k') < netlist.index('V_src')

def test_circuit_graph_add_parameter_uses_parameter_directive_contract():
    circuit = CircuitGraph(xyce_path='Xyce')
    with pytest.raises(ValueError, match='name must be a SPICE identifier'):
        circuit.add_parameter('bad-name', '1k')


@pytest.mark.parametrize("assignment", [
    "A=1,B=2", "A=1, B=2", "A=1\n+ B=2", "A={IF(1,2,3)},B=2",
    "A='1;2',B=2", "A=1,\n+ B=2 ; note",
])
def test_sweep_checks_top_level_assignments_before_launch(assignment):
    project = XyceProject("scan", f"* t\n.PARAM {assignment}\n.END")
    with pytest.raises(ValueError, match="top-level"):
        next(XyceParameterSweep(project, [{"b": 8}]).iter_runs(xyce_path="missing-solver"))


def test_sweep_requires_a_separate_title_before_inserting_parameters():
    project = XyceProject("title", "* title only")
    with pytest.raises(ValueError, match="title"):
        next(XyceParameterSweep(project, [{"R": 1}]).iter_runs())


def test_fragment_cannot_terminate_composition_early():
    graph = CircuitGraph()
    graph.add_node("g", True)
    graph.add_branch("v", "g", [VoltageSource("s", 1)])
    with pytest.raises(ValueError, match="END"):
        graph.compile_project("bad", [".OP", ".END; hidden", ".INVALID"])


def test_settings_do_not_silently_override_managed_option():
    graph = CircuitGraph(solver_params={"DEVICE": {"GMIN": 1e-12}})
    graph.add_node("g", True)
    graph.add_branch("v", "g", [VoltageSource("s", 1)])
    with pytest.raises(ValueError, match="(?i)gmin"):
        graph.compile_project("bad", [".OP", ".OPTIONS device\n+ gmin=1e-3"])


def test_sweep_parameter_cannot_introduce_a_second_statement():
    with pytest.raises(ValueError):
        ParameterDirective("B", "2\n.END")


def test_composed_parameter_subclass_cannot_end_the_deck():
    class InvalidParameter(ParameterDirective):
        def to_spice(self):
            return ".PARAM x=1\n.END; short circuit"

    graph = CircuitGraph()
    graph.add_node("g", True)
    graph.add_directive(InvalidParameter("x", 1))
    with pytest.raises(ValueError, match="END"):
        graph.compile_project("bad", [".OP"])


def test_continuation_after_element_cannot_extend_a_parameter():
    graph = CircuitGraph()
    graph.add_node("g", True)
    graph.add_branch("v", "g", [Resistor("load", 1000)])
    graph.add_parameter("TEMP", 1)
    project = graph.compile_project("r", ["+ TEMP=25", ".OP"])
    assert "R_load N_1 0 1000\n+ TEMP=25" in project.netlist_content


@pytest.mark.parametrize("value", ["1,B=3", "1 b = 3", "{IF(X==1,2,3)},b=4"])
def test_managed_parameter_cannot_add_another_binding(value):
    with pytest.raises(ValueError, match="assignment"):
        ParameterDirective("a", value)
    assert ParameterDirective("a", "{IF(X==1,2,3)}").value == "{IF(X==1,2,3)}"
