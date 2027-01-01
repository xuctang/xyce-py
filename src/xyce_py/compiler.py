from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Literal

import networkx as nx

from ._spice import FrozenMapping, owned_items, validate_non_empty_string
from .directives import OutputSpec
from .elements import BehavioralSource
from .models import _copy_graph

if TYPE_CHECKING:
    from .project import XyceProject


@dataclass(frozen=True)
class _InternalNode:
    kind: Literal["device", "hidden"]
    key: int | str


_END = re.compile(r"^\.END(?=[\s;]|$)", re.IGNORECASE | re.MULTILINE)


def directive_text(item: object) -> str:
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
        lines.append(directive_text(item))
        declare = getattr(item, "output_spec", None)
        if callable(declare):
            outputs.append(declare())
    return lines, outputs


@dataclass(frozen=True)
class NetlistBody:
    """The text of a compiled circuit, the outputs its directives declare and its node names.

    Obtain it from CircuitGraph.compile_body().
    """

    lines: tuple[str, ...]
    outputs: tuple[OutputSpec, ...]
    user_to_spice_node: Mapping[Hashable, str]
    spice_to_user_node: Mapping[str, Hashable]
    expanded_graph: nx.MultiDiGraph
    original_graph: nx.MultiDiGraph

    def to_project(
        self, directives: Iterable[object], outputs: Iterable[OutputSpec] = (),
    ) -> XyceProject:
        """Append the directives of an analysis and .END.

        Print and measure directives declare their own outputs. ``outputs`` adds files
        that native text writes.
        """
        from .project import XyceProject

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
        return XyceProject(text + "\n.END\n", (*dict.fromkeys(specs), *owned_items(outputs, "outputs")))


class _NetlistCompiler:
    def __init__(
        self, graph: nx.MultiDiGraph, directives: Iterable[object],
    ) -> None:
        self.graph = graph
        names: dict[Hashable, str] = {}
        index = 1
        for key, data in graph.nodes(data=True):
            if data.get("is_device"):
                continue
            if data.get("is_ground"):
                names[key] = "0"
            else:
                names[key] = f"N_{index}"
                index += 1
        self.names = FrozenMapping(names)
        self.directives = directives

    def compile_body(self) -> NetlistBody:
        original = _copy_graph(self.graph)
        lines, outputs = self._render(original)
        expanded = original.__class__()
        memo = {id(node): node for node in original}
        expanded.graph.update(deepcopy(original.graph, memo))
        expanded.add_nodes_from(
            (node, deepcopy(data, memo)) for node, data in original.nodes(data=True)
        )
        for a, b, key, data in original.edges(keys=True, data=True):
            if data.get("is_device_link") or len(data["elements"]) == 1:
                expanded.add_edge(a, b, key=key, **deepcopy(data, memo))
                continue
            previous = a
            for i, element in enumerate(data["elements"], 1):
                target = b
                if i < len(data["elements"]):
                    native = self._series_node(a, b, key, i)
                    target = _InternalNode("hidden", native)
                    expanded.add_node(target, is_hidden=True, spice_name=native)
                expanded.add_edge(previous, target, elements=[deepcopy(element, memo)])
                previous = target
        return NetlistBody(tuple(lines), tuple(outputs), self.names,
                           FrozenMapping({v: k for k, v in self.names.items()}), expanded, original)

    def _series_node(self, a: Hashable, b: Hashable, key: Hashable, index: int) -> str:
        return f"_INT_{self.names[a]}_{self.names[b]}_{key}_step{index}"

    def _render(self, graph: nx.MultiDiGraph) -> tuple[list[str], list[OutputSpec]]:
        directives, outputs = _render_directives(self.directives, self.names)
        lines = ["* Generated Circuit", *directives]
        for a, b, key, data in graph.edges(keys=True, data=True):
            if data.get("is_device_link"):
                continue
            start, right = self.names[a], self.names[b]
            elements = data["elements"]
            for i, element in enumerate(elements, 1):
                if isinstance(element, BehavioralSource) and callable(element.equation):
                    renderer = element.equation
                    element.equation = validate_non_empty_string(renderer(self.names), "equation")
                end = right if i == len(elements) else self._series_node(a, b, key, i)
                lines.append(element.to_spice(start, end))
                start = end
        for _, data in graph.nodes(data=True):
            if data.get("is_device"):
                terminals = [self.names[node] for node in data["ordered_nodes"]]
                lines.append(data["device_obj"].to_spice(terminals))
        return lines, outputs
