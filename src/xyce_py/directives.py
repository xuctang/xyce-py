from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from numbers import Real
import re
from typing import Literal, Union

from ._native import check_output_path
from ._spice import format_spice_value, owned_items
from ._spice import validate_spice_identifier as _validate_spice_identifier
from ._spice import validate_non_empty_string as _validate_non_empty_string

DirectiveValue = Union[str, int, float, Real]
OutputKind = Literal["csv", "text", "measurements"]

# Xyce writes the measurements of step i to circuit.cir.<suffix>i. FFT measurements join the transient report.
_REPORT_SUFFIXES = {"TRAN": "mt", "TR": "mt", "FFT": "mt", "AC": "ma", "NOISE": "ma", "DC": "ms"}


def _normalize_analysis(analysis: object) -> str:
    text = _validate_non_empty_string(analysis, "analysis").strip().upper()
    if text.startswith("."):
        raise ValueError("analysis must not include the leading '.'.")
    return _validate_spice_identifier(text, "analysis")


@dataclass(frozen=True)
class OutputSpec:
    """Declare a file that a run writes, relative to its directory.

    The kind decides what ``XyceProjectResult.outputs[name]`` holds: ``csv`` a numeric
    waveform table, ``text`` the text of the file, ``measurements`` the records of every
    step by step number. For measurements, ``path`` omits the step number, for example
    ``circuit.cir.mt`` for transient reports. A missing optional file leaves no entry.

    Several outputs may read one file. ``exclusive`` says that one statement writes the
    file alone, as a PrintDirective does. A run refuses two exclusive outputs when they
    are one file where it runs, and every output that is the netlist itself.
    """

    name: str
    path: str
    kind: OutputKind = "csv"
    required: bool = True
    exclusive: bool = False

    def __post_init__(self) -> None:
        _validate_non_empty_string(self.name, "name")
        check_output_path(_validate_non_empty_string(self.path, "path"))
        if self.kind not in ("csv", "text", "measurements"):
            raise ValueError("kind must be 'csv', 'text' or 'measurements'.")
        if not isinstance(self.required, bool) or not isinstance(self.exclusive, bool):
            raise TypeError("required and exclusive must be booleans.")


@dataclass(frozen=True)
class ParameterDirective:
    """A native parameter declaration in the surrounding scope."""

    name: str
    value: DirectiveValue

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _validate_spice_identifier(self.name, "name"))
        value = format_spice_value(self.value, "value")
        if value.splitlines() != [value]:
            raise ValueError("Parameter value must be a single line.")
        if "=" in value and any(_assignment_names(value)):
            raise ValueError("A parameter value cannot include another assignment.")
        object.__setattr__(self, "value", value)

    def to_spice(self) -> str:
        return f".PARAM {self.name}={self.value}"


def point_directives(parameters: Mapping[str, DirectiveValue]) -> tuple[ParameterDirective, ...]:
    if not isinstance(parameters, Mapping):
        raise TypeError("Each sweep point must be a parameter mapping.")
    point = tuple(ParameterDirective(name, value) for name, value in parameters.items())
    if len({item.name.upper() for item in point}) != len(point):
        raise ValueError(f"Duplicate sweep parameter name in {list(parameters)}.")
    return point


@dataclass(frozen=True)
class OptionsDirective:
    """The options of one Xyce package. Options that you do not set, such as GMIN, keep the default of Xyce."""

    package: str
    values: Mapping[str, DirectiveValue]

    def __post_init__(self) -> None:
        package = _validate_spice_identifier(self.package, "package").upper()
        if not isinstance(self.values, Mapping):
            raise TypeError("values must be a mapping of option names to values.")
        if not self.values:
            raise ValueError("values must be a non-empty mapping of option names to values.")
        normalized_values: dict[str, str] = {}
        for option_name, option_value in self.values.items():
            option_name = _validate_spice_identifier(option_name, "values key").upper()
            if option_name in normalized_values:
                raise ValueError(f"Duplicate option name: {option_name!r}.")
            value = format_spice_value(option_value, "values value")
            visible = _visible_text(value)
            if (value.splitlines() != [value] or ";" in visible
                    or any(_assignment_names(value)) or re.search(r"[\s,]", visible.strip())):
                raise ValueError("An option value must be a single value without assignments or comments.")
            normalized_values[option_name] = value
        object.__setattr__(self, "package", package)
        object.__setattr__(self, "values", normalized_values)

    def to_spice(self) -> str:
        options = " ".join(f"{key}={value}" for key, value in self.values.items())
        return f".OPTIONS {self.package} {options}"


@dataclass(frozen=True)
class PrintDirective:
    """Print variables to the numeric CSV file ``<name>.csv`` and declare it as the output ``name``.

    Precision is left to Xyce unless supplied.
    """

    analysis: str
    variables: Iterable[str]
    name: str = "waveforms"
    precision: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "analysis", _normalize_analysis(self.analysis))
        variables = owned_items(self.variables, "variables")
        if not variables:
            raise ValueError("variables must be a non-empty iterable of strings.")
        text = " ".join(_validate_non_empty_string(item, "variables item") for item in variables)
        if text.splitlines() != [text] or ";" in _visible_text(text) or any(_assignment_names(text)):
            raise ValueError("variables must not change managed PRINT controls or introduce comments.")
        object.__setattr__(self, "variables", variables)
        if re.search(r"[\s;'\"{},=()]", _validate_non_empty_string(self.name, "name")):
            raise ValueError("name must be a single Xyce filename token.")
        self.output_spec()
        if self.precision is not None:
            if isinstance(self.precision, bool) or not isinstance(self.precision, int):
                raise TypeError("precision must be an integer.")
            if self.precision <= 0:
                raise ValueError("precision must be positive.")

    def to_spice(self) -> str:
        precision = "" if self.precision is None else f" PRECISION={self.precision}"
        return (f".PRINT {self.analysis} FORMAT=CSV FILE={self.output_spec().path}{precision} "
                + " ".join(self.variables))

    def output_spec(self) -> OutputSpec:
        """Return the CSV output that this directive writes."""
        return OutputSpec(self.name, f"{self.name}.csv", exclusive=True)


@dataclass(frozen=True)
class MeasureDirective:
    """A measurement and the report that Xyce writes for its analysis.

    The analysis is TRAN, AC, DC, NOISE or FFT. All their measurements form the output
    ``measurements``. A continuous mode such as TRAN_CONT records every event in a report
    of its own, and the output has the lowercase name of the measurement. With PRINT=NONE or
    PRINT=STDOUT Xyce leaves the report empty. Use native text for such a measurement.
    """

    analysis: str
    name: str
    expression: str

    def __post_init__(self) -> None:
        analysis = _normalize_analysis(self.analysis)
        if analysis.removesuffix("_CONT") not in _REPORT_SUFFIXES:
            raise ValueError(f"analysis must be one of {', '.join(_REPORT_SUFFIXES)} or a _CONT mode. "
                             "For other measurements use native text and an OutputSpec.")
        object.__setattr__(self, "analysis", analysis)
        _validate_spice_identifier(self.name, "name")
        _validate_non_empty_string(self.expression, "expression")

    def to_spice(self) -> str:
        return f".MEASURE {self.analysis} {self.name} {self.expression}"

    def output_spec(self) -> OutputSpec:
        """Return the report that holds this measurement."""
        family = self.analysis.removesuffix("_CONT")
        suffix = _REPORT_SUFFIXES[family]
        if family == self.analysis:
            return OutputSpec("measurements", f"circuit.cir.{suffix}", "measurements")
        name = self.name.lower()
        return OutputSpec(name, f"circuit.cir_{name}.{suffix}", "measurements")


_ASSIGNMENT = re.compile(r"(?:^|[\s,])([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)")


def _assignment_names(text: str) -> Iterator[str]:
    for match in _ASSIGNMENT.finditer(_visible_text(text)):
        yield match.group(1).upper()


def _visible_text(text: str) -> str:
    # Preserve offsets while hiding punctuation owned by quoted or braced expressions.
    if any(c in text for c in "{'\""):
        chars = list(text)
        depth = 0
        quote = ""
        for index, char in enumerate(text):
            if quote:
                if char == quote:
                    quote = ""
            elif char in "'\"":
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif not depth:
                continue
            chars[index] = "_"
        text = "".join(chars)
    return text
