from __future__ import annotations

from pathlib import Path
import re

import pytest

from xyce_py import OutputSpec, XyceProject


pytestmark = pytest.mark.xyce


def _documented_analysis_specs():
    document = Path(__file__).resolve().parents[2] / "docs/configurable-features.md"
    section = document.read_text(encoding="utf-8").split("## Analysis directives\n", 1)[1]
    snippet = re.search(r"```python\n(.*?)```", section, flags=re.DOTALL)
    assert snippet is not None
    namespace = {}
    exec(compile(snippet.group(1), str(document), "exec"), namespace)
    return namespace


def test_documented_hb_directives_run_periodic_divider(tmp_path, xyce_path_or_skip):
    specs = _documented_analysis_specs()
    project = XyceProject("documented-hb", "\n".join([
        "* HB divider",
        "V1 in 0 SIN(0 1 1e9)",
        "R1 in out 1000",
        "R2 out 0 1000",
        specs["hb"].to_spice(),
        specs["hb_options"].to_spice(),
        ".PRINT HB_FD FORMAT=CSV FILE=hb.csv V(in) V(out)",
        ".END",
    ]), (OutputSpec.csv("harmonics", "hb.csv"),))
    result = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    frame = result.output("harmonics").frame
    assert list(frame["FREQ"]) == [index * 1e9 for index in range(-5, 6)]
    for _, row in frame.iterrows():
        source = complex(row["Re(V(IN))"], row["Im(V(IN))"])
        output = complex(row["Re(V(OUT))"], row["Im(V(OUT))"])
        # A 1 V sine has Fourier coefficients -j/2 at +f and +j/2 at -f.
        expected = -0.5j if row["FREQ"] == 1e9 else 0.5j if row["FREQ"] == -1e9 else 0j
        assert source == pytest.approx(expected, abs=1e-8)
        assert output == pytest.approx(expected / 2, abs=1e-8)


def test_documented_step_directive_runs_every_divider_value(tmp_path, xyce_path_or_skip):
    specs = _documented_analysis_specs()
    project = XyceProject("documented-step", "\n".join([
        "* stepped divider",
        ".PARAM RLOAD=1000",
        "V1 in 0 10",
        "R1 in out {RLOAD}",
        "R2 out 0 1000",
        ".OP",
        specs["step"].to_spice(),
        ".PRINT DC FORMAT=CSV FILE=step.csv V(out) {RLOAD}",
        ".END",
    ]), (OutputSpec.csv("steps", "step.csv"),))
    result = project.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    frame = result.output("steps").frame
    assert list(frame["{RLOAD}"]) == list(range(1000, 10001, 1000))
    for _, row in frame.iterrows():
        assert row["V(OUT)"] == pytest.approx(10 * 1000 / (row["{RLOAD}"] + 1000), rel=1e-7)
