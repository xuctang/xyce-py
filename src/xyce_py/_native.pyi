"""The compiled part of the package, built from `crates/python`."""

from collections.abc import Iterable, Iterator, Sequence
from os import PathLike
from pathlib import Path
from typing import final

import numpy as np
from numpy.typing import NDArray

_Path = str | PathLike[str]
# command, working directory, return code, stdout, stderr, elapsed seconds
Execution = tuple[list[str], Path, int, str, str, float]
# name, path, kind ("csv", "measurements" or "text"), required, exclusive.
# A measurement path leaves out the step number.
OutputSpec = tuple[str, str, str, bool, bool]
# name, text, value
Measurement = tuple[str, str, float | None]
# The column labels as Xyce wrote them, and the values by row and column
Table = tuple[list[str], NDArray[np.float64]]
# Written outputs by name. Measurements are keyed by step.
Outputs = dict[str, Table | dict[int, list[Measurement]] | str]
Result = tuple[Execution, Outputs]
_Parameters = Sequence[tuple[str, str]]
_Point = tuple[int, list[tuple[str, str]], Result | None, XyceRunError | None]

class XyceRunError(RuntimeError):
    returncode: int | None
    stdout: str
    stderr: str
    run_dir: Path
    elapsed_sec: float
    command: tuple[str, ...]
    cause: Exception | None

@final
class Sweep:
    """Finished points in order: index, parameters, and a result or an error.

    `points` is read on the calling thread, each point when a worker is free.
    An error of `points` or Ctrl-C stops the running points. `close` waits for them.
    Only `stop` may be called while another call waits, and ends that call too.
    """

    def __new__(
        cls,
        netlist: str,
        outputs: Sequence[OutputSpec],
        points: Iterable[_Parameters],
        *,
        max_workers: int,
        xyce_path: _Path | None = None,
        run_dir: _Path | None = None,
        timeout: float | None = None,
    ) -> Sweep: ...
    def __iter__(self) -> Iterator[_Point]: ...
    def __next__(self) -> _Point: ...
    def close(self) -> None:
        """Wait for the running points and end the iteration."""
    def stop(self) -> None:
        """Stop the running points and end the iteration."""

@final
class RandomPoints:
    """The values of random points, in the order of the distributions.

    A distribution is ("uniform", low, high) or ("normal", mean, deviation). The seed is
    given by its 32-bit words, least first.
    """

    def __new__(
        cls, distributions: Sequence[tuple[str, float, float]], samples: int, seed: Sequence[int]
    ) -> RandomPoints: ...
    def __iter__(self) -> Iterator[list[float]]: ...
    def __next__(self) -> list[float]: ...

def check_distribution(kind: str, first: float, second: float) -> None: ...
def with_parameters(netlist: str, parameters: _Parameters) -> str:
    """The netlist that a sweep runs for these parameters."""

def find_xyce_executable() -> str: ...
def run_xyce(
    args: Sequence[str],
    *,
    xyce_path: _Path | None = None,
    cwd: _Path | None = None,
    timeout: float | None = None,
) -> Execution: ...
def run_project(
    netlist: str,
    outputs: Sequence[OutputSpec],
    *,
    xyce_path: _Path | None = None,
    run_dir: _Path | None = None,
    timeout: float | None = None,
) -> Result: ...
def read_csv_output(csv_path: _Path) -> Table: ...
def parse_measurement_records(measurement_text: str) -> list[Measurement]: ...
def check_node_names(names: Sequence[str]) -> None:
    """Raise ValueError when Xyce takes two of the names for one node."""

def translate_labels(labels: Sequence[str], names: Sequence[tuple[str, str]]) -> list[str]:
    """Rename the nodes in voltage labels, given pairs of the name in Xyce and the new one.

    Raises ValueError when two different labels become equal.
    """

def node_voltage_columns(
    labels: Sequence[str], nodes: Sequence[str]
) -> list[tuple[int, int | None] | None]:
    """The real and, if there is one, the imaginary column of each node."""

def report_path(analysis: str, measurement: str) -> str | None:
    """The report of a measurement without its step number, if its analysis has one."""

def check_output_path(path: str) -> None:
    """Raise ValueError unless the path names a file inside a run directory."""
