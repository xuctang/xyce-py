# Graph input and result projection

Circuit topology needs parallel branches, directed terminal polarity and
compiler-expanded internal nodes. `CircuitGraph` owns these contracts over a
NetworkX `MultiDiGraph`; arbitrary NetworkX graphs do not establish them.

Tabular waveforms remain the canonical numeric result because graph annotation
cannot represent every time, frequency, sweep and current output. Projection
copies the topology so inspecting one solution does not mutate a reusable
input or replace user attributes.

Current annotation needs a one-to-one mapping from Xyce output columns to
original graph edges and devices across typed, raw-template and native paths.
Until that mapping exists, currents remain in the waveform table.

AC projection needs both real and imaginary components. A partial pair cannot
establish a voltage, and filling a missing component with zero would invent
solver data. See the [result interface](../api-reference.md).
