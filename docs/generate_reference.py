"""Run with the local package installed to refresh the public API reference."""

import inspect
from pathlib import Path
from textwrap import indent

import xyce_py


def signature(obj):
    if isinstance(obj, property) or obj in (xyce_py.NetlistBody, xyce_py.XyceSweep):  # Made by the package only
        return ""
    try:
        sig = inspect.signature(obj)
    except ValueError:  # Built-in exception constructors
        return ""
    params = [p.replace(annotation=inspect.Parameter.empty) for p in sig.parameters.values() if not p.name.startswith("_")]
    if params and params[0].name == "self":
        params.pop(0)
    return str(sig.replace(parameters=params, return_annotation=inspect.Signature.empty))


def render():
    lines = ["# Public API", "", "Import these names from `xyce_py`. See the [migration guide](migration.md) for 1.x replacements.", ""]
    for name in xyce_py.__all__:
        obj = getattr(xyce_py, name)
        lines.extend([f"### `{name}`", "", f"`{name}{signature(obj)}`", ""])
        if obj.__doc__ and not obj.__doc__.startswith(name + "("):
            lines.extend([inspect.cleandoc(obj.__doc__), ""])
        if inspect.isclass(obj):
            for key in sorted(dir(obj)):
                if key.startswith("_"):
                    continue
                owner = next(base for base in obj.__mro__ if key in vars(base))
                member = getattr(obj, key)
                if owner.__module__.startswith("xyce_py") and (callable(member) or isinstance(member, property)):
                    lines.append(f"- `{name}.{key}{signature(member)}`")
                    if member.__doc__:
                        lines.append(indent(inspect.cleandoc(member.__doc__), "  "))
            lines.append("")
    return "\n".join(line.rstrip() for line in lines).rstrip() + "\n"


if __name__ == "__main__":
    Path(__file__).with_name("api-reference.md").write_text(render(), encoding="utf-8")
