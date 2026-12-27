"""What the OpenTeams overlay's access lists say: its groups for people or agents alone, who starts what of document control's,
and the access pages drawn for it."""

import json
from pathlib import Path

import pytest

from test_access_pages_truth import _agree, _get, _text
from test_sbir import firm_of

OVERLAY = Path(__file__).resolve().parent.parent / "overlays" / "openteams"


@pytest.fixture
def firm(monkeypatch):
    """The overlay, with the people and the spaces the module's tests have."""
    return firm_of(monkeypatch, OVERLAY)


def test_the_openteams_analyst_group_is_agents_only_and_the_sbir_groups_people_only():
    doc = json.loads((OVERLAY / "pack.json").read_text())
    said = {g["id"]: (g.get("people_only"), g.get("agents_only")) for g in doc["groups"]}
    assert said["sbir-analyst"] == (None, True)
    assert all(said[g] == (True, None) for g in ("sbir-lead", "sbir-manager", "sbir-sme"))


def test_a_director_is_on_the_view_and_delete_lists_of_the_scheme_sbir_and_no_other_of_it():
    """Undo: put the director on another list of the scheme, or take it off one of the two (#126)."""
    lists = json.loads((OVERLAY / "pack.json").read_text())["access"]["schemes"]["sbir"]
    ours = ["sbir-lead", "sbir-manager", "sbir-sme"]
    assert {a: sorted(g) for a, g in lists.items()} == {**dict.fromkeys(("create", "edit", "move"), ours),
                                                        **dict.fromkeys(("view", "delete"), ["director", *ours])}


def test_the_openteams_document_space_picks_groups_by_name_and_its_help_is_whole(firm):
    """The type is document control's, with the module's one field; the overlay has none of its own."""
    rt = firm.record_type("DocumentSpace")
    assert firm._owner_of("type", "DocumentSpace") == "dms" and rt.field("holds_templates")
    assert rt.field("reach_roles")["label"] == "Groups that may see it"
    assert rt.field("reach_roles")["type"] == "choice" and rt.field("reach_roles")["choices_from"] == "groups" and rt.field("reach_roles")["list"]
    assert not rt.field("private")["help"].rstrip().endswith(" are") and "role" not in rt.field("private")["help"]


def test_the_overlay_names_the_group_that_starts_refreshing_a_template_s_field_list(firm):
    """The overlay's access settings give the Start of ``dms-template-definitions`` to document-author (who sends a template for review), so
    a person of that group can start it. Undo: take the Start list out of ``pack.json`` and this fails."""
    pack = json.loads((OVERLAY / "pack.json").read_text())
    assert pack["access"]["workflows"]["dms-template-definitions"] == {"start": ["document-author"]}
    assert pack["access"]["workflows"]["dms-template"]["exits"]["send"] == ["document-author"]
    assert firm.workflow("dms-template-definitions")[0].id == "dms-template-definitions"


def test_a_solicitation_s_page_that_changed_is_the_sbir_leads_and_managers_to_answer_as_a_watched_page_is(firm):
    """The module's workflow has the ways out the overlay's own version of document control's had, for the same groups."""
    doc = json.loads((OVERLAY / "pack.json").read_text())["access"]["workflows"]
    assert doc["sbir-page-changed"]["exits"] == {e: ["sbir-lead", "sbir-manager"] for e in ("updated", "stage-draft-rfp", "stage-final-rfp", "no-change")}
    assert doc["dms-page-changed"]["exits"] == {e: ["sbir-lead", "sbir-manager"] for e in ("updated", "no-change")}
    for wid in ("sbir-page-changed", "dms-page-changed"):
        assert {e["id"] for e in firm.workflow(wid)[0].shape["edges"] if e.get("by") != "automation"} >= set(doc[wid]["exits"])


def test_a_members_page_and_their_groups_pages_agree_in_the_openteams_organization(firm):  # noqa: F811
    _agree(firm)


def test_exit_help_keeps_the_written_case_of_a_state_and_an_exit_label_carries_its_state(firm):  # noqa: F811
    page = _text(_get(firm, "sophie", "/workflows/sbir-submission/access")[1])
    assert "From With the SME to Management review." in page and "From Management review to With the SME." in page
    assert "the sme" not in page and "the Sme" not in page and "From with" not in page
    assert "Exit from With the SME: Send to management" in page
