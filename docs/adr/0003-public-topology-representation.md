# Public topology representation

The exposed NetworkX topology supports inspection without requiring callers to
reconstruct circuit connectivity. Elements remain live until compilation. A
compiled body is text, so later edits cannot change an existing solve.

A device is a graph node with an opaque key. Native instance names belong to Xyce and can share a
suffix across device families.

A native subcircuit may connect a terminal to ground internally. A capacitor
may provide an edge without conducting at DC. Weak connectivity is therefore
an optional structural diagnostic, independent of simulation.
