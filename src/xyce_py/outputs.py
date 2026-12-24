from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
import csv
import io
from typing import TextIO
from typing import Literal

import pandas as pd

from ._validation import validate_non_empty_string as _validate_non_empty_string


OutputKind = Literal["csv", "text"]


def validate_relative_output_path(output_path: object, field_name: str) -> str:
    output_path = _validate_non_empty_string(output_path, field_name)
    path = Path(output_path)
    posix_path = PurePosixPath(output_path)
    windows_path = PureWindowsPath(output_path)
    if (
        path.is_absolute()
        or posix_path.is_absolute()
        or windows_path.drive
        or windows_path.root
    ):
        raise ValueError(f"{field_name} must be a relative path inside the Xyce run directory.")
    if output_path == "." or not path.name:
        raise ValueError(f"{field_name} must point to a file inside the Xyce run directory.")
    if any(part == ".." for part in (*path.parts, *posix_path.parts, *windows_path.parts)):
        raise ValueError(f"{field_name} cannot contain '..' path traversal.")
    return output_path


def _header(line: str) -> list[str]:
    # Xyce emits bare commas even inside expressions such as Re(V(A,B)).
    fields = []
    depth = start = 0
    quote = ""
    for i, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("Unbalanced CSV header")
        elif char == "," and depth == 0:
            fields.append(line[start:i].strip())
            start = i + 1
    fields.append(line[start:].strip())
    if depth or quote or not all(fields):
        raise ValueError("Incomplete CSV header")
    return [next(csv.reader([f], strict=True))[0] if f.startswith('"') else f for f in fields]


class _WaveformStream(io.TextIOBase):
    """Normalize only the header and validate record widths as pandas reads."""

    mode = "r"

    def __init__(self, source: TextIO) -> None:
        self.source = source
        names = _header(source.readline())
        self.width = len(names)
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n").writerow(names)
        self.header = buffer.getvalue()
        self.line = 1

    def read(self, size: int | None = -1) -> str:
        if size == 0:
            return ""
        lines = self.source.readlines(-1 if size is None else size)
        for line in lines:
            self.line += 1
            # Numeric Xyce data normally needs only a delimiter count.
            if '"' in line:
                try:
                    fields = next(csv.reader([line], strict=True))
                except csv.Error as exc:
                    raise pd.errors.ParserError(f"Invalid row {self.line}: {exc}") from exc
                valid = len(fields) == self.width and all(f.strip() for f in fields)
            else:
                row = line.strip()
                valid = (row.count(",") == self.width - 1 and bool(row)
                         and not row.startswith(",") and not row.endswith(",")
                         and ",," not in row)
                if valid and (" " in row or "\t" in row):
                    valid = all(f.strip() for f in row.split(","))
            if not valid:
                raise ValueError(f"CSV row {self.line} requires {self.width} nonempty fields")
        header, self.header = self.header, ""
        return header + "".join(lines)


def read_csv_output(csv_path: Path | str) -> pd.DataFrame:
    """Read a complete Xyce waveform, including differential and AC columns."""
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as source:
        stream = _WaveformStream(source)
        # pandas 3.1 unified its converters and deprecated float_precision.
        if tuple(map(int, pd.__version__.split(".")[:2])) < (3, 1):
            frame = pd.read_csv(stream, float_precision="round_trip")
        else:
            frame = pd.read_csv(stream)
    if frame.empty:
        raise ValueError(f"No waveform data in {csv_path}")
    return frame


@dataclass(frozen=True)
class OutputSpec:
    """Declare a named CSV or text file relative to the run directory."""
    name: str
    path: str
    kind: OutputKind = "csv"
    required: bool = True

    def __post_init__(self) -> None:
        name = _validate_non_empty_string(self.name, "name")
        path = validate_relative_output_path(self.path, "path")
        if self.kind not in {"csv", "text"}:
            raise ValueError("kind must be exactly 'csv' or 'text'.")
        if not isinstance(self.required, bool):
            raise TypeError("required must be a boolean.")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "path", path)

    @classmethod
    def csv(cls, name: str, path: str, *, required: bool = True) -> OutputSpec:
        return cls(name=name, path=path, kind="csv", required=required)

    @classmethod
    def text(cls, name: str, path: str, *, required: bool = True) -> OutputSpec:
        return cls(name=name, path=path, kind="text", required=required)

    def resolve_path(self, run_dir: Path) -> Path:
        return Path(run_dir) / self.path


@dataclass(frozen=True)
class OutputArtifact:
    """Loaded output and its original path, which may have been cleaned up."""
    spec: OutputSpec
    path: Path
    exists: bool
    frame: pd.DataFrame | None = None
    text: str | None = None


def normalize_output_specs(output_specs: Iterable[OutputSpec]) -> tuple[OutputSpec, ...]:
    specs = tuple(output_specs)
    seen_names: set[str] = set()
    for spec in specs:
        if not isinstance(spec, OutputSpec):
            raise TypeError("output_specs must contain only OutputSpec instances.")
        if spec.name in seen_names:
            raise ValueError(f"Duplicate output spec name: {spec.name!r}.")
        seen_names.add(spec.name)
    return specs


def load_output_artifact(run_dir: Path, spec: OutputSpec) -> OutputArtifact:
    if not isinstance(spec, OutputSpec):
        raise TypeError("spec must be an OutputSpec instance.")

    output_path = spec.resolve_path(run_dir)
    if not output_path.exists():
        if spec.required:
            raise FileNotFoundError(
                f"Required Xyce output {spec.name!r} was not produced at {output_path}."
            )
        return OutputArtifact(spec=spec, path=output_path, exists=False)

    if spec.kind == "csv":
        return OutputArtifact(
            spec=spec,
            path=output_path,
            exists=True,
            frame=read_csv_output(output_path),
        )

    return OutputArtifact(
        spec=spec,
        path=output_path,
        exists=True,
        text=output_path.read_text(encoding="utf-8"),
    )


def collect_output_artifacts(
    run_dir: Path,
    output_specs: Iterable[OutputSpec],
) -> Mapping[str, OutputArtifact]:
    specs = normalize_output_specs(output_specs)
    cache: dict[tuple[Path, str], OutputArtifact] = {}
    artifacts = {}
    for spec in specs:
        key = (spec.resolve_path(run_dir), spec.kind)
        if key not in cache or (spec.required and not cache[key].exists):
            cache[key] = load_output_artifact(run_dir, spec)
        artifacts[spec.name] = replace(cache[key], spec=spec)
    return artifacts
