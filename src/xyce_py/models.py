from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Mapping
from copy import deepcopy
from numbers import Real
from pathlib import Path
from dataclasses import dataclass
import string
from typing import TYPE_CHECKING, Optional, Union

import networkx as nx
import pandas as pd

from ._validation import FrozenMapping, format_spice_value, owned_items
from ._validation import validate_non_empty_string as _validate_non_empty_string
from .measurements import MeasurementResult
from .outputs import OutputArtifact, native_waveform_columns
from ._solutions import node_voltage_updates_from_waveforms, translated_column_name

if TYPE_CHECKING:
    from .netlists import XyceProjectResult


ValueLike = Union[str, int, float, Real]
NodeRenderer = Callable[[Mapping[Hashable, str]], str]


def _copy_graph(graph: nx.MultiDiGraph) -> nx.MultiDiGraph:
    # Node keys are identities, while all associated data belongs to the snapshot.
    memo = {id(node): node for node in graph}
    # Renderers can own non-copyable resources. Compilation resolves them on the copy.
    for _, _, data in graph.edges(data=True):
        for element in data.get("elements", ()):
            if isinstance(element, BehavioralSource) and callable(element.equation):
                memo[id(element.equation)] = element.equation
    return deepcopy(graph, memo)


def _validate_spice_nodes(node_pos: object, node_neg: object) -> tuple[str, str]:
    return (
        _validate_non_empty_string(node_pos, "node_pos"),
        _validate_non_empty_string(node_neg, "node_neg"),
    )


def _validate_raw_template(
    template: object,
    required_placeholders: list[str],
    substitutions: Mapping[str, str],
) -> str:
    template = _validate_non_empty_string(template, "template")
    placeholders = {
        match.group("named") or match.group("braced")
        for match in string.Template.pattern.finditer(template)
    }
    missing_placeholders = [
        placeholder
        for placeholder in required_placeholders
        if placeholder not in placeholders
    ]
    if missing_placeholders:
        raise ValueError(
            "template must contain placeholders: "
            + ", ".join(f"${placeholder}" for placeholder in missing_placeholders)
        )
    try:
        string.Template(template).substitute(substitutions)
    except (KeyError, ValueError) as exc:
        raise ValueError(f"template contains an invalid or unknown placeholder: {exc}") from exc
    return template


def _validate_mapped_nodes(mapped_nodes: Iterable[str], expected_terminals: int) -> list[str]:
    mapped_nodes = owned_items(mapped_nodes, "mapped_nodes")
    if len(mapped_nodes) != expected_terminals:
        raise ValueError(f"mapped_nodes must contain exactly {expected_terminals} node names.")
    return [
        _validate_non_empty_string(node_name, f"mapped_nodes[{index}]")
        for index, node_name in enumerate(mapped_nodes)
    ]


@dataclass
class CircuitElement(ABC):
    """Base for a two-terminal branch element."""
    name: str

    def __post_init__(self) -> None:
        self.name = _validate_non_empty_string(self.name, "name")

    @abstractmethod
    def to_spice(self, node_pos: str, node_neg: str) -> str:
        raise NotImplementedError


@dataclass
class NTerminalDevice(ABC):
    """Base for a device with ordered terminals."""
    name: str
    model_name: str

    def __post_init__(self) -> None:
        self.name = _validate_non_empty_string(self.name, "name")
        self.model_name = _validate_non_empty_string(self.model_name, "model_name")

    @property
    @abstractmethod
    def expected_terminals(self) -> int:
        raise NotImplementedError

    @property
    def _instance_name(self) -> str | None:
        return None

    def _validated_mapped_nodes(self, mapped_nodes: Iterable[str]) -> list[str]:
        # Keep this validation at the model boundary even though CircuitGraph
        # already checks arity when devices are added to the topology.
        return _validate_mapped_nodes(mapped_nodes, self.expected_terminals)

    @abstractmethod
    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        raise NotImplementedError


@dataclass
class Resistor(CircuitElement):
    """Resistance in ohms or a native expression."""
    value: ValueLike

    def __post_init__(self) -> None:
        super().__post_init__()
        format_spice_value(self.value, "value")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        return f"R_{self.name} {node_pos} {node_neg} {format_spice_value(self.value, 'value')}"


@dataclass
class Capacitor(CircuitElement):
    """Capacitance in farads or a native expression."""
    value: ValueLike

    def __post_init__(self) -> None:
        super().__post_init__()
        format_spice_value(self.value, "value")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        return f"C_{self.name} {node_pos} {node_neg} {format_spice_value(self.value, 'value')}"


@dataclass
class Inductor(CircuitElement):
    """Inductance in henries or a native expression."""
    value: ValueLike

    def __post_init__(self) -> None:
        super().__post_init__()
        format_spice_value(self.value, "value")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        return f"L_{self.name} {node_pos} {node_neg} {format_spice_value(self.value, 'value')}"


@dataclass
class VoltageSource(CircuitElement):
    """Independent voltage source."""
    dc_value: ValueLike
    transient_expr: Optional[str] = None

    def __post_init__(self) -> None:
        super().__post_init__()
        format_spice_value(self.dc_value, "dc_value")
        if self.transient_expr is not None:
            self.transient_expr = _validate_non_empty_string(self.transient_expr, "transient_expr")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        spice_line = f"V_{self.name} {node_pos} {node_neg} DC {format_spice_value(self.dc_value, 'dc_value')}"
        if self.transient_expr is not None:
            spice_line += f" {self.transient_expr}"
        return spice_line


@dataclass
class CurrentSource(CircuitElement):
    """Independent current source."""
    dc_value: ValueLike
    transient_expr: Optional[str] = None

    def __post_init__(self) -> None:
        super().__post_init__()
        format_spice_value(self.dc_value, "dc_value")
        if self.transient_expr is not None:
            self.transient_expr = _validate_non_empty_string(self.transient_expr, "transient_expr")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        spice_line = f"I_{self.name} {node_pos} {node_neg} DC {format_spice_value(self.dc_value, 'dc_value')}"
        if self.transient_expr is not None:
            spice_line += f" {self.transient_expr}"
        return spice_line


@dataclass
class Diode(CircuitElement):
    """Diode referring to a named model."""
    model_name: str

    def __post_init__(self) -> None:
        super().__post_init__()
        self.model_name = _validate_non_empty_string(self.model_name, "model_name")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        return f"D_{self.name} {node_pos} {node_neg} {self.model_name}"


@dataclass
class BJT(NTerminalDevice):
    """Bipolar transistor with collector, base and emitter terminals."""
    @property
    def _instance_name(self) -> str:
        return f"Q_{self.name}"

    @property
    def expected_terminals(self) -> int:
        return 3

    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        collector, base, emitter = self._validated_mapped_nodes(mapped_nodes)
        return f"{self._instance_name} {collector} {base} {emitter} {self.model_name}"


@dataclass
class MOSFET(NTerminalDevice):
    """MOS transistor with ordered drain, gate, source and bulk."""
    @property
    def _instance_name(self) -> str:
        return f"M_{self.name}"

    @property
    def expected_terminals(self) -> int:
        return 4

    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        drain, gate, source, bulk = self._validated_mapped_nodes(mapped_nodes)
        return f"{self._instance_name} {drain} {gate} {source} {bulk} {self.model_name}"


@dataclass
class Subcircuit(NTerminalDevice):
    """Instance of a named subcircuit."""
    terminals: int

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.terminals, bool) or not isinstance(self.terminals, int):
            raise TypeError("terminals must be an integer.")
        if self.terminals <= 0:
            raise ValueError("terminals must be a positive integer.")

    @property
    def _instance_name(self) -> str:
        return f"X_{self.name}"

    @property
    def expected_terminals(self) -> int:
        return self.terminals

    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        mapped_nodes = self._validated_mapped_nodes(mapped_nodes)
        return f"{self._instance_name} {' '.join(mapped_nodes)} {self.model_name}"


@dataclass
class BehavioralSource(CircuitElement):
    """Current or voltage expression, optionally rendered from mapped nodes."""
    equation: str | NodeRenderer
    source_type: str

    def __post_init__(self) -> None:
        super().__post_init__()
        if not callable(self.equation):
            self.equation = _validate_non_empty_string(self.equation, "equation")
        self.source_type = _validate_non_empty_string(self.source_type, "source_type")
        if self.source_type not in {"V", "I"}:
            raise ValueError("source_type must be exactly 'V' or 'I'.")

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        if callable(self.equation):
            raise TypeError("A graph equation renderer must be compiled through CircuitGraph.")
        return f"B_{self.name} {node_pos} {node_neg} {self.source_type}={{{self.equation}}}"


@dataclass
class RawTwoTerminalElement(CircuitElement):
    """Native template for a branch element."""
    template: str

    def __post_init__(self) -> None:
        super().__post_init__()
        self.template = _validate_raw_template(
            self.template,
            ["node_pos", "node_neg"],
            {
                "name": self.name,
                "node_pos": "N_POS",
                "node_neg": "N_NEG",
            },
        )

    def to_spice(self, node_pos: str, node_neg: str) -> str:
        node_pos, node_neg = _validate_spice_nodes(node_pos, node_neg)
        return string.Template(self.template).substitute(
            name=self.name,
            node_pos=node_pos,
            node_neg=node_neg,
        )


@dataclass
class RawNTerminalDevice(NTerminalDevice):
    """Native template with ordered device terminals."""
    terminals: int
    template: str

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.terminals, bool) or not isinstance(self.terminals, int):
            raise TypeError("terminals must be an integer.")
        if self.terminals <= 0:
            raise ValueError("terminals must be a positive integer.")
        substitutions = {
            "name": self.name,
            "model_name": self.model_name,
            **{f"n{index}": f"N_{index}" for index in range(self.terminals)},
        }
        self.template = _validate_raw_template(
            self.template,
            [f"n{index}" for index in range(self.terminals)],
            substitutions,
        )

    @property
    def expected_terminals(self) -> int:
        return self.terminals

    def to_spice(self, mapped_nodes: Iterable[str]) -> str:
        mapped_nodes = self._validated_mapped_nodes(mapped_nodes)
        substitutions = {
            "name": self.name,
            "model_name": self.model_name,
            **{f"n{index}": node for index, node in enumerate(mapped_nodes)},
        }
        return string.Template(self.template).substitute(substitutions)


@dataclass
class SolveResult:
    """A graph compilation snapshot and its completed project result.

    Native waveform columns are authoritative. Use translated_waveforms() for
    readable labels and solved_graph(row) to project one sampled solution.
    """

    original_graph: nx.MultiDiGraph
    expanded_graph: nx.MultiDiGraph
    netlist: str
    spice_to_user_node: Mapping[str, Hashable]
    project_result: XyceProjectResult

    def __post_init__(self) -> None:
        self.spice_to_user_node = FrozenMapping(self.spice_to_user_node)

    @property
    def waveforms(self) -> pd.DataFrame:
        frame = self.output("waveforms").frame
        if frame is None:
            raise TypeError("The waveforms output must be CSV.")
        return frame

    @property
    def outputs(self) -> Mapping[str, OutputArtifact]:
        return self.project_result.outputs

    @property
    def stdout(self) -> str:
        return self.project_result.stdout

    @property
    def stderr(self) -> str:
        return self.project_result.stderr

    @property
    def run_dir(self) -> Path:
        return self.project_result.run_dir

    @property
    def solve_time_sec(self) -> float:
        return self.project_result.solve_time_sec

    def translated_waveforms(self) -> pd.DataFrame:
        """Copy waveforms with mapped voltage labels, rejecting ambiguous labels."""
        native = native_waveform_columns(self.waveforms)
        columns: list[object] = []
        sources: dict[object, object] = {}
        for original, label in zip(native, self.waveforms.columns, strict=True):
            translated = translated_column_name(original, self.spice_to_user_node)
            # Preserve the suffix allocated by pandas only for known duplicates.
            if isinstance(label, str) and isinstance(original, str) and label != original:
                translated = f"{translated}{label[len(original):]}"
            if translated in sources and sources[translated] != label:
                raise ValueError(
                    f"Ambiguous translated waveform label {translated!r}; "
                    "use the original waveforms columns."
                )
            sources[translated] = label
            columns.append(translated)
        frame = self.waveforms.copy()
        frame.attrs.pop("_xyce_native_columns", None)
        frame.columns = columns
        return frame

    def solved_graph(self, row: int = 0) -> nx.MultiDiGraph:
        """Copy the original graph and attach sampled single-node voltages."""
        solved_graph = _copy_graph(self.original_graph)
        updates = node_voltage_updates_from_waveforms(self.waveforms, self.spice_to_user_node, row)
        for user_node_id in solved_graph:
            if "solved_voltage" in solved_graph.nodes[user_node_id]:
                raise RuntimeError("Attribute 'solved_voltage' already exists on node.")
        for user_node_id, value in updates.items():
            solved_graph.nodes[user_node_id]["solved_voltage"] = value
        return solved_graph

    def output(self, name: str) -> OutputArtifact:
        """Return a declared output artifact by name."""
        return self.project_result.output(name)

    def measurements(self, output_name: str = "measurements") -> Mapping[str, MeasurementResult]:
        """Parse a declared measurement text output."""
        return self.project_result.measurements(output_name)
