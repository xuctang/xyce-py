import os
import subprocess
import sys
import threading

import pytest


@pytest.fixture
def wait_for_solver_exit(monkeypatch):
    """Retain pipe readers so tests can observe exit of all inheriting children."""
    readers = []
    original_init = subprocess.Popen.__init__

    def start(process, *args, **kwargs):
        original_init(process, *args, **kwargs)
        if process.stdout is not None:
            readers.append(os.fdopen(os.dup(process.stdout.fileno()), "rb", buffering=0))

    monkeypatch.setattr(subprocess.Popen, "__init__", start)

    def wait():
        for reader in readers:
            # Read only after communicate has finished, so no logs are stolen.
            drained = threading.Thread(target=reader.read, daemon=True)
            drained.start()
            drained.join(3)
            assert not drained.is_alive(), "solver descendants still hold stdout open"

    yield wait
    for reader in readers:
        reader.close()


@pytest.fixture
def xyce_stub(tmp_path):
    path = tmp_path / "Xyce.py"
    path.write_text(f"#!{sys.executable}\n" + r'''
import csv
from pathlib import Path
import re
import sys
text = Path(sys.argv[-1]).read_text()
print("solver stdout")
print("solver stderr", file=sys.stderr)
if ".FAIL" in text:
    sys.exit(3)
match = re.search(r"(?m)^V_\S+\s+\S+\s+\S+\s+DC\s+(\S+)", text)
voltage = float(match.group(1)) if match else 1.0
for line in text.splitlines():
    if line.upper().startswith(".PRINT"):
        output = re.search(r"FILE=(\S+)", line).group(1)
        variables = re.sub(r"^.*?FILE=\S+\s+(?:PRECISION=\d+\s+)?", "", line).split()
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        values = [voltage if "N_1" in variable else voltage / 2 for variable in variables]
        with target.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(variables)
            writer.writerow(values)
for analysis, name in re.findall(r"(?mi)^\.MEASURE\s+(TRAN|AC|DC)\s+(\S+)", text):
    extension = {"TRAN": "mt0", "AC": "ma0", "DC": "ms0"}[analysis.upper()]
    with Path("circuit.cir." + extension).open("a") as handle:
        handle.write(name + " = 5.000000e-01\n")
Path("notes.txt").write_text("attached diagnostics")
''', encoding="utf-8")
    if os.name == "nt":
        launcher = tmp_path / "Xyce.cmd"
        launcher.write_text(f'@"{sys.executable}" "{path}" %*\n', encoding="utf-8")
        return str(launcher)
    path.chmod(0o755)
    return str(path)
