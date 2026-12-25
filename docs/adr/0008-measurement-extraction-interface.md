# Measurement extraction interface

Xyce owns measurement evaluation and failure semantics. Preserve raw reported
values rather than interpreting nonnumeric text as a measurement failure.
Graph measurements bind node keys through a renderer; keeping native
expressions literal avoids reinterpreting a generated node name as a user key.

A declaration, a numbered report and an event are different units. An included
STEP can generate several reports, so automatic collection uses files produced
by the run. Continuous measurements can repeat a name in one file. Ordered
records preserve these events; a unique-name mapping is meaningful only when
each name identifies one event.
