from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import ExitStack
from copy import copy
from dataclasses import dataclass, field
import errno
from os import PathLike
from pathlib import Path
import shutil
import tempfile
from types import MappingProxyType
from typing import Any

from ._validation import validate_non_empty_string as _validate_non_empty_string
from .directives import ParameterDirective, project_measurement_prefixes
from .engine import XyceProcessResult, XyceRunError, _resolve_xyce_executable, run_xyce, validate_timeout
from .measurements import MeasurementResult, parse_measurements
from .outputs import (
    OutputArtifact,
    OutputSpec,
    _AutoMeasurement,
    collect_output_artifacts,
    measurement_files,
    normalize_output_specs,
    select_output_specs,
    validate_relative_output_path,
)


def _run_directory(base_out_dir: Path | str, run_name: str | None,
                   target_dir: Path | None) -> tuple[Path, bool]:
    if target_dir is not None:
        target = Path(target_dir).resolve()
        target.mkdir(parents=True, exist_ok=True)
        return target, False

    base = Path(base_out_dir).resolve()
    if run_name is None:
        base.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="run-", dir=base)), True

    target = (base / run_name).resolve()
    if not target.is_relative_to(base) or target == base:
        raise ValueError(f"Run target escapes base output directory: {target}")
    try:
        target.mkdir(parents=True)
    except FileExistsError:
        if not target.is_dir():
            raise
        return target, False
    return target, True


def _remove_if_empty(directory: Path) -> None:
    try:
        directory.rmdir()
    except OSError as exc:
        if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
            raise


def _write_input(
    netlist_path: Path, content: str, specs: tuple[OutputSpec, ...], reports: tuple[str, ...],
) -> tuple[tuple[OutputSpec, ...], list[Path]]:
    run_dir = netlist_path.parent
    created = []
    paths = {netlist_path}
    writers = []
    for spec in specs:
        path = spec.resolve_path(run_dir)
        if path == netlist_path:
            raise ValueError("Output paths must not overwrite the input circuit.cir netlist.")
        if not path.resolve().is_relative_to(run_dir):
            raise ValueError(f"Run target escapes run directory: {path}")
        if spec._role == "print":
            writers.append(path)
        paths.add(path)
    for path in paths:
        if any(parent in paths for parent in path.parents):
            raise ValueError("Managed run files cannot be parent directories of other files.")
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"Run target already exists: {path}. Choose a new run directory.")

    # Exclusive creates expose case and Unicode aliases on the actual volume.
    with ExitStack() as rollback:
        handle = netlist_path.open("x", encoding="utf-8", newline="")
        rollback.callback(netlist_path.unlink)
        with handle, ExitStack() as probes:
            outputs = paths - {netlist_path}
            for path in outputs:
                missing = []
                parent = path.parent
                while parent != run_dir and not parent.exists():
                    missing.append(parent)
                    parent = parent.parent
                if not parent.is_dir():
                    raise ValueError(f"Managed file cannot be a parent directory: {parent}")
                for directory in reversed(missing):
                    directory.mkdir()
                    created.append(directory)
                    rollback.callback(_remove_if_empty, directory)
            for path in outputs:
                if path.is_dir():
                    raise ValueError(f"Managed file aliases a parent directory: {path}")
                if path.exists() and path.samefile(netlist_path):
                    raise ValueError(f"Output path aliases the input circuit.cir netlist: {path}")
            if len(writers) > 1 or reports:
                for path in writers:
                    try:
                        path.touch(exist_ok=False)
                    except FileExistsError as exc:
                        raise ValueError(f"Multiple PRINT writers for {path}") from exc
                    probes.callback(path.unlink)
            for files in measurement_files(run_dir, reports).values():
                for path in files.values():
                    if any(path.samefile(writer) for writer in writers):
                        raise ValueError(f"PRINT writer conflicts with automatic measurement: {path}")
                    raise FileExistsError(f"Measurement file already exists: {path}")
            readers = select_output_specs(run_dir, specs)
            handle.write(content)
        rollback.pop_all()
    return readers, created


@dataclass(frozen=True)
class XyceProjectResult:
    """Loaded declared outputs and the process evidence for a successful project."""

    execution: XyceProcessResult
    outputs: Mapping[str, OutputArtifact]

    def __post_init__(self) -> None:
        object.__setattr__(self, "outputs", MappingProxyType(dict(self.outputs)))

    def __reduce__(self) -> tuple[Any, tuple[XyceProcessResult, dict[str, OutputArtifact]]]:
        return type(self), (self.execution, dict(self.outputs))

    @property
    def run_dir(self) -> Path:
        return self.execution.cwd

    @property
    def netlist_path(self) -> Path:
        return self.run_dir / "circuit.cir"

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

    def output(self, name: str) -> OutputArtifact:
        """Return one declared output by its name."""
        return self.outputs[_validate_non_empty_string(name, "name")]

    def measurements(self, output_name: str = "measurements") -> Mapping[str, MeasurementResult]:
        """Parse a declared text output as Xyce measurements."""
        if output_name == "measurements" and output_name not in self.outputs:
            choices = [name for name, artifact in self.outputs.items()
                       if artifact.spec._role == "report"]
            if len(choices) > 1:
                raise ValueError(f"Multiple measurement reports. Choose an output: {', '.join(choices)}")
            if choices:
                output_name = choices[0]
        artifact = self.output(output_name)
        if artifact.text is None:
            raise TypeError(f"Output {output_name!r} is not a text output artifact.")
        return parse_measurements(artifact.text)


@dataclass(frozen=True)
class XyceProject:
    """A native netlist and the files to load after successful execution.

    Xyce parses the supplied text as written, including decks ending at EOF.
    """

    name: str
    netlist_content: str
    output_specs: tuple[OutputSpec, ...] = ()
    # Selecting reports to read never narrows the files Xyce may write.
    _measurement_families: tuple[str, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        name = _validate_non_empty_string(self.name, "name")
        content = _validate_non_empty_string(self.netlist_content, "netlist_content")
        reports = project_measurement_prefixes(content)
        specs = normalize_output_specs(self.output_specs, defer_aliases=True)
        reports.update(spec.prefix for spec in specs if isinstance(spec, _AutoMeasurement))
        object.__setattr__(self, "_measurement_families", tuple(sorted(reports)))
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "netlist_content", content)
        object.__setattr__(self, "output_specs", specs)

    def _with_parameters(self, name: str, title: str, newline: str, body: str,
                         parameters: tuple[ParameterDirective, ...]) -> XyceProject:
        # Single-line parameters after the title leave the project's output declarations intact.
        content = newline.join((title, *(item.to_spice() for item in parameters), body))
        point = copy(self)
        object.__setattr__(point, "name", name)
        object.__setattr__(point, "netlist_content", content)
        return point

    @classmethod
    def from_file(
        cls,
        path: Path | str,
        *,
        output_specs: Iterable[OutputSpec] = (),
        name: str | None = None,
    ) -> XyceProject:
        """Read netlist text; execution writes a new copy in the run directory.

        Use run_xyce directly when the original file name or relative includes
        must retain their original directory context.
        """
        path = Path(path)
        with path.open(encoding="utf-8", newline="") as source:
            return cls(name if name is not None else path.stem, source.read(), tuple(output_specs))

    def run(
        self,
        *,
        xyce_path: str | PathLike[str] | None = None,
        base_out_dir: Path | str = "_xyce_runs",
        run_name: str | None = None,
        target_dir: Path | None = None,
        keep_run_dir: bool = True,
        timeout: float | None = None,
    ) -> XyceProjectResult:
        """Run in an isolated directory, load declared outputs, then optionally clean.

        Use run_name under base_out_dir or supply an exact target_dir.
        Failed runs retain their files. Only private temporary directories are
        removed recursively. Named runs retain undeclared files and remove
        only empty directories they created. Caller directories are retained.
        """
        if run_name is not None:
            if target_dir is not None:
                raise ValueError("Choose either run_name under base_out_dir or an exact target_dir.")
            run_name = validate_relative_output_path(run_name, "run_name")
        if not isinstance(keep_run_dir, bool):
            raise TypeError("keep_run_dir must be a boolean.")
        validate_timeout(timeout)
        executable = _resolve_xyce_executable(xyce_path)
        run_dir, owns_run_dir = _run_directory(base_out_dir, run_name, target_dir)
        netlist_path = run_dir / "circuit.cir"
        try:
            readers, created = _write_input(
                netlist_path, self.netlist_content, self.output_specs, self._measurement_families,
            )
        except BaseException:
            if owns_run_dir:
                _remove_if_empty(run_dir)
            raise
        try:
            execution = run_xyce(
                [netlist_path.name], xyce_path=executable, cwd=run_dir, timeout=timeout,
            )
        except XyceRunError as exc:
            exc.netlist_path = netlist_path
            raise
        except OSError as exc:
            exc.add_note(f"Retained run directory: {run_dir}")
            raise
        if execution.returncode != 0:
            raise XyceRunError(
                f"Xyce failed (code {execution.returncode}).\n{execution.stdout}\n{execution.stderr}",
                returncode=execution.returncode, stdout=execution.stdout,
                stderr=execution.stderr, run_dir=run_dir, netlist_path=netlist_path,
                elapsed_sec=execution.elapsed_sec, command=execution.command,
            )
        try:
            outputs = collect_output_artifacts(run_dir, readers)
        except Exception as exc:
            raise XyceRunError(
                f"Unable to load Xyce project outputs: {exc}",
                returncode=execution.returncode, stdout=execution.stdout,
                stderr=execution.stderr, run_dir=run_dir, netlist_path=netlist_path,
                elapsed_sec=execution.elapsed_sec, command=execution.command, cause=exc,
            ) from exc
        result = XyceProjectResult(execution, outputs)
        if not keep_run_dir:
            if owns_run_dir and run_name is None:
                shutil.rmtree(run_dir)
            else:
                netlist_path.unlink(missing_ok=True)
                for path in {artifact.path for artifact in outputs.values() if artifact.exists}:
                    path.unlink(missing_ok=True)
                if owns_run_dir:
                    for directory in reversed(created):
                        _remove_if_empty(directory)
                    _remove_if_empty(run_dir)
        return result
