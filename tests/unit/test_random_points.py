from __future__ import annotations

from itertools import islice
import math
import pickle
import random

import pytest

from xyce_py import NormalDistribution, OutputSpec, UniformDistribution, XyceProject, random_points

PARAMETERS = {"R": UniformDistribution(900, 1100.5), "C": NormalDistribution(1e-9, 2e-10), "L": NormalDistribution(-3, 0.25)}


@pytest.mark.parametrize("seed", [0, 1, 7, -7, 2**32 - 1, 2**32, -2**64 - 3, 123456789**20])
def test_points_equal_one_shared_generator_of_python(seed):
    generator = random.Random(seed)
    expected = [{"R": generator.uniform(900, 1100.5), "C": generator.gauss(1e-9, 2e-10), "L": generator.gauss(-3, 0.25)}
                for _ in range(20_000)]
    points = list(random_points(PARAMETERS, 20_000, seed))
    assert points == expected
    assert [list(point) for point in points[:1]] == [["R", "C", "L"]]


@pytest.mark.parametrize("seed", [2**19968 - 1, 2**19968, 2**19969, -(3**30000)],
                         ids=["624 words", "625 words", "next", "many"])
def test_every_bit_of_a_long_seed_counts(seed):
    generator = random.Random(seed)
    expected = [{"R": generator.uniform(900, 1100.5), "C": generator.gauss(1e-9, 2e-10), "L": generator.gauss(-3, 0.25)}
                for _ in range(1000)]
    assert list(random_points(PARAMETERS, 1000, seed)) == expected


def test_points_are_made_on_demand_and_the_seed_defaults_to_zero():
    points = random_points(PARAMETERS, 10**12)
    assert list(islice(points, 2)) == list(random_points(PARAMETERS, 2, 0))


def test_a_sweep_runs_the_points(python_solver):
    project = XyceProject("# title\nopen('r.csv', 'w').write(f\"R\\n{P['R']}\\n\")\n", [OutputSpec("r", "r.csv")])
    points = list(random_points({"R": UniformDistribution(0, 1e-7)}, 3, seed=5))
    runs = list(project.sweep(random_points({"R": UniformDistribution(0, 1e-7)}, 3, seed=5), xyce_path=python_solver))
    assert [run.result.outputs["r"].iloc[0, 0] for run in runs] == [point["R"] for point in points]
    assert [run.parameters for run in runs] == [{"R": repr(point["R"])} for point in points]


@pytest.mark.parametrize(("make", "arguments", "error"), [
    (UniformDistribution, (1, 1), ValueError), (UniformDistribution, (2, 1), ValueError),
    (UniformDistribution, (0, math.inf), ValueError), (UniformDistribution, (-1.7e308, 1.7e308), ValueError),
    (NormalDistribution, (0, 0), ValueError), (NormalDistribution, (0, -1), ValueError),
    (NormalDistribution, (math.nan, 1), ValueError), (UniformDistribution, (True, 2), TypeError),
    (NormalDistribution, ("1k", 1), TypeError),
])
def test_invalid_distributions_are_rejected(make, arguments, error):
    with pytest.raises(error):
        make(*arguments)


@pytest.mark.parametrize(("arguments", "error"), [
    (({}, 1), ValueError), (({"R": 3}, 1), TypeError), (({"1R": PARAMETERS["R"]}, 1), ValueError),
    (({"R": PARAMETERS["R"], "r": PARAMETERS["R"]}, 1), ValueError), ((PARAMETERS, 0), ValueError),
    ((PARAMETERS, True), TypeError), ((PARAMETERS, 1.5), TypeError), ((PARAMETERS, 1, 1.5), TypeError),
    ((PARAMETERS, 1, True), TypeError), (([PARAMETERS["R"]], 1), TypeError),
])
def test_invalid_studies_are_rejected_at_the_call(arguments, error):
    with pytest.raises(error):
        random_points(*arguments)


def test_distributions_are_values():
    assert pickle.loads(pickle.dumps(PARAMETERS)) == PARAMETERS
