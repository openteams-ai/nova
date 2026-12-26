"""What each member of the OpenTeams overlay may do is what it was when its definitions moved from roles and grants to groups
and access lists (see ``test_access_unchanged.py``; the table is ``openteams_access_before.json``)."""

import json
from pathlib import Path

import access_matrix as am
from openteams_people import add_people
from test_access_unchanged import NEWER, ROOT, same_as_before

NEWER_HERE = NEWER + (
    "type:SbirSolicitation:", "type:SbirTemplate:", "exit:openteams-sbir-solicitation/",   # #208: the solicitation record and templates by agency
    "exit:openteams-sbir-submission/found:", "exit:openteams-sbir-submission/missing:", "exit:openteams-sbir-submission/check-again:",
    "exit:openteams-sbir-submission/use-this:", "exit:openteams-sbir-submission/new-template:",
    "exit:openteams-sbir-submission/withdraw-missing:",   # the submission's finding of its template and Template missing
    "exit:openteams-sbir-batch/nothing-to-research:", "exit:openteams-sbir-batch/to-look-up:",   # #464: Nova's own ways past and to the web research
    "exit:openteams-sbir-batch/researched:",   # and the researcher agent's, which its group alone takes
    "exit:openteams-sbir-submission/to-look-into:", "exit:openteams-sbir-submission/not-researched:",
    "exit:openteams-sbir-submission/researched:", "exit:openteams-sbir-submission/research-again:",
    "exit:openteams-sbir-submission/without-research:",   # #464: the deep research before the fill
    "exit:openteams-sbir-submission/to-criteria:", "exit:openteams-sbir-submission/only-checks:",
    "exit:openteams-sbir-submission/not-scored:", "exit:openteams-sbir-submission/scored:",
    "exit:openteams-sbir-submission/another-criterion:", "exit:openteams-sbir-submission/no-checks:",
    "exit:openteams-sbir-submission/to-checks:", "exit:openteams-sbir-submission/verified:",
    "exit:openteams-sbir-submission/another-check:", "exit:openteams-sbir-submission/all-checked:",
    "exit:openteams-sbir-submission/to-change:", "exit:openteams-sbir-submission/nothing-to-change:",
    "exit:openteams-sbir-submission/improved:", "exit:openteams-sbir-submission/to-criteria-again:",
    "exit:openteams-sbir-submission/not-again:", "exit:openteams-sbir-submission/rescored:",
    "exit:openteams-sbir-submission/another-again:", "exit:openteams-sbir-submission/all-again:",
    "exit:openteams-sbir-submission/left-to-sme:",   # #477: the scoring and its one round of changes, before the SME has it
    "workflow:openteams-sbir-score-again:", "exit:openteams-sbir-score-again/",   # and Score again, which the SME starts
)
# What a member holds now that it did not before, by the owner's decision, matched exactly (no prefix) and only for the member
# named: the owner decided on #270 (2026-12-18) that the analyst agent views document spaces (View only: no create, edit or
# move), so a document kept directly in a space is listed under that space. The test says the action is really there. The owner
# decided on #126 and #231 (2026-12-25) that a director deletes any record of the three schemes, and views what the SBIR scheme
# holds to do so: the Delete lists and that View, never Move. DIRECTOR_GIVEN is every type of them.
DIRECTOR_GIVEN = tuple(f"type:{t}:delete" for t in (
    "Document", "DocumentFolder", "DocumentPackage", "Template", "WatchedPage", "SbirBatch", "SbirPackage", "SbirTemplate",
    "DocumentSpace", "Agency", "SbirSolicitation", "SolicitationPage")) + tuple(
    f"type:{t}:view" for t in ("Agency", "SbirSolicitation", "SolicitationPage"))
MANAGER_TOO = tuple(a for a in DIRECTOR_GIVEN if not a.startswith("type:Agency:"))   # an SBIR manager viewed and deleted the agencies before
GIVEN_LATER = {"sbir-analyst": ("type:DocumentSpace:view",), "probe:director": DIRECTOR_GIVEN,
               "sophie": MANAGER_TOO, "daniel": MANAGER_TOO}   # the two directors, both SBIR managers besides


def test_what_each_member_may_do_is_what_it_was(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    before = json.loads((Path(__file__).parent / "openteams_access_before.json").read_text())
    # the table was made with the people the overlay once named: they are test data now
    table = am.case_matrix(ROOT, "openteams", tmp_path, case=("overlays/openteams", None, "modules"), then=add_people)
    for who, actions in GIVEN_LATER.items():   # given on purpose, so it must be there, whole and exact: the allowance cannot go stale
        for action in actions:
            assert action in table[who], (who, action)
    now = {k: [a for a in v if a not in GIVEN_LATER.get(k, ())] for k, v in table.items()}
    same_as_before(now, before, NEWER_HERE)


def test_a_director_was_given_nothing_but_those(tmp_path, monkeypatch):
    """The types left out of the table above because they are newer than it are held to the list here."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    table = am.case_matrix(ROOT, "openteams", tmp_path, case=("overlays/openteams", None, "modules"), then=add_people)
    more = set(table["probe:director"]) - set(table["probe:everyone"]) - {"organization:member_admin", "organization:policy_owner"}
    assert {a for a in more if a.startswith("type:")} == set(DIRECTOR_GIVEN)
    assert not any(a.endswith((":move", ":edit", ":create")) for a in more) and not any(a.startswith("exit:dms-") for a in more)
