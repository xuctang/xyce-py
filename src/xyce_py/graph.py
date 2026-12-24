from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import cast

import networkx as nx

from ._validation import FrozenMapping, owned_items
from ._validation import validate_non_empty_string as _validate_non_empty_string
from .compiler import NetlistBody, _NetlistCompiler, _render_directive, _validate_top_level_parameters
from .directives import DirectiveValue, MeasureDirective, OptionsDirective, ParameterDirective, PrintDirective
from .models import CircuitElement, NTerminalDevice, NodeRenderer, SolveResult
from .netlists import XyceProject
from .outputs import OutputSpec


PrintVariables = Iterable[str] | Callable[[Mapping[Hashable, str]], Iterable[str]]


class CircuitTopologyError(RuntimeError):
    """The graph lacks a unique ground reference or contains a floating component."""


def _normalize_solver_params(
    solver_params: Mapping[str, Mapping[str, object]] | None,
) -> FrozenMapping[str, Mapping[str, str]]:
    if solver_params is None:
        return FrozenMapping({})
    if not isinstance(solver_params, Mapping):
        raise TypeError("solver_params must be a mapping from option packages to option mappings.")
    normalized: dict[str, Mapping[str, str]] = {}
    for package, values in solver_params.items():
        directive = OptionsDirective(package, cast(Mapping, values))
        if directive.package in normalized:
            raise ValueError(f"Duplicate solver option package: {directive.package!r}.")
        normalized[directive.package] = cast(Mapping[str, str], directive.values)
    return FrozenMapping(normalized)


class CircuitGraph:
    """Build a circuit topology, compile it, and run it through XyceProject.

    Raw strings use native SPICE identifiers. A renderer receives the compilation's
    read-only mapping from user node keys to SPICE identifiers.
    """

    def __init__(
        self,
        xyce_path: str | None = None,
        base_out_dir: Path | str = "_xyce_runs",
        solver_params: Mapping[str, Mapping[str, object]] | None = None,
    ) -> None:
        self.G: nx.MultiDiGraph = nx.MultiDiGraph()
        self.xyce_path = xyce_path
        self.base_out_dir = Path(base_out_dir).resolve()
        self._solver_params = _normalize_solver_params(solver_params)
        self._spice_directives: list[object] = []
        self._measurements: list[tuple[str, str, NodeRenderer]] = []

    @property
    def solver_params(self) -> Mapping[str, Mapping[str, str]]:
        """Return the immutable canonical solver options."""
        return self._solver_params

    def _validate_user_node(self, node_id: Hashable) -> None:
        if node_id is None or not isinstance(node_id, Hashable):
            raise TypeError("node_id must be hashable.")
        hash(node_id)
        if isinstance(node_id, str) and node_id.startswith(("_DEV_", "_INT_")):
            raise ValueError("node_id cannot start with reserved prefixes '_DEV_' or '_INT_'.")
        if node_id in self.G and self.G.nodes[node_id].get("is_device") is True:
            raise ValueError("Internal device nodes cannot be used as user nodes.")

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
        device_node_id = f"_DEV_{device.name}"
        if device_node_id in self.G:
            raise ValueError(f"Device node '{device_node_id}' already exists in the graph.")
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
        """Append native text, a to_spice object, or a node-mapping renderer."""
        owned: object
        if callable(directive) or isinstance(directive, PrintDirective):
            owned = directive
        else:
            rendered = _render_directive(directive, FrozenMapping({}), [])
            owned = rendered
            existing = [
                item for item in self._spice_directives if isinstance(item, str)
            ]
            _validate_top_level_parameters((*existing, rendered))
        self._spice_directives.append(owned)

    def add_parameter(self, name: str, value: object) -> None:
        """Append a parameter, rejecting duplicate top-level names."""
        self.add_directive(ParameterDirective(name, cast(DirectiveValue, value)))

    def add_measurement(self, analysis_type: str, name: str, expression: NodeRenderer) -> None:
        """Add a graph measurement rendered once during compilation.

        Use MeasureDirective with add_directive for a native string expression.
        """
        if not callable(expression):
            raise TypeError(
                "expression must be a node-mapping renderer; "
                "use add_directive(MeasureDirective(...)) for native measurement strings."
            )
        directive = MeasureDirective(analysis_type, name, "placeholder")
        if directive.analysis_type not in {"TRAN", "AC", "DC"}:
            raise ValueError("Graph measurements support TRAN, AC, or DC; use a native directive otherwise.")
        self._measurements.append((directive.analysis_type, directive.name, expression))

    def compile_body(self) -> NetlistBody:
        """Compile the topology and render graph references using one node mapping."""
        return self._compiler().compile_body()

    def _compiler(self) -> _NetlistCompiler:
        self._validate_topology()
        options = [
            OptionsDirective(package, values)
            for package, values in self._solver_params.items()
        ]
        measurements = [
            self._measurement_renderer(analysis, name, expression)
            for analysis, name, expression in self._measurements
        ]
        return _NetlistCompiler(
            self.G,
            [*options, *self._spice_directives, *measurements],
            tuple(dict.fromkeys(analysis for analysis, _, _ in self._measurements)),
        )

    @staticmethod
    def _measurement_renderer(analysis: str, name: str, expression: NodeRenderer) -> NodeRenderer:
        def render(mapping: Mapping[Hashable, str]) -> str:
            return MeasureDirective(analysis, name, expression(mapping)).to_spice()
        return render

    def compile_project(
        self, name: str, simulation_directives: Iterable[object], output_specs: Iterable[OutputSpec] = ()
    ) -> XyceProject:
        """Compile once and compose a project with native simulation directives."""
        return self._compiler().compile_project(name, simulation_directives, output_specs)

    def simulate(
        self,
        analysis_cmd: str,
        *,
        print_vars: PrintVariables | None = None,
        output_specs: Iterable[OutputSpec] = (),
        keep_run_dir: bool = False,
        timeout: float | None = None,
    ) -> SolveResult:
        """Run one OP, TRAN, AC, or DC analysis and return graph snapshots."""
        analysis_cmd = _validate_non_empty_string(analysis_cmd, "analysis_cmd").strip()
        analysis_type = analysis_cmd.split(maxsplit=1)[0].upper()
        if analysis_type not in {".OP", ".TRAN", ".AC", ".DC"}:
            raise ValueError("analysis_cmd must start with one of: .OP, .TRAN, .AC, .DC.")
        body = self.compile_body()
        variables: Iterable[str]
        if print_vars is None:
            variables = [f"V({node})" for node in body.user_to_spice_node.values() if node != "0"]
        elif callable(print_vars):
            variables = print_vars(body.user_to_spice_node)
        else:
            variables = print_vars
        print_type = "DC" if analysis_type == ".OP" else analysis_type[1:]
        project = body.to_project(
            f"simulate_{analysis_type[1:].lower()}",
            [analysis_cmd, PrintDirective(print_type, variables)],
            output_specs,
        )
        result = project.run(
            xyce_path=self.xyce_path,
            base_out_dir=self.base_out_dir,
            keep_run_dir=keep_run_dir,
            timeout=timeout,
        )
        return SolveResult(
            original_graph=body.original_graph,
            expanded_graph=body.expanded_graph,
            netlist=project.netlist_content,
            spice_to_user_node=body.spice_to_user_node,
            project_result=result,
        )

    def simulate_op(
        self,
        print_vars: PrintVariables | None = None,
        output_specs: Iterable[OutputSpec] = (),
        keep_run_dir: bool = False,
        *,
        timeout: float | None = None,
    ) -> SolveResult:
        """Run an operating point analysis."""
        return self.simulate(".OP", print_vars=print_vars, output_specs=output_specs,
                             keep_run_dir=keep_run_dir, timeout=timeout)

    def simulate_transient(
        self,
        step: str,
        stop: str,
        start: str = "0",
        print_vars: PrintVariables | None = None,
        output_specs: Iterable[OutputSpec] = (),
        keep_run_dir: bool = False,
        *,
        timeout: float | None = None,
    ) -> SolveResult:
        """Run a transient analysis with an optional output start time."""
        step = _validate_non_empty_string(step, "step")
        stop = _validate_non_empty_string(stop, "stop")
        start = _validate_non_empty_string(start, "start")
        command = f".TRAN {step} {stop}" + (f" {start}" if start != "0" else "")
        return self.simulate(command, print_vars=print_vars, output_specs=output_specs,
                             keep_run_dir=keep_run_dir, timeout=timeout)

    def simulate_ac(
        self,
        sweep_type: str,
        points: str,
        start_freq: str,
        stop_freq: str,
        print_vars: PrintVariables | None = None,
        output_specs: Iterable[OutputSpec] = (),
        keep_run_dir: bool = False,
        *,
        timeout: float | None = None,
    ) -> SolveResult:
        """Run a native AC sweep."""
        values = [
            _validate_non_empty_string(value, name)
            for value, name in ((sweep_type, "sweep_type"), (points, "points"),
                                (start_freq, "start_freq"), (stop_freq, "stop_freq"))
        ]
        return self.simulate(".AC " + " ".join(values), print_vars=print_vars,
                             output_specs=output_specs, keep_run_dir=keep_run_dir, timeout=timeout)

    def simulate_dc(
        self,
        source_name: str,
        start: str,
        stop: str,
        step: str,
        print_vars: PrintVariables | None = None,
        output_specs: Iterable[OutputSpec] = (),
        keep_run_dir: bool = False,
        *,
        timeout: float | None = None,
    ) -> SolveResult:
        """Run a native DC source sweep."""
        values = [
            _validate_non_empty_string(value, name)
            for value, name in ((source_name, "source_name"), (start, "start"),
                                (stop, "stop"), (step, "step"))
        ]
        return self.simulate(".DC " + " ".join(values), print_vars=print_vars,
                             output_specs=output_specs, keep_run_dir=keep_run_dir, timeout=timeout)

    def _validate_topology(self) -> None:
        grounds = [node for node, data in self.G.nodes(data=True) if data.get("is_ground") is True]
        if not grounds:
            raise CircuitTopologyError("Circuit has no ground reference.")
        if len(grounds) > 1:
            raise CircuitTopologyError("Circuit has multiple ground references.")
        for nodes in nx.weakly_connected_components(self.G):
            if grounds[0] not in nodes:
                raise CircuitTopologyError("Floating subgraph detected with no path to ground.")
