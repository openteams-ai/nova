"""The OpenTeams overlay's record types are kept as written when the type form saves them unchanged."""

from pathlib import Path

import pytest

from nova import remarks
from test_openteams_sbir import firm  # noqa: F401  (OpenTeams, with the document module it is built on)
from test_type_form_roundtrip import _saved_unchanged

SHIPPED = sorted((Path(__file__).parent.parent / "overlays" / "openteams" / "types").glob("*.json"))


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.stem)
def test_each_of_the_overlay_s_types_saved_unchanged_in_the_type_form_says_what_it_said(firm, path):  # noqa: F811
    did = remarks.raw(path.read_text())["id"]
    if did not in firm.record_types():
        pytest.skip(f"{did} is not one of this organization's types")
    before, after = _saved_unchanged(firm, did)
    assert remarks.same_meaning(before, after), (did, remarks.meaning(before), remarks.meaning(after))
