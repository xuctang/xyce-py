# Solver options interface

Xyce owns the option catalog and all unset defaults. The wrapper accepts
caller-provided options without maintaining a second catalog of valid packages
or option names.

The former unconditional GMIN injection changed low-current device behavior.
Conductance settings must come from the caller's model, rather than a wrapper
default. See [solver option migration](../migration.md#graphs-and-results).
