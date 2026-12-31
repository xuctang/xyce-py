from pathlib import Path

import networkx as nx

from xyce_py import OutputArtifact, OutputSpec, SolveResult, XyceProcessResult, XyceProjectResult


def waveform_result(frame, mapping, graph=None):
    if graph is None:
        graph = nx.MultiDiGraph()
    execution = XyceProcessResult((), Path("."), 0, "", "", 0.0)
    artifact = OutputArtifact(OutputSpec.csv("waveforms", "output.csv"), Path("output.csv"), True, frame=frame)
    project = XyceProjectResult(execution, {"waveforms": artifact})
    return SolveResult(graph, graph.copy(), "", mapping, project)
