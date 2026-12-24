from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from numbers import Real
from typing import Generic, TypeVar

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


def validate_real(value: object, field_name: str) -> Real:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{field_name} must be numeric.")
    return value


def format_spice_value(value: object, field_name: str) -> str:
    if isinstance(value, str):
        return validate_non_empty_string(value, field_name)
    return str(validate_real(value, field_name))


def owned_items(items: Iterable[V], field_name: str) -> tuple[V, ...]:
    if isinstance(items, (str, bytes)) or not isinstance(items, Iterable):
        raise TypeError(f"{field_name} must be a non-string iterable.")
    return tuple(items)
