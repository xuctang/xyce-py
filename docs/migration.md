# Moving from 1.x to 2.0

## Graphs and results

- Use `graph.simulate(".OP")` or the OP, TRAN, AC and DC shortcuts. Replace `inplace=True` with `result.solved_graph(row=0)`. The input graph remains reusable. The selected row supplies absolute single-node voltages and complete AC real/imaginary pairs.
- Use `graph.compile_body()` in place of constructing `NetlistCompiler`. Keep that body's mapping when calling `body.to_project(...)`. Replace `add_model`, `add_options`, `add_subcircuit` and `RawDirective` with `add_directive(text)` for raw blocks.
- Native strings use SPICE names. For graph keys, use `print_vars=lambda n: [f"V({n['out']})"]` and `g.add_measurement("TRAN", "peak", lambda n: f"MAX V({n['out']})")`. The same mapping works in a behavioral equation. A key called `N_1` can refer to a different node from the native token N_1. For native measurement text use `MeasureDirective` with a declared output. If translated labels collide, select original columns using the compiled mapping.
- Supply solver options at construction. The compiler leaves device GMIN to Xyce unless you specify it. For an explicit conductance use `solver_params={"DEVICE": {"GMIN": "1e-8"}}` only when that value belongs to your model. Keep the model settings and Xyce version with reproducibility records.
- A `PrintDirective` supplies its own CSV declaration. Give multiple prints distinct names and files. Omit precision for Xyce defaults. Aliases for the same file and reader share a frame, so use `.copy()` for independent edits. Use `read_csv_output(path)` for complete waveform files. Use `parse_measurements(path.read_text())` in place of `read_measurements`. A reported FAILED value retains its text and has no numeric value.

## Circuit identity and initial conditions

Use node attributes such as `is_device` and `is_hidden` to inspect internal NetworkX nodes. Internal keys are opaque. A BJT and a MOSFET can share a suffix because their native instance names differ. Keep one reference node. `graph.validate_connectivity()` checks the visible graph on request. Compilation allows internally grounded subcircuits and connections added by native statements. Electrical solvability depends on the complete model.

A capacitor midpoint can be structurally connected and still have no DC path. For a prescribed initial charge, supply the circuit's initial conditions and the appropriate transient command. An operating-point voltage alone does not establish that charge. Check solver diagnostics and print the control variables needed to verify each trajectory.

Independent sources take their signals by name: `VoltageSource("s", 0, ac=1)` and `VoltageSource("s", 0, transient="SIN(0 1 1k)")` replace the third positional argument and `transient_expr`. Resistors, capacitors, inductors, diodes, transistors and subcircuits take instance parameters, such as `MOSFET("m", "NMOS", parameters={"W": "10u", "L": "1u"})` or `Capacitor("c", "1u", parameters={"IC": 0})`.

Numeric arguments represent values. Use strings for native expressions, including `VoltageSource("src", "{VDD}")` together with a VDD parameter. Use the same scalar for matching sources and parameters. Numeric inputs must be finite. Non-finite markers reported by the simulator remain visible in waveform data.

## Selecting outputs

- Use `precision=17` on a simulation shortcut when closely spaced times must remain distinct. Supply `.OPTIONS MEASURE MEASDGT=16` separately if a measurement needs extra digits. These are explicit examples. Omit them to use simulator defaults.
- PrintDirective always requests a numeric CSV. Drop the former `output_format` argument. Use a native PRINT line and an explicit output for other formats. A single writer may have several reader aliases. Use a text output for tables with nonnumeric fields.
- Graph measurement names must be unique within each analysis, ignoring case. Shortcuts select their own analysis, with OP using DC. When several analyses have registered measurements, specify `analysis_type="TRAN"` on `compile_body` or `compile_project` for a transient deck. Native MeasureDirective expressions still need an explicit text output.
- An automatic graph measurement has the name `measurements` for one ordinary report. With multiple numbered files, use `result.measurements("measurements[0]")` and inspect `result.outputs` for the available step numbers. An explicit `OutputSpec.text("last", "circuit.cir.mt2")` selects just that report for TRAN. AC and DC use ma and ms respectively.
- Use `g.add_measurement("TRAN_CONT", "Edge", lambda n: f"WHEN V({n['out']})=0.5")` to collect every crossing. Read `parse_measurement_records(result.output("measurements.edge").text)` in file order. Each continuous measurement gets a separate report keyed by its lowercased name. With multiple steps, use keys like `measurements.edge[2]`. Selecting one step explicitly affects only that report family.
- Graph measurements support TRAN (also TR), AC, DC and NOISE, plus their native continuous modes `TRAN_CONT`, `AC_CONT`, `DC_CONT` and `NOISE_CONT`. FFT measurements share the transient report. Use `compile_project` with native analysis directives for noise and FFT. For native `MeasureDirective` or raw text, declare the file explicitly, for example `OutputSpec.text("crossings", "circuit.cir_edge.mt0")`. Native failure-reporting options such as MEASFAIL can affect the reported text.

## Composing a deck

Raw projects preserve the supplied text, including decks ending at EOF. Xyce determines whether the deck is valid. Graph compilation adds one final `.END`, so leave it out of graph fragments.

- Parameter scope follows the assembled deck. You can open a subcircuit, call `add_parameter`, close the subcircuit and use the same name at top level. Check for conflicting top-level names when compiling or appending an analysis to a body.
- A continuous measurement such as `TRAN_CONT` and an ordinary `TRAN` measurement share a name space. Use different names for different declarations. Repeated events from one declaration remain valid. The compiler checks local top-level declarations involving a managed name, including native `.MEAS` and `.MEASURE` lines. Xyce resolves includes.
- Use one unquoted Xyce filename token for `PrintDirective.file`. Put output controls in the directive fields and keep comments out of option values. For native syntax use a raw directive and declare the file separately. A text reader can still refer to a path containing spaces.
- Renderers should return an expression without editing the circuit. Change the graph between compilations. A snapshot keeps the element values and resolved expressions used for that solve.
- Waveform CSV validation checks structure and numeric types. Values outside the floating-point range can overflow to infinity or underflow to zero. For exact original tokens, retain the file or request a text output.

## Analysis directives

```python
hb = ".HB 1e9"
hb_options = ".OPTIONS HBINT NUMFREQ=5"
step = ".STEP RLOAD 1k 10k 1k"
```

Keep top-level statements at the left margin. For input-referred noise, supply an AC excitation such as `V1 in 0 DC 0 AC 1` with `.NOISE V(out) V1 DEC 10 1 1e6`. Use native blocks for subcircuits, initial conditions, time integration options and joint DC DATA paths. Preserve the order of continuation rows. A native STEP can restart TIME and produce multiple measurement files. Declare each expected file explicitly in a raw project or retain the directory and inspect the set. A single report cannot represent every step. Native DC DATA can follow different roots of a nonlinear equation in opposite directions. Keep each continuation path in one invocation, and reserve independent scans for points that can start from scratch.

## Execution

Replace `XyceFeatureConfig`, analysis, model, directive and device specs with ordered native text or graph elements. Replace `XyceOutputSpec` and `XyceReportSpec` with `PrintDirective` and `OutputSpec`. Invoke external XDM and ADMS preprocessing with their own tools.

Replace `run_xyce_netlist` and `XyceExecutionResult` with `XyceProject.run()` for managed files. For existing files replace `XyceWorkflowSpec`, `XyceWorkflowResult` and `XyceWorkflowError` with `run_xyce(args, xyce_path=exe, cwd=directory)`. The argument list excludes the executable. A completed process returns `XyceProcessResult` even for a nonzero exit.

Launch errors keep their native OS exception type. If the project has already written the netlist, the exception note and CLI error message identify its directory. A timeout raises `XyceRunError`. Projects also raise it for nonzero exits and missing or malformed required waveforms. Successful process exit alone does not certify a physical result.

Use `elapsed_sec` in place of `solve_time_sec` on results, run errors and CLI JSON. It measures elapsed process time, including launch, and excludes loading the output files. A project can have several outputs. Inspect the named artifacts on success or the retained run directory and error cause on failure.

Choose `run_name` under `base_out_dir` or supply an exact `target_dir`. When cleaning a successful run, Xyce-Py removes private temporary directories recursively. In a named or caller-supplied directory, cleanup leaves unlisted files and other runs intact. An explicit selection of measurement steps limits what you read. Existing reports in the same known writer family still block execution, including after rebuilding a project from its netlist and output specifications. Use isolated directories for native decks whose includes or other commands write additional files.

## Independent sweeps

Replace `SweepParameter` with `XyceParameterSweep.from_product(project, {"R": [100, 200]})` or pass an iterable of mappings directly. Read `run.index` and `run.parameters` instead of `SweepPoint`. Use `iter_runs(max_workers=2)` to consume in order, or `run().runs` to collect. A failed point retains its error and raises it on .result access. Keep original indices if filtering. Supply a fresh generator to repeat a one-shot input.

For large scans, use `iter_runs(keep_run_dirs=False)` and process each outcome as it arrives. This bounds the number of live tables and removes successful private run directories after loading the declared files. Keep the default if you need the original CSV tokens, undeclared outputs or a copy of each deck. Input line endings are preserved when inserting the parameter declarations.

A normal `runs.close()` waits for active points. An interrupt raised while the generator is running stops its solver processes. If the interrupt occurs while you are processing a yielded point, forward it to the suspended generator to stop the remaining work and propagate the interrupt.

```python
runs = sweep.iter_runs(max_workers=2)
for point in runs:
    try:
        process(point)
    except KeyboardInterrupt as exc:
        runs.throw(exc)
```

Replace Monte Carlo and distribution classes with samples generated by the caller. For example, use `rng = numpy.random.default_rng(42)` and `points = ({"R": rng.normal(1000, 20)} for _ in range(1000))`. For exact replay of a 1.x study, reuse saved parameter points or the same Python random.Random seed, distribution methods and draw order. NumPy sequences differ. Simple homogeneous studies may be faster with native .STEP.
