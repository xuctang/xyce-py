# Parameter sweep interface

`XyceParameterSweep` runs Python-side parameter sweeps by generating explicit `.PARAM` variants and executing each variant through `XyceProject`. It does not parse or emulate Xyce `.STEP`; raw netlists can still use native `.STEP` directly through `XyceProject`. Sweep parameters must not already be defined by top-level `.PARAM` statements in the base netlist, because implicit overriding would make ordering and ownership unclear. A same-named parameter inside a `.SUBCKT` is local and does not conflict.

Both parameter and Monte Carlo sweeps share the same limited conflict scanner. It
skips the title and native comments, joins `+` continuations, tracks nested
`.SUBCKT` / `.ENDS` scopes, and excludes quoted or braced expressions from
assignment matching. It follows the comment and continuation rules in the
[Xyce Users' Guide, section 4.1.3](https://www.sandia.gov/app/uploads/sites/155/2022/02/Users_Guide.pdf)
and the parameter scoping rules in the
[Xyce 7.10 Reference Guide, `.SUBCKT`](https://xyce.sandia.gov/download/2068/?tmstv=1754510749).
This scanner does not resolve `.INCLUDE` or `.LIB` files or validate complete
netlist syntax. Xyce owns those semantics; callers must keep swept names free of
conflicting top-level definitions in included files. The base text is preserved.
