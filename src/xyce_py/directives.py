from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from numbers import Real
import re
from typing import Union

from ._validation import FrozenMapping, format_spice_value, owned_items
from ._validation import validate_non_empty_string as _validate_non_empty_string
from .outputs import OutputSpec, _PrintOutput, validate_relative_output_path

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
        value = format_spice_value(self.value, "value")
        if value.splitlines() != [value]:
            raise ValueError("Parameter value must be a single line.")
        if "=" in value and any(_assignment_names(value)):
            raise ValueError("A parameter value cannot include another assignment.")
        object.__setattr__(self, "value", value)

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
    precision: int | None
    name: str

    def __init__(
        self,
        analysis_type: str,
        variables: Iterable[str],
        *,
        file: str = "output.csv",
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
            f".PRINT {self.analysis_type} FORMAT=CSV "
            f"FILE={self.file}{precision} {' '.join(self.variables)}"
        )

    def output_spec(self) -> OutputSpec:
        """Return the required CSV output represented by this directive."""
        return _PrintOutput(self.name, self.file)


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


_ASSIGNMENT = re.compile(r"(?:^|[\s,])([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)")


def _without_comment(line: str) -> str:
    if ";" not in line:
        return line
    quote = ""
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == ";":
            return line[:index]
    return line


def _statements(lines: Iterable[str]) -> Iterator[str]:
    """Yield directive statements. Device lines break continuation scope."""
    parts: list[str] = []
    for line in lines:
        if not line or line[0] in "*;":
            continue
        if line[0].isspace():
            line = line.lstrip()
            if not line.startswith("+"):
                continue
        if line[0] == "+":
            if parts:
                parts.append(_without_comment(line[1:]))
            continue
        if parts:
            yield " ".join(parts)
            parts.clear()
        if line[0] == ".":
            parts.append(_without_comment(line))
    if parts:
        yield " ".join(parts)


def _top_level(lines: Iterable[str]) -> Iterator[tuple[str, str]]:
    depth = 0
    for statement in _statements(lines):
        key, *tail = statement.split(maxsplit=1)
        key = key.upper()
        if key == ".SUBCKT":
            depth += 1
        elif key == ".ENDS":
            depth = max(0, depth - 1)
        elif not depth:
            yield key, tail[0] if tail else ""
            if key == ".END":
                return


def has_top_level_end(content: str) -> bool:
    """Skip the native title, which is never a directive."""
    return any(key == ".END" for key, _ in _top_level(content.splitlines()[1:]))


def validate_directive_text(value: object) -> str:
    text = _validate_non_empty_string(value, "directive").strip("\r\n")
    if any(s.split(maxsplit=1)[0].upper() == ".END" for s in _statements(text.splitlines())):
        raise ValueError("directives must not include '.END'; to_project appends it.")
    return text


def _assignment_names(text: str) -> Iterator[str]:
    # Mask only expressions, so commas and comparisons inside them are opaque.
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
            chars[index] = " "
        text = "".join(chars)
    for match in _ASSIGNMENT.finditer(text):
        yield match.group(1).upper()


def _declarations(lines: Iterable[str], managed: set[tuple[str, str]], *, fragment: bool) -> set[str]:
    parameters: set[str] = set()
    seen: set[tuple[str, str]] = set()
    for key, text in _top_level(lines):
        if fragment and key == ".END":
            raise ValueError("Graph fragments must not include .END.")
        if key == ".PARAM":
            for name in _assignment_names(text):
                if name in parameters:
                    raise ValueError(f"Duplicate top-level parameter name: {name!r}.")
                parameters.add(name)
        elif managed and key in {".OPTION", ".OPTIONS"} and text:
            package, *tail = text.split(maxsplit=1)
            for name in _assignment_names(tail[0] if tail else ""):
                pair = package.upper(), name
                if pair in managed and pair in seen:
                    raise ValueError(f"Duplicate managed option: {pair[0]}.{name}.")
                seen.add(pair)
    return parameters


def existing_param_names(netlist_content: str) -> set[str]:
    return _declarations(netlist_content.splitlines()[1:], set(), fragment=False)


def validate_directive_blocks(
    blocks: Iterable[str], *, managed_options: Iterable[OptionsDirective] = ()
) -> None:
    managed = {(item.package, name) for item in managed_options for name in item.values}
    _declarations((line for block in blocks for line in block.splitlines()), managed, fragment=True)
