from __future__ import annotations

import os
import pickle
import sys

import pytest

from xyce_py import (
    BehavioralSource, CircuitGraph, MeasureDirective, OutputSpec, Resistor, VoltageSource, XyceRunError,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def executable(tmp_path):
    path = tmp_path / "Xyce.py"
    path.write_text(f"#!{sys.executable}\n" + r'''
import csv
from pathlib import Path
import re
import sys
text = Path(sys.argv[-1]).read_text()
print("solver stdout")
print("solver stderr", file=sys.stderr)
if ".FAIL" in text:
    sys.exit(3)
match = re.search(r"(?m)^V_\S+\s+\S+\s+\S+\s+DC\s+(\S+)", text)
voltage = float(match.group(1)) if match else 1.0
for line in text.splitlines():
    if line.upper().startswith(".PRINT"):
        output = re.search(r"FILE=(\S+)", line).group(1)
        variables = re.sub(r"^.*?FILE=\S+\s+(?:PRECISION=\d+\s+)?", "", line).split()
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        values = [voltage if "N_1" in variable else voltage / 2 for variable in variables]
        with target.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(variables)
            writer.writerow(values)
for analysis, name in re.findall(r"(?mi)^\.MEASURE\s+(TRAN|AC|DC)\s+(\S+)", text):
    extension = {"TRAN": "mt0", "AC": "ma0", "DC": "ms0"}[analysis.upper()]
    with Path("circuit.cir." + extension).open("a") as handle:
        handle.write(name + " = 5.000000e-01\n")
Path("notes.txt").write_text("attached diagnostics")
''', encoding="utf-8")
    if os.name == "nt":
        launcher = tmp_path / "Xyce.cmd"
        launcher.write_text(f'@"{sys.executable}" "{path}" %*\n', encoding="utf-8")
        return str(launcher)
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def graph(executable, tmp_path):
    graph = CircuitGraph(xyce_path=executable, base_out_dir=tmp_path / "runs")
    graph.add_node("gnd", is_ground=True)
    graph.add_branch("vin", "gnd", [VoltageSource("src", 10)])
    graph.add_branch("vin", "out", [Resistor("r1", 1000)])
    graph.add_branch("out", "gnd", [Resistor("r2", 1000)])
    return graph


@pytest.mark.parametrize("command, print_type", [
    (".OP", "DC"), (".TRAN 1u 1m", "TRAN"),
    (".AC DEC 10 1 1e6", "AC"), (".DC V_src 1 3 1", "DC"),
    ("  .op  ", "DC"),
])
def test_simulation_uses_project_and_loads_declared_waveforms(graph, command, print_type):
    result = graph.simulate(command)
    assert f".PRINT {print_type} FORMAT=CSV FILE=output.csv V(N_1) V(N_2)" in result.netlist
    assert result.netlist.count(".PRINT") == 1
    assert result.netlist.count("\n.END\n") == 1
    assert result.waveforms.iloc[0].tolist() == [10, 5]
    assert result.stdout.strip() == "solver stdout"
    assert result.stderr.strip() == "solver stderr"
    assert result.elapsed_sec == result.project_result.execution.elapsed_sec
    assert not result.run_dir.exists()
    assert result.output("waveforms").frame is result.waveforms


def test_optional_attachments_are_loaded_before_cleanup(graph):
    result = graph.simulate_op(output_specs=[OutputSpec.text("notes", "notes.txt")])
    assert result.output("notes").text == "attached diagnostics"
    assert not result.run_dir.exists()


def test_kept_runs_use_distinct_directories(graph):
    first = graph.simulate_op(keep_run_dir=True)
    second = graph.simulate_op(keep_run_dir=True)
    assert first.run_dir != second.run_dir
    assert (first.run_dir / "circuit.cir").exists()


def test_same_mapping_renders_print_behavior_measurement_and_initial_condition(graph):
    graph.add_branch("behavior", "gnd", [
        BehavioralSource("b", lambda n: f"V({n['out']})", "V"),
    ])
    graph.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['out']})")
    graph.add_directive(lambda n: f".IC V({n['out']})=0")
    result = graph.simulate_transient(
        "1u", "1m", print_vars=lambda n: iter([f"V({n['out']})", f"V({n['vin']},{n['out']})"])
    )
    assert "B_b N_3 0 V={V(N_2)}" in result.netlist
    assert ".IC V(N_2)=0" in result.netlist
    assert result.netlist.count(".MEASURE TRAN peak MAX V(N_2)") == 1
    assert list(result.waveforms.columns) == ["V(N_2)", "V(N_1,N_2)"]
    assert result.measurements()["peak"].value == 0.5
    restored = pickle.loads(pickle.dumps(result))
    assert restored.netlist == result.netlist
    assert restored.waveforms.equals(result.waveforms)


def test_repeat_solves_preserve_historical_graphs_and_unsampled_nodes(graph):
    source = graph.G.edges["vin", "gnd", 0]["elements"][0]
    source.dc_value = 2
    first = graph.simulate_op()
    source.dc_value = 8
    second = graph.simulate_op(print_vars=lambda n: [f"V({n['vin']})"])
    assert first.solved_graph().nodes["vin"]["solved_voltage"] == 2
    assert second.solved_graph().nodes["vin"]["solved_voltage"] == 8
    assert "solved_voltage" not in second.solved_graph().nodes["out"]
    assert first.original_graph.edges["vin", "gnd", 0]["elements"][0].dc_value == 2
    assert "DC 2" in first.netlist
    assert all("solved_voltage" not in data for _, data in graph.G.nodes(data=True))


def test_result_graphs_and_project_outputs_are_isolated(graph):
    result = graph.simulate_op()
    graph.G.edges["vin", "gnd", 0]["elements"][0].dc_value = 99
    assert result.original_graph.edges["vin", "gnd", 0]["elements"][0].dc_value == 10
    result.expanded_graph.edges["vin", "gnd", 0]["elements"][0].dc_value = 7
    assert result.original_graph.edges["vin", "gnd", 0]["elements"][0].dc_value == 10


def test_project_failure_keeps_evidence_without_graph_updates(graph):
    graph.add_directive(".FAIL")
    with pytest.raises(XyceRunError) as caught:
        graph.simulate_op()
    error = caught.value
    assert error.returncode == 3
    assert error.run_dir.exists()
    assert "solver stdout" in error.stdout
    assert all("solved_voltage" not in data for _, data in graph.G.nodes(data=True))


@pytest.mark.parametrize("command", ["OP", ".NOISE V(N_1) V_src DEC 10 1 1e6", "", " "])
def test_invalid_analysis_does_not_launch(graph, command):
    with pytest.raises((TypeError, ValueError)):
        graph.simulate(command)
    assert not graph.base_out_dir.exists()


@pytest.mark.parametrize("variables", [[], (), "V(N_1)", [3], [""]])
def test_invalid_print_variables_fail_before_launch(graph, variables):
    with pytest.raises((TypeError, ValueError)):
        graph.simulate_op(print_vars=variables)
    assert not graph.base_out_dir.exists()


def test_legacy_simulate_and_inplace_are_removed(graph):
    with pytest.raises(TypeError):
        graph.simulate("OP", ".OP")
    with pytest.raises(TypeError):
        graph.simulate_op(inplace=True)


@pytest.mark.parametrize("method,args,cmd,analysis,suffix", [
    ("simulate_op", (), ".OP", "DC", "ms0"),
    ("simulate_transient", ("1u", "1m", "1n"), ".TRAN 1u 1m 1n", "TRAN", "mt0"),
    ("simulate_ac", ("LIN", "5", "1", "10"), ".AC LIN 5 1 10", "AC", "ma0"),
    ("simulate_dc", ("V_src", "1", "3", "1"), ".DC V_src 1 3 1", "DC", "ms0"),
])
def test_shortcuts_select_measurements_and_print_precision(graph, method, args, cmd, analysis, suffix):
    for kind in ("TRAN", "AC", "DC"):
        graph.add_measurement(kind, "peak", lambda n: f"MAX V({n['out']})")
        graph.add_directive(MeasureDirective(kind, "low", "MIN V(N_1)"))
    result = getattr(graph, method)(*args, precision=16)
    assert cmd in result.netlist
    assert "FILE=output.csv PRECISION=16 V(N_1)" in result.netlist
    assert result.netlist.count(".MEASURE") == 2
    assert f".MEASURE {analysis} peak MAX V(N_2)" in result.netlist
    assert f".MEASURE {analysis} low MIN V(N_1)" in result.netlist
    assert result.output("measurements").path.name == f"circuit.cir.{suffix}"


@pytest.mark.parametrize("call", [
    lambda g: g.simulate_transient("", "1m"),
    lambda g: g.simulate_transient("1u", ""),
    lambda g: g.simulate_transient("1u", "1m", ""),
    lambda g: g.simulate_ac("", "5", "1", "10"),
    lambda g: g.simulate_ac("LIN", "", "1", "10"),
    lambda g: g.simulate_ac("LIN", "5", "", "10"),
    lambda g: g.simulate_ac("LIN", "5", "1", ""),
    lambda g: g.simulate_dc("", "1", "3", "1"),
    lambda g: g.simulate_dc("V_src", "", "3", "1"),
    lambda g: g.simulate_dc("V_src", "1", "", "1"),
    lambda g: g.simulate_dc("V_src", "1", "3", ""),
])
def test_shortcut_inputs_are_validated_before_launch(graph, call):
    with pytest.raises((TypeError, ValueError)):
        call(graph)
    assert not graph.base_out_dir.exists()


def test_projection_rejects_stale_unsampled_voltage(graph):
    graph.G.nodes["out"]["solved_voltage"] = 8
    result = graph.simulate_op(print_vars=lambda n: [f"V({n['vin']})"])
    with pytest.raises(RuntimeError, match="solved_voltage"):
        result.solved_graph()
