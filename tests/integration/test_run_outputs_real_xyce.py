import pytest

from xyce_py import XyceProject, OutputSpec, XyceRunError


pytestmark = pytest.mark.xyce


def project(voltage, output="out.csv", *, required=True):
    return XyceProject(
        f"* repeated run\nV1 1 0 {voltage}\nR1 1 0 1000\n.OP\n"
        f".PRINT DC FORMAT=CSV FILE={output} V(1)\n.END\n",
        (OutputSpec("waveforms", "out.csv", required=required),),
    )


def test_repeated_project_never_reuses_old_waveforms():
    first = project(1).run()
    second = project(2).run()
    assert first.output("waveforms").frame.iloc[0]["V(1)"] == pytest.approx(1)
    assert second.output("waveforms").frame.iloc[0]["V(1)"] == pytest.approx(2)
    with pytest.raises(XyceRunError):
        project(3, "new.csv").run()
    optional = project(4, "new.csv", required=False).run()
    assert optional.output("waveforms").exists is False
    assert optional.output("waveforms").frame is None


def test_project_prepares_multiple_directories_and_text_reports():
    case = XyceProject(
        "* outputs\nV1 1 0 2\nR1 1 0 1000\n.TRAN 1u 2u\n"
        ".PRINT TRAN FORMAT=CSV FILE=a/voltage.csv V(1)\n"
        ".PRINT TRAN FORMAT=CSV FILE=b/current.csv I(V1)\n"
        ".MEASURE TRAN peak MAX V(1)\n.END\n",
        (
            OutputSpec("voltage", "a/voltage.csv"),
            OutputSpec("current", "b/current.csv"),
            OutputSpec("measurements", "circuit.cir.mt0", "text"),
        ),
    )
    result = case.run()
    assert result.output("voltage").frame["V(1)"].iloc[-1] == pytest.approx(2)
    assert result.output("current").frame["I(V1)"].iloc[-1] == pytest.approx(-0.002)
    assert result.measurements()["PEAK"].value == pytest.approx(2)


