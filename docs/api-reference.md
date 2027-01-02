# Public API

Import these names from `xyce_py`.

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

`CircuitGraph()`

Build a circuit topology, compile it, and run it through XyceProject.

Raw strings use native SPICE identifiers. A function in place of a string receives
the mapping from user node keys to SPICE identifiers. It must not change the circuit.
``G`` is the topology as a NetworkX graph. Elements stay live until compilation.

- `CircuitGraph.add_branch(node_a, node_b, elements)`
  Own the sequence and keep its elements live until compilation.
- `CircuitGraph.add_device(device, nodes)`
  Add an owned device and ordered terminals atomically.
- `CircuitGraph.add_directive(directive)`
  Append native text, an object with to_spice(), or a function of the node mapping that returns one.
- `CircuitGraph.add_node(node_id, is_ground=False)`
  Add a user node, optionally assigning the unique ground reference.
- `CircuitGraph.compile_body()`
  Compile the present state of the circuit. Later edits do not change the body.
- `CircuitGraph.expanded_graph()`
  Return a copy of ``G`` in which every element has an edge of its own.

  The junctions between the series elements of a branch become nodes with the
  attributes ``is_hidden=True`` and ``spice_name``, their name in the netlist. The
  edges of a branch keep its key and attributes.
- `CircuitGraph.simulate(analysis, *, print_vars=None, directives=(), outputs=(), precision=None, run_dir=None, xyce_path=None, timeout=None)`
  Run one .OP, .TRAN, .AC, .DC or .NOISE statement and load its waveforms.

  ``print_vars`` defaults to the voltages of all nodes, for .NOISE together with ONOISE
  and INOISE. ``directives`` belong to this run, for example its measurements. Use
  ``compile_body().to_project()`` for other analyses. ``run_dir``, ``xyce_path`` and
  ``timeout`` have the meaning of XyceProject.run.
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

`MeasureDirective(analysis, name, expression)`

A measurement and the report that Xyce writes for its analysis.

The analysis is TRAN, AC, DC, NOISE or FFT. All their measurements form the output
``measurements``. A continuous mode such as TRAN_CONT records every event in a report
of its own, and the output has the lowercase name of the measurement. With PRINT=NONE or
PRINT=STDOUT Xyce leaves the report empty. Use native text for such a measurement.

- `MeasureDirective.output_spec()`
  Return the report that holds this measurement.
- `MeasureDirective.to_spice()`

### `MeasurementResult`

`MeasurementResult(name, value_text, value)`

A named measurement with its reported text and numeric value.

The value is None for FAILED and for a Fourier measurement, whose text is its table.


### `NTerminalDevice`

`NTerminalDevice(name, model_name)`

Base for a device with ordered terminals.

- `NTerminalDevice.expected_terminals`
  Return the number of terminals that CircuitGraph.add_device requires.
- `NTerminalDevice.to_spice(mapped_nodes)`
  Return the native device line for the mapped nodes in terminal order.

### `NetlistBody`

`NetlistBody`

The text of a compiled circuit, the outputs its directives declare and the name of each node.

Obtain it from CircuitGraph.compile_body().

- `NetlistBody.to_project(directives, outputs=())`
  Append the directives of an analysis and .END.

  Print and measure directives declare their own outputs. ``outputs`` adds files
  that native text writes.

### `NormalDistribution`

`NormalDistribution(mean, stddev)`

Normal values with this mean and standard deviation.


### `OptionsDirective`

`OptionsDirective(package, values)`

The options of one Xyce package. Options that you do not set, such as GMIN, keep the default of Xyce.

- `OptionsDirective.to_spice()`

### `OutputSpec`

`OutputSpec(name, path, kind='csv', required=True, exclusive=False)`

Declare a file that a run writes, relative to its directory.

The kind decides what ``XyceProjectResult.outputs[name]`` holds: ``csv`` a numeric
waveform table, ``text`` the text of the file, ``measurements`` the records of every
step by step number. For measurements, ``path`` omits the step number, for example
``circuit.cir.mt`` for transient reports. A missing optional file leaves no entry.

Several outputs may read one file. ``exclusive`` says that one statement writes the
file alone, as a PrintDirective does. A run refuses two exclusive outputs when they
are one file where it runs, and every output that is the netlist itself.

On Windows, Xyce stores a path outside ASCII under other characters, such as ``Ã¶`` for
``ö``. A run finds the file there.


### `ParameterDirective`

`ParameterDirective(name, value)`

A native parameter declaration in the surrounding scope.

- `ParameterDirective.to_spice()`

### `PrintDirective`

`PrintDirective(analysis, variables, name='waveforms', precision=None)`

Print variables to the numeric CSV file ``<name>.csv`` and declare it as the output ``name``.

Precision is left to Xyce unless supplied.

- `PrintDirective.output_spec()`
  Return the CSV output that this directive writes.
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

### `UniformDistribution`

`UniformDistribution(low, high)`

Values between ``low`` and ``high``.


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

`XyceProject(netlist, outputs=(), node_names=<factory>)`

A native netlist and the files to load after a successful run.

Xyce parses the supplied text as written, including decks ending at EOF.
``node_names`` maps SPICE names to the node keys used in results. A compiled circuit
supplies it. The project keeps a copy. As in Xyce, names that differ only in the case of
ASCII letters are one node.

- `XyceProject.netlist_for_point(parameters)`
  Return the netlist that a sweep runs for a point, such as ``run.parameters``.

  Its .PARAM lines follow the title and win over later definitions. To solve the point
  again, sweep it alone: ``project.sweep([run.parameters])``.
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
  ``random_points`` draws seeded points, and any other iterable of mappings works too.

  A solver failure becomes the outcome of its point. Input, configuration and solver
  discovery errors propagate. See `XyceSweep` for ending a sweep early.

### `XyceProjectResult`

`XyceProjectResult(project, execution, outputs, run_dir)`

Loaded outputs and process evidence of a successful run.

``outputs`` maps each declared name to its table, text or measurement records by step.

``run_dir`` keeps the files of the run. It is None when the run used a private
directory, which is removed after loading. For a point of a sweep, ``project`` is
the swept project without the values of the point. Its solved text is
``project.netlist_for_point(run.parameters)``.

- `XyceProjectResult.elapsed_sec`
  Wall time in seconds for the Xyce process, excluding output loading.
- `XyceProjectResult.measurements(name='measurements', *, step=None)`
  Return the measurements of one report by name.

  A run with several steps needs the step number. Use ``outputs[name][step]`` for the
  records in file order, which also hold repeated events of a continuous measurement.
- `XyceProjectResult.node_voltages(row=0, name='waveforms')`
  Return the voltage of each printed node in one row, by the node keys of the circuit.

  AC and noise voltages are complex. ``networkx.set_node_attributes`` puts them on a graph.
- `XyceProjectResult.stderr`
- `XyceProjectResult.stdout`
- `XyceProjectResult.translated_waveforms(name='waveforms')`
  Copy a table with the node keys of the circuit in its voltage labels.

  Two nodes whose keys have the same text, such as 1 and "1", raise an error.
- `XyceProjectResult.waveforms`
  The output named ``waveforms``, which is the default of PrintDirective.

### `XyceRunError`

`XyceRunError`

A run that timed out, failed, or did not write its declared outputs.

``returncode`` is None after a timeout. ``command``, ``stdout``, ``stderr``,
``elapsed_sec`` and ``run_dir``, which keeps the files, describe the run.
``cause`` is the underlying timeout or output error, if there is one.


### `XyceSweep`

`XyceSweep`

The outcomes of a sweep in input order, as `XyceProject.sweep` returns them.

``close`` waits for the running points, so that their files are complete. ``stop``
ends them at once, and may be called from another thread. An error while the sweep
advances, such as Ctrl-C or an invalid point, stops it too. Use the sweep in a ``with``
statement to stop it also when your own code raises. Leaving the statement normally
closes it.

- `XyceSweep.close()`
  Wait for the running points and end the iteration.
- `XyceSweep.stop()`
  Stop the running points at once and end the iteration.

### `find_xyce_executable`

`find_xyce_executable()`

Find Xyce on PATH, then the newest known installation.

### `parse_measurement_records`

`parse_measurement_records(measurement_text)`

Return every measurement in file order, including repeated events and FAILED.

An incomplete entry raises ValueError. The text may end without a line end, which the
report files of a run may not.

### `random_points`

`random_points(parameters, samples, seed=0)`

Draw independent points for `XyceProject.sweep`, each one when it is needed.

A seed always gives the same points: those of one ``random.Random(seed)`` whose
``uniform`` and ``gauss`` are called point after point in the order of the parameters,
as in version 1. For other distributions or correlated parameters, sweep points from
your own generator.

### `read_csv_output`

`read_csv_output(csv_path)`

Read a numeric Xyce table as float64 columns under the labels of Xyce.

Repeated, differential and AC labels are kept. NaN and infinity markers keep their
meaning. Text, rows of another width and a cut last row raise an error. For tables
with text columns use a text output and a suitable reader.

### `run_xyce`

`run_xyce(args, *, xyce_path=None, cwd=None, timeout=None)`

Execute Xyce without interpreting or changing its files.

``args`` excludes the executable. A bare name in ``xyce_path`` is searched on
PATH. Relative paths, including path objects, start in the caller's working
directory. Every exit of the solver itself is a result. A timeout raises
`XyceRunError`, and launch errors keep their native type.

A timeout or Ctrl-C stops the solver with the processes that it started, but
not a process that started its own POSIX session.
