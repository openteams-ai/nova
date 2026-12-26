"""What each member of the OpenTeams overlay may do is what it was when its definitions moved from roles and grants to groups
and access lists, and when its SBIR work became a module (see ``test_access_unchanged.py``; the table is ``openteams_access_before.json``,
made before both: the ids in it are read as the overlay's ``hand_over`` says they are called now, and no other way)."""

import json
from pathlib import Path

import access_matrix as am
from sbir_people import add_people
from test_access_unchanged import NEWER, ROOT, same_as_before

NEWER_HERE = NEWER + (
    "exit:sbir-page-changed/",   # what exit:dms-page-changed/ is above, for a solicitation's page (its lists: test_openteams_access.py)
    "type:SbirSolicitation:", "type:SbirTemplate:", "exit:sbir-solicitation/",   # #208: the solicitation record and templates by agency
    "exit:sbir-submission/found:", "exit:sbir-submission/missing:", "exit:sbir-submission/check-again:",
    "exit:sbir-submission/use-this:", "exit:sbir-submission/new-template:",
    "exit:sbir-submission/withdraw-missing:",   # the submission's finding of its template and Template missing
    "exit:sbir-batch/nothing-to-research:", "exit:sbir-batch/to-look-up:",   # #464: Nova's own ways past and to the web research
    "exit:sbir-batch/researched:",   # and the researcher agent's, which its group alone takes
    "exit:sbir-submission/to-look-into:", "exit:sbir-submission/not-researched:",
    "exit:sbir-submission/researched:", "exit:sbir-submission/research-again:",
    "exit:sbir-submission/without-research:",   # #464: the deep research before the fill
    "exit:sbir-submission/to-criteria:", "exit:sbir-submission/only-checks:",
    "exit:sbir-submission/not-scored:", "exit:sbir-submission/scored:",
    "exit:sbir-submission/another-criterion:", "exit:sbir-submission/no-checks:",
    "exit:sbir-submission/to-checks:", "exit:sbir-submission/verified:",
    "exit:sbir-submission/another-check:", "exit:sbir-submission/all-checked:",
    "exit:sbir-submission/to-change:", "exit:sbir-submission/nothing-to-change:",
    "exit:sbir-submission/improved:", "exit:sbir-submission/to-criteria-again:",
    "exit:sbir-submission/not-again:", "exit:sbir-submission/rescored:",
    "exit:sbir-submission/another-again:", "exit:sbir-submission/all-again:",
    "exit:sbir-submission/left-to-sme:",   # #477: the scoring and its one round of changes, before the SME has it
    "workflow:sbir-score-again:", "exit:sbir-score-again/",   # and Score again, which the SME starts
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


def as_called_now(action: str) -> str:
    """``exit:openteams-sbir-batch/keep:take`` under the workflow's name now, by the overlay's own ``hand_over``."""
    given = json.loads((ROOT / "overlays" / "openteams" / "pack.json").read_text())["hand_over"]
    kind, _, rest = action.partition(":")
    for old, new in (pair for table in given for pair in table.get("names", {}).items()):
        if kind in ("exit", "workflow") and rest.startswith(old):
            return f"{kind}:{new}{rest.removeprefix(old)}"
    return action


def test_what_each_member_may_do_is_what_it_was(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    was = json.loads((Path(__file__).parent / "openteams_access_before.json").read_text())
    before = {who: sorted(map(as_called_now, actions)) for who, actions in was.items()}
    assert before != was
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
