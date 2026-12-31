# Changelog

All notable public changes to `xyce-py` are documented here.

## 2.0.0 (unreleased)

See [Migrating from 1.x](docs/migration.md) for API replacements and numerical settings.

- Bind graph references explicitly and project results onto independent graph snapshots. Replace inplace updates with solved_graph.
- Use run_xyce for caller-managed decks. Projects and simulations collect named outputs before cleanup and preserve diagnostics on failure. Repeated runs use unique directories. Existing declared targets raise FileExistsError.
- Parse differential and AC voltage headers, check waveform widths and share each loaded CSV across aliases.
- Leave GMIN to Xyce unless supplied by the model. To reproduce the previous graph setting, pass solver_params={"DEVICE": {"GMIN": "1e-8"}} explicitly.
- Stream or collect independent parameter mappings with optional bounded concurrency. Supply sampled points from the caller.
- Read process wall time as `elapsed_sec` in Python and CLI JSON. Choose a named run or an exact destination directory.
- Consolidate feature builders, preprocessing adapters and legacy signatures. Python 3.11 or newer is required.
- Select graph measurements by analysis and preserve numbered reports across cleanup. Read repeated continuous events with `parse_measurement_records`.
- Use `precision` on graph simulations for waveform digits. DC sources accept native expressions. Numeric scalars render consistently across circuit and parameter declarations.
- Inspect internal node attributes instead of generated keys. Call `validate_connectivity()` for a structural check. Native connections may complete the circuit.
- Give each managed print a separate destination. Use a native directive for non-CSV formats. Waveform loading rejects malformed numeric data.
- Check parameter names in the assembled circuit scope. Ordinary and continuous measurements in the same analysis share a namespace.
- Protect existing numbered reports even when reading a subset. Cleanup of named runs keeps unrelated files and nested runs.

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
