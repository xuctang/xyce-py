from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time

from ._subprocess import active_sweep, create_windows_job, normalize_timeout_output, terminate_process_tree


def _candidate_xyce_paths() -> tuple[Path, ...]:
    if sys.platform == "win32":
        programs = Path(os.environ.get("ProgramFiles") or "C:/Program Files")
        candidates = list(programs.glob("Xyce*/bin/Xyce.exe"))
    else:
        candidates = [
            *Path("/usr/local").glob("Xyce-Release-*/bin/Xyce"),
            *Path("/usr/local").glob("XyceNF_*/bin/Xyce"),
        ]
    return tuple(sorted(
        candidates,
        key=lambda path: tuple(int(part) for part in re.findall(r"\d+", path.parent.parent.name)),
        reverse=True,
    ))


def _which(name: str) -> str | None:
    if sys.platform != "win32":
        return shutil.which(name)

    # On Windows shutil.which can search the working directory before PATH.
    pathext = os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD"
    extensions = tuple(ext for ext in pathext.split(";") if ext)
    if name.lower().endswith(tuple(ext.lower() for ext in extensions)):
        extensions = ("",)
    for entry in os.environ.get("PATH", "").split(";"):
        directory = entry.strip('"')
        if not directory:
            continue
        for ext in extensions:
            candidate = Path(directory) / (name + ext)
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def find_xyce_executable() -> str:
    """Find Xyce on PATH, then known installations in descending version order."""
    found = _which("Xyce")
    if found is not None:
        return str(Path(found).absolute())
    for candidate in _candidate_xyce_paths():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate.absolute())
    raise FileNotFoundError("Xyce executable was not found on PATH or in known installations.")


def _resolve_xyce_executable(xyce_path: str | os.PathLike[str] | None) -> str:
    if xyce_path is None:
        return find_xyce_executable()
    value = os.fspath(xyce_path)
    if not value:
        raise FileNotFoundError("Xyce executable path is empty.")
    if isinstance(xyce_path, str) and not os.path.dirname(value):
        found = _which(value)
        if found is None:
            raise FileNotFoundError(f"Xyce executable was not found: {value}")
        value = found
    # Validate the original spelling, then anchor it without dereferencing
    # launcher symlinks. The solver may run in a different directory.
    if not stat.S_ISREG(os.stat(value).st_mode) or not os.access(value, os.X_OK):
        raise PermissionError(f"Xyce executable is not executable: {value}")
    return str(Path(value).absolute())


@dataclass(frozen=True)
class XyceProcessResult:
    """Evidence from a completed process, including nonzero normal exits."""

    command: tuple[str, ...]
    cwd: Path
    returncode: int
    stdout: str
    stderr: str
    elapsed_sec: float


class XyceRunError(RuntimeError):
    """A timeout or unsuccessful project run with retained process evidence."""

    def __init__(
        self,
        message: str,
        *,
        returncode: int | None = None,
        stdout: str = "",
        stderr: str = "",
        run_dir: Path | None = None,
        netlist_path: Path | None = None,
        elapsed_sec: float | None = None,
        command: tuple[str, ...] = (),
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.run_dir = run_dir
        self.netlist_path = netlist_path
        self.elapsed_sec = elapsed_sec
        self.command = command
        self.cause = cause


def validate_timeout(timeout: float | None) -> None:
    if timeout is not None and not math.isfinite(timeout):
        raise ValueError("timeout must be finite.")


def run_xyce(
    args: Sequence[str],
    *,
    xyce_path: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
) -> XyceProcessResult:
    """Execute Xyce without interpreting or changing its files.

    ``args`` excludes the executable. A bare string in ``xyce_path`` searches
    PATH. Relative paths, including path objects, start in the caller's
    working directory. Normal exits return evidence. Timeouts raise
    `XyceRunError`, and launch errors keep their native type.
    A timeout stops the solver's POSIX process group or Windows job.
    Launchers that start separate POSIX sessions must manage them directly.
    """
    if isinstance(args, (str, bytes)):
        raise TypeError("args must be a sequence of arguments, not a string.")
    validate_timeout(timeout)
    command = (_resolve_xyce_executable(xyce_path), *args)
    run_dir = Path.cwd() if cwd is None else Path(cwd).absolute()
    started = time.perf_counter()
    creation_flags = 0
    if sys.platform == "win32":
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000004  # CREATE_SUSPENDED
    sweep = active_sweep.get()
    job = create_windows_job()
    assigned = False

    def stop() -> None:
        if job is None:
            terminate_process_tree(process)
        elif assigned:
            job.terminate()
        else:
            process.kill()

    try:
        with subprocess.Popen(
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=os.name != "nt",
            creationflags=creation_flags,
        ) as process:
            try:
                if job is not None:
                    job.assign_and_resume(process.pid)
                    assigned = True
                if sweep is not None:
                    sweep.register(stop)
                stdout_bytes, stderr_bytes = process.communicate(timeout=timeout)
            except BaseException as exc:
                stop()
                if not isinstance(exc, subprocess.TimeoutExpired):
                    raise
                # Only Windows needs to collect output from reader threads.
                # On POSIX a detached process may keep the pipes open indefinitely.
                if sys.platform == "win32":
                    exc.stdout, exc.stderr = process.communicate()
                stdout = normalize_timeout_output(exc.stdout)
                stderr = normalize_timeout_output(exc.stderr)
                raise XyceRunError(
                    f"Xyce timed out after {timeout} seconds.\n{stdout}\n{stderr}",
                    stdout=stdout, stderr=stderr, run_dir=run_dir,
                    elapsed_sec=time.perf_counter() - started, command=command, cause=exc,
                ) from exc
            finally:
                if sweep is not None:
                    sweep.discard(stop)
    finally:
        if job is not None:
            job.close()
    return XyceProcessResult(
        command=command, cwd=run_dir, returncode=process.returncode,
        stdout=normalize_timeout_output(stdout_bytes),
        stderr=normalize_timeout_output(stderr_bytes),
        elapsed_sec=time.perf_counter() - started,
    )
