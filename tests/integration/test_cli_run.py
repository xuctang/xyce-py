from __future__ import annotations

import json
import subprocess
import sys

import pytest


pytestmark = pytest.mark.xyce


def test_cli_run_executes_raw_netlist_with_real_xyce(tmp_path, xyce_path_or_skip):
    netlist_path = tmp_path / "divider.cir"
    netlist_path.write_text(
        """* cli raw voltage divider
V1 1 0 DC 10
R1 1 2 1000
R2 2 0 1000
.OP
.MEASURE DC peak MAX V(2)
.PRINT DC FORMAT=CSV FILE=cli.csv V(1) V(2)
.END
"""
    )

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "xyce_py",
            "run",
            str(netlist_path),
            "--xyce-path",
            xyce_path_or_skip,
            "--target-dir",
            str(tmp_path / "run"),
            "--csv-output",
            "waveforms",
            "cli.csv",
            "--text-output", "measures", "circuit.cir.ms0",
            "--optional-csv-output", "unused", "missing.csv",
            "--optional-text-output", "log", "missing.txt",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert payload["project"] == "divider"
    assert payload["elapsed_sec"] >= 0
    assert payload["run_dir"] == str(tmp_path / "run")
    assert payload["outputs"]["waveforms"]["exists"] is True
    assert payload["outputs"]["waveforms"]["rows"] == 1
    assert payload["outputs"]["waveforms"]["columns"] == ["V(1)", "V(2)"]

    assert payload["outputs"]["measures"]["characters"] > 0
    assert not payload["outputs"]["unused"]["exists"]
    assert not payload["outputs"]["log"]["exists"]

    repeated = subprocess.run(completed.args, capture_output=True, text=True)
    assert repeated.returncode == 1
    assert "Run target already exists" in repeated.stderr
    assert "Traceback" not in repeated.stderr


def test_cli_identifies_saved_failure_directory(tmp_path, xyce_path_or_skip):
    deck = tmp_path / "invalid.cir"
    deck.write_text("* unknown symbol\nV1 a 0 {undefined_voltage}\nR1 a 0 1k\n.OP\n.END\n")
    completed = subprocess.run(
        [sys.executable, "-m", "xyce_py", "run", str(deck), "--xyce-path",
         xyce_path_or_skip, "--base-out-dir", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert completed.returncode != 0
    saved, = tmp_path.glob("run-*/circuit.cir")
    assert str(saved.parent) in completed.stderr
    assert saved.read_text() == deck.read_text()
