from tests.readme_helpers import extract_python_snippet


def test_quick_start_runs_without_xyce():
    namespace = {"__name__": "__main__"}
    exec(extract_python_snippet("Quick Start"), namespace)
    assert namespace["netlist"].startswith("* Generated Circuit\n")
    assert namespace["netlist"].endswith(".END\n")
