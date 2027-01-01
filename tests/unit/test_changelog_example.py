"""The replacement of a 1.x workflow, as the changelog shows it, run with a stand-in for the program."""
from pathlib import Path
import re

import pytest

CHANGELOG = Path(__file__).resolve().parents[2] / "CHANGELOG.md"


def run(folder):
    example = re.search(r"```python\n(.*?)```", CHANGELOG.read_text(encoding="utf-8"), flags=re.DOTALL)
    assert example is not None
    namespace = {"folder": folder}
    exec(example.group(1), namespace)
    return namespace


@pytest.fixture
def folder(python_solver, tmp_path, monkeypatch):
    program = Path(python_solver)
    monkeypatch.setenv("PATH", str(tmp_path))
    program.rename(tmp_path / ("xdm" + program.suffix.replace(".py", "")))
    return tmp_path


WRITE = "# title\nopen('translated.cir', 'w').write('R1 1 0 1\\n')\n"


def test_required_and_optional_files_are_loaded(folder):
    (folder / "model.sp").write_text(WRITE)
    assert run(folder)["translated"] == "R1 1 0 1\n" and run(folder)["waves"] is None
    (folder / "waves.csv").write_text("TIME,V(1)\n0,5\n")
    assert run(folder)["waves"]["V(1)"].tolist() == [5]


@pytest.mark.parametrize(("statement", "error"), [("import sys; sys.exit(3)", RuntimeError), ("pass", FileNotFoundError)])
def test_a_failed_program_or_a_missing_required_file_raises(folder, statement, error):
    (folder / "model.sp").write_text(f"# title\n{statement}\n")
    with pytest.raises(error):
        run(folder)
