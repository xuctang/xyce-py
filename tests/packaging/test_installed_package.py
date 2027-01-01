from importlib import metadata
from pathlib import Path
import subprocess
import sysconfig

import pytest
import xyce_py

pytestmark = pytest.mark.packaging


def test_tests_use_the_installed_package():
    distribution = metadata.distribution("xyce-py")
    module = Path(xyce_py.__file__).resolve()
    assert module == Path(distribution.locate_file("xyce_py/__init__.py")).resolve()
    assert module.with_name("py.typed").is_file() and module.with_name("_native.pyi").is_file()


def test_command_is_installed():
    command = Path(sysconfig.get_path("scripts"), "xyce-py" + (sysconfig.get_config_var("EXE") or ""))
    subprocess.run([str(command), "run", "--help"], check=True)
