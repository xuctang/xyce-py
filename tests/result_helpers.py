from pathlib import Path

from xyce_py import XyceProcessResult, XyceProject, XyceProjectResult


def waveform_result(frame, node_names):
    execution = XyceProcessResult((), Path("."), 0, "", "", 0.0)
    return XyceProjectResult(XyceProject("* deck", node_names=node_names), execution, {"waveforms": frame}, None)
