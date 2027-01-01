"""What each member of the OpenTeams overlay may do is what it was when its definitions moved from roles and grants to groups
and access lists, and when its SBIR work became a module (see ``test_access_unchanged.py``; the table is ``openteams_access_before.json``,
made before both: the ids in it are read as the overlay's ``hand_over`` says they are called now, and no other way)."""

import json
from pathlib import Path

import access_matrix as am
from sbir_people import add_people
from test_access_unchanged import NEWER, ROOT, same_as_before
from test_access_unchanged import as_called_now as spaces_as_called_now

NEWER_HERE = NEWER + (
    "exit:sbir-page-changed/",   # what exit:dms-page-changed/ is above, for a solicitation's page (its lists: test_openteams_access.py)
    "type:SbirSolicitation:", "type:SbirTemplate:", "exit:sbir-solicitation/",   # #208: the solicitation record and templates by agency
    "exit:sbir-solicitation-page/",   # #768: where a solicitation is, a field before, is its page's state (checked below)
    "exit:sbir-submission/check-again:",
    "exit:sbir-submission/use-this:", "exit:sbir-submission/new-template:", "exit:sbir-submission/template-released:", "exit:sbir-submission/another-way:",
    "exit:sbir-submission/withdraw-missing:",   # the submission's finding of its template and Template missing
    "exit:sbir-batch/archive:", "exit:sbir-batch/bring-back:",   # #768: a released batch is archived and brought back (checked below)
    "exit:sbir-batch/researched:",   # #464: the researcher agent's, which its group alone takes
    "exit:sbir-submission/researched:", "exit:sbir-submission/research-again:",
    "exit:sbir-submission/without-research:",   # #464: the deep research before the fill
    "exit:sbir-submission/score:", "exit:sbir-submission/verify:",
    "exit:sbir-submission/improve:", "exit:sbir-submission/rescore:",   # #535: each piece of work done in order has a list of its own
    "exit:sbir-submission/more:", "exit:sbir-submission/done:", "exit:sbir-submission/filled:", "exit:sbir-submission/left-to-sme:",   # Nova's own ways out, before and now: no one's to take
    "exit:sbir-submission/score-again:",   # #477: asked for by the SME; #535: a choice of the submission's own workflow
)
# What a member holds now that it did not before, by the owner's decision, matched exactly (no prefix) and only for the member
# named: the owner decided on #270 (2026-12-18) that the analyst agent views spaces (View only: no create, edit or
# move), so a document kept directly in a space is listed under that space. The test says the action is really there. The owner
# decided on #126 and #231 (2026-12-25) that a director deletes any record of the three schemes, and views what the SBIR scheme
# holds to do so: the Delete lists and that View, never Move. DIRECTOR_GIVEN is every type of them. A space's pictures are of the scheme
# "spaces" (#511), as the space itself is: whoever may delete a space may delete a picture of what it holds.
DIRECTOR_GIVEN = tuple(f"type:{t}:delete" for t in (
    "Document", "DocumentFolder", "DocumentPackage", "Template", "WatchedPage", "SbirBatch", "SbirPackage", "SbirTemplate",
    "Space", "SpacePicture", "Agency", "SbirSolicitation", "SolicitationPage")) + tuple(
    f"type:{t}:view" for t in ("Agency", "SbirSolicitation", "SolicitationPage"))
# A director makes, changes, moves and deletes the organization's views (#554, 2026-12-28): their group approves changes, and the policy
# owners' groups are the ones that the lists of the type View name.
VIEWS_TOO = tuple(f"type:View:{a}" for a in ("create", "edit", "move", "delete"))
OWNERS = tuple(f"type:PermissionSpecification:{a}" for a in ("view", "create", "edit", "move", "delete"))   # who may do what (#682) is a policy owner's
MANAGER_TOO = tuple(a for a in DIRECTOR_GIVEN if not a.startswith("type:Agency:"))   # an SBIR manager viewed and deleted the agencies before
GIVEN_LATER = {"sbir-analyst": ("type:Space:view",), "probe:director": DIRECTOR_GIVEN,
               "sophie": MANAGER_TOO, "daniel": MANAGER_TOO}   # the two directors, both SBIR managers besides


def as_called_now(action: str) -> str:
    """``exit:openteams-sbir-batch/keep:take`` under the workflow's name now, by the overlay's own ``hand_over``."""
    action = spaces_as_called_now(action)
    given = json.loads((ROOT / "overlays" / "openteams" / "pack.json").read_text())["hand_over"]
    kind, _, rest = action.partition(":")
    for old, new in (pair for table in given for pair in table.get("names", {}).items()):
        if kind in ("exit", "workflow") and rest.startswith(old):
            action = f"{kind}:{new}{rest.removeprefix(old)}"
            break
    if action == "workflow:sbir-monthly:start":   # the clock or a lead starts the batch's own workflow (#535)
        return "workflow:sbir-batch:start"
    was = "exit:sbir-submission/filled:"   # the way out of the fill: its list is the work's own, now that the fill is done in order (#535)
    return "exit:sbir-submission/fill:" + action.removeprefix(was) if action.startswith(was) else action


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
    stages = [f"exit:sbir-solicitation-page/{e}:take" for e in ("to-draft", "to-final", "draft-to-final", "back-to-rfi", "back-to-draft",
                                                               "final-to-rfi")]
    for who, may in table.items():   # whoever set the stage by editing the page moves it, and nobody else
        assert [e for e in stages if e in may] == (stages if "type:SolicitationPage:edit" in may else []), who
    kept = ["exit:sbir-batch/archive:take", "exit:sbir-batch/bring-back:take"]
    for who, may in table.items():   # whoever moves a batch, and nobody else
        assert [e for e in kept if e in may] == (kept if "type:SbirBatch:move" in may else []), who


def test_a_director_was_given_nothing_but_those(tmp_path, monkeypatch):
    """The types left out of the table above because they are newer than it are held to the list here."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    table = am.case_matrix(ROOT, "openteams", tmp_path, case=("overlays/openteams", None, "modules"), then=add_people)
    more = set(table["probe:director"]) - set(table["probe:everyone"]) - {"organization:member_admin", "organization:policy_owner"}
    assert {a for a in more if a.startswith("type:")} == {*DIRECTOR_GIVEN, *VIEWS_TOO, *OWNERS}
    more -= {*VIEWS_TOO, *OWNERS}
    assert not any(a.endswith((":move", ":edit", ":create")) for a in more) and not any(a.startswith("exit:dms-") for a in more)
