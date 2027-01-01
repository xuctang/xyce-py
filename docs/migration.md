# Moving from 1.x to 2.0

## Graphs and results

- Use `graph.simulate(".OP")`, or a `.TRAN`, `.AC` or `.DC` statement, in place of the separate methods. `.NOISE` works in the same way. Replace `inplace=True` with `result.solved_graph(row=0)`. The input graph remains reusable. The selected row supplies absolute single-node voltages and complete AC real/imaginary pairs.
- Use `graph.compile_body()` in place of constructing `NetlistCompiler`. Keep that body's mapping when calling `body.to_project(...)`. Replace `add_model`, `add_options`, `add_subcircuit` and `RawDirective` with `add_directive(text)` for raw blocks.
- Native strings use SPICE names. For graph keys, use `print_vars=lambda n: [f"V({n['out']})"]` and `directives=[lambda n: MeasureDirective("TRAN", "peak", f"MAX V({n['out']})")]`. The same mapping works in a behavioral equation. A key called `N_1` can refer to a different node from the native token N_1. If translated labels collide, select original columns using the compiled mapping.
- Add solver options with `graph.add_directive(OptionsDirective("DEVICE", {"GMIN": "1e-8"}))` in place of `solver_params`, or pass them in `directives` of one run. The compiler leaves device GMIN to Xyce unless you specify it. Set an explicit conductance only when that value belongs to your model. Keep the model settings and Xyce version with reproducibility records.
- A `PrintDirective` supplies its own CSV declaration. It writes `<name>.csv`, so give several prints distinct names. Omit precision for Xyce defaults. `result.outputs[name]` is the table itself, or the text of a text output. Use `read_csv_output(path)` for complete waveform files. Use `parse_measurement_records(path.read_text())` in place of `read_measurements`. A reported FAILED value retains its text and has no numeric value.

## Circuit identity and initial conditions

Use node attributes such as `is_device` and `is_hidden` to inspect internal NetworkX nodes. Internal keys are opaque. A BJT and a MOSFET can share a suffix because their native instance names differ. Keep one reference node. `graph.validate_connectivity()` checks the visible graph on request. Compilation allows internally grounded subcircuits and connections added by native statements. Electrical solvability depends on the complete model.

A capacitor midpoint can be structurally connected and still have no DC path. For a prescribed initial charge, supply the circuit's initial conditions and the appropriate transient command. An operating-point voltage alone does not establish that charge. Check solver diagnostics and print the control variables needed to verify each trajectory.

Independent sources take their signals by name: `VoltageSource("s", 0, ac=1)` and `VoltageSource("s", 0, transient="SIN(0 1 1k)")` replace the third positional argument and `transient_expr`. Resistors, capacitors, inductors, diodes, transistors and subcircuits take instance parameters, such as `MOSFET("m", "NMOS", parameters={"W": "10u", "L": "1u"})` or `Capacitor("c", "1u", parameters={"IC": 0})`.

Numeric arguments represent values. Use strings for native expressions, including `VoltageSource("src", "{VDD}")` together with a VDD parameter. Use the same scalar for matching sources and parameters. Numeric inputs must be finite. Non-finite markers reported by the simulator remain visible in waveform data.

## Selecting outputs

- Use `simulate(..., precision=17)` when closely spaced times must remain distinct. Supply `.OPTIONS MEASURE MEASDGT=16` separately if a measurement needs extra digits. These are explicit examples. Omit them to use simulator defaults.
- PrintDirective always requests a numeric CSV. Drop the former `output_format` argument. Use a native PRINT line and an explicit output for other formats. Use a text output for tables with nonnumeric fields.
- A `MeasureDirective` declares its own report, in the graph or in the `directives` of a run. Put it in the run when the same circuit also serves other analyses, because Xyce rejects a measurement of a different analysis.
- `result.measurements()` returns the records of a run by name. With several steps, choose one with `result.measurements(step=2)`. `result.outputs["measurements"]` holds all of them by step number. In a raw deck declare `OutputSpec("measurements", "circuit.cir.mt", "measurements")` for TRAN and FFT. AC and NOISE use `ma`, and DC uses `ms`.
- A continuous measurement such as `MeasureDirective("TRAN_CONT", "Edge", "WHEN V(N_1)=0.5")` records every crossing. Its output has the lowercase name of the measurement, and `result.outputs["edge"][step]` holds the records in file order.
- `MeasureDirective` covers TRAN (also TR), AC, DC, NOISE and FFT, and the continuous modes. For other measurements use native text and an `OutputSpec`. Native failure-reporting options such as MEASFAIL can affect the reported text.

## Composing a deck

Raw projects preserve the supplied text, including decks ending at EOF. Xyce determines whether the deck is valid. Graph compilation adds one final `.END`, so leave it out of graph fragments.

- Parameter scope follows the assembled deck. You can open a subcircuit, add a `ParameterDirective`, close the subcircuit and use the same name at top level. Xyce decides about repeated names. It takes the first `.PARAM` or `.OPTIONS` value and the last `.MEASURE`, and reports options and measurements in its log.
- Use one unquoted Xyce filename token for the name of a `PrintDirective`. Put output controls in the directive fields and keep comments out of option values. For native syntax use a raw directive and declare the file separately. A text reader can still refer to a path containing spaces.
- Renderers should return an expression without editing the circuit. Change the graph between compilations. A snapshot keeps the element values and resolved expressions used for that solve.
- Waveform CSV validation checks structure and numeric types. Values outside the floating-point range can overflow to infinity or underflow to zero. For exact original tokens, retain the file or request a text output.

## Analysis directives

```python
hb = ".HB 1e9"
hb_options = ".OPTIONS HBINT NUMFREQ=5"
step = ".STEP RLOAD 1k 10k 1k"
```

Keep top-level statements at the left margin. For input-referred noise, supply an AC excitation such as `V1 in 0 DC 0 AC 1` with `.NOISE V(out) V1 DEC 10 1 1e6`. Use native blocks for subcircuits, initial conditions, time integration options and joint DC DATA paths. Preserve the order of continuation rows. A native STEP can restart TIME and produce multiple measurement files. The output kind `measurements` collects all of them. Native DC DATA can follow different roots of a nonlinear equation in opposite directions. Keep each continuation path in one invocation, and reserve independent scans for points that can start from scratch.

## Execution

Replace `XyceFeatureConfig`, analysis, model, directive and device specs with ordered native text or graph elements. Replace `XyceOutputSpec` and `XyceReportSpec` with `PrintDirective` and `OutputSpec`. Invoke external XDM and ADMS preprocessing with their own tools.

Replace `run_xyce_netlist` and `XyceExecutionResult` with `XyceProject.run()` for managed files. For existing files replace `XyceWorkflowSpec`, `XyceWorkflowResult` and `XyceWorkflowError` with `run_xyce(args, xyce_path=exe, cwd=directory)`. The argument list excludes the executable. A completed process returns `XyceProcessResult` even for a nonzero exit.

Launch errors keep their native OS exception type. If the project has already written the netlist, the exception note and CLI error message identify its directory. A timeout raises `XyceRunError`. Projects also raise it for nonzero exits and missing or malformed required waveforms. Successful process exit alone does not certify a physical result.

Use `elapsed_sec` in place of `solve_time_sec` on results, run errors and CLI JSON. It measures elapsed process time, including launch, and excludes loading the output files. A project can have several outputs. Inspect the named outputs on success or the retained run directory and error cause on failure.

Projects have no name. Replace `base_out_dir`, `run_name` and `target_dir` with `run_dir`, which must be new or empty and keeps all files. Without it a run uses a private temporary directory, removed after loading. This replaces `keep_run_dir`. Xyce-Py never deletes files in a directory that you name. The run controls `run_dir`, `xyce_path` and `timeout` belong to the call and not to the graph. To run the text of a file, use `XyceProject(path.read_text())`.

## Independent sweeps

Replace `SweepParameter` and sweep objects with `project.sweep(points, max_workers=2)`, where `points` is any iterable of parameter mappings. For a grid use `({"R": r, "C": c} for r, c in itertools.product(rs, cs))`. Read `run.index` and `run.parameters` instead of `SweepPoint`. Use `list(...)` to collect, or process each outcome as it arrives to bound the number of live tables. A failed point retains its error and raises it on `.result` access. With `run_dir="scan"` the files of point 3 are in `scan/3`.

The values of a point replace top-level `.PARAM` and `.GLOBAL_PARAM` definitions of the same name, in the deck and in included files, and dependent parameters follow. A parameter defined inside a subcircuit keeps its local value. A parameter that the deck uses without defining it is also allowed.

A normal `runs.close()` waits for active points. An interrupt raised while the generator is running stops its solver processes. If the interrupt occurs while you are processing a yielded point, forward it to the suspended generator to stop the remaining work and propagate the interrupt.

```python
runs = project.sweep(points, max_workers=2)
for point in runs:
    try:
        process(point)
    except KeyboardInterrupt as exc:
        runs.throw(exc)
```

Replace Monte Carlo and distribution classes with samples generated by the caller. For example, use `rng = numpy.random.default_rng(42)` and `points = ({"R": rng.normal(1000, 20)} for _ in range(1000))`. For exact replay of a 1.x study, reuse saved parameter points or the same Python random.Random seed, distribution methods and draw order. NumPy sequences differ. Simple homogeneous studies may be faster with native .STEP.
