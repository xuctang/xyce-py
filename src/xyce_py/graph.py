from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Mapping
from copy import deepcopy
from os import PathLike
from pathlib import Path
from typing import cast

import networkx as nx

from ._spice import FrozenMapping, owned_items
from ._spice import validate_non_empty_string as _validate_non_empty_string
from .compiler import (
    NetlistBody, _GraphMeasurement, _InternalNode, _NetlistCompiler,
    _directive_text,
)
from .directives import (
    DirectiveValue, MeasureDirective, OptionsDirective, ParameterDirective,
    PrintDirective, _validate_spice_identifier, graph_measurement_mode, measurement_family,
    MEASUREMENT_SUFFIXES,
)
from .elements import CircuitElement, NTerminalDevice, NodeRenderer
from .models import SolveResult
from .netlists import XyceProject
from .outputs import OutputSpec


PrintVariables = Iterable[str] | Callable[[Mapping[Hashable, str]], Iterable[str]]


class CircuitTopologyError(RuntimeError):
    """The graph lacks a unique ground or fails an explicit connectivity check."""


def _normalize_solver_params(
    solver_params: Mapping[str, Mapping[str, object]] | None,
) -> tuple[OptionsDirective, ...]:
    if solver_params is None:
        return ()
    if not isinstance(solver_params, Mapping):
        raise TypeError("solver_params must be a mapping from option packages to option mappings.")
    normalized: dict[str, OptionsDirective] = {}
    for package, values in solver_params.items():
        directive = OptionsDirective(package, cast(Mapping, values))
        if directive.package in normalized:
            raise ValueError(f"Duplicate solver option package: {directive.package!r}.")
        normalized[directive.package] = directive
    return tuple(normalized.values())


class CircuitGraph:
    """Build a circuit topology, compile it, and run it through XyceProject.

    Raw strings use native SPICE identifiers. A renderer receives the compilation's
    read-only mapping from user node keys to SPICE identifiers. Renderers must
    not modify graph topology during compilation.
    """

    def __init__(
        self,
        xyce_path: str | PathLike[str] | None = None,
        base_out_dir: Path | str = "_xyce_runs",
        solver_params: Mapping[str, Mapping[str, object]] | None = None,
    ) -> None:
        self.G: nx.MultiDiGraph = nx.MultiDiGraph()
        self.xyce_path = xyce_path
        self.base_out_dir = Path(base_out_dir).resolve()
        self._options = _normalize_solver_params(solver_params)
        self._spice_directives: list[object] = []

    @property
    def solver_params(self) -> Mapping[str, Mapping[str, str]]:
        """Return the immutable canonical solver options."""
        return FrozenMapping({option.package: cast(Mapping[str, str], option.values)
                              for option in self._options})

    def _validate_user_node(self, node_id: Hashable) -> None:
        if node_id is None or not isinstance(node_id, Hashable):
            raise TypeError("node_id must be hashable.")
        hash(node_id)
        if isinstance(node_id, _InternalNode):
            raise ValueError("Internal device and hidden nodes cannot be used as user nodes.")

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
        device_node_id = _InternalNode("device", instance.upper() if instance else len(self.G))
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
        """Append native text, a to_spice object, or a node-mapping renderer."""
        if not callable(directive) and not isinstance(
            directive, (MeasureDirective, _GraphMeasurement, ParameterDirective, PrintDirective, OptionsDirective)
        ):
            directive = _directive_text(directive)
        self._spice_directives.append(directive)

    def add_parameter(self, name: str, value: object) -> None:
        """Append a parameter. Compilation checks duplicates in the composed scope."""
        self.add_directive(ParameterDirective(name, cast(DirectiveValue, value)))

    def add_measurement(self, analysis_type: str, name: str, expression: NodeRenderer) -> None:
        """Add a graph measurement rendered once during compilation.

        Ordinary results share the `measurements` report. A continuous mode
        such as TRAN_CONT with name Edge produces `measurements.edge`.
        Use MeasureDirective with add_directive for a native string expression.
        """
        if not callable(expression):
            raise TypeError(
                "expression must be a node-mapping renderer; "
                "use add_directive(MeasureDirective(...)) for native measurement strings."
            )
        self.add_directive(_GraphMeasurement(
            graph_measurement_mode(analysis_type), _validate_spice_identifier(name, "name"), expression,
        ))

    def compile_body(self, *, analysis_type: str | None = None) -> NetlistBody:
        """Compile one graph snapshot. Select analysis_type for mixed measurements."""
        return self._compiler(analysis_type).compile_body()

    def _compiler(self, analysis_type: str | None) -> _NetlistCompiler:
        self._validate_ground()
        if analysis_type is None:
            # Reject an ambiguous selection before invoking any measurement renderer.
            kinds = {measurement_family(item.analysis_type) for item in self._spice_directives
                     if isinstance(item, (_GraphMeasurement, MeasureDirective))}
            if len(kinds.intersection(MEASUREMENT_SUFFIXES)) > 1:
                raise ValueError("Select one measurement analysis with analysis_type.")
        else:
            analysis_type = measurement_family(graph_measurement_mode(analysis_type))
        return _NetlistCompiler(self.G, (*self._options, *self._spice_directives), analysis_type)

    def compile_project(
        self, name: str, simulation_directives: Iterable[object], output_specs: Iterable[OutputSpec] = (),
        *, analysis_type: str | None = None,
    ) -> XyceProject:
        """Compile a project without snapshots. Select analysis_type for mixed measurements."""
        return self._compiler(analysis_type).compile_project(name, simulation_directives, output_specs)

    def simulate(
        self,
        analysis_cmd: str,
        *,
        print_vars: PrintVariables | None = None,
        output_specs: Iterable[OutputSpec] = (),
        keep_run_dir: bool = False,
        timeout: float | None = None,
        precision: int | None = None,
    ) -> SolveResult:
        """Run one OP, TRAN, AC, or DC analysis and return graph snapshots."""
        analysis_cmd = _validate_non_empty_string(analysis_cmd, "analysis_cmd").strip()
        analysis_type = analysis_cmd.split(maxsplit=1)[0].upper()
        if analysis_type not in {".OP", ".TRAN", ".AC", ".DC"}:
            raise ValueError("analysis_cmd must start with one of: .OP, .TRAN, .AC, .DC.")
        print_type = measurement_family(analysis_type[1:])
        body = self._compiler(print_type).compile_body(standalone=False)
        variables: Iterable[str]
        if print_vars is None:
            variables = [f"V({node})" for node in body.user_to_spice_node.values() if node != "0"]
        elif callable(print_vars):
            variables = print_vars(body.user_to_spice_node)
        else:
            variables = print_vars
        project = body.to_project(
            f"simulate_{analysis_type[1:].lower()}",
            [analysis_cmd, PrintDirective(print_type, variables, precision=precision)],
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
        precision: int | None = None,
    ) -> SolveResult:
        """Run an operating point analysis."""
        return self.simulate(".OP", print_vars=print_vars, output_specs=output_specs,
                             keep_run_dir=keep_run_dir, timeout=timeout, precision=precision)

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
        precision: int | None = None,
    ) -> SolveResult:
        """Run a transient analysis with an optional output start time."""
        step = _validate_non_empty_string(step, "step")
        stop = _validate_non_empty_string(stop, "stop")
        start = _validate_non_empty_string(start, "start")
        command = f".TRAN {step} {stop}" + (f" {start}" if start != "0" else "")
        return self.simulate(command, print_vars=print_vars, output_specs=output_specs,
                             keep_run_dir=keep_run_dir, timeout=timeout, precision=precision)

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
        precision: int | None = None,
    ) -> SolveResult:
        """Run a native AC sweep."""
        values = [
            _validate_non_empty_string(value, name)
            for value, name in ((sweep_type, "sweep_type"), (points, "points"),
                                (start_freq, "start_freq"), (stop_freq, "stop_freq"))
        ]
        return self.simulate(".AC " + " ".join(values), print_vars=print_vars,
                             output_specs=output_specs, keep_run_dir=keep_run_dir, timeout=timeout, precision=precision)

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
        precision: int | None = None,
    ) -> SolveResult:
        """Run a native DC source sweep."""
        values = [
            _validate_non_empty_string(value, name)
            for value, name in ((source_name, "source_name"), (start, "start"),
                                (stop, "stop"), (step, "step"))
        ]
        return self.simulate(".DC " + " ".join(values), print_vars=print_vars,
                             output_specs=output_specs, keep_run_dir=keep_run_dir, timeout=timeout, precision=precision)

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
