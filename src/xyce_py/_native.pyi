"""The compiled part of the package, built from `crates/python`."""

from collections.abc import Iterable, Iterator, Sequence
from os import PathLike
from pathlib import Path
from typing import final

import numpy as np
from numpy.typing import NDArray

_Path = str | PathLike[str]
# command, working directory, return code, stdout, stderr, elapsed seconds
_Execution = tuple[list[str], Path, int, str, str, float]
# name, path, kind ("csv", "measurements" or "text"), required.
# A measurement path leaves out the step number.
_OutputSpec = tuple[str, str, str, bool]
# name, text, value
_Measurement = tuple[str, str, float | None]
# The column labels as Xyce wrote them, and the values by row and column
_Table = tuple[list[str], NDArray[np.float64]]
# Written outputs by name. Measurements are keyed by step.
_Outputs = dict[str, _Table | dict[int, list[_Measurement]] | str]
_Parameters = Sequence[tuple[str, str]]

class XyceRunError(RuntimeError):
    """A timeout or unsuccessful project run with retained process evidence."""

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
    Call `close` at the end, or `stop` after a KeyboardInterrupt.
    """

    def __new__(
        cls,
        netlist: str,
        outputs: Sequence[_OutputSpec],
        points: Iterable[_Parameters],
        *,
        max_workers: int,
        xyce_path: _Path | None = None,
        run_dir: _Path | None = None,
        timeout: float | None = None,
    ) -> Sweep: ...
    def __iter__(self) -> Iterator[
        tuple[int, list[tuple[str, str]], tuple[_Execution, _Outputs] | None, XyceRunError | None]
    ]: ...
    def __next__(self) -> tuple[
        int, list[tuple[str, str]], tuple[_Execution, _Outputs] | None, XyceRunError | None
    ]: ...
    def close(self) -> None:
        """Wait for the running points and end the iteration."""
    def stop(self) -> None:
        """Stop the running points and end the iteration."""

def find_xyce_executable() -> Path: ...
def run_xyce(
    args: Sequence[str],
    *,
    xyce_path: _Path | None = None,
    cwd: _Path | None = None,
    timeout: float | None = None,
) -> _Execution: ...
def run_project(
    netlist: str,
    outputs: Sequence[_OutputSpec],
    *,
    xyce_path: _Path | None = None,
    run_dir: _Path | None = None,
    timeout: float | None = None,
) -> tuple[_Execution, _Outputs]: ...
def read_csv_output(csv_path: _Path) -> _Table: ...
def parse_measurement_records(measurement_text: str) -> list[_Measurement]: ...
def translate_labels(labels: Sequence[str], names: dict[str, str]) -> list[str]:
    """Rename the nodes in voltage labels. The keys of `names` are upper case.

    Raises ValueError when two different labels become equal.
    """

def node_voltage_columns(
    labels: Sequence[str], nodes: Sequence[str]
) -> list[tuple[int, int | None] | None]:
    """The real and, if there is one, the imaginary column of each node."""

def check_output_path(path: str) -> None:
    """Raise ValueError unless the path names a file inside a run directory."""
