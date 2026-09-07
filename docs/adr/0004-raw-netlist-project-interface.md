# Raw netlist project interface

`XyceProject` is the raw-netlist interface for callers who already know Xyce syntax or need analysis/device coverage that is not yet modeled by `CircuitGraph`. It carries exact netlist text to Xyce, declares expected output specs explicitly, and leaves Xyce responsible for parsing advanced directives. This keeps `CircuitGraph` focused on topology-based Python construction while giving advanced Xyce users a deeper module for exact netlist execution.

The engine owns run-directory creation, output-target collision checks and
parent-directory preparation. Projects provide every declared output path and
collect artifacts before cleanup. Default runs use unique directories; explicit
paths are preserved and existing targets fail before execution. Directory
ownership travels with the execution result so cleanup preserves caller files.
