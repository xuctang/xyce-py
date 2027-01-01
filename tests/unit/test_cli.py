from __future__ import annotations

import json
import subprocess
import sys

import pytest

from xyce_py.cli import main

DECK = "# title\nopen('wave.csv', 'w').write('V(1),I(V1)\\n1,2\\n')\nopen('notes', 'w').write('text')\nopen('circuit.cir.mt1', 'w').write('P = 1\\n')\n"


def test_run_prints_a_summary_of_the_declared_outputs(python_solver, tmp_path):
    (tmp_path / "deck.cir").write_text(DECK)
    completed = subprocess.run([
        sys.executable, "-m", "xyce_py", "run", str(tmp_path / "deck.cir"), "--xyce-path", python_solver,
        "--run-dir", str(tmp_path / "run"), "--csv-output", "wave", "wave.csv", "--text-output", "notes", "notes",
        "--optional-csv-output", "a", "a.csv", "--measurements-output", "m", "circuit.cir.mt", "--optional-text-output", "b", "b.txt",
    ], check=True, capture_output=True, text=True)
    summary = json.loads(completed.stdout)
    assert summary["run_dir"] == str(tmp_path / "run")
    assert summary["outputs"]["wave"]["rows"] == 1
    assert summary["outputs"]["wave"]["columns"] == ["V(1)", "I(V1)"]
    assert summary["outputs"]["notes"]["characters"] == 4
    assert summary["outputs"]["m"]["steps"] == [1]
    assert not summary["outputs"]["a"]["exists"] and not summary["outputs"]["b"]["exists"]


def test_the_deck_is_run_byte_for_byte(python_solver, tmp_path, capsys):
    deck = "# é\r\npass\r\n# last line".encode()
    (tmp_path / "deck.cir").write_bytes(deck)
    assert main(["run", str(tmp_path / "deck.cir"), "--xyce-path", python_solver, "--run-dir", str(tmp_path / "run")]) == 0
    assert (tmp_path / "run" / "circuit.cir").read_bytes() == deck


@pytest.mark.parametrize(("statement", "code"), [("import sys; sys.exit(7)", 7), ("pass", 1)])
def test_failure_returns_the_solver_code_and_names_the_directory(python_solver, tmp_path, capsys, statement, code):
    (tmp_path / "deck.cir").write_text(f"# title\n{statement}\n")
    assert main(["run", str(tmp_path / "deck.cir"), "--xyce-path", python_solver,
                 "--run-dir", str(tmp_path / "run"), "--csv-output", "wave", "wave.csv"]) == code
    captured = capsys.readouterr()
    assert str(tmp_path / "run") in captured.err and captured.out == ""


def test_missing_deck_is_reported_without_a_traceback(tmp_path, capsys):
    assert main(["run", str(tmp_path / "missing.cir")]) == 1
    assert "missing.cir" in capsys.readouterr().err
