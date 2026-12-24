from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from copy import copy, deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import networkx as nx

from ._validation import FrozenMapping, owned_items, validate_non_empty_string
from .directives import (
    MeasureDirective, OptionsDirective, PrintDirective,
    _normalize_analysis_type, validate_directive_blocks, validate_directive_text,
)
from .models import BehavioralSource, NodeRenderer, _copy_graph
from .outputs import OutputSpec, _AutoMeasurement, measurement_index, normalize_output_specs

if TYPE_CHECKING:
    from .netlists import XyceProject


_MEASUREMENT_SUFFIXES = {"TRAN": "mt", "AC": "ma", "DC": "ms"}


def _measurement_analysis(analysis_type: str) -> str:
    analysis = _normalize_analysis_type(analysis_type)
    if analysis == "OP":
        return "DC"
    if analysis not in _MEASUREMENT_SUFFIXES:
        raise ValueError("Graph measurement analysis_type must be TRAN, AC, DC, or OP.")
    return analysis


@dataclass(frozen=True)
class _InternalNode:
    kind: Literal["device", "hidden"]
    key: int | str


@dataclass(frozen=True)
class _GraphMeasurement:
    analysis_type: str
    name: str
    expression: NodeRenderer


def _register_measurement(
    seen: set[tuple[str, str]], item: MeasureDirective | _GraphMeasurement,
) -> None:
    key = (item.analysis_type, item.name.upper())
    if key in seen:
        raise ValueError(f"Duplicate {item.analysis_type} measurement name: {item.name!r}.")
    seen.add(key)


def _directive_text(item: object) -> str:
    if not isinstance(item, str):
        to_spice = getattr(item, "to_spice", None)
        if not callable(to_spice):
            raise TypeError("directives must be strings, renderers, or objects with to_spice().")
        item = to_spice()
    return validate_directive_text(item)


@dataclass(frozen=True)
class _Declarations:
    blocks: tuple[str, ...]
    options: tuple[OptionsDirective, ...]
    measurements: frozenset[tuple[str, str]]
    prints: tuple[OutputSpec, ...]
    analysis: str | None
    collect: bool


def _render_directives(
    items: Iterable[object], mapping: Mapping[Hashable, str],
    analysis: str | None, body: _Declarations | None = None,
) -> _Declarations:
    lines: list[str] = []
    options: list[OptionsDirective] = []
    measurements = set(body.measurements) if body else set()
    prints = list(body.prints) if body else []
    paths = {Path(spec.path) for spec in prints}
    collect = False
    selected = analysis
    for item in items:
        if body is None and isinstance(item, str):
            # The graph owns validated literal blocks. Renderers and the tail are fresh.
            lines.append(item)
            continue
        if callable(item):
            item = item(mapping)
        if isinstance(item, (_GraphMeasurement, MeasureDirective)):
            if item.analysis_type in _MEASUREMENT_SUFFIXES:
                if analysis and item.analysis_type != analysis and body is None:
                    continue
                if selected and item.analysis_type != selected:
                    raise ValueError("Select one measurement analysis with analysis_type.")
                selected = item.analysis_type
            _register_measurement(measurements, item)
            if isinstance(item, _GraphMeasurement):
                collect = True
                item = MeasureDirective(item.analysis_type, item.name, item.expression(mapping))
        elif isinstance(item, PrintDirective):
            spec = item.output_spec()
            path = Path(spec.path)
            if path in paths:
                raise ValueError(f"Duplicate PRINT output path: {spec.path!r}.")
            paths.add(path)
            prints.append(spec)
        elif isinstance(item, OptionsDirective):
            options.append(item)
        lines.append(_directive_text(item))
    return _Declarations(
        tuple(lines), tuple(options), frozenset(measurements), tuple(prints), selected, collect,
    )


def _project_outputs(
    explicit: Iterable[OutputSpec], prints: tuple[OutputSpec, ...], families: tuple[str, ...],
) -> tuple[OutputSpec, ...]:
    specs = {spec.name: spec for spec in normalize_output_specs(explicit)}
    for writer in prints:
        reader = specs.get(writer.name)
        if reader and (reader.kind != writer.kind or Path(reader.path) != Path(writer.path)):
            raise ValueError(f"Duplicate output spec name: {writer.name!r}.")
        specs[writer.name] = writer
    outputs = list(specs.values())
    for prefix in families:
        if not any(spec.kind == "text" and measurement_index(prefix, str(Path(spec.path))) is not None
                   for spec in outputs):
            outputs.append(_AutoMeasurement("measurements", prefix + "0", "text"))
    return tuple(outputs)


@dataclass(frozen=True)
class _Deck:
    lines: tuple[str, ...]
    user_to_spice_node: Mapping[Hashable, str]
    spice_to_user_node: Mapping[str, Hashable]
    _declarations: _Declarations

    @property
    def measurement_analyses(self) -> tuple[str, ...]:
        """Return the selected graph measurement families for automatic collection."""
        if self._declarations.collect and self._declarations.analysis is not None:
            return (self._declarations.analysis,)
        return ()

    @property
    def output_specs(self) -> tuple[OutputSpec, ...]:
        """Return the outputs declared by graph PRINT directives."""
        return self._declarations.prints

    def to_project(
        self,
        name: str,
        simulation_directives: Iterable[object],
        output_specs: Iterable[OutputSpec] = (),
    ) -> XyceProject:
        """Append native analysis directives and one .END to the selected body.

        Explicit text outputs for a measurement family select just those reports.
        """
        from .netlists import XyceProject

        items = owned_items(simulation_directives, "simulation_directives")
        if not items:
            raise ValueError("simulation_directives must be a non-empty iterable.")
        body = self._declarations
        tail = _render_directives(items, self.user_to_spice_node, body.analysis, body)
        validate_directive_blocks(
            (*self.lines[1:], *tail.blocks), managed_options=(*body.options, *tail.options),
        )
        families = tuple(f"circuit.cir.{_MEASUREMENT_SUFFIXES[a]}" for a in self.measurement_analyses)
        return XyceProject(
            name, "\n".join((*self.lines, *tail.blocks, ".END")) + "\n",
            output_specs=_project_outputs(output_specs, tail.prints, families),
            _measurement_families=families,
        )


@dataclass(frozen=True)
class NetlistBody(_Deck):
    """Use CircuitGraph.compile_body() to obtain native lines, node maps and isolated circuit snapshots."""

    expanded_graph: nx.MultiDiGraph
    original_graph: nx.MultiDiGraph


class _NetlistCompiler:
    def __init__(
        self, graph: nx.MultiDiGraph, directives: Iterable[object], analysis: str | None,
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
        self.declarations = _render_directives(directives, self.names, analysis)

    def compile_body(self, *, standalone: bool = True) -> NetlistBody:
        resolved: dict[int, object] = {}
        deck = self._render(resolved)
        if standalone:
            validate_directive_blocks(deck.lines[1:], managed_options=deck._declarations.options)
        original = _copy_graph(self.graph, resolved)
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
        return NetlistBody(deck.lines, deck.user_to_spice_node, deck.spice_to_user_node,
                           deck._declarations, expanded, original)

    def compile_project(self, name: str, directives: Iterable[object],
                        specs: Iterable[OutputSpec]) -> XyceProject:
        return self._render(None).to_project(name, directives, specs)

    def _series_node(self, a: Hashable, b: Hashable, key: Hashable, index: int) -> str:
        return f"_INT_{self.names[a]}_{self.names[b]}_{key}_step{index}"

    def _render(self, resolved: dict[int, object] | None) -> _Deck:
        declarations = self.declarations
        lines = ["* Generated Circuit", *declarations.blocks]
        for a, b, key, data in self.graph.edges(keys=True, data=True):
            if data.get("is_device_link"):
                continue
            start, right = self.names[a], self.names[b]
            elements = data["elements"]
            for i, element in enumerate(elements, 1):
                if isinstance(element, BehavioralSource) and callable(element.equation):
                    equation = validate_non_empty_string(element.equation(self.names), "equation")
                    source = copy(element)
                    source.equation = equation
                    if resolved is not None:
                        resolved[id(element)] = deepcopy(source)
                    element = source
                end = right if i == len(elements) else self._series_node(a, b, key, i)
                lines.append(element.to_spice(start, end))
                start = end
        for _, data in self.graph.nodes(data=True):
            if data.get("is_device"):
                terminals = [self.names[node] for node in data["ordered_nodes"]]
                lines.append(data["device_obj"].to_spice(terminals))
        return _Deck(tuple(lines), self.names,
                     FrozenMapping({v: k for k, v in self.names.items()}), declarations)
