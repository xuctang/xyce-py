from __future__ import annotations

from collections.abc import Hashable, Mapping

import pandas as pd


def voltage_column_reference(column: object) -> tuple[str, str] | None:
    """Return the SPICE node and component for native single-node voltage columns."""
    if not isinstance(column, str):
        return None
    for component, prefix, suffix in (("", "V(", ")"), ("Re", "Re(V(", "))"), ("Im", "Im(V(", "))")):
        if column.startswith(prefix) and column.endswith(suffix):
            return column[len(prefix):-len(suffix)], component
    return None


def validate_solution_row(row: object, waveforms: pd.DataFrame) -> int:
    if isinstance(row, bool) or not isinstance(row, int):
        raise TypeError("row must be an integer.")
    if row < 0 or row >= len(waveforms):
        raise IndexError("row is out of range for waveforms.")
    return row


def node_voltage_updates_from_waveforms(
    waveforms: pd.DataFrame,
    spice_to_user_node: Mapping[str, Hashable],
    row: object,
) -> dict[Hashable, object]:
    row = validate_solution_row(row, waveforms)
    node_voltage_updates: dict[Hashable, object] = {}
    solution_row = waveforms.iloc[row]
    complex_updates: dict[Hashable, object] = {}
    for column, value in solution_row.items():
        reference = voltage_column_reference(column)
        if reference is None:
            continue
        spice_id, component = reference
        if spice_id == "0" or spice_id not in spice_to_user_node:
            continue
        user_node = spice_to_user_node[spice_id]
        if component == "":
            node_voltage_updates[user_node] = value
        elif component == "Re" and f"Im(V({spice_id}))" in solution_row:
            complex_updates[user_node] = complex(value, solution_row[f"Im(V({spice_id}))"])
    node_voltage_updates.update(complex_updates)
    return node_voltage_updates
