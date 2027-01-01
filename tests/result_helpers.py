from pathlib import Path

import networkx as nx

from xyce_py import OutputArtifact, OutputSpec, SolveResult, XyceProcessResult, XyceProject, XyceProjectResult


def waveform_result(frame, mapping, graph=None):
    if graph is None:
        graph = nx.MultiDiGraph()
    execution = XyceProcessResult((), Path("."), 0, "", "", 0.0)
    artifact = OutputArtifact(OutputSpec("waveforms", "output.csv"), Path("output.csv"), True, frame=frame)
    project = XyceProjectResult(XyceProject("* deck"), execution, {"waveforms": artifact}, None)
    return SolveResult(graph, graph.copy(), "", mapping, project)
