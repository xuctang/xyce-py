from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterable
import shutil
from pathlib import Path
from typing import Optional
import subprocess
import sys
import time
import tempfile

import pandas as pd

from ._subprocess import normalize_timeout_output
from .outputs import read_csv_output, validate_relative_output_path


def _candidate_xyce_paths() -> tuple[Path, ...]:
    candidates = [
        *sorted(Path("/usr/local").glob("Xyce-Release-*/bin/Xyce")),
        *sorted(Path("/usr/local").glob("XyceNF_*/bin/Xyce")),
    ]
    windows_program_files = Path("C:/Program Files")
    if sys.platform == "win32" and windows_program_files.exists():
        candidates.extend(sorted(windows_program_files.glob("Xyce*/bin/Xyce.exe")))
    return tuple(candidates)


def find_xyce_executable() -> str:
    for candidate_path in _candidate_xyce_paths():
        if candidate_path.exists():
            return str(candidate_path)
    return shutil.which("Xyce") or "Xyce"


def _read_waveforms(csv_path: Path) -> pd.DataFrame:
    return read_csv_output(csv_path)


def _cleanup_run_artifacts(
    *,
    run_dir: Path,
    netlist_path: Path,
    csv_path: Path,
    remove_run_dir: bool,
) -> None:
    if remove_run_dir:
        if run_dir.exists():
            shutil.rmtree(run_dir)
        return

    artifact_paths = [netlist_path, csv_path, csv_path.with_suffix(".prn")]
    for artifact_path in artifact_paths:
        artifact_path.unlink(missing_ok=True)


@dataclass(frozen=True)
class XyceExecutionResult:
    run_dir: Path
    netlist_path: Path
    stdout: str
    stderr: str
    waveforms: pd.DataFrame
    solve_time_sec: float
    owns_run_dir: bool = False


def run_xyce_netlist(
    *,
    xyce_path: str,
    base_out_dir: Path | str,
    netlist_content: str,
    csv_name: str,
    run_name: str | None = None,
    target_dir: Optional[Path] = None,
    keep_run_dir: bool = False,
    timeout: float | None = None,
    output_paths: Iterable[str] = (),
) -> XyceExecutionResult:
    if isinstance(output_paths, str):
        raise TypeError("output_paths must be an iterable of relative paths, not a string.")
    csv_name = validate_relative_output_path(csv_name, "csv_name")
    declared_paths = dict.fromkeys([
        csv_name,
        *(validate_relative_output_path(path, "output_paths item") for path in output_paths),
    ])
    if any(Path(path) == Path("circuit.cir") for path in declared_paths):
        raise ValueError("Output paths must not overwrite the input circuit.cir netlist.")
    if target_dir is not None:
        run_dir = Path(target_dir)
        remove_run_dir = False
    else:
        base_path = Path(base_out_dir)
        if not base_path.is_absolute():
            base_path = base_path.resolve()
        if run_name is None:
            base_path.mkdir(parents=True, exist_ok=True)
            run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=base_path))
            remove_run_dir = True
        else:
            run_dir = base_path / run_name
            remove_run_dir = not run_dir.exists()
    run_dir.mkdir(parents=True, exist_ok=True)

    netlist_path = run_dir / "circuit.cir"
    csv_path = run_dir / csv_name
    output_targets = [run_dir / path for path in declared_paths]
    for path in [netlist_path, *output_targets, csv_path.with_suffix(".prn")]:
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"Run target already exists: {path}. Choose a new run directory.")
    for path in output_targets:
        path.parent.mkdir(parents=True, exist_ok=True)
    with netlist_path.open("x", encoding="utf-8") as netlist_file:
        netlist_file.write(netlist_content)

    solve_started_at = time.perf_counter()
    try:
        completed_process = subprocess.run(
            [xyce_path, netlist_path.name],
            cwd=run_dir,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        solve_time_sec = time.perf_counter() - solve_started_at
        stdout = normalize_timeout_output(exc.stdout)
        stderr = normalize_timeout_output(exc.stderr)
        raise XyceRunError(
            (
                f"Xyce timed out after {exc.timeout} seconds.\n\n"
                f"--- XYCE STDOUT (Partial) ---\n{stdout}\n"
                f"--- XYCE STDERR (Partial) ---\n{stderr}"
            ),
            stdout=stdout,
            stderr=stderr,
            run_dir=run_dir,
            netlist_path=netlist_path,
            csv_path=csv_path,
            solve_time_sec=solve_time_sec,
        ) from exc
    solve_time_sec = time.perf_counter() - solve_started_at

    if completed_process.returncode != 0:
        error_message = (
            f"Xyce failed (code {completed_process.returncode}).\n\n"
            f"--- XYCE STDOUT (Detailed Error) ---\n{completed_process.stdout}\n"
            f"--- XYCE STDERR ---\n{completed_process.stderr}"
        )
        raise XyceRunError(
            error_message,
            returncode=completed_process.returncode,
            stdout=completed_process.stdout,
            stderr=completed_process.stderr,
            run_dir=run_dir,
            netlist_path=netlist_path,
            csv_path=csv_path,
            solve_time_sec=solve_time_sec,
        )

    waveforms = _read_waveforms(csv_path)

    if not keep_run_dir:
        _cleanup_run_artifacts(
            run_dir=run_dir,
            netlist_path=netlist_path,
            csv_path=csv_path,
            remove_run_dir=remove_run_dir,
        )

    return XyceExecutionResult(
        run_dir,
        netlist_path,
        completed_process.stdout,
        completed_process.stderr,
        waveforms,
        solve_time_sec,
        owns_run_dir=remove_run_dir,
    )


class XyceRunError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        returncode: Optional[int] = None,
        stdout: str = "",
        stderr: str = "",
        run_dir: Optional[Path] = None,
        netlist_path: Optional[Path] = None,
        csv_path: Optional[Path] = None,
        solve_time_sec: Optional[float] = None,
    ):
        super().__init__(message)
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.run_dir = run_dir
        self.netlist_path = netlist_path
        self.csv_path = csv_path
        self.solve_time_sec = solve_time_sec
