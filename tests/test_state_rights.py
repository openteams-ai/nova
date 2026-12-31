"""A workflow's state says who edits or comments while a record is there (#768). It only takes away from what the permission
specification gives. In the document-control test organization."""
import copy
import html
import json

import pytest

from builders import org as orgs
from conftest import M
from nova import importer, mcp, who_changes
from nova.states import compile_states
from test_views_of_workflow_states import DEAL, SALES, shop  # noqa: F401 - shop is a fixture
from test_check_together import in_force
from test_web import call, server, token  # noqa: F401 - server is a fixture

PEOPLE = ("rana", "sam", "amara", "jo", "noor", "billing-agent")
# every rule a state can say, one of them nobody can pass
RULES = [{"fields": ["handler"]}, {"roles": ["document-controller"]}, {"authors": True}, {"work": ["follow-lead"]},
         {"fields": ["handler"], "roles": ["document-author"], "authors": True}]


def deals(hub, spaces, workflow: dict) -> list[str]:
    """Two records made under ``workflow`` as it comes into force (records made before go on by the version they began on). The
    first names sam as its handler."""
    in_force(hub, ("workflow", workflow))
    out = []
    for who in ("rana", "sam"):
        made = hub.create_record(M(hub, "rana"), "Deal", {"title": who, "customer": who, "owned_by": {"reference": spaces["Yard"]},
                                                          **({"handler": "sam"} if who == "rana" else {})})
        out.append(f"Deal/{made['id']}")
    return out


def may(hub, refs) -> dict:
    """Who may edit and who may comment on each record as it stands."""
    out = {}
    for ref in refs:
        rec = hub.records.read(*ref.split("/", 1))
        rt = hub.type_for(hub.record_type("Deal"), rec)
        for who in PEOPLE:
            me = M(hub, who)
            out["edit", ref, who] = hub.may(me, "edit", rec) and hub.edit_by_refusal(me, rt, ref, rec) is None
            out["comment", ref, who] = hub.may_comment(me, rt, ref, rec)
    return out


def with_rule(rule: dict, key: str = "edit_by", **state) -> dict:
    doc = copy.deepcopy(SALES)
    for s in doc["state"]:
        if s["id"] == "lead":
            s.update({key: rule, **state})
    return doc


@pytest.fixture
def yard(shop):
    hub, spaces = shop
    handled = {**DEAL, "field": [*DEAL["field"], {"name": "handler", "type": "member"}]}
    in_force(hub, ("type", handled))
    return hub, spaces


@pytest.mark.parametrize("rule", RULES, ids=["-".join(r) for r in RULES])
def test_no_state_gives_anybody_anything(yard, rule):
    hub, spaces = yard
    was = may(hub, deals(hub, spaces, SALES))
    now = may(hub, deals(hub, spaces, with_rule(rule)))
    pairs = [(k, allowed, again) for (k, allowed), again in zip(was.items(), now.values()) if k[0] == "edit"]
    assert [k for k, allowed, again in pairs if again and not allowed] == []
    assert len(rule) > 1 or any(allowed and not again for _, allowed, again in pairs)   # (and a rule of one kind does take away)


def test_the_one_a_state_names_edits_and_another_is_told_why_not(yard):
    hub, spaces = yard
    refs = deals(hub, spaces, with_rule({"fields": ["handler"]}))
    hub.update_record(M(hub, "sam"), refs[0], {"value": 5})
    with pytest.raises(Exception, match="Only its handler edits a deal while it is lead"):
        hub.update_record(M(hub, "rana"), refs[0], {"value": 6})


def test_a_locked_state_stays_locked_and_those_named_comment_only_where_they_may_comment(yard):
    hub, spaces = yard
    refs = deals(hub, spaces, with_rule({"roles": ["document-controller"]}, "comment_by", locked=True))
    now = may(hub, refs)
    named = [who for who in PEOPLE if now["comment", refs[0], who]]
    assert named and all(hub.listed(M(hub, w), "comment", hub.records.read(*refs[0].split("/", 1)))
                         and "document-controller" in hub.roles_of(w) for w in named)
    for who in PEOPLE:
        with pytest.raises(Exception):
            hub.update_record(M(hub, who), refs[0], {"value": 9})


def test_every_way_in_is_held_to_it(yard, server):
    """The API, the chat's tools, an import and an agent ask the one question a save asks."""
    hub, spaces = yard
    ref = deals(hub, spaces, with_rule({"fields": ["handler"]}))[0]
    rid, why = ref.split("/")[1], "Only its handler edits a deal while it is lead"
    version = lambda: hub.records.read("Deal", rid)["meta"]["versionId"]  # noqa: E731

    status, said = call(server, "PATCH", f"/api/records/{ref}", token=token(hub, "rana"), body={"value": 6, "_version": version()})
    assert status == 403 and why in said

    mcp.ask_access(hub, M(hub, "rana"), "organization", roles=[r["id"] for r in hub.roles()], reason="test", acknowledged=True,
                   clients=[{"name": "test client", "runs_in": mcp.residency(hub)}])
    mcp.approve_access(hub, M(hub, "amara"), "organization")
    out = mcp.call_tool(hub, "organization", M(hub, "rana"), "update_deal", {"id": rid, "version": version(), "value": 6})
    assert out["isError"] and why in out["content"][0]["text"], out

    got = importer.run(hub, M(hub, "rana"), {"type": "Deal", "match": "id", "on_match": "update", "columns": {"id": "Id", "value": "Value"}},
                       f"Id,Value\n{rid},6\n".encode())
    assert not got["written"] and why in json.dumps(got["problems"]), got

    agent = M(hub, "billing-agent")
    assert why in hub.edit_by_refusal(agent, hub.type_for(hub.record_type("Deal"), hub.records.read("Deal", rid)), ref,
                                      hub.records.read("Deal", rid))
    with pytest.raises(Exception):
        hub.update_record(agent, ref, {"value": 6})
    assert hub.records.read("Deal", rid).get("value") is None


def test_the_approver_reads_it_and_cannot_be_its_writer(yard):
    hub, spaces = yard
    deals(hub, spaces, SALES)
    version = hub.propose_workflow(M(hub, "rana"), json.dumps(with_rule({"fields": ["handler"]})))["version"]
    assert "While Lead: only its handler edits." in json.dumps(hub.agent_impact("sales-flow", version))
    with pytest.raises(Exception):
        hub.approve_workflow(M(hub, "rana"), "sales-flow", version)


def test_the_table_of_who_may_do_what_says_it_by_state(hub, server):
    orgs.build_dms(hub)
    status, page = call(server, "GET", "/records/PermissionSpecification/standard", token=token(hub, "amara"))
    said = html.unescape(page)
    assert status == 200 and "while Draft: only its owner, whoever has written it, whoever it was given to or a " in said
    assert "nobody edits; only whoever it was given to comments in its file." in said


def test_what_a_state_cannot_say():
    for state, why in (({"edit_by": {}}, "who of those the permission specification lets"),
                       ({"edit_by": {"states": ["lead"], "authors": True}}, "who of those"),
                       ({"comment_by": {"fields": ["handler"]}}, "who of those"),
                       ({"edit_by": {"authors": True}, "comment_by": {"work": ["x"]}}, "says nothing")):
        problems: list = []
        compile_states(with_rule(state.get("edit_by", state.get("comment_by")), next(iter(state)),
                                 **{k: v for k, v in list(state.items())[1:]}), problems)
        assert any(why in str(p) for p in problems), (state, problems)
    assert who_changes.while_in("Review", True, [], ["whoever it was given to"]) == \
        "While Review: nobody edits; only whoever it was given to comments in its file."


def test_a_state_that_names_what_is_not_there_is_refused_when_proposed(yard):
    hub, _ = yard
    for rule, why in (({"fields": ["nobody"]}, "there is no field 'nobody'"), ({"fields": ["customer"]}, "a member field of one value"),
                      ({"roles": ["no-such-group"]}, "there is no group 'no-such-group'"), ({"work": ["no-such-step"]}, "has no step 'no-such-step'")):
        with pytest.raises(Exception) as refused:
            hub.propose_workflow(M(hub, "rana"), json.dumps(with_rule(rule)))
        assert why in "; ".join(str(p) for p in refused.value.problems), (rule, refused.value.problems)
