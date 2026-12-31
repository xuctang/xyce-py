from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
import csv
import io
import os
from typing import Literal, TextIO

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
    if "\0" in line:
        raise ValueError("NUL in CSV header")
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
    if depth or quote:
        raise ValueError("Incomplete CSV header")
    names = [next(csv.reader([f], strict=True))[0] if f.startswith('"') else f for f in fields]
    if not all(name.strip() for name in names):
        raise ValueError("Incomplete CSV header")
    return names


class _WaveformStream(io.TextIOBase):
    """Normalize only the header and validate record widths as pandas reads."""

    mode = "r"

    def __init__(self, source: TextIO) -> None:
        self.source = source
        self.names = _header(source.readline())
        self.width = len(self.names)
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n").writerow(self.names)
        self.header = buffer.getvalue()
        self.line = 1

    def read(self, size: int | None = -1) -> str:
        if size == 0:
            return ""
        lines = self.source.readlines(-1 if size is None else size)
        for line in lines:
            self.line += 1
            if "\0" in line:
                raise ValueError(f"NUL in CSV row {self.line}")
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
    """Read numeric Xyce waveforms, preserving repeated, differential and AC columns.

    Validation covers record structure and numeric types. Range and rounding
    follow pandas conversion, including possible overflow and underflow.
    Explicit NaN and infinity markers retain their numeric meanings. For
    arbitrary text columns use a text output and a suitable table reader.
    """
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as source:
        stream = _WaveformStream(source)
        nan_markers = ["nan", "-nan", "+nan", "NaN", "-NaN", "+NaN", "NAN", "-NAN", "+NAN"]
        # pandas 3.1 unified its converters and deprecated float_precision.
        if tuple(map(int, pd.__version__.split(".")[:2])) < (3, 1):
            frame = pd.read_csv(
                stream, float_precision="round_trip", keep_default_na=False, na_values=nan_markers
            )
        else:
            frame = pd.read_csv(stream, keep_default_na=False, na_values=nan_markers)
    if frame.empty:
        raise ValueError(f"No waveform data in {csv_path}")
    for column, dtype in frame.dtypes.items():
        if dtype.kind not in "iuf":
            raise ValueError(f"Non-numeric data in waveform column {column!r} in {csv_path}")
    # pandas disambiguates labels positionally. Keep the actual correspondence
    # so a literal suffix, a reordered frame or a column subset remains valid.
    originals = {
        column: name for column, name in zip(frame.columns, stream.names, strict=True)
        if column != name
    }
    if originals:
        frame.attrs["_xyce_native_columns"] = originals
    return frame


def native_waveform_columns(frame: pd.DataFrame) -> list[object]:
    originals = frame.attrs.get("_xyce_native_columns", {})
    return [originals.get(column, column) for column in frame.columns]


@dataclass(frozen=True)
class OutputSpec:
    """Declare a numeric waveform CSV or text file relative to the run directory."""
    name: str
    path: str
    kind: OutputKind = "csv"
    required: bool = True
    _role: Literal["print", "report"] | None = field(default=None, kw_only=True, compare=False, repr=False)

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


class _AutoMeasurement(OutputSpec):
    """A graph measurement family identified by its step-zero path."""

    @property
    def prefix(self) -> str:
        return self.path.removesuffix("0")

    def candidate(self, spec: OutputSpec) -> bool:
        return (spec.kind == "text" and not isinstance(spec, _AutoMeasurement)
                and measurement_index(self.prefix, str(Path(spec.path)).lower()) is not None)


def measurement_index(prefix: str, filename: str) -> int | None:
    if not filename.startswith(prefix):
        return None
    suffix = filename[len(prefix):]
    return int(suffix) if suffix.isascii() and suffix.isdecimal() else None


def measurement_files(run_dir: Path, prefixes: Iterable[str]) -> dict[str, dict[int, Path]]:
    """Group numbered reports from one directory scan, including continuous measurements."""
    reports: dict[str, dict[int, Path]] = {prefix: {} for prefix in prefixes}
    if not reports:
        return reports
    for path in run_dir.iterdir():
        name = path.name.lower()
        prefix = name.rstrip("0123456789")
        if prefix not in reports:
            continue
        index = measurement_index(prefix, name)
        if index is None:
            continue
        if not path.name.startswith(prefix):
            # The filesystem decides if differently cased names alias a report.
            expected = run_dir / name
            try:
                if not os.path.samestat(expected.lstat(), path.lstat()):
                    continue
            except FileNotFoundError:
                continue
        if index in reports[prefix]:
            raise ValueError(f"Ambiguous measurement files for {prefix!r} step {index}.")
        reports[prefix][index] = path
    return reports


def select_output_specs(run_dir: Path, specs: tuple[OutputSpec, ...]) -> tuple[OutputSpec, ...]:
    """Resolve explicit subset aliases after protection and before the solver runs."""
    explicit = [s for s in specs if s.kind == "text" and not isinstance(s, _AutoMeasurement)]

    def selected(family: _AutoMeasurement) -> bool:
        for spec in explicit:
            if family.candidate(spec):
                path = spec.resolve_path(run_dir)
                expected = run_dir / path.name.lower()
                # Even a missing optional step selects the family on this volume.
                expected.touch(exist_ok=False)
                try:
                    if path.exists() and expected.samefile(path):
                        return True
                finally:
                    expected.unlink()
        return False

    return normalize_output_specs(
        spec for spec in specs if not isinstance(spec, _AutoMeasurement) or not selected(spec)
    )


def _expanded_specs(run_dir: Path, specs: tuple[OutputSpec, ...]) -> Iterable[OutputSpec]:
    reports = measurement_files(run_dir, (s.prefix for s in specs if isinstance(s, _AutoMeasurement)))
    for spec in specs:
        if isinstance(spec, _AutoMeasurement):
            files = reports[spec.prefix]
            if files:
                for index, path in sorted(files.items()):
                    name = spec.name if len(files) == 1 and index == 0 else f"{spec.name}[{index}]"
                    yield OutputSpec(name, path.name, "text", _role="report")
                continue
        yield spec


@dataclass(frozen=True)
class OutputArtifact:
    """Loaded output and its original path, which may have been cleaned up."""
    spec: OutputSpec
    path: Path
    exists: bool
    frame: pd.DataFrame | None = None
    text: str | None = None


def normalize_output_specs(
    output_specs: Iterable[OutputSpec], *, defer_aliases: bool = False,
) -> tuple[OutputSpec, ...]:
    specs = tuple(output_specs)
    seen_names: dict[str, OutputSpec] = {}
    for spec in specs:
        if not isinstance(spec, OutputSpec):
            raise TypeError("output_specs must contain only OutputSpec instances.")
        previous = seen_names.get(spec.name)
        if previous is not None:
            if defer_aliases and (
                (isinstance(spec, _AutoMeasurement) and spec.candidate(previous))
                or (isinstance(previous, _AutoMeasurement) and previous.candidate(spec))
            ):
                continue
            raise ValueError(f"Duplicate output spec name: {spec.name!r}.")
        seen_names[spec.name] = spec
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
    cache: dict[tuple[int, int, OutputKind], OutputArtifact] = {}
    artifacts = {}
    for spec in _expanded_specs(run_dir, specs):
        if spec.name in artifacts:
            raise ValueError(f"Duplicate output spec name: {spec.name!r}.")
        path = spec.resolve_path(run_dir)
        try:
            stat = path.stat()
        except FileNotFoundError:
            artifacts[spec.name] = load_output_artifact(run_dir, spec)
            continue
        key = (stat.st_dev, stat.st_ino, spec.kind)
        if key not in cache:
            cache[key] = load_output_artifact(run_dir, spec)
        artifacts[spec.name] = replace(cache[key], spec=spec, path=path)
    return artifacts
