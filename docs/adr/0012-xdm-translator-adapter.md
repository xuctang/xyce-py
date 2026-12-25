# External XDM preprocessing

XDM owns translation syntax and command-line semantics. Callers invoke XDM
with its own tools before passing the translated netlist to Xyce-Py; a separate
wrapper adapter does not add a simulator contract.

This replaces the 1.x XDM adapter. See [execution migration](../migration.md#execution).
