from __future__ import annotations

import pytest

from xyce_py import CircuitGraph, RawNTerminalDevice, VoltageSource


pytestmark = pytest.mark.xyce


def test_eleven_terminal_template_preserves_circuit_connectivity(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    graph.add_node("gnd", is_ground=True)
    for index in range(10):
        graph.add_branch(f"input_{index}", "gnd", [VoltageSource(f"src_{index}", index + 1)])
    # Unequal resistances and source voltages make terminal miswiring observable.
    graph.add_subcircuit("\n".join([
        ".SUBCKT SUM " + " ".join(f"p{index}" for index in range(11)),
        *(f"R{index} p{index} p10 {1000 * (index + 1)}" for index in range(10)),
        "RLOAD p10 0 1000",
        ".ENDS",
    ]))
    graph.add_device(
        RawNTerminalDevice("sum", "SUM", 11,
            "X_$name " + " ".join(f"${{n{index}}}" for index in range(11)) + " $model_name"),
        [*(f"input_{index}" for index in range(10)), "out"],
    )
    result = graph.simulate_op()
    expected = sum((index + 1) / (1000 * (index + 1)) for index in range(10)) / (
        sum(1 / (1000 * (index + 1)) for index in range(10)) + 1 / 1000
    )
    assert result.translated_waveforms().iloc[0]["V(out)"] == pytest.approx(expected, rel=1e-7)
