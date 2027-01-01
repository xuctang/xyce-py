from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from .directives import OutputKind, OutputSpec
from .engine import XyceRunError
from .project import XyceProject, XyceProjectResult

_OUTPUT_OPTIONS: dict[str, tuple[OutputKind, bool]] = {
    "csv_output": ("csv", True), "text_output": ("text", True),
    "measurements_output": ("measurements", True),
    "optional_csv_output": ("csv", False), "optional_text_output": ("text", False),
    "optional_measurements_output": ("measurements", False),
}


def _summarize_output(spec: OutputSpec, result: XyceProjectResult) -> dict[str, object]:
    summary: dict[str, object] = {
        "exists": spec.name in result.outputs, "kind": spec.kind, "path": spec.path, "required": spec.required,
    }
    if spec.name in result.outputs:
        output = result.outputs[spec.name]
        if spec.kind == "csv":
            summary |= {"columns": list(output.columns), "rows": len(output)}
        elif spec.kind == "text":
            summary["characters"] = len(output)
        else:
            summary["steps"] = list(output)
    return summary


def _summarize_result(result: XyceProjectResult) -> dict[str, object]:
    return {
        "elapsed_sec": result.elapsed_sec,
        "outputs": {spec.name: _summarize_output(spec, result) for spec in result.project.outputs},
        "run_dir": None if result.run_dir is None else str(result.run_dir),
        "stderr": result.stderr,
        "stdout": result.stdout,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="xyce-py", description="Run Xyce netlists through xyce-py.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run a copy of a Xyce netlist and print a JSON summary.")
    run.add_argument("netlist", type=Path, help="Path to the Xyce netlist file.")
    run.add_argument("--run-dir", type=Path, help="New or empty directory that keeps the files of the run.")
    run.add_argument("--xyce-path", help="Path to the Xyce executable. Defaults to auto-detection.")
    run.add_argument("--timeout", type=float, help="Solver timeout in seconds.")
    for name, (kind, required) in _OUTPUT_OPTIONS.items():
        run.add_argument(
            "--" + name.replace("_", "-"), action="append", default=[], nargs=2, metavar=("NAME", "PATH"),
            help=f"Declare {'a required' if required else 'an optional'} {kind} output file.",
        )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        project = XyceProject(args.netlist.read_text(encoding="utf-8"), tuple(
            OutputSpec(name, path, kind, required)
            for option, (kind, required) in _OUTPUT_OPTIONS.items()
            for name, path in getattr(args, option)
        ))
        result = project.run(run_dir=args.run_dir, xyce_path=args.xyce_path, timeout=args.timeout)
    except XyceRunError as exc:
        print(exc, f"Retained run directory: {exc.run_dir}", sep="\n", file=sys.stderr)
        return exc.returncode or 1
    except (OSError, ValueError) as exc:
        print(exc, *getattr(exc, "__notes__", ()), sep="\n", file=sys.stderr)
        return 1
    print(json.dumps(_summarize_result(result), sort_keys=True))
    return 0
