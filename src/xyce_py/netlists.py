from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
import shutil
import tempfile
from types import MappingProxyType
from typing import Any

from ._validation import validate_non_empty_string as _validate_non_empty_string
from .engine import XyceProcessResult, XyceRunError, _resolve_xyce_executable, run_xyce
from .measurements import MeasurementResult, parse_measurements
from .outputs import (
    OutputArtifact,
    OutputSpec,
    collect_output_artifacts,
    normalize_output_specs,
    validate_relative_output_path,
)


def _netlist_has_end(netlist_content: str) -> bool:
    for line in netlist_content.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("*") and stripped.split(maxsplit=1)[0].upper() == ".END":
            return True
    return False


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
    def solve_time_sec(self) -> float:
        return self.execution.elapsed_sec

    def output(self, name: str) -> OutputArtifact:
        """Return one declared output by its name."""
        return self.outputs[_validate_non_empty_string(name, "name")]

    def measurements(self, output_name: str = "measurements") -> Mapping[str, MeasurementResult]:
        """Parse a declared text output as Xyce measurements."""
        artifact = self.output(output_name)
        if artifact.text is None:
            raise TypeError(f"Output {output_name!r} is not a text output artifact.")
        return parse_measurements(artifact.text)


@dataclass(frozen=True)
class XyceProject:
    """A complete native netlist and the files to load after successful execution."""

    name: str
    netlist_content: str
    output_specs: tuple[OutputSpec, ...] = ()

    def __post_init__(self) -> None:
        name = _validate_non_empty_string(self.name, "name")
        content = _validate_non_empty_string(self.netlist_content, "netlist_content")
        if not _netlist_has_end(content):
            raise ValueError("netlist_content must contain a top-level '.END' line.")
        specs = normalize_output_specs(self.output_specs)
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "netlist_content", content)
        object.__setattr__(self, "output_specs", specs)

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
        return cls(name if name is not None else path.stem,
                   path.read_text(encoding="utf-8"), tuple(output_specs))

    def run(
        self,
        *,
        xyce_path: str | None = None,
        base_out_dir: Path | str = "_xyce_runs",
        run_name: str | None = None,
        target_dir: Path | None = None,
        keep_run_dir: bool = True,
        timeout: float | None = None,
    ) -> XyceProjectResult:
        """Run in an isolated directory, load declared outputs, then optionally clean.

        Failed runs retain their files. Caller-owned directories are never removed;
        cleanup there removes only the new netlist and declared output files.
        """
        if run_name is not None:
            run_name = validate_relative_output_path(run_name, "run_name")
        if not isinstance(keep_run_dir, bool):
            raise TypeError("keep_run_dir must be a boolean.")
        executable = _resolve_xyce_executable(xyce_path)
        managed = {Path("circuit.cir")}
        for spec in self.output_specs:
            output = Path(spec.path)
            if output == Path("circuit.cir"):
                raise ValueError("Output paths must not overwrite the input circuit.cir netlist.")
            managed.add(output)
            if spec.kind == "csv":
                managed.add(output.with_suffix(".prn"))
        for path in managed:
            if any(parent in managed for parent in path.parents if parent != Path(".")):
                raise ValueError("Managed run files cannot be parent directories of other files.")

        if target_dir is not None:
            run_dir = Path(target_dir).resolve()
            owns_run_dir = False
        else:
            base = Path(base_out_dir).resolve()
            if run_name is None:
                base.mkdir(parents=True, exist_ok=True)
                run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=base))
                owns_run_dir = True
            else:
                run_dir = base / run_name
                owns_run_dir = not run_dir.exists()
        run_dir.mkdir(parents=True, exist_ok=True)
        managed_paths = {run_dir / path for path in managed}
        for path in managed_paths:
            if not path.resolve().is_relative_to(run_dir):
                raise ValueError(f"Run target escapes run directory: {path}")
            if path.exists() or path.is_symlink():
                raise FileExistsError(f"Run target already exists: {path}. Choose a new run directory.")
        for path in managed_paths:
            path.parent.mkdir(parents=True, exist_ok=True)
        netlist_path = run_dir / "circuit.cir"
        with netlist_path.open("x", encoding="utf-8") as netlist_file:
            netlist_file.write(self.netlist_content)
        try:
            execution = run_xyce(
                [netlist_path.name], xyce_path=executable, cwd=run_dir, timeout=timeout,
            )
        except XyceRunError as exc:
            exc.netlist_path = netlist_path
            raise
        if execution.returncode != 0:
            raise XyceRunError(
                f"Xyce failed (code {execution.returncode}).\n{execution.stdout}\n{execution.stderr}",
                returncode=execution.returncode, stdout=execution.stdout,
                stderr=execution.stderr, run_dir=run_dir, netlist_path=netlist_path,
                solve_time_sec=execution.elapsed_sec, command=execution.command,
            )
        try:
            outputs = collect_output_artifacts(run_dir, self.output_specs)
        except Exception as exc:
            raise XyceRunError(
                f"Unable to load Xyce project outputs: {exc}",
                returncode=execution.returncode, stdout=execution.stdout,
                stderr=execution.stderr, run_dir=run_dir, netlist_path=netlist_path,
                solve_time_sec=execution.elapsed_sec, command=execution.command, cause=exc,
            ) from exc
        result = XyceProjectResult(execution, outputs)
        if not keep_run_dir:
            if owns_run_dir:
                shutil.rmtree(run_dir)
            else:
                for path in managed_paths:
                    path.unlink(missing_ok=True)
        return result
