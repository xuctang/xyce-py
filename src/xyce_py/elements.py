from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from numbers import Real
import string
from typing import ClassVar, Union

from ._spice import format_assignments, format_spice_value, validate_non_empty_string


ValueLike = Union[str, int, float, Real]
NodeRenderer = Callable[[Mapping[Hashable, str]], str]


def _instance_parameters(parameters: Mapping[str, ValueLike] | None, prefix: str = " ") -> str:
    return prefix + format_assignments(parameters, "parameters") if parameters else ""


def _validate_terminals(terminals: object) -> None:
    if isinstance(terminals, bool) or not isinstance(terminals, int):
        raise TypeError("terminals must be an integer.")
    if terminals <= 0:
        raise ValueError("terminals must be a positive integer.")


def _validate_template(template: object, terminals: Iterable[str], names: set[str]) -> str:
    text = validate_non_empty_string(template, "template")
    parsed = string.Template(text)
    found = set(parsed.get_identifiers())
    missing = [f"${terminal}" for terminal in terminals if terminal not in found]
    if missing:
        raise ValueError(f"template must contain placeholders: {', '.join(missing)}")
    unknown = found.difference(names, terminals)
    if unknown or not parsed.is_valid():
        raise ValueError(f"template contains an invalid or unknown placeholder: {sorted(unknown)}")
    return text


@dataclass
class CircuitElement(ABC):
    """Base for a two-terminal branch element."""
    name: str

    def __post_init__(self) -> None:
        validate_non_empty_string(self.name, "name")

    @abstractmethod
    def to_spice(self, node_pos: str, node_neg: str) -> str:
        """Return the native element line for the mapped nodes."""


@dataclass
class NTerminalDevice(ABC):
    """Base for a device with ordered terminals."""
    name: str
    model_name: str

    def __post_init__(self) -> None:
        validate_non_empty_string(self.name, "name")
        validate_non_empty_string(self.model_name, "model_name")

    @property
    @abstractmethod
    def expected_terminals(self) -> int:
        """Return the number of terminals that CircuitGraph.add_device requires."""

    @property
    def _instance_name(self) -> str | None:
        return None

    @abstractmethod
    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        """Return the native device line for the mapped nodes in terminal order."""


@dataclass
class _Passive(CircuitElement):
    _letter: ClassVar[str]
    value: ValueLike
    parameters: Mapping[str, ValueLike] | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.to_spice("", "")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        value = format_spice_value(self.value, "value")
        return f"{self._letter}_{self.name} {node_pos} {node_neg} {value}{_instance_parameters(self.parameters)}"


@dataclass
class Resistor(_Passive):
    """Resistance in ohms or a native expression, with optional instance parameters."""
    _letter = "R"


@dataclass
class Capacitor(_Passive):
    """Capacitance in farads or a native expression, with instance parameters such as IC."""
    _letter = "C"


@dataclass
class Inductor(_Passive):
    """Inductance in henries or a native expression, with instance parameters such as IC."""
    _letter = "L"


@dataclass
class _IndependentSource(CircuitElement):
    _letter: ClassVar[str]
    dc_value: ValueLike
    ac: ValueLike | None = field(default=None, kw_only=True)
    transient: str | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.to_spice("", "")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        line = f"{self._letter}_{self.name} {node_pos} {node_neg} DC {format_spice_value(self.dc_value, 'dc_value')}"
        if self.ac is not None:
            line += f" AC {format_spice_value(self.ac, 'ac')}"
        if self.transient is not None:
            line += f" {validate_non_empty_string(self.transient, 'transient')}"
        return line


@dataclass
class VoltageSource(_IndependentSource):
    """Independent voltage source.

    ``ac`` is the small-signal magnitude, or native text such as "1 90" with a phase in
    degrees. ``transient`` is a native waveform such as "SIN(0 1 1k)".
    """
    _letter = "V"


@dataclass
class CurrentSource(_IndependentSource):
    """Independent current source with the same arguments as VoltageSource."""
    _letter = "I"


@dataclass
class Diode(CircuitElement):
    """Diode referring to a named model, with optional instance parameters."""
    model_name: str
    parameters: Mapping[str, ValueLike] | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        super().__post_init__()
        validate_non_empty_string(self.model_name, "model_name")
        self.to_spice("", "")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        return f"D_{self.name} {node_pos} {node_neg} {self.model_name}{_instance_parameters(self.parameters)}"


@dataclass
class BehavioralSource(CircuitElement):
    """Current or voltage expression, optionally rendered from mapped nodes."""
    equation: str | NodeRenderer
    source_type: str

    def __post_init__(self) -> None:
        super().__post_init__()
        if not callable(self.equation):
            validate_non_empty_string(self.equation, "equation")
        if validate_non_empty_string(self.source_type, "source_type") not in {"V", "I"}:
            raise ValueError("source_type must be exactly 'V' or 'I'.")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        if callable(self.equation):
            raise TypeError("A graph equation renderer must be compiled through CircuitGraph.")
        return f"B_{self.name} {node_pos} {node_neg} {self.source_type}={{{self.equation}}}"


@dataclass
class RawTwoTerminalElement(CircuitElement):
    """Native template for a branch element."""
    template: str

    def __post_init__(self) -> None:
        super().__post_init__()
        _validate_template(self.template, ("node_pos", "node_neg"), {"name"})

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        return string.Template(self.template).substitute(
            name=self.name, node_pos=node_pos, node_neg=node_neg,
        )


@dataclass
class _ModelDevice(NTerminalDevice):
    _letter: ClassVar[str]
    _parameter_prefix: ClassVar[str] = " "
    parameters: Mapping[str, ValueLike] | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.to_spice(())

    @property
    def _instance_name(self) -> str:
        return f"{self._letter}_{self.name}"

    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        parameters = _instance_parameters(self.parameters, self._parameter_prefix)
        return f"{self._instance_name} {' '.join(mapped_nodes)} {self.model_name}{parameters}"


@dataclass
class BJT(_ModelDevice):
    """Bipolar transistor with collector, base and emitter terminals."""
    _letter = "Q"

    @property
    def expected_terminals(self) -> int:
        return 3


@dataclass
class MOSFET(_ModelDevice):
    """MOS transistor with ordered drain, gate, source and bulk.

    Give its size as instance parameters, such as ``parameters={"W": "10u", "L": "1u"}``.
    """
    _letter = "M"

    @property
    def expected_terminals(self) -> int:
        return 4


@dataclass
class Subcircuit(_ModelDevice):
    """Instance of a named subcircuit, with optional values for its parameters."""
    _letter = "X"
    _parameter_prefix = " PARAMS: "
    terminals: int

    def __post_init__(self) -> None:
        super().__post_init__()
        _validate_terminals(self.terminals)

    @property
    def expected_terminals(self) -> int:
        return self.terminals


@dataclass
class RawNTerminalDevice(NTerminalDevice):
    """Native template with ordered device terminals."""
    terminals: int
    template: str

    def __post_init__(self) -> None:
        super().__post_init__()
        _validate_terminals(self.terminals)
        _validate_template(
            self.template, [f"n{index}" for index in range(self.terminals)], {"name", "model_name"},
        )

    @property
    def expected_terminals(self) -> int:
        return self.terminals

    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        return string.Template(self.template).substitute(
            {f"n{index}": node for index, node in enumerate(mapped_nodes)},
            name=self.name, model_name=self.model_name,
        )
