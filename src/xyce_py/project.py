"""Run native netlists and load what they write. The work is done in ``_native``."""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from operator import index
from os import PathLike
from pathlib import Path
from types import TracebackType
from typing import Any

import pandas as pd

from . import _native
from ._native import XyceRunError
from ._spice import FrozenMapping, owned_items, validate_non_empty_string
from .directives import DirectiveValue, OutputSpec, ParameterDirective


@dataclass(frozen=True)
class XyceProcessResult:
    """Evidence from a completed process, including nonzero normal exits."""

    command: tuple[str, ...]
    cwd: Path
    returncode: int
    stdout: str
    stderr: str
    elapsed_sec: float


def _process_result(execution: _native.Execution) -> XyceProcessResult:
    return XyceProcessResult(tuple(execution[0]), *execution[1:])


def run_xyce(
    args: Sequence[str],
    *,
    xyce_path: str | PathLike[str] | None = None,
    cwd: str | PathLike[str] | None = None,
    timeout: float | None = None,
) -> XyceProcessResult:
    """Execute Xyce without interpreting or changing its files.

    ``args`` excludes the executable. A bare name in ``xyce_path`` is searched on
    PATH. Relative paths, including path objects, start in the caller's working
    directory. Every exit of the solver itself is a result. A timeout raises
    `XyceRunError`, and launch errors keep their native type.

    A timeout or Ctrl-C stops the solver with the processes that it started, but
    not a process that started its own POSIX session.
    """
    return _process_result(_native.run_xyce(args, xyce_path=xyce_path, cwd=cwd, timeout=timeout))


@dataclass(frozen=True)
class MeasurementResult:
    """A named measurement with its reported text and numeric value.

    The value is None for FAILED and for a Fourier measurement, whose text is its table.
    """

    name: str
    value_text: str
    value: float | None


def _measurement_results(records: Iterable[_native.Measurement]) -> tuple[MeasurementResult, ...]:
    return tuple(MeasurementResult(*record) for record in records)


def parse_measurement_records(measurement_text: str) -> tuple[MeasurementResult, ...]:
    """Return every measurement in file order, including repeated events and FAILED.

    An incomplete entry raises ValueError. The text may end without a line end, which the
    report files of a run may not.
    """
    return _measurement_results(_native.parse_measurement_records(measurement_text))


def _frame(table: _native.Table) -> pd.DataFrame:
    labels, values = table
    return pd.DataFrame(values, columns=labels, copy=False)


def read_csv_output(csv_path: str | PathLike[str]) -> pd.DataFrame:
    """Read a numeric Xyce table as float64 columns under the labels of Xyce.

    Repeated, differential and AC labels are kept. NaN and infinity markers keep their
    meaning. Text, rows of another width and a cut last row raise an error. For tables
    with text columns use a text output and a suitable reader.
    """
    return _frame(_native.read_csv_output(csv_path))


def _labels(columns: Iterable[object]) -> list[str]:
    """The text labels by position. A label of another type cannot name a voltage."""
    return [column if isinstance(column, str) else "" for column in columns]


@dataclass(frozen=True)
class XyceProjectResult:
    """Loaded outputs and process evidence of a successful run.

    ``outputs`` maps each declared name to its table, text or measurement records by step.

    ``run_dir`` keeps the files of the run. It is None when the run used a private
    directory, which is removed after loading. For a point of a sweep, ``project`` is
    the swept project without the values of the point.
    """

    project: XyceProject = field(repr=False)
    execution: XyceProcessResult
    outputs: Mapping[str, Any]
    run_dir: Path | None

    @property
    def stdout(self) -> str:
        return self.execution.stdout

    @property
    def stderr(self) -> str:
        return self.execution.stderr

    @property
    def elapsed_sec(self) -> float:
        """Wall time in seconds for the Xyce process, excluding output loading."""
        return self.execution.elapsed_sec

    @property
    def waveforms(self) -> pd.DataFrame:
        """The output named ``waveforms``, which is the default of PrintDirective."""
        return self.outputs["waveforms"]

    def translated_waveforms(self, name: str = "waveforms") -> pd.DataFrame:
        """Copy a table with the node keys of the circuit in its voltage labels.

        Two nodes whose keys have the same text, such as 1 and "1", raise an error.
        """
        frame = self.outputs[name].copy()
        names = [(native, str(node)) for native, node in self.project.node_names.items()]
        labels = _native.translate_labels(_labels(frame.columns), names)
        frame.columns = [new if isinstance(old, str) else old
                         for old, new in zip(frame.columns, labels, strict=True)]
        return frame

    def node_voltages(self, row: int = 0, name: str = "waveforms") -> dict[Hashable, Any]:
        """Return the voltage of each printed node in one row, by the node keys of the circuit.

        AC and noise voltages are complex. ``networkx.set_node_attributes`` puts them on a graph.
        """
        # Currents stay in the table. Their labels do not identify the branch of every element.
        frame = self.outputs[name]
        values = frame.iloc[index(row)].tolist()
        names = {native: node for native, node in self.project.node_names.items() if native != "0"}
        columns = _native.node_voltage_columns(_labels(frame.columns), list(names))
        voltages: dict[Hashable, Any] = {}
        for node, parts in zip(names.values(), columns, strict=True):
            if parts is not None:
                real, imaginary = parts
                voltages[node] = values[real] if imaginary is None else complex(values[real], values[imaginary])
        return voltages

    def measurements(self, name: str = "measurements", *, step: int | None = None) -> dict[str, MeasurementResult]:
        """Return the measurements of one report by name.

        A run with several steps needs the step number. Use ``outputs[name][step]`` for the
        records in file order, which also hold repeated events of a continuous measurement.
        """
        reports = self.outputs[name]
        if step is None:
            if len(reports) != 1:
                raise ValueError(f"Select one of the steps {list(reports)} of {name!r}.")
            step, = reports
        records = {record.name: record for record in reports[step]}
        if len(records) != len(reports[step]):
            raise ValueError(f"Report {name!r} repeats a measurement. Use outputs[{name!r}][{step}].")
        return records


@dataclass(frozen=True)
class SweepRunResult:
    """A point's index in the input order, its rendered parameters and its outcome.

    Accessing ``result`` raises the solver error of a failed point.
    """

    index: int
    parameters: Mapping[str, str]
    _result: XyceProjectResult | None = field(default=None, repr=False)
    error: XyceRunError | None = None

    @property
    def result(self) -> XyceProjectResult:
        """Return this point's project result, or raise its saved error."""
        if self.error is not None:
            raise self.error.with_traceback(None) from self.error.cause
        assert self._result is not None
        return self._result


def _point_directives(parameters: Mapping[str, DirectiveValue]) -> tuple[ParameterDirective, ...]:
    if not isinstance(parameters, Mapping):
        raise TypeError("Each sweep point must be a parameter mapping.")
    point = tuple(ParameterDirective(name, value) for name, value in parameters.items())
    if len({item.name.upper() for item in point}) != len(point):
        raise ValueError(f"Duplicate sweep parameter name in {list(parameters)}.")
    return point


@dataclass(frozen=True)
class XyceProject:
    """A native netlist and the files to load after a successful run.

    Xyce parses the supplied text as written, including decks ending at EOF.
    ``node_names`` maps SPICE names to the node keys used in results. A compiled circuit
    supplies it. The project keeps a copy. As in Xyce, names that differ only in the case of
    ASCII letters are one node.
    """

    netlist: str
    outputs: tuple[OutputSpec, ...] = ()
    node_names: Mapping[str, Hashable] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        validate_non_empty_string(self.netlist, "netlist")
        outputs = owned_items(self.outputs, "outputs")
        if not all(isinstance(spec, OutputSpec) for spec in outputs):
            raise TypeError("outputs must contain only OutputSpec instances.")
        if len({spec.name for spec in outputs}) != len(outputs):
            raise ValueError(f"Duplicate output name in {[spec.name for spec in outputs]}.")
        object.__setattr__(self, "outputs", outputs)
        names = FrozenMapping(self.node_names)
        _native.check_node_names(list(names))
        if len(set(names.values())) != len(names):
            raise ValueError("node_names must give each node a key of its own.")
        object.__setattr__(self, "node_names", names)

    def run(
        self,
        *,
        run_dir: str | PathLike[str] | None = None,
        xyce_path: str | PathLike[str] | None = None,
        timeout: float | None = None,
    ) -> XyceProjectResult:
        """Run the netlist as circuit.cir in its own directory and load the declared outputs.

        ``run_dir`` must be new or empty, and keeps all files. Without it the run uses a
        private temporary directory, which is removed after loading. A failed run keeps
        its files in either case. See ``XyceRunError.run_dir``.
        """
        return self._result(
            _native.run_project(self.netlist, self._specs(), xyce_path=xyce_path, run_dir=run_dir, timeout=timeout),
            keep=run_dir is not None,
        )

    def _specs(self) -> list[_native.OutputSpec]:
        return [(spec.name, spec.path, spec.kind, spec.required, spec.exclusive) for spec in self.outputs]

    def _result(self, result: _native.Result, *, keep: bool) -> XyceProjectResult:
        execution = _process_result(result[0])
        outputs: dict[str, Any] = {}
        for name, output in result[1].items():
            if isinstance(output, str):
                outputs[name] = output
            elif isinstance(output, dict):
                outputs[name] = {step: _measurement_results(records) for step, records in output.items()}
            else:
                outputs[name] = _frame(output)
        return XyceProjectResult(self, execution, outputs, execution.cwd if keep else None)

    def sweep(
        self,
        points: Iterable[Mapping[str, DirectiveValue]],
        *,
        run_dir: str | PathLike[str] | None = None,
        xyce_path: str | PathLike[str] | None = None,
        timeout: float | None = None,
        max_workers: int = 1,
    ) -> XyceSweep:
        """Run the project once per parameter mapping and yield the outcomes in input order.

        The values of a point replace top-level .PARAM and .GLOBAL_PARAM definitions of the
        same name, also in included files. Parameters inside a subcircuit keep their scope.
        At most ``max_workers`` points are in flight, and points are consumed as needed.
        Point ``i`` uses the directory ``run_dir/i``, where ``run_dir`` must be new or empty.
        Random samples come from the caller, whose study owns the distribution and the seed.

        A solver failure becomes the outcome of its point. Input, configuration and solver
        discovery errors propagate. See `XyceSweep` for ending a sweep early.
        """
        if isinstance(max_workers, bool):
            raise TypeError("max_workers must be an integer.")
        rendered = ([(item.name, str(item.value)) for item in _point_directives(point)] for point in points)
        return XyceSweep(self, run_dir is not None, _native.Sweep(
            self.netlist, self._specs(), rendered,
            max_workers=max_workers, xyce_path=xyce_path, run_dir=run_dir, timeout=timeout,
        ))


class XyceSweep(Iterator[SweepRunResult]):
    """The outcomes of a sweep in input order, as `XyceProject.sweep` returns them.

    ``close`` waits for the running points, so that their files are complete. ``stop``
    ends them at once, and may be called from another thread. Ctrl-C while the sweep
    waits for a point stops it. Use the sweep in a ``with`` statement to stop it also
    when your own code raises. Leaving the statement normally closes it.
    """

    def __init__(self, project: XyceProject, keep: bool, points: _native.Sweep) -> None:
        self._project = project
        self._keep = keep
        self._points = points

    def __next__(self) -> SweepRunResult:
        try:
            number, parameters, result, error = next(self._points)
        except KeyboardInterrupt:
            self.stop()
            raise
        except BaseException:
            self.close()
            raise
        return SweepRunResult(
            number, dict(parameters), None if result is None else self._project._result(result, keep=self._keep), error,
        )

    def close(self) -> None:
        """Wait for the running points and end the iteration."""
        self._points.close()

    def stop(self) -> None:
        """Stop the running points at once and end the iteration."""
        self._points.stop()

    def __enter__(self) -> XyceSweep:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None,
    ) -> None:
        if error is None:
            self.close()
        else:
            self.stop()

    def __del__(self) -> None:
        self.close()
