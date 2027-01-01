from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
import csv
import io
from typing import Literal, TextIO

import pandas as pd

from ._spice import validate_non_empty_string as _validate_non_empty_string


OutputKind = Literal["csv", "text"]


def validate_relative_output_path(output_path: object, field_name: str) -> str:
    text = _validate_non_empty_string(output_path, field_name)
    path = Path(text)
    if path.anchor or ".." in path.parts or not path.name:
        raise ValueError(f"{field_name} must be a relative path to a file inside the run directory.")
    return text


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


def measurement_index(prefix: str, filename: str) -> int | None:
    if not filename.startswith(prefix):
        return None
    suffix = filename[len(prefix):]
    return int(suffix) if suffix.isascii() and suffix.isdecimal() else None


def measurement_files(run_dir: Path, prefixes: Iterable[str]) -> dict[str, dict[int, Path]]:
    """Group the numbered reports of a run, including continuous measurements."""
    reports: dict[str, dict[int, Path]] = {prefix: {} for prefix in prefixes}
    for path in run_dir.iterdir() if reports else ():
        prefix = path.name.rstrip("0123456789")
        if prefix in reports and (index := measurement_index(prefix, path.name)) is not None:
            reports[prefix][index] = path
    return reports


def _expanded_specs(run_dir: Path, specs: tuple[OutputSpec, ...]) -> Iterable[OutputSpec]:
    reports = measurement_files(run_dir, (s.prefix for s in specs if isinstance(s, _AutoMeasurement)))
    for spec in specs:
        if isinstance(spec, _AutoMeasurement):
            files = reports[spec.prefix]
            if files:
                for index, path in sorted(files.items()):
                    name = spec.name if len(files) == 1 and index == 0 else f"{spec.name}[{index}]"
                    yield OutputSpec(name, path.name, "text")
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


def normalize_output_specs(output_specs: Iterable[OutputSpec]) -> tuple[OutputSpec, ...]:
    specs = tuple(output_specs)
    names: set[str] = set()
    for spec in specs:
        if not isinstance(spec, OutputSpec):
            raise TypeError("outputs must contain only OutputSpec instances.")
        if spec.name in names:
            raise ValueError(f"Duplicate output spec name: {spec.name!r}.")
        names.add(spec.name)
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
