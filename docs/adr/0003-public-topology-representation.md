# Public topology representation

CircuitGraph.G exposes the NetworkX topology for inspection. A branch owns
its sequence, but its element objects remain live until compilation. Changing
a source affects the next solve. Each compiled body and solve result snapshots
the circuit independently.

CircuitGraph.spice_directives is a tuple of ordered declarations. Use
add_directive to append a declaration and compile_body().lines to inspect
resolved text and node names.
