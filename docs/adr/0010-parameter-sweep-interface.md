# Independent parameter sweeps

Each mapping describes an independent run. Preserve its index even on failure so filtering results never renumbers inputs. An ordered iterator limits in-flight work and lets callers release completed tables. Collecting it is convenient for small studies.

Sample generation belongs to the caller because libraries and experiments choose their own distributions, correlations and random streams. Native continuation paths couple successive points and must remain one Xyce invocation. A point is inserted before the deck and Xyce runs with `-redefined_params usefirst`, so the value of the point wins over every later top-level definition, including those in included files that a text scan cannot see. Subcircuit scopes retain native semantics.
