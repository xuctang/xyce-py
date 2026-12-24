from pathlib import Path

import pytest

from xyce_py import XyceProject, OutputSpec, XyceParameterSweep, XyceRunError


pytestmark = pytest.mark.xyce


def project(voltage, output="out.csv", *, required=True):
    return XyceProject(
        "repeat",
        f"* repeated run\nV1 1 0 {voltage}\nR1 1 0 1000\n.OP\n"
        f".PRINT DC FORMAT=CSV FILE={output} V(1)\n.END\n",
        (OutputSpec.csv("waveforms", "out.csv", required=required),),
    )


def test_repeated_project_never_reuses_old_waveforms(tmp_path, xyce_path_or_skip):
    first = project(1).run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    second = project(2).run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert first.run_dir != second.run_dir
    assert first.output("waveforms").frame.iloc[0]["V(1)"] == pytest.approx(1)
    assert second.output("waveforms").frame.iloc[0]["V(1)"] == pytest.approx(2)
    with pytest.raises(XyceRunError):
        project(3, "new.csv").run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    optional = project(4, "new.csv", required=False).run(
        xyce_path=xyce_path_or_skip, base_out_dir=tmp_path,
    )
    assert optional.output("waveforms").exists is False
    assert optional.output("waveforms").frame is None


def test_project_prepares_multiple_directories_and_text_reports(tmp_path, xyce_path_or_skip):
    case = XyceProject(
        "outputs",
        "* outputs\nV1 1 0 2\nR1 1 0 1000\n.TRAN 1u 2u\n"
        ".PRINT TRAN FORMAT=CSV FILE=a/voltage.csv V(1)\n"
        ".PRINT TRAN FORMAT=CSV FILE=b/current.csv I(V1)\n"
        ".MEASURE TRAN peak MAX V(1)\n.END\n",
        (
            OutputSpec.csv("voltage", "a/voltage.csv"),
            OutputSpec.csv("current", "b/current.csv"),
            OutputSpec.text("measurements", "circuit.cir.mt0"),
        ),
    )
    result = case.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
    assert result.output("voltage").frame["V(1)"].iloc[-1] == pytest.approx(2)
    assert result.output("current").frame["I(V1)"].iloc[-1] == pytest.approx(-0.002)
    assert result.measurements()["PEAK"].value == pytest.approx(2)


def test_sweep_rerun_uses_independent_directories(tmp_path, xyce_path_or_skip):
    sweep = XyceParameterSweep.from_product(project("{SUPPLY}"), {"SUPPLY": [1, 2, 3]})
    seen: set[Path] = set()
    for _ in range(2):
        result = sweep.run(xyce_path=xyce_path_or_skip, base_out_dir=tmp_path)
        assert len(result.runs) == 3
        for run in result.runs:
            assert run.result.run_dir not in seen
            seen.add(run.result.run_dir)
            assert run.result.output("waveforms").frame.iloc[0]["V(1)"] == pytest.approx(
                float(run.parameters["SUPPLY"])
            )


def test_explicit_csv_does_not_claim_an_unrelated_prn(tmp_path, xyce_path_or_skip):
    sibling = tmp_path / "out.prn"
    sibling.write_text("existing data")
    result = project(3).run(target_dir=tmp_path, xyce_path=xyce_path_or_skip, keep_run_dir=False)
    assert result.output("waveforms").frame.iloc[0, 0] == 3
    assert sibling.read_text() == "existing data"
