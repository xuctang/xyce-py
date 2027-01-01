from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from numbers import Real
import string
from typing import ClassVar, Union

from ._spice import format_assignments, format_spice_value, owned_items, validate_non_empty_string


ValueLike = Union[str, int, float, Real]
NodeRenderer = Callable[[Mapping[Hashable, str]], str]


def _instance_parameters(parameters: Mapping[str, ValueLike] | None, prefix: str = " ") -> str:
    return prefix + format_assignments(parameters, "parameters") if parameters else ""


def _node_names(nodes: Iterable[str], count: int) -> tuple[str, ...]:
    names = owned_items(nodes, "nodes")
    if len(names) != count:
        raise ValueError(f"nodes must contain exactly {count} node names.")
    return tuple(validate_non_empty_string(name, "node name") for name in names)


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
class _NativeElement(CircuitElement):
    """An element whose line is its letter and name, its nodes, and its arguments."""
    _letter: ClassVar[str]

    def __post_init__(self) -> None:
        super().__post_init__()
        self._arguments()

    @abstractmethod
    def _arguments(self) -> str:
        """Return the checked text that follows the nodes."""

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        nodes = " ".join(_node_names((node_pos, node_neg), 2))
        return f"{self._letter}_{self.name} {nodes} {self._arguments()}"


@dataclass
class _Passive(_NativeElement):
    value: ValueLike
    parameters: Mapping[str, ValueLike] | None = field(default=None, kw_only=True)

    def _arguments(self) -> str:
        return format_spice_value(self.value, "value") + _instance_parameters(self.parameters)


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
class _IndependentSource(_NativeElement):
    dc_value: ValueLike
    ac: ValueLike | None = field(default=None, kw_only=True)
    transient: str | None = field(default=None, kw_only=True)

    def _arguments(self) -> str:
        text = f"DC {format_spice_value(self.dc_value, 'dc_value')}"
        if self.ac is not None:
            text += f" AC {format_spice_value(self.ac, 'ac')}"
        if self.transient is not None:
            text += f" {validate_non_empty_string(self.transient, 'transient')}"
        return text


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
class Diode(_NativeElement):
    """Diode referring to a named model, with optional instance parameters."""
    _letter = "D"
    model_name: str
    parameters: Mapping[str, ValueLike] | None = field(default=None, kw_only=True)

    def _arguments(self) -> str:
        return validate_non_empty_string(self.model_name, "model_name") + _instance_parameters(self.parameters)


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
        nodes = " ".join(_node_names((node_pos, node_neg), 2))
        return f"B_{self.name} {nodes} {self.source_type}={{{self.equation}}}"


@dataclass
class RawTwoTerminalElement(CircuitElement):
    """Native template for a branch element."""
    template: str

    def __post_init__(self) -> None:
        super().__post_init__()
        _validate_template(self.template, ("node_pos", "node_neg"), {"name"})

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _node_names((node_pos, node_neg), 2)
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
        self._arguments()

    @property
    def _instance_name(self) -> str:
        return f"{self._letter}_{self.name}"

    def _arguments(self) -> str:
        return self.model_name + _instance_parameters(self.parameters, self._parameter_prefix)

    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        nodes = " ".join(_node_names(mapped_nodes, self.expected_terminals))
        return f"{self._instance_name} {nodes} {self._arguments()}"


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
        nodes = _node_names(mapped_nodes, self.expected_terminals)
        return string.Template(self.template).substitute(
            {f"n{index}": node for index, node in enumerate(nodes)},
            name=self.name, model_name=self.model_name,
        )
