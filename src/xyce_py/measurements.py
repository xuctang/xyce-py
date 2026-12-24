from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ._validation import validate_non_empty_string as _validate_non_empty_string


@dataclass(frozen=True)
class MeasurementResult:
    """A named measurement with original text and optional numeric value."""
    name: str
    value_text: str
    value: float | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _validate_non_empty_string(self.name, "name"))
        object.__setattr__(self, "value_text", _validate_non_empty_string(self.value_text, "value_text"))
        if self.value is not None and (isinstance(self.value, bool) or not isinstance(self.value, float)):
            raise TypeError("value must be a float or None.")


def _parse_measurement_value(value_text: str) -> float | None:
    try:
        return float(value_text)
    except ValueError:
        return None


def parse_measurement_records(measurement_text: str) -> tuple[MeasurementResult, ...]:
    """Return every measurement in file order, including repeated events and FAILED."""
    if not isinstance(measurement_text, str):
        raise TypeError("measurement_text must be a string.")

    records = []
    for line_number, line in enumerate(measurement_text.splitlines(), start=1):
        stripped_line = line.strip()
        if not stripped_line or stripped_line.startswith("*"):
            continue
        if "=" not in stripped_line:
            raise ValueError(f"Measurement line {line_number} must contain '='.")

        name, value_text = (part.strip() for part in stripped_line.split("=", maxsplit=1))
        name = _validate_non_empty_string(name, f"measurement line {line_number} name")
        value_text = _validate_non_empty_string(value_text, f"measurement line {line_number} value")
        records.append(MeasurementResult(name, value_text, _parse_measurement_value(value_text)))
    return tuple(records)


def parse_measurements(measurement_text: str) -> Mapping[str, MeasurementResult]:
    """Index one report by unique name. Use parse_measurement_records for repeated events."""
    measurements: dict[str, MeasurementResult] = {}
    for record in parse_measurement_records(measurement_text):
        if record.name in measurements:
            raise ValueError(
                f"Duplicate measurement name: {record.name!r}. "
                "Use parse_measurement_records for repeated events."
            )
        measurements[record.name] = record
    return MappingProxyType(measurements)
