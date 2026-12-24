"""CI executes the same notebooks against a wheel with the simulator present."""
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("path", sorted(Path("examples").glob("*.ipynb")))
def test_notebook_cells_are_valid_python(path):
    cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
    code = [cell for cell in cells if cell["cell_type"] == "code"]
    assert code
    for cell in code:
        compile("".join(cell["source"]), str(path), "exec")
