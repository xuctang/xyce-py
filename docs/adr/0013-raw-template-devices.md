# Raw template devices

Raw template devices provide an escape hatch for advanced Xyce elements inside
a graph. Topology owns the substituted node names; callers own the device text.
Xyce remains the authority for the resulting device's physical and syntactic
meaning, avoiding a second device grammar in Python.

Typed classes cover common devices. Fully raw netlists use `XyceProject`.
