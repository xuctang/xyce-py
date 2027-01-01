from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import pickle
import sys
import threading

import pytest

from xyce_py import OutputSpec, XyceProject, XyceRunError


WAVE = OutputSpec("wave", "wave.csv")
DECK = "# title\nopen('wave.csv', 'w').write('V(1)\\n2\\n')\nprint('log')\n"


@pytest.fixture
def private_runs(monkeypatch, tmp_path):
    """Place private run directories where a test can list them."""
    root = tmp_path / "private"
    root.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(root))
    return root


@pytest.mark.parametrize(("arguments", "error"), [
    (("",), ValueError), ((" ",), ValueError), ((3,), TypeError),
    ((DECK, ["wave.csv"]), TypeError), ((DECK, "wave.csv"), TypeError), ((DECK, [WAVE, WAVE]), ValueError),
])
def test_invalid_projects_are_rejected(arguments, error):
    with pytest.raises(error):
        XyceProject(*arguments)


def test_private_run_loads_outputs_and_leaves_no_files(python_solver, private_runs):
    project = XyceProject(DECK, [WAVE])
    result = project.run(xyce_path=python_solver)
    assert result.outputs["wave"].iloc[0, 0] == 2
    assert result.stdout.strip() == "log"
    assert result.project is project
    assert result.run_dir is None
    assert list(private_runs.iterdir()) == []
    assert pickle.loads(pickle.dumps(result)).outputs["wave"].equals(result.outputs["wave"])


def test_run_directory_keeps_the_exact_deck_and_all_files(python_solver, tmp_path, private_runs):
    target = tmp_path / "study" / "a"
    deck = DECK.replace("\n", "\r\n") + "# é"
    result = XyceProject(deck).run(run_dir=target, xyce_path=python_solver)
    assert result.run_dir == target
    assert (target / "circuit.cir").read_bytes() == deck.encode()
    assert (target / "wave.csv").exists()
    assert list(private_runs.iterdir()) == []


def test_run_directory_must_be_new_or_empty(python_solver, tmp_path):
    target = tmp_path / "run"
    target.mkdir()
    project = XyceProject(DECK, [WAVE])
    project.run(run_dir=target, xyce_path=python_solver)
    (target / "wave.csv").write_text("earlier")
    with pytest.raises(FileExistsError, match="not empty"):
        project.run(run_dir=target, xyce_path=python_solver)
    assert (target / "wave.csv").read_text() == "earlier"


@pytest.mark.parametrize("kinds", ["run", "sweep", "both"])
def test_one_of_several_callers_gets_a_run_directory(python_solver, tmp_path, kinds):
    callers = 4
    project = XyceProject("# title\nopen('by', 'x').close()\n")
    barrier = threading.Barrier(callers)

    def call(number, target):
        barrier.wait()
        try:
            if kinds == "run" or kinds == "both" and number % 2:
                project.run(run_dir=target, xyce_path=python_solver)
            else:
                list(project.sweep([{}], run_dir=target, xyce_path=python_solver))
        except FileExistsError as error:
            assert "not empty" in str(error)
            return 0
        return 1

    with ThreadPoolExecutor(callers) as pool:
        for attempt in range(20):
            target = tmp_path / str(attempt)
            used = sum(pool.map(call, range(callers), [target] * callers))
            # A run and a sweep that meet may both step back.
            assert used == 1 or kinds == "both" and used == 0
            assert len(list(target.rglob("by"))) == used


@pytest.mark.parametrize("made", ["before", "by the run"])
@pytest.mark.parametrize("paths", [["circuit.cir/log"], ["a/b.csv", "./circuit.cir/b/log"], ["a", "a/log"]])
def test_outputs_that_cannot_be_written_are_refused_without_a_trace(python_solver, tmp_path, made, paths):
    target = tmp_path / "study" / "run"
    if made == "before":
        target.mkdir(parents=True)
    project = XyceProject("# title\nopen('ran', 'w').close()\n", [OutputSpec(path, path, "text", False) for path in paths])
    for run in (project.run, lambda **options: next(project.sweep([{}], **options))):
        with pytest.raises(ValueError, match="netlist|folder"):
            run(run_dir=target, xyce_path=python_solver)
        assert list(tmp_path.glob("study/**/*")) == ([target] if made == "before" else [])


@pytest.mark.skipif(os.name == "nt", reason="POSIX path limit")
def test_a_run_directory_may_be_as_long_as_its_files_allow(python_solver, tmp_path):
    # Room for a separator, the longest file name of the run and the final NUL.
    length = os.pathconf(tmp_path, "PC_PATH_MAX") - 1 - len("circuit.cir") - 1
    target = tmp_path
    while (missing := length - len(os.fsencode(target))) > 0:
        target /= "d" * (missing - 1 if missing <= 201 else min(200, missing - 3))
    result = XyceProject(DECK, [OutputSpec("wave", "wave.csv", exclusive=True)]).run(run_dir=target, xyce_path=python_solver)
    assert len(os.fsencode(target)) == length
    assert result.outputs["wave"].iloc[0, 0] == 2


def test_relative_paths_start_in_the_working_directory_of_the_caller(python_solver, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    solver = os.path.join(".", Path(python_solver).name)
    result = XyceProject(DECK, [WAVE]).run(run_dir="run", xyce_path=solver)
    assert result.run_dir == tmp_path / "run"


@pytest.mark.parametrize("private", [True, False])
@pytest.mark.parametrize(("statement", "returncode", "cause"), [
    ("sys.exit(7)", 7, None),
    ("pass", 0, FileNotFoundError),
    ("open('wave.csv', 'w').write('A\\nbad\\n')", 0, ValueError),
])
def test_failed_runs_keep_their_files_and_evidence(
    python_solver, tmp_path, private_runs, private, statement, returncode, cause,
):
    project = XyceProject(f"# title\nprint('log', flush=True)\n{statement}\n", [WAVE])
    with pytest.raises(XyceRunError) as caught:
        project.run(run_dir=None if private else tmp_path / "run", xyce_path=python_solver)
    error = caught.value
    assert error.returncode == returncode
    assert "log" in error.stdout
    assert error.command[-1] == "circuit.cir" and error.elapsed_sec > 0
    assert error.__cause__ is error.cause
    assert error.cause is None if cause is None else isinstance(error.cause, cause)
    assert error.run_dir == (next(private_runs.iterdir()) if private else tmp_path / "run")
    assert (error.run_dir / "circuit.cir").read_text() == project.netlist


def test_timeout_names_the_run_directory(python_solver, tmp_path):
    with pytest.raises(XyceRunError, match="timed out") as caught:
        XyceProject("# title\nimport time; time.sleep(10)\n").run(
            run_dir=tmp_path / "run", xyce_path=python_solver, timeout=0.3)
    assert caught.value.returncode is None
    assert (caught.value.run_dir / "circuit.cir").is_file()


def test_optional_output_may_be_absent_but_not_damaged(python_solver, tmp_path):
    optional = OutputSpec("wave", "wave.csv", required=False)
    absent = XyceProject("# title\npass\n", [optional]).run(xyce_path=python_solver)
    assert absent.outputs == {}
    damaged = XyceProject("# title\nopen('wave.csv', 'w').write('A,B\\n1\\n')\n", [optional])
    with pytest.raises(XyceRunError):
        damaged.run(xyce_path=python_solver)


def test_directories_of_declared_outputs_are_created(python_solver):
    deck = "# title\nopen('a/b/wave.csv', 'w').write('A\\n1\\n')\n"
    result = XyceProject(deck, [OutputSpec("wave", "a/b/wave.csv")]).run(xyce_path=python_solver)
    assert result.outputs["wave"].iloc[0, 0] == 1


@pytest.mark.parametrize("arguments", [{"xyce_path": "missing/Xyce"}, {"timeout": float("nan"), "xyce_path": sys.executable}])
def test_invalid_run_controls_create_no_directory(tmp_path, arguments):
    project = XyceProject(DECK)
    for run in (project.run, lambda **kwargs: project.sweep([{}], **kwargs)):
        with pytest.raises((OSError, ValueError)):
            run(run_dir=tmp_path / "run", **arguments)
    assert not (tmp_path / "run").exists()
