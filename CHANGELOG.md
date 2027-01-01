# Changelog

All notable public changes to `xyce-py` are documented here.

## 2.0.0 (unreleased)

- Running Xyce and reading its files is now compiled Rust code. Wheels exist for Linux, macOS and Windows. Python 3.11 or newer is required.
- Every run of a circuit returns voltages and labels by the node keys of the circuit.
- A run uses a private directory that is removed after loading, or keeps its files in a new or empty `run_dir`. A failed run always keeps its files.
- A timeout, Ctrl-C or a stopped sweep also ends the processes that the solver started, in every process group of its session.
- A sweep runs several points at a time. The values of a point win over those of the netlist, also in included files.
- Measurements declare their own report. Results hold the records of every step, repeated continuous events and Fourier tables.
- `simulate` also runs `.NOISE`, and takes `precision` for waveform digits. Sources accept native expressions.
- A measurement that Xyce reports as `FAILED` has no value. An empty or cut report and an incomplete Fourier table are errors.
- Node names are compared as Xyce compares them, without the case of ASCII letters only. Two prints that would write the same file are refused on the disk where the run takes place.
- `xyce-py run` removes the files of a successful run unless `--run-dir` is given. In 1.x it kept them in `_xyce_runs`.
- The CSV reader accepts differential, AC and repeated labels. It refuses malformed or cut rows, and all columns are `float64`.
- The compiler no longer sets GMIN. Xyce decides, unless the model sets it. Repeated parameters, options and measurements are left to Xyce as well.

### Replacements for the 1.x interface

| 1.x | 2.0 |
| --- | --- |
| `simulate_op`, `simulate_transient`, `simulate_ac`, `simulate_dc` | `graph.simulate(".OP")`, or a `.TRAN`, `.AC`, `.DC` or `.NOISE` statement |
| `inplace=True` | `networkx.set_node_attributes(graph.G, result.node_voltages(), "solved_voltage")` |
| `solved_graph(row)` | `solved = graph.G.copy()`, then `networkx.set_node_attributes(solved, result.node_voltages(row), "solved_voltage")` |
| `NetlistCompiler` | `graph.compile_body()`, then `to_project(...)` |
| `expanded_graph` | `graph.expanded_graph()`. A hidden node has its native name in `spice_name` |
| `add_model`, `add_options`, `add_subcircuit`, `RawDirective` | `graph.add_directive(text)` |
| `add_parameter`, `add_measurement` | `graph.add_directive(ParameterDirective(...))` or `MeasureDirective(...)` |
| `solver_params` | `OptionsDirective`, in the circuit or in `directives` of one run |
| The built-in GMIN | `OptionsDirective("DEVICE", {"GMIN": "1e-8"})` |
| Third argument of a source, `transient_expr` | `VoltageSource("s", 0, ac=1)`, `VoltageSource("s", 0, transient="SIN(0 1 1k)")` |
| `PrintDirective(..., file="a.csv")` | `PrintDirective(..., name="a")`, which writes `a.csv` and loads it as `outputs["a"]`. For another file name use a native `.PRINT` line and an `OutputSpec` |
| `output_format` | Always CSV. For other formats use native text and an `OutputSpec` |
| `read_measurements` | `result.measurements()`, or `parse_measurement_records(text)` |
| `run_xyce_netlist`, `XyceExecutionResult` | `XyceProject(text, outputs).run()` |
| `XyceWorkflowSpec`, `XyceWorkflowResult`, `XyceWorkflowError` | `run_xyce(args, xyce_path=program, cwd=folder)`, which returns any exit code as a result |
| `expected_outputs` of a workflow | Read the files from `cwd` after checking the exit code, as in the example below |
| `XyceOutputSpec`, `XyceReportSpec` | `OutputSpec`, `PrintDirective`, `MeasureDirective` |
| `XyceFeatureConfig` and the analysis, model and device specs | Native text or circuit elements |
| `base_out_dir`, `run_name`, `target_dir`, `keep_run_dir` | `run_dir` |
| `solve_time_sec` | `elapsed_sec` |
| `SweepParameter`, `SweepPoint` and sweep objects | `project.sweep(points)`, with `run.index` and `run.parameters` |
| `netlist_for_point(point)` | `project.netlist_for_point(run.parameters)` |
| `XyceMonteCarloSweep`, `MonteCarloParameter` | `project.sweep(random_points({"R": UniformDistribution(900, 1100)}, samples, seed))`. The same seed and order give the points of 1.x |
| `xyce-py run --target-dir`, `--base-out-dir`, `--run-name`, `--discard-run-dir`, `--name` | `--run-dir`, or nothing to discard the files |
| `solve_time_sec`, `netlist_path`, `project` in the JSON of `xyce-py run` | `elapsed_sec`. The other two are gone. An output has its declared `path`, and `run_dir` is null unless the files are kept |
| XDM and ADMS adapters | The tools themselves, for example with `run_xyce` as below |

A 1.x workflow with a required and an optional output becomes:

```python
from xyce_py import read_csv_output, run_xyce

result = run_xyce(["model.sp"], xyce_path="xdm", cwd=folder)
if result.returncode != 0:
    raise RuntimeError(f"xdm failed ({result.returncode}): {result.stderr}")
translated = (folder / "translated.cir").read_text()  # Required: an error if it is missing
waves = read_csv_output(folder / "waves.csv") if (folder / "waves.csv").exists() else None
```

## 1.0.1 - 2026-07-07

### Added

- Optional `timeout` controls for Xyce netlist execution, graph simulations,
  raw projects, sweeps, XDM translation, and configurable external workflows.
- Static-analysis packaging via the `quality` extra, plus mypy and ruff CI gates.
- Community metadata files for contributions, conduct, citation, issues, and
  pull requests.

### Changed

- `keep_run_dir=False` now removes package-created run directories after
  successful output collection while preserving caller-owned `target_dir`
  directories.
- Pinned example-notebook dependencies moved from `requirements.txt` to
  `constraints/examples.txt`.
- Package text file I/O now pins UTF-8 encoding.

## 1.0.0 - 2026-06-13

### Added

- Public `CircuitGraph` topology interface backed by an internal
  `networkx.MultiDiGraph`.
- Typed helpers for common circuit elements, devices, analyses, directives,
  measurements, sweeps, output artifacts, and solved graph projection.
- Raw `XyceProject` execution for exact Xyce netlists.
- Configurable exact-text feature specs for advanced Xyce analyses, devices,
  models, output/report declarations, XDM workflows, and ADMS workflows.
- Command-line `xyce-py run` wrapper for exact netlist execution.

### Documented

- API reference for exported public functions, classes, methods, parameters,
  return values, and error modes.
- Capability matrix that distinguishes typed support, raw support, configurable
  support, partial support, and planned support.
- Zero-preparation setup path for users who need to install and configure Xyce.
- Example notebooks for beginner circuit construction, raw netlist workflows,
  configurable feature specs, and design sweeps.

### Tested

- Unit, property, integration, packaging, and release-smoke tests for the
  wrapper-owned contracts.
- Real-Xyce integration tests for supported simulation paths when Xyce is
  available.
- Documentation and example drift checks.
- Package coverage gate for the public package modules.

### Packaged

- MIT license declaration.
- `py.typed` marker for typed Python users.
- Lean wheel containing installable package files and metadata.
- Source distribution containing package source, tests, docs, examples,
  release tools, and public source-adjacent material.
- GitHub Actions workflows for CI, release candidates, final PyPI publish,
  post-publish smoke tests, dependency audit, and Xyce runner smoke tests.
