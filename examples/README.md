# Examples

Install xyce-py, Xyce, ipykernel and nbconvert. Run from the checkout with
`jupyter nbconvert --execute --to notebook --output-dir="$TMPDIR" examples/*.ipynb`.
Each notebook uses a temporary run directory and checks its own numerical results.

1. [Graph quick start](01_circuitgraph_quickstart.ipynb) builds a voltage divider and measures a delayed RC pulse.
2. [Native continuation](02_native_continuation.ipynb) compares an existing file with a managed project on a joint DC DATA path.
3. [Design sweeps](03_sweeps_for_design_analysis.ipynb) collects a Cartesian grid and streams independent samples.
