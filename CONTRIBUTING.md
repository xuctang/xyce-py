# Contributing

Thank you for improving `xyce-py`.

## Development Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[test,quality]'
```

## Checks

Run the relevant checks before opening a pull request:

```bash
pytest tests/unit
pytest tests/property
pytest -m xyce tests/integration
# In an environment installed from a wheel or sdist
pytest -m packaging tests/packaging
python -m mypy src/xyce_py
python -m ruff check src tests
```

Real-Xyce integration tests require a local Sandia Xyce executable and are marked
with `@pytest.mark.xyce`. Explicit selection requires Xyce. Regenerate the API reference with `python docs/generate_reference.py` after an editable install.

## Contribution Rules

- Keep Xyce as the simulator; do not reimplement Xyce parsing or solving in this package.
- Preserve fail-fast validation for package-owned Python contracts.
- Do not add hidden defaults, fallback behavior, or guessed circuit semantics.
- Keep runtime dependencies in `pyproject.toml`; use constraints files only for documented reproducibility cases.
