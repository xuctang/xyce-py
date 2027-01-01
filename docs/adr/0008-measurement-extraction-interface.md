# Measurement extraction interface

Xyce owns measurement evaluation and failure semantics. Preserve raw reported
values rather than interpreting nonnumeric text as a measurement failure.
A measurement belongs to the run that evaluates it, because Xyce rejects a
measurement of another analysis. Functions bind node keys; keeping native
expressions literal avoids reinterpreting a generated node name as a user key.

A declaration, a numbered report and an event are different units. An included
STEP can generate several reports, so the output holds the files that the run
produced, by step number. Continuous measurements can repeat a name in one file. Ordered
records preserve these events; a unique-name mapping is meaningful only when
each name identifies one event.
