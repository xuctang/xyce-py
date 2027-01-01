from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import gc
from itertools import product
import pickle
import threading
import weakref

import pytest

from xyce_py import OutputSpec, XyceProject, XyceRunError


ECHO = XyceProject(
    "# title\n.PARAM R=9\nopen('r.csv', 'w').write(f\"R\\n{P['R']}\\n\")\n", [OutputSpec("r", "r.csv")],
)


def value(point):
    return point.result.outputs["r"].iloc[0, 0]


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
    assert ECHO.run(xyce_path=python_solver).outputs["r"].iloc[0, 0] == 9


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_netlist_of_a_point_is_what_the_sweep_ran(python_solver, tmp_path, newline):
    project = XyceProject(ECHO.netlist.replace("\n", newline), ECHO.outputs)
    run, = project.sweep([{"R": 0.1, "C": "{2*R}"}], xyce_path=python_solver, run_dir=tmp_path / "sweep")
    text = project.netlist_for_point(run.parameters)
    assert text == project.netlist_for_point({"R": 0.1, "C": "{2*R}"})
    assert text.split(newline)[:4] == ["# title", ".PARAM R=0.1", ".PARAM C={2*R}", ".PARAM R=9"]
    assert (tmp_path / "sweep" / "0" / "circuit.cir").read_bytes() == text.encode()
    assert XyceProject(text, project.outputs).run(xyce_path=python_solver).outputs["r"].iloc[0, 0] == value(run) == 0.1
    with pytest.raises(ValueError):
        project.netlist_for_point({"R": 1, "r": 2})


def test_sweep_directory_must_be_new_or_empty(python_solver, tmp_path):
    (tmp_path / "sweep").mkdir()
    (tmp_path / "sweep" / "note").touch()
    with pytest.raises(FileExistsError):
        ECHO.sweep([{}], run_dir=tmp_path / "sweep", xyce_path=python_solver)


@pytest.mark.parametrize("made", ["before", "by the sweep"])
def test_a_stop_while_the_first_point_is_made_leaves_the_directory_free(python_solver, tmp_path, made):
    target = tmp_path / "study" / "sweep"
    if made == "before":
        target.mkdir(parents=True)

    def points():
        runs.stop()
        yield {"R": 1}

    runs = ECHO.sweep(points(), run_dir=target, xyce_path=python_solver)
    assert list(runs) == []
    assert list(tmp_path.glob("study/**/*")) == ([target] if made == "before" else [])
    run, = ECHO.sweep([{"R": 1}], run_dir=target, xyce_path=python_solver)
    assert value(run) == 1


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


def finishing(directory):
    """Points that each finish a file after a moment."""
    return XyceProject("# title\nimport time\nopen('started', 'w').close()\ntime.sleep(0.5)\nopen('finished', 'w').close()\n"), {
        "run_dir": directory, "max_workers": 3,
    }


@pytest.mark.parametrize("leave", ["close", "break", "exit"])
def test_leaving_a_sweep_lets_the_running_points_finish(python_solver, tmp_path, leave):
    project, options = finishing(tmp_path / "sweep")
    points = ({} for _ in range(20))
    runs = project.sweep(points, xyce_path=python_solver, **options)
    if leave == "exit":
        with runs:
            next(runs)
    else:
        for _ in runs:
            break
        runs.close() if leave == "close" else runs.__del__()
    started = list((tmp_path / "sweep").glob("*/started"))
    assert len(started) == len(list((tmp_path / "sweep").glob("*/finished"))) == 3
    assert list(runs) == []


@pytest.mark.parametrize("at", ["stop", "exception", "points", "bad point", "bad point in with", "wait", "thread"])
def test_a_stopped_sweep_ends_every_solver_and_its_children(python_solver, processes, press_ctrl_c, at):
    deck = (f"# title\nimport subprocess, sys\nif P['I'] == '0': sys.exit()\nhold = {processes.hold!r}\n"
            "subprocess.Popen([sys.executable, '-c', hold])\nexec(hold)\n")

    def points():
        yield from ({"I": index} for index in range(3))
        if at == "points":
            processes.wait_for(4)
            raise KeyboardInterrupt
        if at.startswith("bad point"):
            processes.wait_for(4)
            raise ValueError("bad point")
        yield {"I": 3}

    def from_thread(action):
        processes.wait_for(6)
        action()

    runs = XyceProject(deck).sweep(points(), xyce_path=python_solver, max_workers=3)
    assert next(runs).index == 0
    with ThreadPoolExecutor() as pool:
        if at == "stop":
            processes.wait_for(4)
            runs.stop()
        elif at == "exception":
            with pytest.raises(ZeroDivisionError), runs:
                processes.wait_for(4)
                1 / 0
        elif at.startswith("bad point"):
            with pytest.raises(ValueError, match="bad point"), runs if at.endswith("with") else nullcontext():
                next(runs)
        elif at == "thread":
            stopping = pool.submit(from_thread, runs.stop)
            with pytest.raises(StopIteration):
                next(runs)
            stopping.result()
        else:
            if at == "wait":
                pool.submit(from_thread, press_ctrl_c)
            with pytest.raises(KeyboardInterrupt):
                next(runs)
    processes.assert_ended()
    assert list(runs) == []
