# Measurement extraction interface

`xyce-py` parses Xyce measurement output files such as `circuit.cir.mt0` through a dedicated measurement result module. The parser accepts Xyce's `NAME = value` output shape, preserves the raw value text, and exposes a float only when Python can parse the value exactly as numeric text. It does not infer failed-measurement semantics or parse measurement expressions; Xyce remains responsible for `.MEASURE` evaluation.

Graph measurements bind node keys through a renderer. Keeping native expressions literal avoids reinterpreting a generated node name as a user key.

A declaration, a numbered report and an event are different units. An
included STEP can generate several reports, so automatic collection uses
files produced by the run. Continuous measurements can repeat a name in one
file. The ordered records preserve these events, and a unique-name mapping
is available only when each name identifies one event.
