from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from fractions import Fraction
from math import isfinite
import re
from typing import Generic, TypeVar

from pandas.api.types import is_float, is_integer

K = TypeVar("K")
V = TypeVar("V")


class FrozenMapping(Mapping[K, V], Generic[K, V]):
    """An owned, read-only mapping that supports pickle round trips."""

    def __init__(self, values: Mapping[K, V]) -> None:
        self.__values = dict(values)

    def __getitem__(self, key: K) -> V:
        return self.__values[key]

    def __iter__(self) -> Iterator[K]:
        return iter(self.__values)

    def __len__(self) -> int:
        return len(self.__values)

    def copy(self) -> dict[K, V]:
        return self.__values.copy()


def validate_non_empty_string(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string.")
    if not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value


def validate_spice_identifier(value: object, field_name: str) -> str:
    text = validate_non_empty_string(value, field_name)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text):
        raise ValueError(f"{field_name} must be a SPICE identifier.")
    return text


def format_spice_value(value: object, field_name: str) -> str:
    """Emit exact integers, binary64 literals or caller-owned SPICE expressions."""
    if isinstance(value, str):
        return validate_non_empty_string(value, field_name)
    if is_integer(value):
        return str(int(value))
    if isinstance(value, Fraction):
        if value.denominator == 1:
            return str(value.numerator)
        try:
            number = float(value)
        except OverflowError as exc:
            raise ValueError(f"{field_name} exceeds the floating-point range.") from exc
        if number == 0:
            raise ValueError(f"{field_name} underflows the floating-point range.")
    elif is_float(value):
        number = float(value)
        if not isfinite(number):
            raise ValueError(f"{field_name} must be finite.")
        if number != value:
            raise ValueError(f"{field_name} cannot be represented exactly as a float.")
    else:
        raise TypeError(f"{field_name} must be numeric or a SPICE string.")
    return repr(number)


def format_assignments(values: Mapping[str, object], field_name: str) -> str:
    return " ".join(
        f"{validate_spice_identifier(name, f'{field_name} key')}={format_spice_value(value, f'{field_name} value')}"
        for name, value in values.items()
    )


def owned_items(items: Iterable[V], field_name: str) -> tuple[V, ...]:
    if isinstance(items, (str, bytes)) or not isinstance(items, Iterable):
        raise TypeError(f"{field_name} must be a non-string iterable.")
    return tuple(items)
