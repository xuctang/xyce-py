from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Mapping
from copy import copy, deepcopy
from dataclasses import dataclass
from itertools import count
from os import PathLike
import re

import networkx as nx

from ._spice import owned_items, validate_non_empty_string
from .directives import OutputSpec, PrintDirective
from .elements import BehavioralSource, CircuitElement, NTerminalDevice
from .project import XyceProject, XyceProjectResult

PrintVariables = Iterable[str] | Callable[[Mapping[Hashable, str]], Iterable[str]]

_PRINT_TYPES = {".OP": "DC", ".DC": "DC", ".TRAN": "TRAN", ".AC": "AC", ".NOISE": "NOISE"}
_END = re.compile(r"^\.END(?=[\s;]|$)", re.IGNORECASE | re.MULTILINE)


class CircuitTopologyError(RuntimeError):
    """The graph lacks a unique ground or fails an explicit connectivity check."""


@dataclass(frozen=True)
class _DeviceNode:
    """The node that stands for a device in the topology graph."""

    key: int | str


def _directive_text(item: object) -> str:
    if not isinstance(item, str):
        to_spice = getattr(item, "to_spice", None)
        if not callable(to_spice):
            raise TypeError("directives must be strings, renderers, or objects with to_spice().")
        item = to_spice()
    return validate_non_empty_string(item, "directive").strip("\r\n")


def _render_directives(
    items: Iterable[object], names: Mapping[Hashable, str],
) -> tuple[list[str], list[OutputSpec]]:
    """Return the text of the directives and the outputs that they declare."""
    lines: list[str] = []
    outputs: list[OutputSpec] = []
    for item in items:
        if callable(item):
            item = item(names)
        lines.append(_directive_text(item))
        declare = getattr(item, "output_spec", None)
        if callable(declare):
            outputs.append(declare())
    return lines, outputs


@dataclass(frozen=True)
class NetlistBody:
    """The text of a compiled circuit, the outputs its directives declare and the name of each node.

    Obtain it from CircuitGraph.compile_body().
    """

    lines: tuple[str, ...]
    outputs: tuple[OutputSpec, ...]
    user_to_spice_node: Mapping[Hashable, str]

    def to_project(
        self, directives: Iterable[object], outputs: Iterable[OutputSpec] = (),
    ) -> XyceProject:
        """Append the directives of an analysis and .END.

        Print and measure directives declare their own outputs. ``outputs`` adds files
        that native text writes.
        """
        items = owned_items(directives, "directives")
        if not items:
            raise ValueError("directives must be a non-empty iterable.")
        lines, declared = _render_directives(items, self.user_to_spice_node)
        text = "\n".join((*self.lines, *lines))
        if _END.search(text):
            raise ValueError("The circuit and its directives must not include '.END'. It is appended here.")
        specs = (*self.outputs, *declared)
        # File names that differ only in case are one file on most macOS and Windows disks.
        printed = [spec.path.casefold() for spec in specs if spec.kind == "csv"]
        if len(set(printed)) != len(printed):
            raise ValueError("Each PrintDirective needs a name of its own.")
        # Measurements of one analysis share a report.
        outputs = (*dict.fromkeys(specs), *owned_items(outputs, "outputs"))
        node_names = {native: node for node, native in self.user_to_spice_node.items()}
        return XyceProject(text + "\n.END\n", outputs, node_names)


class CircuitGraph:
    """Build a circuit topology, compile it, and run it through XyceProject.

    Raw strings use native SPICE identifiers. A function in place of a string receives
    the mapping from user node keys to SPICE identifiers. It must not change the circuit.
    ``G`` is the topology as a NetworkX graph. Elements stay live until compilation.
    """

    def __init__(self) -> None:
        self.G: nx.MultiDiGraph = nx.MultiDiGraph()
        self._spice_directives: list[object] = []

    def _validate_user_node(self, node_id: Hashable) -> None:
        if node_id is None or not isinstance(node_id, Hashable):
            raise TypeError("node_id must be hashable.")
        hash(node_id)
        if isinstance(node_id, _DeviceNode):
            raise ValueError("The graph node of a device cannot be used as a circuit node.")

    def add_node(self, node_id: Hashable, is_ground: bool = False) -> None:
        """Add a user node, optionally assigning the unique ground reference."""
        self._validate_user_node(node_id)
        if not isinstance(is_ground, bool):
            raise TypeError("is_ground must be a boolean.")
        if is_ground and any(node != node_id and data.get('is_ground') for node, data in self.G.nodes(data=True)):
            raise ValueError("Only one ground node may be defined in the graph.")
        self.G.add_node(node_id)
        if is_ground:
            self.G.nodes[node_id]["is_ground"] = True

    def add_branch(
        self, node_a: Hashable, node_b: Hashable, elements: Iterable[CircuitElement]
    ) -> None:
        """Own the sequence and keep its elements live until compilation."""
        self._validate_user_node(node_a)
        self._validate_user_node(node_b)
        items = owned_items(elements, "elements")
        if not items:
            raise ValueError("elements must be a non-empty iterable of CircuitElement instances.")
        if not all(isinstance(element, CircuitElement) for element in items):
            raise TypeError("elements must contain only CircuitElement instances.")
        elements_copy = list(items)
        self.G.add_edge(node_a, node_b, elements=elements_copy)

    def add_device(self, device: NTerminalDevice, nodes: Iterable[Hashable]) -> None:
        """Add an owned device and ordered terminals atomically."""
        if not isinstance(device, NTerminalDevice):
            raise TypeError("device must be an NTerminalDevice instance.")
        items = owned_items(nodes, "nodes")
        if len(items) != device.expected_terminals:
            raise ValueError(f"nodes must contain exactly {device.expected_terminals} node identifiers.")
        instance = device._instance_name
        device_node_id = _DeviceNode(instance.upper() if instance else len(self.G))
        if device_node_id in self.G:
            raise ValueError(f"Device instance '{instance}' already exists in the graph.")
        for node in items:
            self._validate_user_node(node)
        device_copy = deepcopy(device)
        self.G.add_node(
            device_node_id, is_device=True, device_obj=device_copy, ordered_nodes=list(items)
        )
        for node in items:
            self.G.add_edge(device_node_id, node, is_device_link=True)

    @property
    def spice_directives(self) -> tuple[object, ...]:
        """Return ordered declarations. Use compile_body().lines for resolved text."""
        return tuple(self._spice_directives)

    def add_directive(self, directive: object) -> None:
        """Append native text, an object with to_spice(), or a function of the node mapping that returns one."""
        if not callable(directive):
            _directive_text(directive)
        self._spice_directives.append(directive)

    def compile_body(self) -> NetlistBody:
        """Compile the present state of the circuit. Later edits do not change the body."""
        self._validate_ground()
        number = count(1)
        names: dict[Hashable, str] = {
            node: "0" if data.get("is_ground") else f"N_{next(number)}"
            for node, data in self.G.nodes(data=True) if not data.get("is_device")
        }
        directives, outputs = _render_directives(self._spice_directives, names)
        lines = ["* Generated Circuit", *directives]
        for a, b, key, data in self.G.edges(keys=True, data=True):
            if data.get("is_device_link"):
                continue
            start, elements = names[a], data["elements"]
            for i, element in enumerate(elements, 1):
                end = names[b] if i == len(elements) else f"_INT_{names[a]}_{names[b]}_{key}_step{i}"
                if isinstance(element, BehavioralSource) and callable(element.equation):
                    renderer, element = element.equation, copy(element)
                    element.equation = validate_non_empty_string(renderer(names), "equation")
                lines.append(element.to_spice(start, end))
                start = end
        for _, data in self.G.nodes(data=True):
            if data.get("is_device"):
                lines.append(data["device_obj"].to_spice([names[node] for node in data["ordered_nodes"]]))
        return NetlistBody(tuple(lines), tuple(outputs), names)

    def simulate(
        self,
        analysis: str,
        *,
        print_vars: PrintVariables | None = None,
        directives: Iterable[object] = (),
        outputs: Iterable[OutputSpec] = (),
        precision: int | None = None,
        run_dir: str | PathLike[str] | None = None,
        xyce_path: str | PathLike[str] | None = None,
        timeout: float | None = None,
    ) -> XyceProjectResult:
        """Run one .OP, .TRAN, .AC, .DC or .NOISE statement and load its waveforms.

        ``print_vars`` defaults to the voltages of all nodes, for .NOISE together with ONOISE
        and INOISE. ``directives`` belong to this run, for example its measurements. Use
        ``compile_body().to_project()`` for other analyses. ``run_dir``, ``xyce_path`` and
        ``timeout`` have the meaning of XyceProject.run.
        """
        command = validate_non_empty_string(analysis, "analysis").split(maxsplit=1)[0].upper()
        if command not in _PRINT_TYPES:
            raise ValueError(f"analysis must start with one of: {', '.join(_PRINT_TYPES)}.")
        body = self.compile_body()
        variables: Iterable[str]
        if print_vars is None:
            variables = [f"V({node})" for node in body.user_to_spice_node.values() if node != "0"]
            if command == ".NOISE":
                variables += ["ONOISE", "INOISE"]
        elif callable(print_vars):
            variables = print_vars(body.user_to_spice_node)
        else:
            variables = print_vars
        project = body.to_project(
            [analysis.strip(), PrintDirective(_PRINT_TYPES[command], variables, precision=precision),
             *owned_items(directives, "directives")], outputs,
        )
        return project.run(run_dir=run_dir, xyce_path=xyce_path, timeout=timeout)

    def _validate_ground(self) -> None:
        grounds = [node for node, data in self.G.nodes(data=True) if data.get("is_ground") is True]
        if not grounds:
            raise CircuitTopologyError("Circuit has no ground reference.")
        if len(grounds) > 1:
            raise CircuitTopologyError("Circuit has multiple ground references.")

    def validate_connectivity(self) -> None:
        """Check weak connectivity to ground before any native additions or subcircuit expansion."""
        self._validate_ground()
        if not nx.is_weakly_connected(self.G):
            raise CircuitTopologyError("Disconnected subgraph has no graph path to ground.")
