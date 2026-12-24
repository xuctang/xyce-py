from __future__ import annotations

from collections.abc import Hashable, Mapping
import re
from typing import Any

import pandas as pd

from .outputs import native_waveform_columns

_VOLTAGE = re.compile(
    r"^\s*(?:(RE|IM)\s*\(\s*)?(V|VR|VI|VM|VP|VDB)\s*\(\s*([^()]*)\s*\)\s*(?(1)\))\s*$",
    re.IGNORECASE,
)


def voltage_reference(column: object) -> tuple[tuple[str, ...], str, str] | None:
    """Parse native voltage columns without interpreting graph identifiers."""
    if not isinstance(column, str):
        return None
    match = _VOLTAGE.fullmatch(column)
    if match is None:
        return None
    wrapper, operator, arguments = match.groups()
    nodes = tuple(argument.strip() for argument in arguments.split(","))
    if len(nodes) not in (1, 2) or not all(nodes):
        return None
    return nodes, operator.upper(), (wrapper or "").upper()


def voltage_column_reference(column: object) -> tuple[str, str] | None:
    reference = voltage_reference(column)
    if reference is None:
        return None
    nodes, operator, wrapper = reference
    if len(nodes) != 1 or operator not in {"V", "VR", "VI"}:
        return None
    if operator == "VR" and not wrapper:
        wrapper = "RE"
    elif operator == "VI" and not wrapper:
        wrapper = "IM"
    elif operator != "V":
        return None
    return nodes[0], {"RE": "Re", "IM": "Im", "": ""}[wrapper]


def translated_column_name(column: object, mapping: Mapping[str, Hashable]) -> object:
    reference = voltage_reference(column)
    if reference is None:
        return column
    nodes, operator, wrapper = reference
    if not any(node.upper() in mapping for node in nodes):
        return column
    arguments = ",".join(str(mapping.get(node.upper(), node)) for node in nodes)
    voltage = f"{operator}({arguments})"
    return f"{wrapper.title()}({voltage})" if wrapper else voltage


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
    mapping = {node.upper(): user for node, user in spice_to_user_node.items()}
    components: dict[Hashable, dict[str, Any]] = {}
    for column, value in zip(native_waveform_columns(waveforms), waveforms.iloc[row], strict=True):
        reference = voltage_column_reference(column)
        if reference is None:
            continue
        spice_id, component = reference
        spice_id = spice_id.upper()
        if spice_id == "0" or spice_id not in mapping:
            continue
        user_node = mapping[spice_id]
        node_components = components.setdefault(user_node, {})
        if component in node_components:
            raise ValueError(f"Multiple voltage columns describe node {user_node!r}.")
        node_components[component] = value
    updates: dict[Hashable, object] = {}
    for user_node, values in components.items():
        if "Re" in values and "Im" in values:
            updates[user_node] = complex(values["Re"], values["Im"])
        elif "" in values:
            updates[user_node] = values[""]
    return updates
