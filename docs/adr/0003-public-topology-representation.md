# Public topology representation

The exposed NetworkX topology supports inspection without requiring callers to
reconstruct circuit connectivity. Elements remain live until compilation;
compiled bodies and results snapshot the circuit so later edits cannot change
an existing solve.

Internal graph keys are opaque because compilation introduces nodes that have
no user-level identity. Native instance names belong to Xyce and can share a
suffix across device families.

A native subcircuit may connect a terminal to ground internally. A capacitor
may provide an edge without conducting at DC. Weak connectivity is therefore
an optional structural diagnostic, independent of simulation.
