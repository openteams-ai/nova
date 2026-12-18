"""Moving every shipped definition from roles, access classes and grants to groups, schemes and access lists left what each
member may do as it was. ``tests/access_before/<case>.json`` is what the definitions said before (made by
``tests/access_matrix.py`` from the files as they stood when document control still shipped its own roles and grants):
for each member and each group's probe, every action on every record type (view, create, edit, delete, move), every
workflow's start, every exit and the organization's powers. The same table, read off the definitions now, must be the same."""
import json
from pathlib import Path

import pytest

import access_matrix as am

ROOT = Path(__file__).resolve().parent.parent
BEFORE = Path(__file__).parent / "access_before"
# kinds of record, and the workflows watching a page adds, that came after the tables were made: not in them, and not a change
NEWER = ("type:UserGroup:", "type:WatchedPage:", "exit:dms-page-changed/", "exit:dms-page-unreadable/",
         "type:SbirSolicitation:", "type:SbirTemplate:", "exit:openteams-sbir-solicitation/",   # #208: the solicitation record and templates by agency
         "type:SolicitationPage:", "workflow:dms-check-page-now:",   # #162: a solicitation's page, a kind of watched page, its watchers may check it now
         "exit:openteams-sbir-submission/found:", "exit:openteams-sbir-submission/missing:", "exit:openteams-sbir-submission/check-again:",
         "exit:openteams-sbir-submission/use-this:", "exit:openteams-sbir-submission/new-template:",
         "exit:openteams-sbir-submission/withdraw-missing:",   # the submission's finding of its template and Template missing
         "workflow:dms-template-definitions:")   # #78: Refresh the field list, started by hand on a draft template
# exits a later, reviewed change lists for everyone where the table had nobody: a trainee's reading (dms-training's read) lists
# everyone since an exit with no list became the Move list's for a named person too. It is still given to the trainee named
# alone, and nobody else takes, does or is given it
# (test_rules::test_a_task_for_everyone_given_to_one_person_is_their_own_work_and_nobody_else_does_it)
OWN_WORK_FOR_EVERYONE = ("exit:dms-training/read:take",)
# What a member holds now that it did not before, by the owner's decision, matched exactly (no prefix) and only for the member
# named: the owner decided on #270 (2026-12-18) that the analyst agent views document spaces (View only: no create, edit or
# move), so a document kept directly in a space is listed under that space. The test says the action is really there.
GIVEN_LATER = {"sbir-analyst": ("type:DocumentSpace:view",)}


@pytest.mark.parametrize("case", sorted(am.CASES))
def test_what_each_member_may_do_is_what_it_was(case, tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    left_out = lambda table: {k: [a for a in v if not a.startswith(NEWER + OWN_WORK_FOR_EVERYONE)] for k, v in table.items()}  # noqa: E731
    before = left_out(json.loads((BEFORE / f"{case}.json").read_text()))
    table = am.case_matrix(ROOT, case, tmp_path)
    for who, actions in GIVEN_LATER.items():   # given on purpose, so it must be there, whole and exact: the allowance cannot go stale
        for action in actions:
            assert action in table.get(who, ()) or (who not in table and case != "openteams"), (who, action)
    now = {k: [a for a in v if a not in GIVEN_LATER.get(k, ())] for k, v in left_out(table).items()}
    assert {k: v for k, v in now.items() if k in before} == before
    # a group the organization defines now that no definition did before (document control's, in an organization that does
    # not install it) is held by nobody here and is worth what every person has, and no more
    for extra in sorted(set(now) - set(before)):
        assert now[extra] == before["probe:everyone"], extra


def test_every_case_has_its_table():
    assert {p.stem for p in BEFORE.glob("*.json")} == set(am.CASES)
