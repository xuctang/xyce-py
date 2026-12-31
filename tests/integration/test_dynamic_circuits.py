"""Circuit-level checks for native paths, parameter identity and output lifetime."""
import math
import pickle

import numpy as np
import pytest

from xyce_py import (
    CircuitGraph, Resistor, VoltageSource, OutputSpec, XyceProject, MeasureDirective,
    BehavioralSource, Subcircuit, RawTwoTerminalElement, PrintDirective,
    read_csv_output, run_xyce, parse_measurement_records,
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


def test_continuation_keeps_the_selected_nonlinear_branch(tmp_path, xyce_path_or_skip):
    # v**3 - v - x has three roots at x=0. The two outer endpoints
    # each have a single real root, fixing opposite continuation paths.
    def solve(values):
        rows = "".join(f"+ {v}\n" for v in values)
        project = XyceProject("roots", f"""* cubic
Vx x 0 0
B1 v 0 I={{V(v)*V(v)*V(v)-V(v)-V(x)}}
.DC DATA=path
.DATA path
+ Vx
{rows}.ENDDATA
.PRINT DC FORMAT=CSV FILE=roots.csv PRECISION=16 V(x) V(v)
.END
""", (OutputSpec.csv("roots", "roots.csv"),))
        frame = project.run(base_out_dir=tmp_path, xyce_path=xyce_path_or_skip).output("roots").frame
        x, v = frame["V(X)"], frame["V(V)"]
        assert x.tolist() == values
        # Residual at Xyce's default DC convergence settings.
        assert (v**3 - v).tolist() == pytest.approx(values, abs=1e-5)
        return v[x == 0].item()

    path = [-0.6, -0.4, -0.2, 0, 0.2, 0.4, 0.6]
    assert solve(path) < 0 < solve(path[::-1])


def test_nonlinear_rc_with_graph_renderer(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("g", True)
    graph.add_branch("in", "g", [VoltageSource("s", 1)])
    graph.add_branch("in", "out", [Resistor("r", 1000)])
    graph.add_branch("out", "g", [RawTwoTerminalElement("c", "C_$name $node_pos $node_neg 1u IC=0")])
    graph.add_branch("out", "g", [
        BehavioralSource("b", lambda n: f"1e-3*V({n['out']})*V({n['out']})", "I")
    ])
    graph.add_directive(".OPTIONS TIMEINT RELTOL=1e-6 ABSTOL=1e-10")
    result = graph.simulate(".TRAN 1u 1m 0 1u UIC", precision=16)
    frame = result.translated_waveforms()
    # In milliseconds du/ds = 1 - u - u**2, u(0) = 0.
    a, b = (math.sqrt(5)-1)/2, -(math.sqrt(5)+1)/2
    decay = np.exp(-math.sqrt(5) * frame.TIME / 1e-3)
    assert frame.TIME.iloc[-1] == pytest.approx(1e-3)
    assert frame["V(out)"].to_numpy() == pytest.approx(
        (a*(1-decay)/(1-(a/b)*decay)).to_numpy(), abs=1e-6
    )


def test_internal_ground_of_single_terminal_subcircuit(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("g", True)
    graph.add_directive(".SUBCKT SRC p")
    graph.add_parameter("gain", 2)
    graph.add_directive("Vsrc p 0 DC {gain}\n.ENDS SRC")
    graph.add_parameter("gain", 3)
    graph.add_branch("ref", "g", [VoltageSource("ref", "{gain}")])
    graph.add_device(Subcircuit("u", "SRC", 1), ["out"])
    nodes = graph.simulate_op().solved_graph().nodes
    assert nodes["out"]["solved_voltage"] == 2
    assert nodes["ref"]["solved_voltage"] == 3


@pytest.mark.parametrize("initial", [0.2, 0.8])
def test_isolated_capacitors_keep_their_initial_charge(tmp_path, xyce_path_or_skip, initial):
    p = XyceProject("charge", f"""* isolated midpoint
V1 a 0 1
C1 a x 1n
C2 x 0 1n
.IC V(a)=1 V(x)={initial}
.TRAN 1u 10u UIC
.PRINT TRAN FORMAT=CSV FILE=x.csv V(x)
.END
""", [OutputSpec.csv("x", "x.csv")])
    frame = p.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path).output("x").frame
    assert frame.TIME.iloc[-1] == pytest.approx(1e-5)
    np.testing.assert_allclose(frame["V(X)"], initial)


@pytest.mark.parametrize("value", [np.float16(1.1), np.float32(1.2)])
def test_same_scalar_has_zero_differential_voltage(tmp_path, xyce_path_or_skip, value):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("g", True)
    graph.add_parameter("ref", value)
    graph.add_branch("a", "g", [VoltageSource("v", value)])
    graph.add_branch("b", "g", [VoltageSource("ref", "{ref}")])
    r = graph.simulate_op(print_vars=lambda n: [f"V({n['a']},{n['b']})"], precision=17)
    assert r.waveforms.iloc[0, 0] == pytest.approx(0)


def test_included_step_reports_survive_cleanup(tmp_path, xyce_path_or_skip):
    include = tmp_path / "steps.inc"
    include.write_text(".STEP V_src 1 3 1\n")
    g = CircuitGraph(xyce_path_or_skip, tmp_path)
    g.add_node("g", True)
    g.add_branch("a", "g", [VoltageSource("src", 1)])
    g.add_branch("a", "g", [Resistor("load", 1000)])
    g.add_directive(f'.INCLUDE "{include}"')
    g.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['a']})")
    r = g.simulate_transient("1u", "2u")
    assert not r.run_dir.exists()
    assert (r.waveforms.TIME == 0).sum() == 3
    assert [r.measurements(f"measurements[{i}]")["PEAK"].value for i in range(3)] == [1, 2, 3]
    with pytest.raises(ValueError):
        r.measurements()
    # Selecting a report explicitly remains a subset, even with native STEP.
    p = g.compile_project("one", [".TRAN 1u 2u", PrintDirective("TRAN", ["V(N_1)"])],
                          [OutputSpec.text("last", "circuit.cir.mt2")])
    result = p.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert set(result.outputs) == {"waveforms", "last"}
    assert result.measurements("last")["PEAK"].value == 3


def test_continuous_events_keep_repeated_names(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("g", True)
    graph.add_branch("a", "g", [VoltageSource("src", 0, "PULSE(0 1 1u 1n 1n 1u 2u)")])
    graph.add_branch("a", "g", [Resistor("r", 10)])
    graph.add_directive(MeasureDirective("TRAN_CONT", "Count", "WHEN V(N_1)=0.5"))
    graph.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['a']})")
    assert graph.simulate_op().solved_graph().nodes["a"]["solved_voltage"] == pytest.approx(0)
    result = graph.simulate(".TRAN 1u 6u", output_specs=[
        OutputSpec.text("events", "circuit.cir_count.mt0"),
    ])
    assert result.measurements()["PEAK"].value == pytest.approx(1)
    events = parse_measurement_records(result.output("events").text)
    assert [record.name for record in events] == ["COUNT"] * 5
    assert [record.value for record in events] == pytest.approx(
        [1.0005e-6, 2.0015e-6, 3.0005e-6, 4.0015e-6, 5.0005e-6]
    )


def test_graph_stepped_crossings_survive_cleanup(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("g", True)
    graph.add_branch("a", "g", [VoltageSource("s", 0, "PULSE(0 1 0 1u 1u 1u 5u)")])
    graph.add_branch("a", "g", [Resistor("r", 10)])
    graph.add_directive(".STEP R_r LIST 10 20")
    graph.add_measurement("TR", "peak", lambda n: f"MAX V({n['a']})")
    graph.add_measurement("TRAN_CONT", "Edge", lambda n: f"WHEN V({n['a']})=0.25")
    graph.add_measurement("TRAN_CONT", "Half", lambda n: f"WHEN V({n['a']})=0.5")
    result = graph.simulate_transient("0.1u", "4u")
    assert not result.run_dir.exists()
    for step in (0, 1):
        assert result.measurements(f"measurements[{step}]")["PEAK"].value == pytest.approx(1)
        for name, level in [("edge", 0.25), ("half", 0.5)]:
            records = parse_measurement_records(result.output(f"measurements.{name}[{step}]").text)
            assert [r.name for r in records] == [name.upper()] * 2
            assert [r.value for r in records] == pytest.approx([level * 1e-6, (3 - level) * 1e-6])


def test_print_precision_keeps_fast_edge_times(tmp_path, xyce_path_or_skip):
    graph = CircuitGraph(xyce_path_or_skip, tmp_path)
    graph.add_node("g", True)
    graph.add_branch("a", "g", [VoltageSource("s", 0, "PULSE(0 1 1 1n 1n 1 3)")])
    graph.add_branch("a", "g", [Resistor("r", 1000)])
    graph.add_directive(".OPTIONS MEASURE MEASDGT=16")
    graph.add_measurement("TRAN", "edge", lambda n: f"WHEN V({n['a']})=0.5 RISE=1")
    r = graph.simulate_transient("1m", "1.001", precision=17)
    window = r.waveforms.TIME.between(1, 1+1e-9)
    assert r.waveforms.TIME[window].nunique() > 1
    assert r.measurements()["EDGE"].value == pytest.approx(1.0000000005, rel=0, abs=1e-12)
