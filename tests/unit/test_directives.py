from __future__ import annotations
from collections.abc import Mapping
import pytest
from xyce_py import MeasureDirective, OptionsDirective, OutputSpec, ParameterDirective, PrintDirective
pytestmark = pytest.mark.unit


@pytest.mark.parametrize("name", ["out ", "out;memo", "out file", 'out"', "out{a}", "out,other"])
def test_print_name_must_be_one_native_filename_token(name):
    with pytest.raises(ValueError, match="token"):
        PrintDirective("DC", ["V(1)"], name=name)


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
def test_analysis_is_one_normalized_marker(directive):
    args = (["V(1)"],) if directive is PrintDirective else ("peak", "MAX V(1)")
    assert directive(" tran_cont ", *args).analysis == "TRAN_CONT"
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
    directive = PrintDirective('dc', ['V(1)', 'I(V1)'], name='nested/output', precision=17)
    assert directive.to_spice() == '.PRINT DC FORMAT=CSV FILE=nested/output.csv PRECISION=17 V(1) I(V1)'
    assert directive.output_spec() == OutputSpec('nested/output', 'nested/output.csv')

@pytest.mark.parametrize('analysis', ['', ' ', '.DC', None, 3])
def test_print_directive_rejects_invalid_analysis(analysis):
    with pytest.raises((TypeError, ValueError)):
        PrintDirective(analysis, ['V(1)'])

@pytest.mark.parametrize('variables', [[], (), 'V(1)', ['V(1)', ''], ['V(1)', 3]])
def test_print_directive_rejects_invalid_variables(variables):
    with pytest.raises((TypeError, ValueError)):
        PrintDirective('DC', variables)

@pytest.mark.parametrize('bad_name', ['', ' ', '../output', '/tmp/output'])
def test_print_directive_rejects_names_outside_the_run_directory(bad_name):
    with pytest.raises(ValueError):
        PrintDirective('DC', ['V(1)'], name=bad_name)

@pytest.mark.parametrize("analysis,name,path", [
    ("TRAN", "measurements", "circuit.cir.mt"), ("FFT", "measurements", "circuit.cir.mt"),
    ("ac", "measurements", "circuit.cir.ma"), ("NOISE", "measurements", "circuit.cir.ma"),
    ("DC", "measurements", "circuit.cir.ms"), ("TRAN_CONT", "edge", "circuit.cir_edge.mt"),
    ("NOISE_CONT", "edge", "circuit.cir_edge.ma"),
])
def test_measure_directive_declares_its_report(analysis, name, path):
    assert MeasureDirective(analysis, "Edge", "MAX V(1)").output_spec() == OutputSpec(name, path, "measurements")

def test_measure_directive_names_the_way_for_unknown_analyses():
    with pytest.raises(ValueError, match="OutputSpec"):
        MeasureDirective("HB", "peak", "MAX V(1)")

def test_measure_directive_preserves_expression_text():
    directive = MeasureDirective('tran', 'rise_time', 'TRIG V(out) VAL=0.1 RISE=1 TARG V(out) VAL=0.9 RISE=1')
    assert directive.to_spice() == '.MEASURE TRAN rise_time TRIG V(out) VAL=0.1 RISE=1 TARG V(out) VAL=0.9 RISE=1'

@pytest.mark.parametrize('bad_expression', ['', ' ', None, 3])
def test_measure_directive_rejects_invalid_expression(bad_expression):
    with pytest.raises((TypeError, ValueError)):
        MeasureDirective('TRAN', 'rise_time', bad_expression)

def test_sweep_parameter_cannot_introduce_a_second_statement():
    with pytest.raises(ValueError):
        ParameterDirective("B", "2\n.END")


@pytest.mark.parametrize("value", ["1,B=3", "1 b = 3", "{IF(X==1,2,3)},b=4"])
def test_managed_parameter_cannot_add_another_binding(value):
    with pytest.raises(ValueError, match="assignment"):
        ParameterDirective("a", value)
    assert ParameterDirective("a", "{IF(X==1,2,3)}").value == "{IF(X==1,2,3)}"
