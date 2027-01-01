from __future__ import annotations

from pathlib import Path

import pytest

from xyce_py import CircuitGraph, Capacitor, Resistor, VoltageSource, find_xyce_executable


@pytest.fixture(scope="session")
def xyce_path_or_skip() -> str:
    return find_xyce_executable()


@pytest.fixture
def build_voltage_divider(tmp_path):
    def _build(*, xyce_path: str = "Xyce", base_out_dir: Path | None = None) -> CircuitGraph:
        graph = CircuitGraph(
            xyce_path=xyce_path,
            base_out_dir=str(base_out_dir or tmp_path),
        )
        graph.add_node("gnd", is_ground=True)
        graph.add_branch("vin", "gnd", [VoltageSource("src", 10.0)])
        graph.add_branch("vin", "vout", [Resistor("r1", 1000)])
        graph.add_branch("vout", "gnd", [Resistor("r2", 1000)])
        return graph

    return _build


@pytest.fixture
def build_transient_graph(tmp_path):
    def _build(*, xyce_path: str = "Xyce", base_out_dir: Path | None = None) -> CircuitGraph:
        graph = CircuitGraph(
            xyce_path=xyce_path,
            base_out_dir=str(base_out_dir or tmp_path),
        )
        graph.add_node("gnd", is_ground=True)
        graph.add_branch(
            "vin",
            "gnd",
            [VoltageSource("pulse", 0.0, transient="PULSE(0 1 0 1u 1u 5u 10u)")],
        )
        graph.add_branch("vin", "vout", [Resistor("r1", 1000)])
        graph.add_branch("vout", "gnd", [Capacitor("c1", "1u")])
        return graph

    return _build
