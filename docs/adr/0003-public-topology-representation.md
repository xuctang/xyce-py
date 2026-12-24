# Public topology representation

CircuitGraph.G exposes the NetworkX topology for inspection. A branch owns
its sequence, but its element objects remain live until compilation. Changing
a source affects the next solve. Each compiled body and solve result snapshots
the circuit independently.

CircuitGraph.spice_directives is a tuple of ordered declarations. Use
add_directive to append a declaration and compile_body().lines to inspect
resolved text and node names.

Internal node keys belong to the graph. Test the is_device and is_hidden
attributes when inspecting a compiled topology. Native instance names
belong to Xyce and can share a suffix across device families.

A native subcircuit may connect a terminal to ground internally. A capacitor
may provide an edge without conducting at DC. Weak connectivity is therefore
an optional structural diagnostic, independent of simulation.
