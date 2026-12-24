from __future__ import annotations

from collections.abc import Iterator
import pickle
import threading
import time

import pytest

from xyce_py import XyceParameterSweep, XyceProject, XyceRunError

pytestmark = pytest.mark.unit

NETLIST = "* divider\nV1 1 0 10\nR1 1 0 {R}\n.OP\n.END\n"


def test_product_runs_in_declared_order_without_eager_execution(monkeypatch):
    calls = []
    def run(self, **kwargs):
        calls.append((self.netlist_content, kwargs))
        return self
    monkeypatch.setattr(XyceProject, "run", run)
    sweep = XyceParameterSweep.from_product(XyceProject("divider", NETLIST),
                                           {"R": [1000, 3000], "C": ["1n", "2n"]})
    assert calls == []
    outcomes = sweep.run().runs
    assert [outcome.index for outcome in outcomes] == [0, 1, 2, 3]
    assert [outcome.parameters["C"] for outcome in outcomes] == ["1n", "2n", "1n", "2n"]
    assert all(".PARAM R=" in content for content, _ in calls)
    assert len(sweep.run().runs) == 4


@pytest.mark.parametrize("workers", [1, 3])
def test_ordered_results_preserve_failures_and_original_parameters(monkeypatch, tmp_path, workers):
    error = XyceRunError("solver failure", returncode=1)
    def run(self, **kwargs):
        index = int(self.name.rsplit("_", 1)[1])
        time.sleep((3 - index) * 0.005)
        assert kwargs == dict(xyce_path="solver", base_out_dir=tmp_path,
                              run_name=f"batch_{index:04d}", keep_run_dir=False, timeout=2.5)
        if index == 1:
            raise error
        return self
    monkeypatch.setattr(XyceProject, "run", run)
    points = ({"R": value} for value in [1000, 2000, 3000])
    result = XyceParameterSweep(XyceProject("divider", NETLIST), points).run(
        xyce_path="solver", base_out_dir=tmp_path, run_name="batch",
        keep_run_dirs=False, timeout=2.5, max_workers=workers)
    assert [outcome.index for outcome in result.runs] == [0, 1, 2]
    assert result.run(1).error is error
    with pytest.raises(XyceRunError) as caught:
        result.run(1).result
    assert caught.value is error
    assert result.run(2).result.name == "batch_0002"
    with pytest.raises(TypeError):
        result.run(0).parameters["R"] = "changed"
    with pytest.raises(KeyError):
        result.run(5)


def test_parallel_close_bounds_consumption_and_reclaims_workers(monkeypatch):
    consumed = []
    active = []
    lock = threading.Lock()
    def points() -> Iterator[dict[str, int]]:
        for index in range(20):
            consumed.append(index)
            yield {"R": index + 1}
    def run(self, **kwargs):
        with lock:
            active.append(self.name)
        time.sleep(0.02)
        with lock:
            active.remove(self.name)
        return self
    monkeypatch.setattr(XyceProject, "run", run)
    iterator = XyceParameterSweep(XyceProject("divider", NETLIST), points()).iter_runs(max_workers=2)
    assert consumed == []
    assert next(iterator).index == 0
    assert consumed == [0, 1]
    iterator.close()
    assert consumed == [0, 1]
    assert active == []


@pytest.mark.parametrize("error", [FileNotFoundError("solver"), ValueError("configuration")])
@pytest.mark.parametrize("workers", [1, 2])
def test_configuration_and_discovery_errors_propagate(monkeypatch, error, workers):
    def run(self, **kwargs):
        raise error
    monkeypatch.setattr(XyceProject, "run", run)
    with pytest.raises(type(error), match=str(error)):
        XyceParameterSweep(XyceProject("divider", NETLIST), [{"R": 1000}]).run(max_workers=workers)


@pytest.mark.parametrize("definitions,conflict", [
    (".param other=1\n* comment\n  + r=2k", True),
    (".SUBCKT load a b\n.PARAM R=1k\n.ENDS load", False),
    (".GLOBAL_PARAM R=1k", False),
    ("* .PARAM R=1k\n.PARAM other=1 ; R=2k", False),
    (" .PARAM R=1k", False),
    (".PARAM other={IF(R==1000, {2+3}, 4)}", False),
])
def test_only_visible_top_level_param_conflicts(monkeypatch, definitions, conflict):
    monkeypatch.setattr(XyceProject, "run", lambda self, **kwargs: self)
    project = XyceProject("scope", NETLIST.replace("V1", definitions + "\nV1"))
    sweep = XyceParameterSweep(project, [{"R": 1000}])
    if conflict:
        with pytest.raises(ValueError, match="already defined"):
            sweep.run()
    else:
        result = sweep.run().run(0)
        assert definitions in result.result.netlist_content


@pytest.mark.parametrize("point", [{"R": 1, "r": 2}, {"R": True}, [1, 2]])
def test_invalid_point_fails_before_solver(monkeypatch, point):
    def run(self, **kwargs):
        pytest.fail("Invalid points must not reach the solver")
    monkeypatch.setattr(XyceProject, "run", run)
    with pytest.raises((TypeError, ValueError)):
        XyceParameterSweep(XyceProject("divider", NETLIST), [point]).run()


@pytest.mark.parametrize("kwargs", [dict(max_workers=0), dict(max_workers=True),
                                    dict(keep_run_dirs="yes"), dict(run_name=" ")])
def test_invalid_run_controls_fail_before_consuming_points(kwargs):
    def points():
        pytest.fail("invalid controls must not consume input")
        yield {}
    with pytest.raises((TypeError, ValueError)):
        XyceParameterSweep(XyceProject("divider", NETLIST), points()).run(**kwargs)


def test_failed_point_pickle_preserves_error_and_parameters(monkeypatch):
    def run(self, **kwargs):
        raise XyceRunError("failure", returncode=2, stdout="solver log")
    monkeypatch.setattr(XyceProject, "run", run)
    result = XyceParameterSweep(XyceProject("divider", NETLIST), [{"R": "1k"}]).run()
    restored = pickle.loads(pickle.dumps(result)).run(0)
    assert restored.index == 0
    assert restored.parameters == {"R": "1k"}
    with pytest.raises(XyceRunError, match="failure") as caught:
        restored.result
    assert caught.value.returncode == 2
    assert caught.value.stdout == "solver log"


def test_one_shot_points_are_consumed_once(monkeypatch):
    monkeypatch.setattr(XyceProject, "run", lambda self, **kwargs: self)
    points = ({"R": value} for value in [1000, 2000])
    sweep = XyceParameterSweep(XyceProject("divider", NETLIST), points)
    assert len(sweep.run().runs) == 2
    assert sweep.run().runs == ()


def test_product_requires_at_least_one_axis():
    with pytest.raises(ValueError, match="non-empty"):
        XyceParameterSweep.from_product(XyceProject("divider", NETLIST), {})


def test_parallel_sampling_stays_on_caller_thread_and_owns_each_mapping(monkeypatch):
    caller = threading.get_ident()
    shared = {}
    def points():
        for value in [1000, 2000, 3000]:
            assert threading.get_ident() == caller
            shared["R"] = value
            yield shared
    monkeypatch.setattr(XyceProject, "run", lambda self, **kwargs: self)
    runs = XyceParameterSweep(XyceProject("divider", NETLIST), points()).run(max_workers=2).runs
    assert [float(run.parameters["R"]) for run in runs] == [1000, 2000, 3000]


def test_product_rejects_a_bare_string_axis():
    with pytest.raises(TypeError, match="non-string"):
        XyceParameterSweep.from_product(XyceProject("divider", NETLIST), {"R": "10"})
