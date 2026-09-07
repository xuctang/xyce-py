# Changelog

All notable public changes to `xyce-py` are documented here.

## Unreleased

### Fixed

- Translate measurement node references in one pass to prevent user/generated
  node name collisions from changing the measured node.
- Use independent default run directories for raw projects and sweep points.
  Explicit `run_name` and `target_dir` retain their exact destination; an existing
  input netlist or declared output now raises `FileExistsError` before execution.
  Use a fresh destination for a repeated retained run. Cleanup preserves existing
  caller-owned directories and their unrelated files.
- Prepare parent directories for every declared output, including auxiliary CSV
  and text artifacts.
- Stop injecting `GMIN=1e-8` into graph-generated netlists. Unset options now use
  native Xyce defaults. To reproduce the former setting, pass
  `solver_params={"DEVICE": {"GMIN": "1e-8"}}` explicitly. Low-current device
  results can change because GMIN is a conductance in siemens.
- Translate AC real/imaginary voltage column names and project complete pairs as
  Python complex node voltages without altering canonical waveform data.
- Restrict sweep `.PARAM` conflicts to top-level logical statements, respecting
  subcircuit scopes, continuations, and comments in the supplied netlist text.
- Validate complete `string.Template` identifiers and distinguish literal dollar
  escapes from required terminal placeholders.
- Correct HB and STEP documentation syntax and execute those snippets in real
  Xyce tests. Clarify the difference between emission support and tested behavior.

### Tested

- Analytic resistor-mesh/KCL, finite-rise RC transient, excited AC transfer,
  low-current diode parity, and eleven-terminal connectivity regressions.
- Repeated-run output ownership across projects, CLI, grid sweeps, and Monte Carlo.

## 1.0.1 - 2026-07-07

### Added

- Optional `timeout` controls for Xyce netlist execution, graph simulations,
  raw projects, sweeps, XDM translation, and configurable external workflows.
- Static-analysis packaging via the `quality` extra, plus mypy and ruff CI gates.
- Community metadata files for contributions, conduct, citation, issues, and
  pull requests.

### Changed

- `keep_run_dir=False` now removes package-created run directories after
  successful output collection while preserving caller-owned `target_dir`
  directories.
- Pinned example-notebook dependencies moved from `requirements.txt` to
  `constraints/examples.txt`.
- Package text file I/O now pins UTF-8 encoding.

## 1.0.0 - 2026-06-13

### Added

- Public `CircuitGraph` topology interface backed by an internal
  `networkx.MultiDiGraph`.
- Typed helpers for common circuit elements, devices, analyses, directives,
  measurements, sweeps, output artifacts, and solved graph projection.
- Raw `XyceProject` execution for exact Xyce netlists.
- Configurable exact-text feature specs for advanced Xyce analyses, devices,
  models, output/report declarations, XDM workflows, and ADMS workflows.
- Command-line `xyce-py run` wrapper for exact netlist execution.

### Documented

- API reference for exported public functions, classes, methods, parameters,
  return values, and error modes.
- Capability matrix that distinguishes typed support, raw support, configurable
  support, partial support, and planned support.
- Zero-preparation setup path for users who need to install and configure Xyce.
- Example notebooks for beginner circuit construction, raw netlist workflows,
  configurable feature specs, and design sweeps.

### Tested

- Unit, property, integration, packaging, and release-smoke tests for the
  wrapper-owned contracts.
- Real-Xyce integration tests for supported simulation paths when Xyce is
  available.
- Documentation and example drift checks.
- Package coverage gate for the public package modules.

### Packaged

- MIT license declaration.
- `py.typed` marker for typed Python users.
- Lean wheel containing installable package files and metadata.
- Source distribution containing package source, tests, docs, examples,
  release tools, and public source-adjacent material.
- GitHub Actions workflows for CI, release candidates, final PyPI publish,
  post-publish smoke tests, dependency audit, and Xyce runner smoke tests.
