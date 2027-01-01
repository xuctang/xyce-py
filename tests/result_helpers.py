from pathlib import Path

import networkx as nx

from xyce_py import SolveResult, XyceProcessResult, XyceProject, XyceProjectResult


def waveform_result(frame, mapping, graph=None):
    if graph is None:
        graph = nx.MultiDiGraph()
    execution = XyceProcessResult((), Path("."), 0, "", "", 0.0)
    project = XyceProjectResult(XyceProject("* deck"), execution, {"waveforms": frame}, None)
    return SolveResult(graph, graph.copy(), "", mapping, project)
