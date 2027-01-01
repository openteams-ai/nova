"""Moving every shipped definition from roles, access classes and grants to groups, schemes and access lists left what each
member may do as it was. ``tests/access_before/<case>.json`` is what the definitions said before (made by
``tests/access_matrix.py`` from the files as they stood when document control still shipped its own roles and grants):
for each member and each group's probe, every action on every record type (view, create, edit, delete, move), every
workflow's start, every exit and the organization's powers. The same table, read off the definitions now, must be the same."""
import json
from pathlib import Path

import pytest

import access_matrix as am
from nova import approved, specifications
from nova.definition_records import type_of
from nova.hub import Hub
from nova.people import KIND_TYPES

ROOT = Path(__file__).resolve().parent.parent
BEFORE = Path(__file__).parent / "access_before"
# kinds of record, and the workflows watching a page adds, that came after the tables were made: not in them, and not a change
NEWER = (
         # #768: the ways out of a folder's and a training record's workflows, where their types said the moves (the tables of
         # test_dms_states_let_go.py compare who may take them)
         "exit:dms-folder/", "exit:dms-training/read-late:",
         # and of a package's and a template's (test_dms_packages_let_go.py compares those, before and after, for each person)
         "exit:dms-package/withdraw-", "exit:dms-template/propose-withdrawal-draft:",
         # and of a document's (test_dms_documents_let_go.py compares those, in every state of every kind, for each person)
         "exit:dms-document/propose-retirement-draft:", "exit:dms-document/discard:",
         # and of Nova's own, for the types that had none (test_plain_workflow.py compares who may take them with who could edit)
         "exit:plain/",
         "type:PermissionSpecification:",   # #682: who may do what, as records: ``specified`` says who has a part in them
         # #627: the members' records, which every person may view; since #753 a person's, an agent's and a service's each of a type of its own
         "type:UserGroup:", "type:Member:", *(f"type:{t}:" for t in KIND_TYPES.values()),
         # #577: what a space is set up by. Any person writes one, and it counts once a policy owner who did not write it approves it
         "type:RecordSpecification:", "type:WorkflowSpecification:", "type:ScreenSpecification:",
         "type:SpaceSpecification:",   # #791: the one a space picks, which names those; ``specified`` says who has a part in it
         "type:Drawing:", "type:SpacePicture:",   # #511: a picture of what a space holds, and the code one is drawn with
         "type:Setup:", *(f"type:{type_of(k)}:" for k in Hub.KINDS if k != "view"),   # #623: the definitions' records and the space they are in, which every person may view
         "type:NovaModule:view",   # #755: which modules are installed, which every person may read. Nobody makes, changes, moves or deletes one: that would show
         "type:NovaConnector:view",   # #771: which connectors are installed, read by the same people; what is set in one, by policy owners only
         "type:View:",   # #554: the organization's views, which were definitions
         "type:WatchedPage:", "exit:dms-page-changed/", "exit:dms-page-unreadable/",
         "type:SolicitationPage:", "workflow:dms-check-page-now:",   # #162: a solicitation's page, a kind of watched page, its watchers may check it now
         "workflow:dms-template-definitions:",   # #78: Refresh the field list, started by hand on a draft template
         "workflow:dms-leave-blank:", "workflow:dms-needed-after-all:")   # #476: a document of a package intentionally left blank
# exits a later, reviewed change lists for everyone where the table had nobody: a trainee's reading (dms-training's read) lists
# everyone since an exit with no list became the Move list's for a named person too. It is still given to the trainee named
# alone, and nobody else takes, does or is given it
# (test_rules::test_a_task_for_everyone_given_to_one_person_is_their_own_work_and_nobody_else_does_it)
OWN_WORK_FOR_EVERYONE = ("exit:dms-training/read:take",)


def as_called_now(action: str) -> str:
    """A document space is a space since #555, and everyone may do with one what they could."""
    return action.replace("type:DocumentSpace:", "type:Space:")


def same_as_before(table: dict, before: dict, newer: tuple = NEWER) -> None:
    """``table`` (a matrix read now) says what ``before`` said, leaving aside what is ``newer`` than it."""
    left_out = lambda t: {k: [a for a in v if not a.startswith(newer + OWN_WORK_FOR_EVERYONE)] for k, v in t.items()}  # noqa: E731
    before, now = left_out(before), left_out(table)
    assert {k: v for k, v in now.items() if k in before} == before
    # a group the organization defines now that no definition did before (document control's, in an organization that does
    # not install it) is held by nobody here and is worth what every person has, and no more
    for extra in sorted(set(now) - set(before)):
        assert now[extra] == before["probe:everyone"], extra


@pytest.mark.parametrize("case", sorted(am.CASES))
def test_what_each_member_may_do_is_what_it_was(case, tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    before = {who: sorted(map(as_called_now, may)) for who, may in json.loads((BEFORE / f"{case}.json").read_text()).items()}
    there = any(a.startswith("type:Space:") for may in before.values() for a in may)   # without document control there were no spaces
    asked = []
    table = am.case_matrix(ROOT, case, tmp_path, then=lambda hub: asked.extend((hub, approvers(hub))))
    same_as_before(table, before, NEWER if there else (*NEWER, "type:Space:"))
    of = lambda may, kind: [a.replace(kind, "") for a in may if a.startswith(kind)]  # noqa: E731
    for who, may in table.items():   # a picture is made, seen and changed by whoever may do the same with the space it is kept in
        assert of(may, "type:SpacePicture:") == of(may, "type:Space:"), who
    specified(*asked, table)


def approvers(hub) -> dict[str, set[str]]:
    """Who may put a specification of each kind into force. Asked before the groups' probes are there, which are no members."""
    return {kind: {m["id"] for m in hub.members() if hub.power_refusal(m, rt.signature(specifications.APPROVED), f"{kind}/{specifications.STANDARD}") is None}
            for kind in specifications.KINDS if (rt := hub.record_type(kind)) is not None}


def specified(hub, approve: dict[str, set[str]], table: dict) -> None:
    """Where there are spaces, every person reads, writes and sends for review what one is set up by, nobody deletes one, and no agent or
    service has a part in it. Only a policy owner puts one into force: each move there is signed, and the signature is theirs. The kind that says
    who may do what is in every organization: policy owners read and write it, and whoever manages members reads it."""
    spaces = hub.record_type("Space") is not None
    members = {m["id"]: m for m in hub.members()}
    for kind, k in specifications.KINDS.items():
        if k.kept:
            assert hub.record_type(kind) is not None, kind
            for who, may in table.items():
                owns, manages = (f"organization:{power}" in may for power in ("policy_owner", "member_admin"))
                writes = owns and (who not in members or members[who]["kind"] == "person")
                assert [a.rpartition(":")[2] for a in may if a.startswith(f"type:{kind}:")] == [
                    *(["create", "delete", "edit", "move"] if writes else []), *(["view"] if owns or manages else [])], (who, kind)
            continue
        rt = hub.record_type(kind)
        assert (rt is not None) == spaces, kind
        for who, may in table.items():
            person = who not in members or members[who]["kind"] == "person"   # (a group's probe is one, and no member)
            may_now = [a.rpartition(":")[2] for a in may if a.startswith(f"type:{kind}:")]
            assert may_now == (["create", "edit", "move", "view"] if spaces and person else []), (who, kind)
        if spaces:
            assert approve[kind] == {who for who in members if "organization:policy_owner" in table[who]} != set(), kind
            assert {t.get("sign") for t in rt.lifecycle["transition"] if t["to"] == approved.IN_FORCE} == {specifications.APPROVED}, kind


def test_every_case_has_its_table():
    assert {p.stem for p in BEFORE.glob("*.json")} == set(am.CASES)
