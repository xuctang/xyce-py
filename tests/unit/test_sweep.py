from __future__ import annotations

import gc
from itertools import product
import pickle
import threading
import time
import weakref

import pytest

from xyce_py import OutputSpec, XyceProject, XyceRunError

pytestmark = pytest.mark.unit

ECHO = XyceProject(
    "# title\n.PARAM R=9\nopen('r.csv', 'w').write(f\"R\\n{P['R']}\\n\")\n", [OutputSpec("r", "r.csv")],
)


def value(point):
    return point.result.output("r").frame.iloc[0, 0]


@pytest.mark.parametrize("workers", [1, 3])
def test_outcomes_keep_the_input_order_and_failures(python_solver, tmp_path, workers):
    # The first points take longest, so parallel points finish in reverse order.
    project = XyceProject(
        "# title\nimport sys, time\ntime.sleep(0.05 * (4 - int(P['R'])))\nprint('log')\nif P['R'] == '2': sys.exit(5)\n"
        + ECHO.netlist.split("\n", 2)[2], ECHO.outputs)
    points = ({"R": r} for r in (1, 2, 3, 4))
    runs = list(project.sweep(points, run_dir=tmp_path / "sweep", xyce_path=python_solver, max_workers=workers))
    assert [run.index for run in runs] == [0, 1, 2, 3]
    assert [run.parameters for run in runs] == [{"R": str(r)} for r in (1, 2, 3, 4)]
    assert [value(run) for run in runs if run.error is None] == [1, 3, 4]
    assert runs[1].error.returncode == 5 and "log" in runs[1].error.stdout
    with pytest.raises(XyceRunError):
        runs[1].result
    assert [run.result.run_dir for run in runs if not run.error] == [tmp_path / "sweep" / str(i) for i in (0, 2, 3)]
    assert runs[1].error.run_dir == tmp_path / "sweep" / "1"


def test_point_replaces_the_value_of_the_deck(python_solver):
    grid = [{"R": r, "C": c} for r, c in product([100, 200], ["1n", "2n"])]
    runs = list(ECHO.sweep(grid, xyce_path=python_solver))
    assert [value(run) for run in runs] == [100, 100, 200, 200]
    assert ECHO.run(xyce_path=python_solver).output("r").frame.iloc[0, 0] == 9


def test_sweep_directory_must_be_new_or_empty(python_solver, tmp_path):
    (tmp_path / "sweep").mkdir()
    (tmp_path / "sweep" / "note").touch()
    with pytest.raises(FileExistsError):
        ECHO.sweep([{}], run_dir=tmp_path / "sweep", xyce_path=python_solver)


@pytest.mark.parametrize("workers", [1, 2])
def test_points_are_consumed_on_demand_by_the_calling_thread(python_solver, workers):
    consumed = []
    shared = {}

    def points():
        for index in range(20):
            consumed.append(threading.get_ident())
            shared["R"] = index
            yield shared

    runs = ECHO.sweep(points(), xyce_path=python_solver, max_workers=workers)
    assert consumed == []
    assert value(next(runs)) == 0
    assert value(next(runs)) == 1
    runs.close()
    assert consumed == [threading.get_ident()] * (workers + 1)
    assert list(runs) == []


@pytest.mark.parametrize(("points", "error"), [
    ([{"R": 1, "r": 2}], ValueError), ([{"R": True}], TypeError), ([{"R": "1 b=2"}], ValueError), ([[1, 2]], TypeError),
])
def test_invalid_point_stops_the_sweep(python_solver, points, error):
    with pytest.raises(error):
        list(ECHO.sweep(points, xyce_path=python_solver))


@pytest.mark.parametrize("workers", [0, True, 1.5])
def test_invalid_worker_count_is_rejected_at_the_call(python_solver, workers):
    with pytest.raises((TypeError, ValueError)):
        ECHO.sweep([{}], xyce_path=python_solver, max_workers=workers)


def test_sweep_requires_a_separate_title(python_solver):
    with pytest.raises(ValueError, match="title"):
        XyceProject("* title").sweep([{"R": 1}], xyce_path=python_solver)


@pytest.mark.parametrize("workers", [1, 2])
def test_failed_points_hold_evidence_but_no_frames(python_solver, workers):
    class Local:
        pass

    def run():
        local = Local()
        project = XyceProject("# title\nprint('log')\n", [OutputSpec("missing", "missing.csv")])
        return list(project.sweep([{}, {}], xyce_path=python_solver, max_workers=workers)), weakref.ref(local)

    runs, reference = run()
    gc.collect()
    assert reference() is None
    for point in pickle.loads(pickle.dumps(runs)):
        with pytest.raises(XyceRunError) as caught:
            point.result
        assert isinstance(caught.value.__cause__, FileNotFoundError)
        assert "log" in caught.value.stdout and (caught.value.run_dir / "circuit.cir").is_file()


@pytest.mark.parametrize("interrupt_at", ["input", "consumer"])
def test_interrupt_stops_active_parallel_solvers_and_descendants(
    python_solver, tmp_path, interrupt_at, wait_for_solver_exit,
):
    child = ('import pathlib,time; pathlib.Path("started").touch(); '
             'time.sleep(1); pathlib.Path("finished").touch()')
    deck = ("# title\nimport subprocess,sys,time,os\n"
            "if os.path.basename(os.getcwd()) == '0': sys.exit(0)\n"
            f"subprocess.Popen([sys.executable, '-c', {child!r}])\n"
            "time.sleep(1)\nopen('finished', 'w').close()\n")
    directory = tmp_path / "sweep"

    def wait_for_children():
        deadline = time.monotonic() + 5
        while len(list(directory.glob("*/started"))) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(list(directory.glob("*/started"))) == 2

    def points():
        yield from ({}, {}, {})
        if interrupt_at == "input":
            wait_for_children()
            raise KeyboardInterrupt

    runs = XyceProject(deck).sweep(points(), xyce_path=python_solver, run_dir=directory, max_workers=3)
    assert next(runs).index == 0
    with pytest.raises(KeyboardInterrupt):
        if interrupt_at == "consumer":
            wait_for_children()
            runs.throw(KeyboardInterrupt())
        else:
            next(runs)
    wait_for_solver_exit()
    assert not list(directory.glob("*/finished"))
