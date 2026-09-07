# Solver options interface

`CircuitGraph.solver_params` is a package-to-options mapping that emits `.OPTIONS <package> key=value...` lines through `OptionsDirective`. `xyce-py` validates the Python-side mapping shape and directive tokens, but it does not maintain a catalog of valid Xyce option packages or option names.

The compiler emits only caller-provided options, preserving their relative order.
Xyce owns all unset defaults. The former unconditional `GMIN=1e-8` injection was
removed because it changes low-current device behavior. `GMIN` has units of
conductance (siemens); users who need that setting can explicitly pass
`solver_params={"DEVICE": {"GMIN": "1e-8"}}`.
