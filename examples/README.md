# Examples

Install [Xyce](https://xyce.sandia.gov/downloads/executables/) separately and confirm that `Xyce -v` works.
From the repository root, use a virtual environment with Python 3.11 or newer.

```bash
python -m pip install . ipykernel nbconvert
python -m nbconvert --execute --to notebook --output-dir=build/notebooks examples/*.ipynb
```

Each notebook uses a temporary run directory and checks its own numerical results.

1. [Graph quick start](01_circuitgraph_quickstart.ipynb) builds a voltage divider and measures a delayed RC pulse.
2. [Native continuation](02_native_continuation.ipynb) compares an existing file with a managed project on a joint DC DATA path.
3. [Design sweeps](03_sweeps_for_design_analysis.ipynb) collects a Cartesian grid and streams independent samples.
