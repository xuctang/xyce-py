from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from numbers import Real
import re
from typing import Union

from ._validation import FrozenMapping, format_spice_value, owned_items
from ._validation import validate_non_empty_string as _validate_non_empty_string
from .outputs import OutputSpec, validate_relative_output_path

DirectiveValue = Union[str, int, float, Real]
_SPICE_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_spice_identifier(value: object, field_name: str) -> str:
    value = _validate_non_empty_string(value, field_name)
    if not _SPICE_IDENTIFIER_PATTERN.fullmatch(value):
        raise ValueError(f"{field_name} must be a SPICE identifier.")
    return value


def _normalize_analysis_type(analysis_type: object) -> str:
    analysis_type = _validate_non_empty_string(analysis_type, "analysis_type").upper()
    if analysis_type.startswith("."):
        raise ValueError("analysis_type must not include the leading '.'.")
    return analysis_type


@dataclass(frozen=True)
class ParameterDirective:
    """A native top-level parameter declaration."""

    name: str
    value: DirectiveValue

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _validate_spice_identifier(self.name, "name"))
        object.__setattr__(self, "value", format_spice_value(self.value, "value"))

    def to_spice(self) -> str:
        return f".PARAM {self.name}={self.value}"


@dataclass(frozen=True)
class OptionsDirective:
    """An immutable, case-insensitive Xyce option package."""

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
            normalized_values[option_name] = format_spice_value(option_value, "values value")
        object.__setattr__(self, "package", package)
        object.__setattr__(self, "values", FrozenMapping(normalized_values))

    def to_spice(self) -> str:
        options = " ".join(f"{key}={value}" for key, value in self.values.items())
        return f".OPTIONS {self.package} {options}"


@dataclass(frozen=True, init=False)
class PrintDirective:
    """Print CSV variables and declare the same file for project collection.

    Precision is left to Xyce unless explicitly supplied.
    """

    analysis_type: str
    variables: tuple[str, ...]
    file: str
    output_format: str
    precision: int | None
    name: str

    def __init__(
        self,
        analysis_type: str,
        variables: Iterable[str],
        *,
        file: str = "output.csv",
        output_format: str = "CSV",
        precision: int | None = None,
        name: str = "waveforms",
    ) -> None:
        variables = owned_items(variables, "variables")
        if not variables:
            raise ValueError("variables must be a non-empty iterable of strings.")
        object.__setattr__(self, "analysis_type", _normalize_analysis_type(analysis_type))
        object.__setattr__(self, "variables", tuple(
            _validate_non_empty_string(item, "variables item") for item in variables
        ))
        object.__setattr__(self, "file", validate_relative_output_path(file, "file"))
        output_format = _validate_non_empty_string(output_format, "output_format").upper()
        if output_format != "CSV":
            raise ValueError("output_format must be exactly 'CSV'.")
        object.__setattr__(self, "output_format", output_format)
        if precision is not None:
            if isinstance(precision, bool) or not isinstance(precision, int):
                raise TypeError("precision must be an integer.")
            if precision <= 0:
                raise ValueError("precision must be positive.")
        object.__setattr__(self, "precision", precision)
        object.__setattr__(self, "name", _validate_non_empty_string(name, "name"))

    def to_spice(self) -> str:
        precision = "" if self.precision is None else f" PRECISION={self.precision}"
        return (
            f".PRINT {self.analysis_type} FORMAT={self.output_format} "
            f"FILE={self.file}{precision} {' '.join(self.variables)}"
        )

    def output_spec(self) -> OutputSpec:
        """Return the required CSV output represented by this directive."""
        return OutputSpec.csv(self.name, self.file)


@dataclass(frozen=True)
class MeasureDirective:
    """A native measurement expression, without graph-name substitution."""

    analysis_type: str
    name: str
    expression: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "analysis_type", _normalize_analysis_type(self.analysis_type))
        object.__setattr__(self, "name", _validate_spice_identifier(self.name, "name"))
        object.__setattr__(self, "expression", _validate_non_empty_string(self.expression, "expression"))

    def to_spice(self) -> str:
        return f".MEASURE {self.analysis_type} {self.name} {self.expression}"


_PARAM_ASSIGNMENT_PATTERN = re.compile(r"(?<!\S)([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)")


def _netlist_statements(netlist_content: str) -> Iterator[str]:
    """Join native continuation lines, skipping the title and Xyce comments."""
    statement = ""
    for line in netlist_content.splitlines()[1:]:
        line = line.split(";", 1)[0]
        stripped = line.strip()
        if not stripped or stripped.startswith("*"):
            continue
        if stripped.startswith("+"):
            statement += " " + stripped[1:]
            continue
        # Xyce treats leading whitespace as a comment except on continuations.
        if line[0].isspace():
            continue
        if statement:
            yield statement
        statement = stripped
    if statement:
        yield statement


def _parameter_assignment_text(statement: str) -> str:
    """Hide expressions so comparison operators cannot look like assignments."""
    characters: list[str] = []
    brace_depth = 0
    quote: str | None = None
    for character in statement:
        if quote is not None:
            if character == quote:
                quote = None
            characters.append(" ")
        elif character in {"'", '"'}:
            quote = character
            characters.append(" ")
        elif character == "{":
            brace_depth += 1
            characters.append(" ")
        elif character == "}":
            brace_depth -= 1
            characters.append(" ")
        else:
            characters.append(" " if brace_depth else character)
    return "".join(characters)


def existing_param_names(netlist_content: str) -> set[str]:
    existing_names: set[str] = set()
    subcircuit_depth = 0
    for statement in _netlist_statements(netlist_content):
        first_token = statement.split(maxsplit=1)[0].upper()
        if first_token == ".SUBCKT":
            subcircuit_depth += 1
        elif first_token == ".ENDS":
            subcircuit_depth -= 1
        elif first_token == ".END" and subcircuit_depth == 0:
            break
        elif first_token == ".PARAM" and subcircuit_depth == 0:
            assignments = _parameter_assignment_text(statement)
            for name in _PARAM_ASSIGNMENT_PATTERN.findall(assignments):
                key = name.upper()
                if key in existing_names:
                    raise ValueError(f"Duplicate top-level parameter name: {name!r}.")
                existing_names.add(key)
    return existing_names
