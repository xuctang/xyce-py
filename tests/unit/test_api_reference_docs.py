from __future__ import annotations

from pathlib import Path


from docs.generate_reference import render


API_REFERENCE = Path("docs/api-reference.md")


def test_api_reference_matches_current_signatures_and_usage():
    assert API_REFERENCE.read_text(encoding="utf-8") == render(), "Run python docs/generate_reference.py"
