from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from operator import index
import re
from typing import Any

import pandas as pd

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


def translated_labels(columns: Iterable[object], node_names: Mapping[str, Hashable]) -> list[object]:
    """Replace the SPICE names in voltage labels by the keys of the nodes."""
    mapping = {native.upper(): node for native, node in node_names.items()}
    labels: dict[object, object] = {}
    translated = []
    for column in columns:
        label = column
        reference = voltage_reference(column)
        if reference is not None and any(node.upper() in mapping for node in reference[0]):
            nodes, operator, wrapper = reference
            arguments = ",".join(str(mapping.get(node.upper(), node)) for node in nodes)
            label = f"{operator}({arguments})"
            if wrapper:
                label = f"{wrapper.title()}({label})"
        if labels.setdefault(label, column) != column:
            raise ValueError(f"Ambiguous translated waveform label {label!r}; use the original waveforms columns.")
        translated.append(label)
    return translated


def node_voltages(waveforms: pd.DataFrame, node_names: Mapping[str, Hashable], row: int) -> dict[Hashable, Any]:
    """Collect absolute node voltages. Derived quantities and half of a complex pair are left out."""
    mapping = {native.upper(): node for native, node in node_names.items() if native != "0"}
    components: dict[Hashable, dict[str, Any]] = {}
    for column, value in zip(waveforms.columns, waveforms.iloc[index(row)], strict=True):
        reference = voltage_column_reference(column)
        if reference is None or reference[0].upper() not in mapping:
            continue
        node = mapping[reference[0].upper()]
        values = components.setdefault(node, {})
        if reference[1] in values:
            raise ValueError(f"Multiple voltage columns describe node {node!r}.")
        values[reference[1]] = value
    voltages: dict[Hashable, Any] = {}
    for node, values in components.items():
        if "Re" in values and "Im" in values:
            voltages[node] = complex(values["Re"], values["Im"])
        elif "" in values:
            voltages[node] = values[""]
    return voltages
