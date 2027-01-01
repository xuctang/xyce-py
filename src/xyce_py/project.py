from __future__ import annotations

from collections.abc import Generator, Hashable, Iterable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from copy import deepcopy
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path
import shutil
import tempfile
from typing import Any

import pandas as pd

from ._spice import owned_items, validate_non_empty_string
from ._subprocess import SweepProcesses, active_sweep
from .directives import DirectiveValue, OutputSpec, ParameterDirective
from .engine import XyceProcessResult, XyceRunError, _resolve_xyce_executable, run_xyce, validate_timeout
from .measurements import MeasurementResult, parse_measurement_records
from .outputs import read_csv_output
from ._solutions import node_voltages, translated_labels

_DECK = "circuit.cir"


def _claim_directory(run_dir: str | PathLike[str]) -> Path:
    """Create a run directory. Files of an earlier run never mix with new ones."""
    directory = Path(run_dir).absolute()
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise FileExistsError(f"Run directory is not empty: {directory}")
    return directory


def _load_outputs(directory: Path, specs: Iterable[OutputSpec]) -> dict[str, Any]:
    outputs: dict[str, Any] = {}
    for spec in specs:
        path = directory / spec.path
        if spec.kind == "measurements":
            reports = {
                int(number): file for file in path.parent.iterdir()
                if file.name.startswith(path.name) and (number := file.name[len(path.name):]).isdecimal()
            }
            if reports:
                outputs[spec.name] = {
                    step: parse_measurement_records(reports[step].read_text(encoding="utf-8"))
                    for step in sorted(reports)
                }
        elif path.exists():
            outputs[spec.name] = (read_csv_output(path) if spec.kind == "csv"
                                  else path.read_text(encoding="utf-8"))
        if spec.required and spec.name not in outputs:
            raise FileNotFoundError(f"Required Xyce output {spec.name!r} was not produced at {path}.")
    return outputs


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
        frame.columns = translated_labels(frame.columns, self.project.node_names)
        return frame

    def node_voltages(self, row: int = 0, name: str = "waveforms") -> dict[Hashable, Any]:
        """Return the voltage of each printed node in one row, by the node keys of the circuit.

        AC and noise voltages are complex. ``networkx.set_node_attributes`` puts them on a graph.
        """
        return node_voltages(self.outputs[name], self.project.node_names, row)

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
            error = deepcopy(self.error)
            raise error from error.cause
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
    supplies it.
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
        validate_timeout(timeout)
        return self._execute(self.netlist, (), run_dir, _resolve_xyce_executable(xyce_path), timeout)

    def _execute(
        self, netlist: str, arguments: tuple[str, ...], run_dir: str | PathLike[str] | None,
        executable: str, timeout: float | None,
    ) -> XyceProjectResult:
        directory = Path(tempfile.mkdtemp(prefix="xyce-")) if run_dir is None else _claim_directory(run_dir)
        try:
            (directory / _DECK).write_text(netlist, encoding="utf-8", newline="")
            # Xyce does not create the directories of its output files.
            for spec in self.outputs:
                (directory / spec.path).parent.mkdir(parents=True, exist_ok=True)
            execution = run_xyce((*arguments, _DECK), xyce_path=executable, cwd=directory, timeout=timeout)
        except OSError as exc:
            exc.add_note(f"Retained run directory: {directory}")
            raise
        cause = None
        message = f"Xyce failed (code {execution.returncode}).\n{execution.stdout}\n{execution.stderr}"
        if execution.returncode == 0:
            try:
                outputs = _load_outputs(directory, self.outputs)
            except (OSError, ValueError) as exc:
                cause = exc
                message = f"Unable to load Xyce project outputs: {exc}"
        if execution.returncode or cause:
            raise XyceRunError(
                message, returncode=execution.returncode, stdout=execution.stdout, stderr=execution.stderr,
                run_dir=directory, elapsed_sec=execution.elapsed_sec, command=execution.command, cause=cause,
            ) from cause
        if run_dir is None:
            shutil.rmtree(directory)
        return XyceProjectResult(self, execution, outputs, None if run_dir is None else directory)

    def sweep(
        self,
        points: Iterable[Mapping[str, DirectiveValue]],
        *,
        run_dir: str | PathLike[str] | None = None,
        xyce_path: str | PathLike[str] | None = None,
        timeout: float | None = None,
        max_workers: int = 1,
    ) -> Generator[SweepRunResult, None, None]:
        """Run the project once per parameter mapping and yield the outcomes in input order.

        The values of a point replace top-level .PARAM and .GLOBAL_PARAM definitions of the
        same name, also in included files. Parameters inside a subcircuit keep their scope.
        At most ``max_workers`` points are in flight, and points are consumed as needed.
        Point ``i`` uses the directory ``run_dir/i``, where ``run_dir`` must be new or empty.

        A solver failure becomes the outcome of its point. Input, configuration and solver
        discovery errors propagate. Closing the iterator cancels queued work and waits for
        running points. A KeyboardInterrupt inside the generator stops its active solvers.
        To pass on an interrupt from the consumer, call runs.throw(exc).
        """
        if isinstance(max_workers, bool) or not isinstance(max_workers, int):
            raise TypeError("max_workers must be an integer.")
        if max_workers < 1:
            raise ValueError("max_workers must be positive.")
        validate_timeout(timeout)
        title, newline, body = self.netlist.partition("\n")
        if not newline:
            raise ValueError("A sweep needs a separate netlist title line for parameter insertion.")
        executable = _resolve_xyce_executable(xyce_path)
        directory = None if run_dir is None else _claim_directory(run_dir)
        return self._sweep_points(points, title, body, directory, executable, timeout, max_workers)

    def _sweep_points(
        self, points: Iterable[Mapping[str, DirectiveValue]], title: str, body: str,
        directory: Path | None, executable: str, timeout: float | None, max_workers: int,
    ) -> Generator[SweepRunResult, None, None]:
        def execute(index: int, point: tuple[ParameterDirective, ...]) -> SweepRunResult:
            netlist = "\n".join((title, *(item.to_spice() for item in point), body))
            parameters = {item.name: str(item.value) for item in point}
            try:
                # The first definition is the one from the point.
                result = self._execute(
                    netlist, ("-redefined_params", "usefirst"),
                    None if directory is None else directory / str(index), executable, timeout,
                )
            except XyceRunError as error:
                # Exceptions retain their entire call stack, including caller-owned data.
                return SweepRunResult(index, parameters, error=deepcopy(error))
            return SweepRunResult(index, parameters, result)

        numbered = enumerate(points)
        if max_workers == 1:
            for index, parameters in numbered:
                yield execute(index, _point_directives(parameters))
            return

        pending: list[Future[SweepRunResult]] = []
        processes = SweepProcesses()
        executor = ThreadPoolExecutor(max_workers=max_workers, initializer=active_sweep.set,
                                      initargs=(processes,))

        def submit_next() -> None:
            for index, parameters in numbered:
                pending.append(executor.submit(execute, index, _point_directives(parameters)))
                return

        try:
            for _ in range(max_workers):
                submit_next()
            while pending:
                yield pending.pop(0).result()
                submit_next()
        except KeyboardInterrupt:
            processes.interrupt()
            raise
        finally:
            try:
                # Keep Ctrl-C interruptible while close() waits for active points.
                if pending:
                    wait([future for future in pending if not future.cancel()])
            except KeyboardInterrupt:
                processes.interrupt()
                raise
            finally:
                executor.shutdown(wait=True, cancel_futures=True)
