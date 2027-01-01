# Public API

Import these names from `xyce_py`. See the [migration guide](migration.md) for 1.x replacements.

### `BJT`

`BJT(name, model_name, *, parameters=None)`

Bipolar transistor with collector, base and emitter terminals.

- `BJT.expected_terminals`
- `BJT.to_spice(mapped_nodes)`

### `BehavioralSource`

`BehavioralSource(name, equation, source_type)`

Current or voltage expression, optionally rendered from mapped nodes.

- `BehavioralSource.to_spice(node_pos, node_neg)`

### `Capacitor`

`Capacitor(name, value, *, parameters=None)`

Capacitance in farads or a native expression, with instance parameters such as IC.

- `Capacitor.to_spice(node_pos, node_neg)`

### `CircuitElement`

`CircuitElement(name)`

Base for a two-terminal branch element.

- `CircuitElement.to_spice(node_pos, node_neg)`
  Return the native element line for the mapped nodes.

### `CircuitGraph`

`CircuitGraph(*, solver_params=None)`

Build a circuit topology, compile it, and run it through XyceProject.

Raw strings use native SPICE identifiers. A renderer receives the compilation's
read-only mapping from user node keys to SPICE identifiers. Renderers must
not modify graph topology during compilation.

- `CircuitGraph.add_branch(node_a, node_b, elements)`
  Own the sequence and keep its elements live until compilation.
- `CircuitGraph.add_device(device, nodes)`
  Add an owned device and ordered terminals atomically.
- `CircuitGraph.add_directive(directive)`
  Append native text, a to_spice object, or a node-mapping renderer.
- `CircuitGraph.add_measurement(analysis_type, name, expression)`
  Add a graph measurement rendered once during compilation.

  Ordinary results share the `measurements` report. A continuous mode
  such as TRAN_CONT with name Edge produces `measurements.edge`.
  Use MeasureDirective with add_directive for a native string expression.
- `CircuitGraph.add_node(node_id, is_ground=False)`
  Add a user node, optionally assigning the unique ground reference.
- `CircuitGraph.add_parameter(name, value)`
  Append a parameter. Compilation checks duplicates in the composed scope.
- `CircuitGraph.compile_body(*, analysis_type=None)`
  Compile one graph snapshot. Select analysis_type for mixed measurements.
- `CircuitGraph.compile_project(directives, outputs=(), *, analysis_type=None)`
  Compile a project without snapshots. Select analysis_type for mixed measurements.
- `CircuitGraph.simulate(analysis, *, print_vars=None, outputs=(), precision=None, run_dir=None, xyce_path=None, timeout=None)`
  Run one .OP, .TRAN, .AC or .DC statement and return graph snapshots.

  ``run_dir``, ``xyce_path`` and ``timeout`` have the meaning of XyceProject.run.
- `CircuitGraph.solver_params`
  Return the immutable canonical solver options.
- `CircuitGraph.spice_directives`
  Return ordered declarations. Use compile_body().lines for resolved text.
- `CircuitGraph.validate_connectivity()`
  Check weak connectivity to ground before any native additions or subcircuit expansion.

### `CircuitTopologyError`

`CircuitTopologyError`

The graph lacks a unique ground or fails an explicit connectivity check.


### `CurrentSource`

`CurrentSource(name, dc_value, *, ac=None, transient=None)`

Independent current source with the same arguments as VoltageSource.

- `CurrentSource.to_spice(node_pos, node_neg)`

### `Diode`

`Diode(name, model_name, *, parameters=None)`

Diode referring to a named model, with optional instance parameters.

- `Diode.to_spice(node_pos, node_neg)`

### `Inductor`

`Inductor(name, value, *, parameters=None)`

Inductance in henries or a native expression, with instance parameters such as IC.

- `Inductor.to_spice(node_pos, node_neg)`

### `MOSFET`

`MOSFET(name, model_name, *, parameters=None)`

MOS transistor with ordered drain, gate, source and bulk.

Give its size as instance parameters, such as ``parameters={"W": "10u", "L": "1u"}``.

- `MOSFET.expected_terminals`
- `MOSFET.to_spice(mapped_nodes)`

### `MeasureDirective`

`MeasureDirective(analysis_type, name, expression)`

A native measurement expression, without graph-name substitution.

- `MeasureDirective.to_spice()`

### `MeasurementResult`

`MeasurementResult(name, value_text, value)`

A named measurement with original text and optional numeric value.


### `NTerminalDevice`

`NTerminalDevice(name, model_name)`

Base for a device with ordered terminals.

- `NTerminalDevice.expected_terminals`
  Return the number of terminals that CircuitGraph.add_device requires.
- `NTerminalDevice.to_spice(mapped_nodes)`
  Return the native device line for the mapped nodes in terminal order.

### `NetlistBody`

`NetlistBody`

Use CircuitGraph.compile_body() to obtain native lines, node maps and isolated circuit snapshots.

- `NetlistBody.measurement_analyses`
  Return the selected graph measurement families for automatic collection.
- `NetlistBody.output_specs`
  Return the outputs declared by graph PRINT directives.
- `NetlistBody.to_project(directives, outputs=())`
  Append native analysis directives and one .END to the selected body.

  Explicit text outputs for a measurement family select just those reports.

### `OptionsDirective`

`OptionsDirective(package, values)`

An immutable, case-insensitive Xyce option package.

- `OptionsDirective.to_spice()`

### `OutputArtifact`

`OutputArtifact(spec, path, exists, frame=None, text=None)`

Loaded output and its original path, which may have been cleaned up.


### `OutputSpec`

`OutputSpec(name, path, kind='csv', required=True)`

Declare a numeric waveform CSV or text file relative to the run directory.

- `OutputSpec.csv(name, path, *, required=True)`
- `OutputSpec.resolve_path(run_dir)`
- `OutputSpec.text(name, path, *, required=True)`

### `ParameterDirective`

`ParameterDirective(name, value)`

A native parameter declaration in the surrounding scope.

- `ParameterDirective.to_spice()`

### `PrintDirective`

`PrintDirective(analysis_type, variables, *, file='output.csv', precision=None, name='waveforms')`

Print CSV variables and declare the same file for project collection.

Precision is left to Xyce unless explicitly supplied.

- `PrintDirective.output_spec()`
  Return the required CSV output represented by this directive.
- `PrintDirective.to_spice()`

### `RawNTerminalDevice`

`RawNTerminalDevice(name, model_name, terminals, template)`

Native template with ordered device terminals.

- `RawNTerminalDevice.expected_terminals`
- `RawNTerminalDevice.to_spice(mapped_nodes)`

### `RawTwoTerminalElement`

`RawTwoTerminalElement(name, template)`

Native template for a branch element.

- `RawTwoTerminalElement.to_spice(node_pos, node_neg)`

### `Resistor`

`Resistor(name, value, *, parameters=None)`

Resistance in ohms or a native expression, with optional instance parameters.

- `Resistor.to_spice(node_pos, node_neg)`

### `SolveResult`

`SolveResult(original_graph, expanded_graph, netlist, spice_to_user_node, project_result)`

A graph compilation snapshot and its completed project result.

Native waveform columns are authoritative. Use translated_waveforms() for
readable labels and solved_graph(row) to project one sampled solution.

- `SolveResult.elapsed_sec`
- `SolveResult.measurements(output_name='measurements')`
  Parse a declared measurement text output.
- `SolveResult.output(name)`
  Return a declared output artifact by name.
- `SolveResult.outputs`
- `SolveResult.run_dir`
- `SolveResult.solved_graph(row=0)`
  Copy the original graph and attach sampled single-node voltages.
- `SolveResult.stderr`
- `SolveResult.stdout`
- `SolveResult.translated_waveforms()`
  Copy waveforms with mapped voltage labels, rejecting ambiguous labels.
- `SolveResult.waveforms`

### `Subcircuit`

`Subcircuit(name, model_name, terminals, *, parameters=None)`

Instance of a named subcircuit, with optional values for its parameters.

- `Subcircuit.expected_terminals`
- `Subcircuit.to_spice(mapped_nodes)`

### `SweepRunResult`

`SweepRunResult(index, parameters, error=None)`

A point's index in the input order, its rendered parameters and its outcome.

Accessing ``result`` raises the solver error of a failed point.

- `SweepRunResult.result`
  Return this point's project result, or raise its saved error.

### `VoltageSource`

`VoltageSource(name, dc_value, *, ac=None, transient=None)`

Independent voltage source.

``ac`` is the small-signal magnitude, or native text such as "1 90" with a phase in
degrees. ``transient`` is a native waveform such as "SIN(0 1 1k)".

- `VoltageSource.to_spice(node_pos, node_neg)`

### `XyceProcessResult`

`XyceProcessResult(command, cwd, returncode, stdout, stderr, elapsed_sec)`

Evidence from a completed process, including nonzero normal exits.


### `XyceProject`

`XyceProject(netlist, outputs=())`

A native netlist and the files to load after a successful run.

Xyce parses the supplied text as written, including decks ending at EOF.

- `XyceProject.run(*, run_dir=None, xyce_path=None, timeout=None)`
  Run the netlist as circuit.cir in its own directory and load the declared outputs.

  ``run_dir`` must be new or empty, and keeps all files. Without it the run uses a
  private temporary directory, which is removed after loading. A failed run keeps
  its files in either case. See ``XyceRunError.run_dir``.
- `XyceProject.sweep(points, *, run_dir=None, xyce_path=None, timeout=None, max_workers=1)`
  Run the project once per parameter mapping and yield the outcomes in input order.

  The values of a point replace top-level .PARAM and .GLOBAL_PARAM definitions of the
  same name, also in included files. Parameters inside a subcircuit keep their scope.
  At most ``max_workers`` points are in flight, and points are consumed as needed.
  Point ``i`` uses the directory ``run_dir/i``, where ``run_dir`` must be new or empty.

  A solver failure becomes the outcome of its point. Input, configuration and solver
  discovery errors propagate. Closing the iterator cancels queued work and waits for
  running points. A KeyboardInterrupt inside the generator stops its active solvers.
  To pass on an interrupt from the consumer, call runs.throw(exc).

### `XyceProjectResult`

`XyceProjectResult(project, execution, outputs, run_dir)`

Loaded outputs and process evidence of a successful run.

``run_dir`` keeps the files of the run. It is None when the run used a private
directory, which is removed after loading. For a point of a sweep, ``project`` is
the swept project without the values of the point.

- `XyceProjectResult.elapsed_sec`
  Wall time in seconds for the Xyce process, excluding output loading.
- `XyceProjectResult.measurements(output_name='measurements')`
  Parse a declared text output as Xyce measurements.
- `XyceProjectResult.output(name)`
  Return one declared output by its name.
- `XyceProjectResult.stderr`
- `XyceProjectResult.stdout`

### `XyceRunError`

`XyceRunError(message, *, returncode=None, stdout='', stderr='', run_dir=None, elapsed_sec=None, command=(), cause=None)`

A timeout or unsuccessful project run with retained process evidence.


### `find_xyce_executable`

`find_xyce_executable()`

Find Xyce on PATH, then known installations in descending version order.

### `parse_measurement_records`

`parse_measurement_records(measurement_text)`

Return every measurement in file order, including repeated events and FAILED.

### `parse_measurements`

`parse_measurements(measurement_text)`

Index one report by unique name. Use parse_measurement_records for repeated events.

### `read_csv_output`

`read_csv_output(csv_path)`

Read numeric Xyce waveforms, preserving repeated, differential and AC columns.

Validation covers record structure and numeric types. Range and rounding
follow pandas conversion, including possible overflow and underflow.
Explicit NaN and infinity markers retain their numeric meanings. For
arbitrary text columns use a text output and a suitable table reader.

### `run_xyce`

`run_xyce(args, *, xyce_path=None, cwd=None, timeout=None)`

Execute Xyce without interpreting or changing its files.

``args`` excludes the executable. A bare string in ``xyce_path`` searches
PATH. Relative paths, including path objects, start in the caller's
working directory. Normal exits return evidence. Timeouts raise
`XyceRunError`, and launch errors keep their native type.
A timeout stops the solver's POSIX process group or Windows job.
Launchers that start separate POSIX sessions must manage them directly.
