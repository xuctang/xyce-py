import _thread
import contextlib
import os
import signal
import socket
import sys

import pytest


def _launcher(script):
    if os.name == "nt":
        launcher = script.with_suffix(".cmd")
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
        return str(launcher)
    script.chmod(0o755)
    return str(script)


class Processes:
    """Solver processes that show their life through a connection to the test."""

    def __init__(self, server):
        self._server = server
        self._connections = []
        # Ends with the test at the latest. A solver that nobody stops says so.
        self.hold = (f"import select, socket; connection = socket.create_connection({server.getsockname()!r}); "
                     "select.select([connection], [], [], 60)[0] or connection.send(b'not stopped')")

    def wait_for(self, count):
        while len(self._connections) < count:
            connection, _ = self._server.accept()
            connection.settimeout(10)
            self._connections.append(connection)

    def assert_ended(self):
        for connection in self._connections:
            # A killed process closes or resets its connection.
            with connection, contextlib.suppress(ConnectionResetError):
                assert connection.recv(1) == b""


@pytest.fixture
def processes():
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(10)
        yield Processes(server)


@pytest.fixture
def press_ctrl_c():
    """Interrupt the main thread, also where the test program started with Ctrl-C ignored."""
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield _thread.interrupt_main
    signal.signal(signal.SIGINT, previous)


@pytest.fixture
def xyce_stub(tmp_path, monkeypatch):
    """Put a stand-in for Xyce on PATH that answers the directives of a circuit."""
    path = tmp_path / "bin" / "Xyce"
    path.parent.mkdir()
    path.write_text(f"#!{sys.executable}\n" + r'''
import csv
from pathlib import Path
import re
import sys
text = Path(sys.argv[-1]).read_text(encoding="utf-8")
print("solver stdout")
print("solver stderr", file=sys.stderr)
if ".FAIL" in text:
    sys.exit(3)
match = re.search(r"(?m)^V_\S+\s+\S+\s+\S+\s+DC\s+(\S+)", text)
voltage = float(match.group(1)) if match else 1.0
for line in text.splitlines():
    if line.upper().startswith(".PRINT"):
        output = re.search(r"FILE=(\S+)", line).group(1)
        if sys.platform == "win32":
            # Xyce opens files with the narrow functions of C.
            output = output.encode().decode("mbcs", "replace")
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
    _launcher(path)
    monkeypatch.setenv("PATH", str(path.parent), prepend=os.pathsep)


@pytest.fixture
def python_solver(tmp_path):
    """Run the Python statements of a deck. P holds the values of its .PARAM lines, first one wins."""
    path = tmp_path / "python_solver.py"
    path.write_text(f"#!{sys.executable}\n" + r'''
import sys
lines = open(sys.argv[-1], encoding="utf-8").read().split("\n")[1:]
P = {}
for line in lines:
    if line.startswith(".PARAM "):
        P.setdefault(*line.removeprefix(".PARAM ").split("=", 1))
exec("\n".join(line for line in lines if not line.startswith(".")))
''', encoding="utf-8")
    return _launcher(path)
