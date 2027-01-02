"""A chat has the move tool of a type that names no workflow itself, where a workflow specification gives its records one (#790)."""
import copy

import pytest

import specs
from conftest import M
from nova import mcp
from specs import WORKFLOWS, approve, draft, follows, space, without_plain
from test_carried_workflow import HAND, UNSAID
from test_check_together import FLOW, in_force
from test_mcp import call


@pytest.fixture
def yard(hub):
    """Equipment loans and big loans, a kind of them, kept in spaces; neither type names a workflow."""
    loan = {k: v for k, v in {**UNSAID, **specs.HOME, "field": UNSAID["field"][:2]}.items() if k != "lifecycle"}
    big = {"id": "BigLoan", "label": "Big loan", "plural": "Big loans", "extends": "EquipmentLoan", "field": []}
    without_plain(hub, "EquipmentLoan", "BigLoan")   # types with no states: only a specification gives their records a workflow
    in_force(hub, ("type", loan), ("type", big), ("workflow", FLOW))
    hub.authz.write([("group:document-controller", "member", specs.member_ref("rana"))])
    return hub


def tools(hub, who: str = "liam") -> dict:
    return {t["name"]: t for t in mcp.tools(hub, "organization", M(hub, who))}


@pytest.mark.parametrize("kind", ["EquipmentLoan", "BigLoan"])
def test_a_type_given_its_workflow_by_a_specification_has_a_move_tool_that_goes_by_the_record_s_own(yard, kind):
    slug = mcp.slug(kind)
    assert f"move_{slug}" not in tools(yard)
    ref = approve(yard, draft(yard, WORKFLOWS, workflows=follows(**{kind: HAND})))
    at = space(yard, "Shed", workflow_specification=ref)
    move = tools(yard)[f"move_{slug}"]
    assert "Lend equipment" in move["description"] and "lent" in move["inputSchema"]["properties"]["to"].get("enum", ["lent"])
    other = {"EquipmentLoan": "BigLoan", "BigLoan": "EquipmentLoan"}[kind]
    assert f"move_{mcp.slug(other)}" not in tools(yard)   # a row names one type
    made = call(yard, "organization", "liam", f"create_{slug}", {"item": "Ladder", "owned_by": at})["structuredContent"]
    moved = call(yard, "organization", "liam", f"move_{slug}", {"id": made["ref"].partition("/")[2], "version": made["version"], "to": "lent"})
    assert not moved.get("isError"), moved["content"][0]["text"]
    assert yard.records.read(*made["ref"].split("/"))["status"] == "lent"
    assert f"move_{slug}" not in tools(yard, "intake-agent")


def test_a_record_that_follows_no_workflow_is_refused_in_words(yard):
    plain = space(yard, "Loft")
    ref = approve(yard, draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=HAND)))
    space(yard, "Shed", workflow_specification=ref)
    made = call(yard, "organization", "liam", "create_equipmentloan", {"item": "Ladder", "owned_by": plain})["structuredContent"]
    said = call(yard, "organization", "liam", "move_equipmentloan",
                {"id": made["ref"].partition("/")[2], "version": made["version"], "to": "lent"})
    assert said["isError"] and "follows no workflow" in said["content"][0]["text"]


def test_a_type_given_nova_s_plain_workflow_is_moved_by_it(hub):
    """As a type with no workflow of its own comes into force now (#768): its records are moved from a chat without anybody saying how."""
    loan = {k: v for k, v in {**UNSAID, **specs.HOME, "field": UNSAID["field"][:2]}.items() if k != "lifecycle"}
    in_force(hub, ("type", loan))
    hub.authz.write([("group:document-controller", "member", specs.member_ref("rana"))])
    at = space(hub, "Shed")
    made = call(hub, "organization", "liam", "create_equipmentloan", {"item": "Ladder", "owned_by": at})["structuredContent"]
    moved = call(hub, "organization", "liam", "move_equipmentloan",
                 {"id": made["ref"].partition("/")[2], "version": made["version"], "to": "archived"})
    assert not moved.get("isError"), moved["content"][0]["text"]
    assert hub.records.read(*made["ref"].split("/"))["status"] == "archived"
