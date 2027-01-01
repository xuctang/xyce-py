# xyce-py

Build a circuit in Python, run [Sandia Xyce](https://xyce.sandia.gov/), and inspect a pandas waveform table. You can also run an existing deck in place or submit exact netlist text with named output files.

## Install

Use Python 3.11 or newer. These examples use the 2.x API.

- From the `v2` checkout, run `python -m pip install .` at the repository root. The local guides are in `docs/` and the notebooks in `examples/`.
- For a published 2.x release, run `python -m pip install "xyce-py>=2,<3"`. See the [2.0 migration guide](https://github.com/xuctang/xyce-py/blob/v2.0.0/docs/migration.md) for interface changes.

## Quick Start

Compilation works without a simulator installation. A single compilation gives you the node mapping and the netlist body for the same circuit.

```python
from xyce_py import CircuitGraph, PrintDirective, Resistor, VoltageSource

g = CircuitGraph()
g.add_node("ground", is_ground=True)
g.add_branch("in", "ground", [VoltageSource("supply", 10)])
g.add_branch("in", "out", [Resistor("top", 1000)])
g.add_branch("out", "ground", [Resistor("bottom", 1000)])
body = g.compile_body()
out = body.user_to_spice_node["out"]
project = body.to_project([
    ".OP", PrintDirective("DC", [f"V({out})"], file="divider.csv", precision=17)
])
netlist = project.netlist
print(netlist)
```

## Configure Xyce

Install [Xyce separately](https://xyce.sandia.gov/downloads/executables/). Add its executable directory to PATH and verify it with `Xyce -v`. Use `find_xyce_executable()` to inspect discovery. It checks PATH first, then known installation directories.

To select a specific installation, pass `xyce_path` to `simulate`, `run`, `sweep` or `run_xyce`. A bare string such as `"Xyce"` searches PATH. A path object or a string such as `"./bin/Xyce"` selects a file from the caller's working directory. Absolute paths also work.

## Run with Xyce

```python
from xyce_py import CircuitGraph, Resistor, VoltageSource

g = CircuitGraph()
g.add_node("gnd", is_ground=True)
g.add_branch("in", "gnd", [VoltageSource("s", 10)])
g.add_branch("in", "out", [Resistor("r1", 1000)])
g.add_branch("out", "gnd", [Resistor("r2", 1000)])
result = g.simulate(".OP")
print(result.translated_waveforms())
assert result.solved_graph(row=0).nodes["out"]["solved_voltage"] == 5
```

## Transient response

```python
from xyce_py import Capacitor, CircuitGraph, Resistor, VoltageSource

g = CircuitGraph()
g.add_node("gnd", is_ground=True)
g.add_branch("in", "gnd", [VoltageSource("s", 0, transient="PULSE(0 1 5u 1u 1u 10u 25u)")])
g.add_branch("in", "out", [Resistor("r", 1000)])
g.add_branch("out", "gnd", [Capacitor("c", "1n")])
g.add_directive(".OPTIONS MEASURE MEASDGT=16")
g.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['out']})")
result = g.simulate(".TRAN 1u 25u", precision=17, print_vars=lambda n: [f"V({n['out']})"])
print(result.translated_waveforms())
print(result.measurements()["PEAK"].value)
```

Use `precision` for waveform digits and `MEASDGT` for measurement digits. Omitting either keeps the corresponding Xyce default. Neither setting controls the integration step. Fast edges may round to the same printed time, and a native step can restart the time axis. Keep all samples in order.

Use TIME for physical time. A row index selects a sample on Xyce's adaptive grid.

## Files and failures

A run uses a private temporary directory and removes it after loading the declared outputs. Pass `run_dir="runs/a"` to keep every file. The directory must be new or empty, so files of two runs never mix. A failed run keeps its files in either case. Inspect `XyceRunError.run_dir`, `stdout` and `stderr`.

Graph measurements load all numbered reports before cleanup, including those produced by a step inside an include file. With multiple steps, select one by its original step number, for example `result.measurements("measurements[2]")`. A `TRAN_CONT` measurement named `Edge` has its own report. Read all crossings with `parse_measurement_records(result.output("measurements.edge").text)`. See the [migration guide](https://github.com/xuctang/xyce-py/blob/v2.0.0/docs/migration.md) for explicit output selection.

## Existing files and advanced analyses

A project runs exact netlist text. A sweep runs it once per parameter mapping and yields the outcomes in order.

```python
from xyce_py import OutputSpec, XyceProject

project = XyceProject("""* divider
V1 in 0 10
R1 in out {RTOP}
R2 out 0 1000
.PARAM RTOP=9000
.OP
.PRINT DC FORMAT=CSV FILE=v.csv V(out)
.END
""", [OutputSpec("v", "v.csv")])
for run in project.sweep([{"RTOP": 1000}, {"RTOP": 3000}], max_workers=2):
    print(run.parameters, run.result.output("v").frame.iloc[0, 0])
```

The values of a point replace top-level `.PARAM` and `.GLOBAL_PARAM` definitions of the same name, also in included files. Parameters inside a subcircuit keep their scope.

Use `run_xyce(["physical.cir"], cwd=stage_dir)` to run a file where it is, with its name, relative includes and working directory. Inspect the return code before using partial files. A project runs its text as `circuit.cir` in the run directory, so give includes as absolute paths. Raw netlists can write files beyond the declared outputs. Use trusted decks.

From the shell, run `xyce-py run model.cir --csv-output waves wave.csv` for a deck that prints to wave.csv. Use `xyce-py run --help` for text and optional output flags.

[Examples](https://github.com/xuctang/xyce-py/blob/v2.0.0/examples/README.md) · [API reference](https://github.com/xuctang/xyce-py/blob/v2.0.0/docs/api-reference.md) · [Analysis choices](https://github.com/xuctang/xyce-py/blob/v2.0.0/docs/capability-matrix.md) · [Migration](https://github.com/xuctang/xyce-py/blob/v2.0.0/docs/migration.md) · [Contributing](https://github.com/xuctang/xyce-py/blob/v2.0.0/CONTRIBUTING.md)
