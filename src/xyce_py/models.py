from __future__ import annotations

from collections.abc import Hashable, Mapping
from copy import deepcopy
from pathlib import Path
from dataclasses import dataclass
from typing import TYPE_CHECKING

import networkx as nx
import pandas as pd

from ._spice import FrozenMapping
from .elements import BehavioralSource
from .measurements import MeasurementResult
from .outputs import OutputArtifact, native_waveform_columns
from ._solutions import node_voltage_updates_from_waveforms, translated_column_name

if TYPE_CHECKING:
    from .project import XyceProjectResult


def _copy_graph(graph: nx.MultiDiGraph) -> nx.MultiDiGraph:
    # Node keys are identities, while all associated data belongs to the snapshot.
    memo = {id(node): node for node in graph}
    # Renderers can own non-copyable resources. Compilation resolves them on the copy.
    for _, _, data in graph.edges(data=True):
        for element in data.get("elements", ()):
            if isinstance(element, BehavioralSource) and callable(element.equation):
                memo[id(element.equation)] = element.equation
    return deepcopy(graph, memo)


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
    def run_dir(self) -> Path | None:
        return self.project_result.run_dir

    @property
    def elapsed_sec(self) -> float:
        return self.project_result.elapsed_sec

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
