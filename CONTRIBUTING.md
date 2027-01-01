# Contributing

Development needs Python 3.11 or newer and [Rust](https://rustup.rs/). The integration tests also need [Xyce](https://xyce.sandia.gov/downloads/executables/) on PATH.

```bash
python -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[test,quality]"   # again after a change in crates/
python -m pytest                             # without Xyce
python -m pytest -m xyce
cargo test -p xyce
cargo clippy --workspace --all-targets
python -m ruff check . && python -m mypy src/xyce_py
python docs/generate_reference.py            # after a change of the public interface
```

Xyce stays the only parser of its netlist language. Checks in this package cover what Python adds, and never guess circuit semantics or hide an error behind a default.
