# Native Xyce feature text

Xyce owns its simulator grammar. Recreating its analysis directives, device and
model families, solver options and report modes as parallel Python catalogs
would duplicate that grammar and drift from the simulator.

Ordered native text and graph elements provide the feature boundary. Typed
conveniences are useful where they add a stable Python contract, while raw
projects preserve access to the full simulator surface. External XDM and ADMS
preprocessing stays with those tools.

This replaces the 1.x configurable feature and workflow specs. See
[execution migration](../migration.md#execution).
