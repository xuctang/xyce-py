# Compile once per simulation

The compiled body binds user keys to native names before any graph expressions are rendered. A simulation uses that same mapping for projection. Recompiling after a caller has selected output variables could bind those names to a different circuit. Project execution owns file handling so graph and native analyses share the same failure semantics.
