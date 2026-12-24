# Choosing an entry point

| Need | Entry point | Result |
| --- | --- | --- |
| Build without a solver | `graph.compile_body()` | Native lines, node maps and expanded topology |
| Operating point, transient, AC, DC | `simulate_op`, `simulate_transient`, `simulate_ac`, `simulate_dc` | Waveforms and graph projection |
| Graph plus advanced analysis | `body.to_project()` or `graph.compile_project()` | Managed netlist with named outputs |
| Complete native text | `XyceProject` | Declared CSV and text artifacts |
| Existing file or staged solver run | `run_xyce` | Process status, timing and logs, with files left to the caller |
| Independent parameter mappings | `XyceParameterSweep` | Ordered point results, streamed or collected |

Use raw directives for native analysis syntax such as .HB, .STEP and .NOISE. Xyce owns the analysis and device semantics. A project does not infer output files from arbitrary text. See [migration examples](migration.md).
