"""Random points for `XyceProject.sweep`. The numbers are drawn in ``_native``."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import astuple, dataclass
from numbers import Real
from operator import index
from typing import ClassVar

from . import _native
from .directives import point_directives


@dataclass(frozen=True)
class _Distribution:
    _kind: ClassVar[str]

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if isinstance(value, bool) or not isinstance(value, Real):
                raise TypeError(f"{name} must be a number.")
            object.__setattr__(self, name, float(value))
        _native.check_distribution(*self._record())

    def _record(self) -> tuple[str, float, float]:
        first, second = astuple(self)
        return self._kind, first, second


@dataclass(frozen=True)
class UniformDistribution(_Distribution):
    """Values between ``low`` and ``high``."""
    _kind = "uniform"
    low: float
    high: float


@dataclass(frozen=True)
class NormalDistribution(_Distribution):
    """Normal values with this mean and standard deviation."""
    _kind = "normal"
    mean: float
    stddev: float


def random_points(
    parameters: Mapping[str, UniformDistribution | NormalDistribution], samples: int, seed: int = 0,
) -> Iterator[dict[str, float]]:
    """Draw independent points for `XyceProject.sweep`, each one when it is needed.

    A seed always gives the same points: those of one ``random.Random(seed)`` whose
    ``uniform`` and ``gauss`` are called point after point in the order of the parameters,
    as in version 1. For other distributions or correlated parameters, sweep points from
    your own generator.
    """
    point_directives(dict.fromkeys(parameters, 0) if isinstance(parameters, Mapping) else parameters)
    if not parameters:
        raise ValueError("parameters must be a non-empty mapping.")
    if not all(isinstance(item, _Distribution) for item in parameters.values()):
        raise TypeError("Each parameter needs a UniformDistribution or a NormalDistribution.")
    if isinstance(samples, bool) or isinstance(seed, bool):
        raise TypeError("samples and seed must be integers.")
    magnitude = abs(index(seed))
    data = magnitude.to_bytes(4 * max(1, (magnitude.bit_length() + 31) // 32), "little")
    words = [int.from_bytes(data[start:start + 4], "little") for start in range(0, len(data), 4)]
    names = tuple(parameters)
    values = _native.RandomPoints([item._record() for item in parameters.values()], samples, words)
    return (dict(zip(names, point, strict=True)) for point in values)
