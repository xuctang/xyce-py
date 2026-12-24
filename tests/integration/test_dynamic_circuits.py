"""Circuit-level checks for native paths, parameter identity and output lifetime."""
import math
import pickle

import pytest

from xyce_py import (
    CircuitGraph, Resistor, VoltageSource, OutputSpec, XyceProject,
    read_csv_output, run_xyce,
)

pytestmark = pytest.mark.xyce


def test_existing_deck_keeps_joint_continuation_path(tmp_path, xyce_path_or_skip):
    deck = tmp_path / "physical.cir"
    deck.write_text("""* joint continuation
V_BIAS_A bias_a 0 0
V_BIAS_B bias_b 0 0
V_BIAS_C bias_c 0 0
V_BIAS_D bias_d 0 0
B_sum out 0 V={V(bias_a)+V(bias_b)+V(bias_c)+V(bias_d)}
R1 out 0 1
.OP
.DC DATA=continuation
.DATA continuation
+ V_BIAS_A V_BIAS_B V_BIAS_C V_BIAS_D
+ 0 1 2 3
+ 0.5 0.25 0 1
+ 1 0 0 0
.ENDDATA
.PRINT DC FORMAT=CSV PRECISION=16 FILE=step.csv V(bias_a) V(bias_b) V(bias_c) V(bias_d) V(out) I(V_BIAS_A)
.END
""")
    original = deck.read_bytes()
    proc = run_xyce([deck.name], xyce_path=xyce_path_or_skip, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert deck.read_bytes() == original
    assert not (tmp_path / "circuit.cir").exists()
    frame = read_csv_output(tmp_path / "step.csv")
    assert frame["V(BIAS_A)"].tolist() == [0, 0.5, 1]
    assert frame["V(OUT)"].tolist() == [6, 1.75, 1]
    assert frame["I(V_BIAS_A)"].tolist() == [0, 0, 0]


def test_initial_charge_and_differential_voltage(tmp_path, xyce_path_or_skip):
    project = XyceProject("rc", """* RC
V1 in 0 1
R1 in out 1k
C1 out 0 1u IC=0
.OPTIONS TIMEINT RELTOL=1e-7 ABSTOL=1e-10 BREAKPOINTS=0.0005
.TRAN 1u 1m 0 1u UIC
.PRINT TRAN FORMAT=CSV PRECISION=16 FILE=trace.csv V(in,out) V(out) V(in)
.END
""", (OutputSpec.csv("rc", "trace.csv"),))
    frame = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path,
                        keep_run_dir=False).output("rc").frame
    assert min(abs(frame.TIME - 0.0005)) < 1e-12
    assert frame["V(OUT)"].iloc[-1] == pytest.approx(1 - math.exp(-1), abs=1e-5)
    assert (frame["V(IN,OUT)"] + frame["V(OUT)"]).tolist() == pytest.approx(frame["V(IN)"].tolist())


def test_mutating_source_does_not_change_history(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path=xyce_path_or_skip, base_out_dir=str(tmp_path))
    graph.add_node("g", True)
    source = VoltageSource("s", 2)
    graph.add_branch("a", "g", [source])
    graph.add_branch("b", "a", [Resistor("r", 1)])
    graph.add_branch("b", "g", [Resistor("q", 1)])
    first = graph.simulate_op(print_vars=lambda n: [f"V({n['a']})"])
    source.dc_value = 8
    second = graph.simulate_op(print_vars=lambda n: [f"V({n['b']})"])
    old = pickle.loads(pickle.dumps(first)).solved_graph()
    assert old["a"]["g"][0]["elements"][0].dc_value == 2
    assert old.nodes["a"]["solved_voltage"] == 2
    assert "solved_voltage" not in second.solved_graph().nodes["a"]
    assert second.solved_graph().nodes["b"]["solved_voltage"] == 4


def test_step_preserves_each_measurement_and_time_restart(tmp_path, xyce_path_or_skip):
    project = XyceProject("steps", """* stepped divider
V1 in 0 1
R1 in out 1
R2 out 0 2
.STEP R1 1 3 1
.TRAN 1m 2m
.MEASURE TRAN peak MAX V(out)
.PRINT TRAN FORMAT=CSV FILE=t.csv V(out)
.END
""", (OutputSpec.csv("waves", "t.csv"),
      *(OutputSpec.text(str(i), f"circuit.cir.mt{i}") for i in range(3))))
    result = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert [result.measurements(str(i))["PEAK"].value for i in range(3)] == pytest.approx(
        [2 / 3, 0.5, 0.4], rel=1e-6)
    assert (result.output("waves").frame.TIME == 0).sum() == 3


@pytest.mark.parametrize(("command", "analysis", "variable", "expected"), [
    (".AC LIN 3 1 10", "AC", "VM", 1),
    (".DC V_src 0 2 1", "DC", "V", 2),
    (".OP", "DC", "V", None),
    (".TRAN 1u 3u", "TRAN", "V", 2),
])
def test_graph_measurement_files(tmp_path, xyce_path_or_skip, command, analysis, variable, expected):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("g", is_ground=True)
    graph.add_branch("a", "g", [VoltageSource("src", 2, "AC 1")])
    graph.add_branch("a", "g", [Resistor("load", 1000)])
    graph.add_measurement(analysis, "peak", lambda nodes: f"MAX {variable}({nodes['a']})")
    result = graph.simulate(command)
    assert result.netlist.count(".MEASURE") == 1
    peak = result.measurements()["PEAK"]
    if expected is None:
        assert peak.value is None and peak.value_text == "FAILED"
    else:
        assert peak.value == pytest.approx(expected)
