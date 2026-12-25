# Caller-owned Monte Carlo sampling

Sampling belongs to the caller because distributions, correlations and random
streams are part of the experiment. Generated parameter points use the same
independent sweep runner as other scans. Native Xyce randomization remains
available through raw netlists.

This replaces the package-owned 1.x distributions and Monte Carlo interface.
See [sweep migration and replay guidance](../migration.md#independent-sweeps).
