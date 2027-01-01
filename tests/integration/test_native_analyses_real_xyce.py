from __future__ import annotations

import pytest

from xyce_py import OutputSpec, XyceProject


pytestmark = pytest.mark.xyce


def test_harmonic_balance_of_a_divider():
    project = XyceProject("\n".join([
        "* HB divider",
        "V1 in 0 SIN(0 1 1e9)",
        "R1 in out 1000",
        "R2 out 0 1000",
        ".HB 1e9",
        ".OPTIONS HBINT NUMFREQ=5",
        ".PRINT HB_FD FORMAT=CSV FILE=hb.csv V(in) V(out)",
        ".END",
    ]), (OutputSpec("harmonics", "hb.csv"),))
    result = project.run()
    frame = result.outputs["harmonics"]
    assert list(frame["FREQ"]) == [index * 1e9 for index in range(-5, 6)]
    for _, row in frame.iterrows():
        source = complex(row["Re(V(IN))"], row["Im(V(IN))"])
        output = complex(row["Re(V(OUT))"], row["Im(V(OUT))"])
        # A 1 V sine has Fourier coefficients -j/2 at +f and +j/2 at -f.
        expected = -0.5j if row["FREQ"] == 1e9 else 0.5j if row["FREQ"] == -1e9 else 0j
        assert source == pytest.approx(expected, abs=1e-8)
        assert output == pytest.approx(expected / 2, abs=1e-8)


def test_native_step_runs_every_divider_value():
    project = XyceProject("\n".join([
        "* stepped divider",
        ".PARAM RLOAD=1000",
        "V1 in 0 10",
        "R1 in out {RLOAD}",
        "R2 out 0 1000",
        ".OP",
        ".STEP RLOAD 1k 10k 1k",
        ".PRINT DC FORMAT=CSV FILE=step.csv V(out) {RLOAD}",
        ".END",
    ]), (OutputSpec("steps", "step.csv"),))
    result = project.run()
    frame = result.outputs["steps"]
    assert list(frame["{RLOAD}"]) == list(range(1000, 10001, 1000))
    for _, row in frame.iterrows():
        assert row["V(OUT)"] == pytest.approx(10 * 1000 / (row["{RLOAD}"] + 1000), rel=1e-7)
