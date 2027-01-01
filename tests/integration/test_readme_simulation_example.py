from __future__ import annotations

import pytest

from tests.readme_helpers import extract_python_snippet


pytestmark = pytest.mark.xyce


def run(section):
    namespace = {"__name__": "__main__"}
    exec(extract_python_snippet(section), namespace)
    return namespace


def test_operating_point_example():
    assert len(run("Run with Xyce")["result"].waveforms) == 1


def test_delayed_pulse_example():
    result = run("Transient response")["result"]
    assert result.measurements()["PEAK"].value == pytest.approx(result.waveforms.iloc[:, 1].max(), rel=1e-5)


def test_sweep_example(capsys):
    run("Native netlists and sweeps")
    assert capsys.readouterr().out.splitlines() == ["{'RTOP': '1000'} 5.0", "{'RTOP': '3000'} 2.5"]
