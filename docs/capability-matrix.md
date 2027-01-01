# Choosing an entry point

| Need | Entry point | Result |
| --- | --- | --- |
| Build without a solver | `graph.compile_body()` | Native lines, node maps and expanded topology |
| Operating point, transient, AC, DC, noise | `graph.simulate(".TRAN 1u 1m")` | Waveforms and graph projection |
| Graph plus advanced analysis | `graph.compile_body().to_project()` | Managed netlist with named outputs |
| Complete native text | `XyceProject` | Declared tables, texts and measurements |
| Existing file or staged solver run | `run_xyce` | Process status, timing and logs, with files left to the caller |
| Independent parameter mappings | `XyceProject.sweep` | Point outcomes in input order |

Use raw directives for native analysis syntax such as .HB and .STEP. Xyce owns the analysis and device semantics. A project does not infer output files from arbitrary text. See [migration examples](migration.md).
