# Monte Carlo sweep interface

> Superseded in 2.0. See the [migration guide](../migration.md). The text below describes the 1.x decision.

`XyceMonteCarloSweep` is a reproducible sampled parameter sweep that generates explicit `.PARAM` values from package-provided distributions and a deterministic seed, then executes each point through the same sweep runner used by `XyceParameterSweep`. It does not infer statistical correctness or emulate any native Xyce randomization features; native Monte Carlo netlists can still be run exactly through `XyceProject`.
