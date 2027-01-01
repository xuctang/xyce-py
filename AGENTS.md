# Notes for agents

- Commands are in [CONTRIBUTING.md](CONTRIBUTING.md). A plain `pytest` skips every test that runs Xyce, so also run `python -m pytest -m xyce` for a change that reaches the solver.
- Xyce is the only parser of its netlist language. Do not add a second one in Python or Rust, or a catalog of its options, analyses or models.
- `crates/xyce` holds the rules for running Xyce and reading its files, and works without Python. `crates/python` only converts values. Python holds the circuit, because node keys, elements and expressions are the user's own objects.
- The version is set once, in `Cargo.toml`. `CITATION.cff`, the links in `README.md` and the `Documentation` link in `pyproject.toml` name it too.
- Release: set the version and the changelog date, wait for green CI on that commit, then push the tag `v<version>`. The tag publishes to PyPI, so only the owner pushes it. The PyPI trusted publisher points to `publish.yml` and the environment `pypi`.
