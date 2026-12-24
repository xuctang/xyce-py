from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from copy import copy, deepcopy
from typing import TYPE_CHECKING
from dataclasses import dataclass

import networkx as nx

from ._validation import FrozenMapping, owned_items, validate_non_empty_string
from .directives import PrintDirective, existing_param_names
from .models import BehavioralSource, _copy_graph
from .outputs import OutputSpec, normalize_output_specs

if TYPE_CHECKING:
    from .netlists import XyceProject


@dataclass(frozen=True)
class _Deck:
    lines: tuple[str, ...]
    user_to_spice_node: Mapping[Hashable, str]
    spice_to_user_node: Mapping[str, Hashable]
    measurement_analyses: tuple[str, ...]

    output_specs: tuple[OutputSpec, ...]
    _directive_count: int

    def to_project(
        self,
        name: str,
        simulation_directives: Iterable[object],
        output_specs: Iterable[OutputSpec] = (),
    ) -> XyceProject:
        """Compose directives and declared outputs, appending one .END.

        Graph measurements in native STEP runs require explicit output specs,
        since one measurement file does not represent all steps.
        """
        from .netlists import XyceProject

        items = owned_items(simulation_directives, "simulation_directives")
        if not items:
            raise ValueError("simulation_directives must be a non-empty iterable.")
        specs = list(normalize_output_specs(output_specs))
        for spec in self.output_specs:
            if spec not in specs:
                specs.append(spec)
        directives = [_render_directive(item, self.user_to_spice_node, specs) for item in items]
        blocks = (*self.lines[1:1+self._directive_count], *directives)
        if self.measurement_analyses:
            stepped = any(
                line.strip().split(maxsplit=1)[0].upper() == ".STEP"
                for block in blocks for line in block.splitlines()
                if line.strip() and not line.lstrip().startswith("*")
            )
            suffixes = {"TRAN": "mt0", "AC": "ma0", "DC": "ms0"}
            for analysis in self.measurement_analyses:
                path = f"circuit.cir.{suffixes[analysis]}"
                if any(spec.path == path and spec.kind == "text" for spec in specs):
                    continue
                if stepped:
                    raise ValueError(
                        "Native .STEP graph measurements require explicit output_specs; "
                        "one measurement file does not represent all steps."
                    )
                output_name = "measurements" if len(self.measurement_analyses) == 1 else f"measurements_{analysis.lower()}"
                specs.append(OutputSpec.text(output_name, path))
        _validate_top_level_parameters(blocks)
        return XyceProject(
            name,
            "\n".join((*self.lines, *directives, ".END")) + "\n",
            output_specs=normalize_output_specs(specs),
        )


def _render_directive(item: object, mapping: Mapping[Hashable, str], specs: list[OutputSpec]) -> str:
    if callable(item):
        item = item(mapping)
    if isinstance(item, PrintDirective):
        spec = item.output_spec()
        if spec not in specs:
            specs.append(spec)
    if not isinstance(item, str):
        to_spice = getattr(item, "to_spice", None)
        if not callable(to_spice):
            raise TypeError("directives must be strings, renderers, or objects with to_spice().")
        item = to_spice()
    text = validate_non_empty_string(item, "directive").strip("\r\n")
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("*") and stripped.split(maxsplit=1)[0].upper() == ".END":
            raise ValueError("directives must not include '.END'; to_project appends it.")
    return text


def _validate_top_level_parameters(blocks: Iterable[str]) -> None:
    existing_param_names("*\n" + "\n".join(blocks))


@dataclass(frozen=True)
class NetlistBody(_Deck):
    """Native lines and node identities with isolated original and expanded circuits."""

    expanded_graph: nx.MultiDiGraph
    original_graph: nx.MultiDiGraph


class _NetlistCompiler:
    def __init__(self, graph: nx.MultiDiGraph, directives: Iterable[object],
                 analyses: tuple[str, ...]) -> None:
        self.graph = graph
        self.directives = directives
        self.analyses = analyses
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

    def compile_body(self) -> NetlistBody:
        original = _copy_graph(self.graph)
        expanded = original.__class__()
        memo = {id(node): node for node in original}
        expanded.graph.update(deepcopy(original.graph, memo))
        expanded.add_nodes_from(
            (node, deepcopy(data, memo)) for node, data in original.nodes(data=True)
        )
        deck = self._render(original, expanded)
        return NetlistBody(deck.lines, deck.user_to_spice_node, deck.spice_to_user_node,
                           deck.measurement_analyses, deck.output_specs, deck._directive_count, expanded, original)

    def compile_project(self, name: str, directives: Iterable[object],
                        specs: Iterable[OutputSpec]) -> XyceProject:
        return self._render(self.graph, None).to_project(name, directives, specs)

    def _render(self, graph: nx.MultiDiGraph, expanded: nx.MultiDiGraph | None) -> _Deck:
        lines = ["* Generated Circuit"]
        specs: list[OutputSpec] = []
        lines.extend(_render_directive(item, self.names, specs) for item in self.directives)
        directive_count = len(lines) - 1
        _validate_top_level_parameters(lines)
        for a, b, key, data in graph.edges(keys=True, data=True):
            if data.get("is_device_link"):
                if expanded is not None:
                    expanded.add_edge(a, b, key=key, **deepcopy(data))
                continue
            left, right = self.names[a], self.names[b]
            elements = data["elements"]
            previous = a
            start = left
            for i, element in enumerate(elements, 1):
                if isinstance(element, BehavioralSource) and callable(element.equation):
                    equation = validate_non_empty_string(element.equation(self.names), "equation")
                    if expanded is None:
                        element = copy(element)
                    element.equation = equation
                last = i == len(elements)
                end = right if last else f"_INT_{left}_{right}_{key}_step{i}"
                lines.append(element.to_spice(start, end))
                if expanded is not None:
                    target = b if last else end
                    if not last:
                        expanded.add_node(target, is_hidden=True)
                    if len(elements) == 1:
                        expanded.add_edge(a, b, key=key, **deepcopy(data))
                    else:
                        expanded.add_edge(previous, target, elements=[deepcopy(element)])
                    previous = target
                start = end
        for _, data in graph.nodes(data=True):
            if data.get("is_device"):
                terminals = [self.names[node] for node in data["ordered_nodes"]]
                lines.append(data["device_obj"].to_spice(terminals))
        return _Deck(tuple(lines), self.names,
                     FrozenMapping({v: k for k, v in self.names.items()}), self.analyses, tuple(specs), directive_count)
