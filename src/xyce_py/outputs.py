from __future__ import annotations

from pathlib import Path
import csv
import io
from typing import TextIO

import pandas as pd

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
