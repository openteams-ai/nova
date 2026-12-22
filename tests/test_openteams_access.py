"""What the OpenTeams overlay's access lists say: its groups for people or agents alone, the document space's groups field,
and the access pages drawn for it."""

import json
from pathlib import Path

from test_access_pages_truth import _agree, _get, _text
from test_openteams_sbir import firm  # noqa: F401  (OpenTeams on document control, built once)

def test_the_openteams_analyst_group_is_agents_only_and_the_sbir_groups_people_only():
    doc = json.loads((Path(__file__).resolve().parent.parent / "overlays" / "openteams" / "pack.json").read_text())
    said = {g["id"]: (g.get("people_only"), g.get("agents_only")) for g in doc["groups"]}
    assert said["sbir-analyst"] == (None, True)
    assert all(said[g] == (True, None) for g in ("sbir-lead", "sbir-manager", "sbir-sme"))


def test_the_openteams_document_space_picks_groups_by_name_and_its_help_is_whole():
    doc = json.loads((Path(__file__).resolve().parent.parent / "overlays" / "openteams" / "types" / "DocumentSpace.json").read_text())
    field = {f["name"]: f for f in doc["field"]}
    assert field["reach_roles"]["label"] == "Groups that may see it"
    assert field["reach_roles"]["type"] == "choice" and field["reach_roles"]["choices_from"] == "groups" and field["reach_roles"]["list"]
    assert not field["private"]["help"].rstrip().endswith(" are") and "role" not in field["private"]["help"]


def test_a_members_page_and_their_groups_pages_agree_in_the_openteams_organization(firm):  # noqa: F811
    _agree(firm)


def test_exit_help_keeps_the_written_case_of_a_state_and_an_exit_label_carries_its_state(firm):  # noqa: F811
    page = _text(_get(firm, "sophie", "/workflows/openteams-sbir-submission/access")[1])
    assert "From With the SME to Management review." in page and "From Management review to With the SME." in page
    assert "the sme" not in page and "the Sme" not in page and "From with" not in page
    assert "Exit from With the SME: Send to management" in page
