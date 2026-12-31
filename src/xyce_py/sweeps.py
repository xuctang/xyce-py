from __future__ import annotations

from collections.abc import Generator, Iterable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from copy import deepcopy
from dataclasses import dataclass, field
from itertools import product
from os import PathLike
from pathlib import Path
import re
from types import MappingProxyType

from ._subprocess import SweepProcesses, active_sweep
from ._validation import owned_items
from .directives import DirectiveValue, ParameterDirective, existing_param_names
from .outputs import validate_relative_output_path
from .netlists import XyceProject, XyceProjectResult
from .engine import XyceRunError, validate_timeout


def _validate_sweep_index(index: object) -> int:
    if isinstance(index, bool) or not isinstance(index, int):
        raise TypeError("index must be an integer.")
    if index < 0:
        raise ValueError("index must be non-negative.")
    return index


def _normalize_point(parameters: Mapping[str, DirectiveValue], existing: set[str]) -> tuple[ParameterDirective, ...]:
    if not isinstance(parameters, Mapping):
        raise TypeError("Each sweep point must be a parameter mapping.")
    normalized = []
    seen: set[str] = set()
    for name, value in parameters.items():
        parameter = ParameterDirective(name, value)
        key = parameter.name.upper()
        if key in seen:
            raise ValueError(f"Duplicate sweep parameter name: {name!r}.")
        if key in existing:
            raise ValueError(f"Sweep parameter already defined by a top-level .PARAM: {name!r}.")
        seen.add(key)
        normalized.append(parameter)
    return tuple(normalized)


@dataclass(frozen=True, init=False)
class SweepRunResult:
    """A point's original index, rendered parameters, and outcome.

    Accessing ``result`` rethrows the solver error for a failed point.
    """

    index: int
    parameters: Mapping[str, str]
    _result: XyceProjectResult | None = field(repr=False)
    error: XyceRunError | None

    def __init__(self, index: int, parameters: Mapping[str, str],
                 result: XyceProjectResult | None = None,
                 error: XyceRunError | None = None) -> None:
        if (result is None) == (error is None):
            raise ValueError("A sweep point must have exactly one result or error.")
        object.__setattr__(self, "index", _validate_sweep_index(index))
        object.__setattr__(self, "parameters", MappingProxyType(dict(parameters)))
        object.__setattr__(self, "_result", result)
        # Exceptions retain their entire call stack, including caller-owned data.
        object.__setattr__(self, "error", deepcopy(error))

    @property
    def result(self) -> XyceProjectResult:
        """Return this point's project result, or raise its saved error."""
        if self.error is not None:
            error = deepcopy(self.error)
            raise error from error.cause
        assert self._result is not None
        return self._result

    def __reduce__(self) -> tuple[object, tuple[object, ...]]:
        return (type(self), (self.index, dict(self.parameters), self._result, self.error))


@dataclass(frozen=True)
class XyceParameterSweepResult:
    """Collected sweep outcomes in input order, including failures."""

    name: str
    runs: tuple[SweepRunResult, ...]

    def run(self, index: int) -> SweepRunResult:
        """Look up an outcome by its original point index."""
        index = _validate_sweep_index(index)
        # Collected runs are dense. A caller can also retain a reordered subset.
        if index < len(self.runs) and self.runs[index].index == index:
            return self.runs[index]
        for outcome in self.runs:
            if outcome.index == index:
                return outcome
        raise KeyError(index)


@dataclass(frozen=True)
class _ProductPoints:
    names: tuple[str, ...]
    axes: tuple[tuple[DirectiveValue, ...], ...]

    def __iter__(self) -> Iterator[Mapping[str, DirectiveValue]]:
        for values in product(*self.axes):
            yield dict(zip(self.names, values))


class XyceParameterSweep:
    """Run parameter mappings against a project without materializing the points.

    Points are consumed once per iteration. A one-shot iterator is exhausted
    after execution; provide a new iterator to repeat externally sampled data.
    Top-level .PARAM definitions cannot be replaced. Native .GLOBAL_PARAM and
    subcircuit-local .PARAM definitions retain Xyce's scope semantics.
    """

    def __init__(self, project: XyceProject,
                 points: Iterable[Mapping[str, DirectiveValue]]) -> None:
        if not isinstance(project, XyceProject):
            raise TypeError("project must be an XyceProject.")
        self.project = project
        self.points = points

    @classmethod
    def from_product(cls, project: XyceProject,
                     parameters: Mapping[str, Iterable[DirectiveValue]]) -> XyceParameterSweep:
        """Create a Cartesian product in mapping and value iteration order."""
        if not isinstance(parameters, Mapping):
            raise TypeError("parameters must be a mapping.")
        if not parameters:
            raise ValueError("parameters must be a non-empty mapping.")
        names = tuple(parameters)
        axes = tuple(owned_items(parameters[name], "parameter axis") for name in names)
        return cls(project, _ProductPoints(names, axes))

    def iter_runs(self, *, xyce_path: str | PathLike[str] | None = None,
                  base_out_dir: Path | str = "_xyce_runs", run_name: str | None = None,
                  keep_run_dirs: bool = True, timeout: float | None = None,
                  max_workers: int = 1) -> Generator[SweepRunResult, None, None]:
        """Yield ordered outcomes with at most ``max_workers`` points in flight.

        Solver failures become point outcomes; input, configuration and solver
        discovery errors propagate. Closing the iterator cancels queued work and
        waits for running points before returning. A KeyboardInterrupt
        inside the generator stops its active solver trees. To propagate an
        interrupt from the consumer, call runs.throw(exc) on the suspended
        generator. This cancels active work and re-raises the interrupt.
        """
        if isinstance(max_workers, bool) or not isinstance(max_workers, int):
            raise TypeError("max_workers must be an integer.")
        if max_workers < 1:
            raise ValueError("max_workers must be positive.")
        if run_name is not None:
            run_name = validate_relative_output_path(run_name, "run_name")
        if not isinstance(keep_run_dirs, bool):
            raise TypeError("keep_run_dirs must be a boolean.")

        validate_timeout(timeout)
        source = self.project
        existing = existing_param_names(source.netlist_content)
        parts = re.split(r"(\r\n?|\n)", source.netlist_content, maxsplit=1)
        if len(parts) == 1:
            raise ValueError("A sweep needs a separate netlist title line for parameter insertion.")
        title, newline, body = parts

        def execute(index: int, point: tuple[ParameterDirective, ...]) -> SweepRunResult:
            name = f"{run_name or source.name}_{index:04d}"
            parameters = {item.name: str(item.value) for item in point}
            project = source._with_parameters(name, title, newline, body, point)
            try:
                result = project.run(xyce_path=xyce_path, base_out_dir=base_out_dir,
                                     run_name=name if run_name is not None else None,
                                     keep_run_dir=keep_run_dirs, timeout=timeout)
            except XyceRunError as error:
                return SweepRunResult(index, parameters, error=error)
            return SweepRunResult(index, parameters, result=result)

        points = enumerate(self.points)
        if max_workers == 1:
            for index, parameters in points:
                yield execute(index, _normalize_point(parameters, existing))
            return

        pending: list[Future[SweepRunResult]] = []
        processes = SweepProcesses()
        executor = ThreadPoolExecutor(max_workers=max_workers, initializer=active_sweep.set,
                                      initargs=(processes,))
        try:
            for _ in range(max_workers):
                point = next(points, None)
                if point is None:
                    break
                index, parameters = point
                pending.append(executor.submit(execute, index, _normalize_point(parameters, existing)))
            while pending:
                yield pending.pop(0).result()
                point = next(points, None)
                if point is not None:
                    index, parameters = point
                    pending.append(executor.submit(execute, index, _normalize_point(parameters, existing)))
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

    def run(self, *, xyce_path: str | PathLike[str] | None = None,
            base_out_dir: Path | str = "_xyce_runs", run_name: str | None = None,
            keep_run_dirs: bool = True, timeout: float | None = None,
            max_workers: int = 1) -> XyceParameterSweepResult:
        """Collect ``iter_runs`` into an ordered result, preserving point errors."""
        return XyceParameterSweepResult(self.project.name, tuple(self.iter_runs(
            xyce_path=xyce_path, base_out_dir=base_out_dir, run_name=run_name,
            keep_run_dirs=keep_run_dirs, timeout=timeout, max_workers=max_workers)))
