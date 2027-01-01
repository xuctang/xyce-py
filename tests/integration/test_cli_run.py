from __future__ import annotations

import json
import subprocess
import sys

import pytest


pytestmark = pytest.mark.xyce


def run_cli(*arguments):
    return subprocess.run([sys.executable, "-m", "xyce_py", "run", *map(str, arguments)], capture_output=True, text=True)


def test_cli_run_executes_raw_netlist_with_real_xyce(tmp_path):
    deck = tmp_path / "divider.cir"
    deck.write_text("""* cli raw voltage divider
V1 1 0 DC 10
R1 1 2 1000
R2 2 0 1000
.OP
.MEASURE DC peak MAX V(2)
.PRINT DC FORMAT=CSV FILE=cli.csv V(1) V(2)
.END
""")
    arguments = [deck, "--run-dir", tmp_path / "run", "--csv-output", "waveforms", "cli.csv",
                 "--text-output", "measures", "circuit.cir.ms0"]
    completed = run_cli(*arguments)
    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout)
    assert summary["elapsed_sec"] >= 0
    assert summary["run_dir"] == str(tmp_path / "run")
    assert summary["outputs"]["waveforms"]["rows"] == 1
    assert summary["outputs"]["waveforms"]["columns"] == ["V(1)", "V(2)"]
    assert summary["outputs"]["measures"]["characters"] > 0

    repeated = run_cli(*arguments)
    assert repeated.returncode == 1
    assert "not empty" in repeated.stderr and "Traceback" not in repeated.stderr


def test_cli_identifies_saved_failure_directory(tmp_path):
    deck = tmp_path / "invalid.cir"
    deck.write_text("* unknown symbol\nV1 a 0 {undefined_voltage}\nR1 a 0 1k\n.OP\n.END\n")
    completed = run_cli(deck, "--run-dir", tmp_path / "run")
    assert completed.returncode != 0
    assert str(tmp_path / "run") in completed.stderr
    assert (tmp_path / "run" / "circuit.cir").read_text() == deck.read_text()
