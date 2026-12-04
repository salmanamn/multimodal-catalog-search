"""Evidence files (D7): written by the scripts, present for each milestone, and clean — no terminal escape codes
(VS Code's OSC 633, colour), no `@` (addresses, user names), a final newline."""

import pytest
import versions

EVIDENCE = versions.ROOT / "docs" / "evidence"
REQUIRED = ["m1-slice.txt", "m1-images.txt", "m1-qdrant.txt"]


@pytest.mark.parametrize("name", REQUIRED)
def test_milestone_evidence_exists(name):
    assert (EVIDENCE / name).is_file()


def test_evidence_is_clean():
    files = sorted(EVIDENCE.glob("*.txt"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "\x1b" not in text and "\x07" not in text, f"{path.name}: terminal escape codes"
        assert "@" not in text, f"{path.name}: contains '@'"
        assert text.endswith("\n"), f"{path.name}: no final newline"


def test_evidence_reports_success():
    slice_text = (EVIDENCE / "m1-slice.txt").read_text()
    params = versions.load()
    assert f"slice rows: {int(params['SLICE_TYPES']) * int(params['SLICE_PER_TYPE'])}\n" in slice_text
    licence = next(line for line in slice_text.splitlines() if line.startswith("licence: "))
    assert "Attribution 4.0 International" in licence
    assert "failed: 0\n" in (EVIDENCE / "m1-images.txt").read_text()
    assert "SMOKE PASSED" in (EVIDENCE / "m1-qdrant.txt").read_text()
