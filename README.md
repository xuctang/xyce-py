# xyce-py

Build a circuit in Python, run [Sandia Xyce](https://xyce.sandia.gov/), and read the results as pandas tables. You can also run existing netlists, unchanged or once per set of parameters.

| You have | Use | You get |
| --- | --- | --- |
| A circuit, without a solver | `graph.compile_body()` | Netlist lines and the names of the nodes |
| A circuit and a `.OP`, `.TRAN`, `.AC`, `.DC` or `.NOISE` analysis | `graph.simulate(".TRAN 1u 1m")` | Waveforms, measurements and voltages by node |
| A circuit and any other analysis | `graph.compile_body().to_project([...])` | A project, as in the next row |
| The text of a netlist | `XyceProject(text, outputs).run()` | The declared tables, texts and measurements |
| A project and sets of parameters | `project.sweep(points)` | One result or error per set, in order |
| A file to run where it is | `run_xyce(["model.cir"], cwd=folder)` | Exit code, logs and time |
| A file and a shell | `xyce-py run model.cir` | A summary as JSON |

## Install

```bash
python -m pip install "xyce-py>=2,<3"
```

Use Python 3.11 or newer. Wheels exist for Linux (x86-64, ARM), macOS (Apple silicon, Intel) and Windows (x86-64). Elsewhere, and for `python -m pip install .` in a checkout, pip builds the package with [Rust](https://rustup.rs/) 1.95 or newer. The [changelog](https://github.com/xuctang/xyce-py/blob/v2.0.0/CHANGELOG.md) lists what replaces the 1.x interface.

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
    ".OP", PrintDirective("DC", [f"V({out})"], name="divider", precision=17)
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
assert result.node_voltages() == {"in": 10, "out": 5}
```

## Transient response

```python
from xyce_py import Capacitor, CircuitGraph, MeasureDirective, Resistor, VoltageSource

g = CircuitGraph()
g.add_node("gnd", is_ground=True)
g.add_branch("in", "gnd", [VoltageSource("s", 0, transient="PULSE(0 1 5u 1u 1u 10u 25u)")])
g.add_branch("in", "out", [Resistor("r", 1000)])
g.add_branch("out", "gnd", [Capacitor("c", "1n")])
g.add_directive(".OPTIONS MEASURE MEASDGT=16")
result = g.simulate(
    ".TRAN 1u 25u", precision=17, print_vars=lambda n: [f"V({n['out']})"],
    directives=[lambda n: MeasureDirective("TRAN", "peak", f"MAX V({n['out']})")],
)
print(result.translated_waveforms())
print(result.measurements()["PEAK"].value)
```

Use `precision` for waveform digits and `MEASDGT` for measurement digits. Omitting either keeps the corresponding Xyce default. Neither setting controls the integration step. Fast edges may round to the same printed time, and a native step can restart the time axis. Keep all samples in order.

Results use the node keys of your circuit. `translated_waveforms()` puts them in the column labels, and `node_voltages(row=-1)` returns the voltages of one row. `result.waveforms` keeps the labels of Xyce, and `result.project.netlist` is the solved text. For a point of a sweep, `project.netlist_for_point(run.parameters)` is. Use TIME for physical time, because rows follow Xyce's adaptive grid.

## Other analyses and steps

Functions in `print_vars` and `directives` receive the SPICE name of every node, so `n['out']` names your node `"out"`. Plain text uses SPICE names directly.

`simulate` writes one analysis. For any other, such as `.HB`, or for `.STEP`, pass the native lines to `g.compile_body().to_project([...])`. Its `run` and `sweep` return the same kind of result. `add_directive` adds to the circuit, and `directives` belongs to one run.

With several steps, select one by its number, for example `result.measurements(step=2)`. A continuous measurement such as `TRAN_CONT` named `Edge` has a report of its own, and `result.outputs["edge"][0]` lists all its crossings in file order. A Fourier measurement (`FOUR`) has no single value. Its `value_text` is the table.

Xyce owns all defaults, including GMIN. To set one, use for example `OptionsDirective("DEVICE", {"GMIN": "1e-8"})`. Xyce also decides whether the circuit can be solved. `g.validate_connectivity()` only reports parts that no element connects. `g.expanded_graph()` is a copy of the topology `g.G` in which the junctions inside series branches are nodes too.

## Files and failures

A run uses a private temporary directory and removes it after loading the declared outputs. Pass `run_dir="runs/a"` to keep every file. The directory must be new or empty, so files of two runs never mix. A failed run keeps its files in either case. Inspect `XyceRunError.run_dir`, `stdout` and `stderr`.

A timeout or Ctrl-C stops Xyce together with the processes that it started.

## Native netlists and sweeps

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
with project.sweep([{"RTOP": 1000}, {"RTOP": 3000}], max_workers=2) as runs:
    for run in runs:
        print(run.parameters, run.result.outputs["v"].iloc[0, 0])
```

The values of a point replace top-level `.PARAM` and `.GLOBAL_PARAM` definitions of the same name, also in included files. Parameters inside a subcircuit keep their scope. `points` is any iterable of mappings, so a grid comes from `itertools.product`. Points are independent. Where each solution should start from the previous one, use one native `.DC DATA` analysis.

`random_points({"RTOP": UniformDistribution(900, 1100)}, 500, seed=1)` draws seeded uniform or normal points for a sweep. For other distributions or correlated parameters, sweep points from your own generator, for example NumPy.

To solve one point again, sweep it alone with `project.sweep([run.parameters])`. `result.project` has the values of the netlist, not those of the point.

To end a sweep early, leave the `with` block or call `runs.close()`, which lets the running points finish, or call `runs.stop()`, which stops them at once. An error in the block or an invalid point stops them too.

A project runs its text as `circuit.cir` in the run directory, so give includes as absolute paths. On Windows, Xyce finds them only under ASCII paths. `run_xyce` runs a file with its own name, relative includes and working directory. Check the return code before using partial files. A netlist can write files beyond the declared outputs, so use netlists that you trust.

From the shell, run `xyce-py run model.cir --csv-output waves wave.csv` for a netlist that prints to wave.csv. Add `--run-dir runs/a` to keep the files of a successful run. `xyce-py run --help` shows the options for text, measurements and optional files.

## More

- [API reference](https://github.com/xuctang/xyce-py/blob/v2.0.0/docs/api-reference.md)
- Notebooks, which check their own results: [graph quick start](https://github.com/xuctang/xyce-py/blob/v2.0.0/examples/01_circuitgraph_quickstart.ipynb), [continuation with native text](https://github.com/xuctang/xyce-py/blob/v2.0.0/examples/02_native_continuation.ipynb), [design sweeps](https://github.com/xuctang/xyce-py/blob/v2.0.0/examples/03_sweeps_for_design_analysis.ipynb)
- [Contributing](https://github.com/xuctang/xyce-py/blob/v2.0.0/CONTRIBUTING.md)
