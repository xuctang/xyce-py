# xyce-py Testing Matrix

This matrix maps wrapper-owned failure classes to automated tests. Xyce owns simulator syntax and solver implementations. Tests verify wrapper behavior and selected complete circuits against independent analytic results; they do not certify all Xyce analyses or models.

| Area | Failure classes covered | Primary tests |
| --- | --- | --- |
| Public API and packaging | missing exports, stale package metadata, missing CLI entry point, missing `py.typed`, stale wheel/sdist contents | `tests/unit/test_api_contract.py`, `tests/packaging/test_installed_package.py`, `tests/unit/test_release_smoke.py` |
| API reference documentation | missing public export entries, missing public class method/property entries | `tests/unit/test_api_reference_docs.py` |
| Examples | missing target audience labels, invalid notebook JSON, dirty executed outputs, non-compilable notebook code cells, beginner example drifting to low-level compiler seams | `tests/unit/test_examples.py` |
| CLI | bad output declaration kind, text output summaries, Xyce failures, target-dir/discard controls, `python -m xyce_py` exit behavior | `tests/unit/test_cli.py`, `tests/integration/test_cli_run.py` |
| Validation helpers | non-string, empty string, whitespace-only values | `tests/unit/test_directives.py`, `tests/unit/test_graph_contracts.py`, `tests/unit/test_models_contracts.py` |
| Directive builders | invalid identifiers, duplicate option names, empty mappings/lists, invalid output paths, invalid analysis type, unsupported print format | `tests/unit/test_directives.py` |
| Configurable Xyce features | exact directive/model/device/output emission, mapping construction, unknown config keys, unsafe paths, duplicate output declarations, workflow command shape, workflow failures, missing workflow outputs, XDM/ADMS defaults | `tests/unit/test_features.py`, `tests/unit/test_graph.py`, `tests/unit/test_api_contract.py`, `tools/release_smoke.py` |
| Graph topology | reserved node prefixes, unhashable nodes, duplicate grounds/devices, invalid branch/device containers, floating subgraphs, non-boolean run controls, invalid solver params | `tests/unit/test_graph.py`, `tests/unit/test_graph_contracts.py`, `tests/unit/test_simulate_contracts.py` |
| Compiler | deterministic node mapping, hidden-node expansion, repeated compile calls, defensive graph copies, malformed edge contracts, missing expanded graph guard | `tests/unit/test_compiler.py`, `tests/unit/test_compiler_contracts.py`, `tests/property/test_compiler_hypothesis.py` |
| Models and devices | invalid values, invalid model names, invalid terminal counts, raw template placeholder errors, invalid mapped nodes, abstract method guards, non-text measurement access | `tests/unit/test_models.py`, `tests/unit/test_models_contracts.py`, `tests/property/test_models_hypothesis.py` |
| Simulation helpers | unsupported directives, legacy signature handling, print-var validation, measurement node translation, inplace mutation safety, execution error propagation | `tests/unit/test_simulate_semantics.py`, `tests/unit/test_simulate_contracts.py`, `tests/integration/test_simulate_*.py` |
| Solved graph projection | non-mutating graph copy, waveform row selection, node voltage annotation, ground/unmapped voltage skip, invalid row types, out-of-range rows, existing solved attribute collision | `tests/unit/test_models.py`, `tests/unit/test_models_contracts.py` |
| Engine | subprocess success/failure, nested CSV output, cleanup behavior, target directory handling, Xyce error object fields | `tests/unit/test_engine.py`, `tests/unit/test_engine_contracts.py` |
| Output artifacts | missing required output, missing optional output, malformed CSV, text output parsing, path traversal rejection, read-only output maps | `tests/unit/test_outputs.py`, `tests/unit/test_netlists.py` |
| Raw netlist projects | missing `.END`, exact text preservation, from-file loading, run controls, cleanup after collection, missing output preservation | `tests/unit/test_netlists.py`, `tests/integration/test_raw_netlist_project.py` |
| Measurements | malformed lines, duplicate names, non-string input, numeric and non-numeric values, file reads | `tests/unit/test_measurements.py`, `tests/integration/test_measurements_real_xyce.py` |
| Parameter sweeps and Monte Carlo | duplicate parameters, existing `.PARAM` conflicts, invalid samples/seeds/distributions, invalid points, deterministic sampling, run aggregation | `tests/unit/test_sweeps.py`, `tests/integration/test_parameter_sweep_real_xyce.py` |
| XDM adapter | invalid args, missing/non-directory working dir, default working dir, nonzero exit, missing expected output, undeclared output text reads | `tests/unit/test_xdm.py` |
| Release and dependency policy | final/prerelease version gates, pip-audit allowlist validation, release smoke output | `tests/unit/test_release_helpers.py`, `tests/unit/test_pip_audit_policy.py`, `tools/release_smoke.py` |

## Correctness regressions

| Contract | Evidence | Tests |
| --- | --- | --- |
| Measurement references are translated once | Colliding user/SPICE node names still measure the distinct 10 V and 5 V nodes | `tests/integration/test_measurements_real_xyce.py`, `tests/unit/test_simulate_semantics.py` |
| Results belong to the current run | Repeated project, CLI, grid, and Monte Carlo runs; required/optional missing outputs; all output parents prepared | `tests/integration/test_run_outputs_real_xyce.py`, `tests/integration/test_cli_run.py`, `tests/unit/test_engine_contracts.py` |
| Unset solver options remain native | Graph and raw reversed-diode currents agree with native defaults, explicit GMIN, and GMIN=0 | `tests/integration/test_simulate_op.py` |
| Series/parallel topology preserves Kirchhoff equations | Independent two-node conductance solve; voltage error <= 0.1 uV and KCL residual <= 0.1 nA after CSV formatting | `tests/integration/test_resistive_mesh_real_xyce.py` |
| RC transient matches its finite-rise input | Analytic ramp/step response across all rows; 10 uV absolute error budget with explicitly tightened TIMEINT options | `tests/integration/test_simulate_tran.py` |
| AC data and projection agree | Excited RC transfer `1/(1+j*2*pi*f*R*C)`, cutoff value `0.5-0.5j`, complete/incomplete component pairs, unchanged canonical DataFrame | `tests/integration/test_simulate_ac.py`, `tests/unit/test_models.py` |
| Sweep parameters respect scope | Top-level continuations rejected on conflict; local/nested definitions accepted in both grid and Monte Carlo execution | `tests/unit/test_sweeps.py`, `tests/integration/test_parameter_sweep_real_xyce.py` |
| Template terminal identity is exact | `$n1` vs `$n10`, braced names, `$$` escapes, and an eleven-terminal weighted circuit | `tests/unit/test_models.py`, `tests/integration/test_raw_device_real_xyce.py` |
| Documented HB/STEP syntax executes | Python snippets extracted from the documentation; all eleven Fourier coefficients and all ten STEP points checked | `tests/integration/test_documented_analyses_real_xyce.py` |

The numeric budgets above are test-specific error allowances, with voltage and
current units stated explicitly. They do not change runtime solver tolerances or
transform accepted results. Frequency-domain linear checks allow for CSV decimal
precision; transient checks also account for numerical integration.

Run the complete local suite with
`python -m pytest --cov=xyce_py --cov-report=term-missing -q`. The CI unit job uses
`python -m pytest tests/unit -m unit --cov=xyce_py --cov-fail-under=95`.
Coverage measures exercised lines, not mathematical correctness. Real-Xyce tests
skip when the executable is unavailable; artifact checks may skip when `dist/`
is absent or stale. Report those omissions and validate freshly built wheel/sdist
artifacts separately before claiming packaging verification.
