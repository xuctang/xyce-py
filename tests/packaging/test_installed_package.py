from importlib import metadata
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest
import xyce_py

from tests.readme_helpers import extract_python_snippet

pytestmark = pytest.mark.packaging


def test_installed_distribution():
    dist = metadata.distribution("xyce-py")
    project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    assert dist.version == project["version"]
    assert dist.metadata["Requires-Python"] == project["requires-python"]
    assert dist.metadata["License-Expression"] == project["license"]
    module = Path(xyce_py.__file__).resolve()
    assert module == Path(dist.locate_file("xyce_py/__init__.py")).resolve()
    assert module.with_name("py.typed").is_file()
    assert all(hasattr(xyce_py, name) for name in xyce_py.__all__)
    command = Path(sys.executable).with_name("xyce-py.exe" if sys.platform == "win32" else "xyce-py")
    assert "run" in subprocess.check_output([str(command), "--help"], text=True)


def test_installed_quick_start():
    namespace = {}
    exec(extract_python_snippet("Quick Start"), namespace)
    assert namespace["netlist"].endswith(".END\n")
