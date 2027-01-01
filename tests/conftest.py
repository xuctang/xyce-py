import tempfile

import pytest


@pytest.fixture(scope="session", autouse=True)
def private_run_root(tmp_path_factory):
    """Failed runs keep their files. Put them where pytest removes old files."""
    tempfile.tempdir = str(tmp_path_factory.mktemp("runs"))
    yield
    tempfile.tempdir = None
