"""A record listed in another space over MCP (``add_to_space``, ``take_out_of_space``, part of #510): the record page's own "Add to space", by
plain names, with its refusals. In the boatyard with the module ``tasks`` (``tests/tasks_yard.py``)."""
import pytest

from conftest import M
from nova import acting, mcp
from nova.hub import Denied, NotFound
from tasks_yard import a_yard, space, stored, task


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    def edit(doc):   # the spaces are written by whoever leads the yard, and the dock office
        doc["access"]["schemes"]["spaces"] = {**doc["access"]["schemes"]["spaces"], "edit": ["yard-lead", "dock-office"]}
    hub = a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-lists")
    home = space(hub, "Website")
    return hub, home, space(hub, "Winter storage"), task(hub, home, "Paint the sign")


def section(hub, at, name) -> str:
    return f"Section/{hub.create_record(M(hub, 'mel'), 'Section', {'name': name, 'owned_by': {'reference': at}})['id']}"


def chat(hub, tool, args, who="mel"):
    with acting.acting_for(hub, M(hub, who), "desk-model") as me:
        return mcp.call_tool(hub, mcp.ALL, me, tool, args, ts=mcp.all_tools(hub, me, ["core", "spaces", "tasks"]))


def add(hub, who="mel", **args):
    return chat(hub, "core__add_to_space", {"record": "Paint the sign", "space": "Winter storage", **args}, who)


def ok(res) -> dict:
    assert not res["isError"], res["content"][0]["text"]
    return res["structuredContent"]


def refused(res, kind) -> str:
    assert res["isError"] and res["structuredContent"]["error"] == kind, res["structuredContent"]
    return res["content"][0]["text"]


def listed(hub, at) -> list[tuple]:
    return [(r["ref"], r["section"], r["needed_by"]) for r in hub.db.space_lists.find({"space": at})]


def test_a_record_is_listed_in_another_space_and_taken_out_again_by_plain_names(yard):
    hub, home, other, sign = yard
    ashore, before = section(hub, other, "Ashore"), stored(hub, sign)
    out = ok(add(hub, section="ashore", needed_by="2027-02-01"))
    assert listed(hub, other) == [(sign, ashore, "2027-02-01")] and stored(hub, sign) == before
    assert (out["ref"], out["version"], out["link"]) == (sign, "1", f"/records/{sign}")
    assert out["also_in"] == [{"space": other, "title": "Winter storage", "section": "Ashore", "needed_by": "2027-02-01"}]
    out = ok(chat(hub, "core__take_out_of_space", {"record": "WEB-1", "space": other}))
    assert out["also_in"] == [] and listed(hub, other) == [] and stored(hub, sign) == before
    assert "does not list it" in refused(chat(hub, "core__take_out_of_space", {"record": "WEB-1", "space": other}), "not_found")


def test_it_gives_nobody_a_way_in_and_names_no_space_its_caller_may_not_open(yard):
    hub, _, other, sign = yard
    shut = space(hub, "Refit", private=True, people=["mel"])
    keel = task(hub, shut, "Survey the keel", who="mel")
    ok(add(hub, record="Survey the keel"))
    with pytest.raises((Denied, NotFound)):
        hub.read_record(M(hub, "finn"), keel)
    ok(add(hub, space="Refit"))
    assert [s["title"] for s in ok(add(hub, "finn"))["also_in"]] == ["Winter storage"]              # and nothing of the other
    for what, name in (("space", "Refit"), ("record", "Survey the keel")):                          # one they may not open is a name nobody has
        said = [refused(add(hub, "finn", **{what: n}), "invalid").replace(n, "X") for n in (name, "Nothing here")]
        assert len(set(said)) == 1


def test_whoever_may_not_edit_the_space_is_refused_in_the_pages_words(yard):
    hub, _, other, sign = yard
    with pytest.raises(Denied) as page:
        hub.add_to_space(M(hub, "bo"), sign, other)
    assert str(page.value) in refused(add(hub, "bo"), "denied") and "Winter storage" in str(page.value) and listed(hub, other) == []


def test_a_section_is_one_of_that_spaces_own(yard):
    hub, home, other, sign = yard
    section(hub, home, "Design")
    assert "which has none" in refused(add(hub, section="Design"), "invalid")
    ashore = section(hub, other, "Ashore")
    text = refused(add(hub, section="Design"), "invalid")
    assert "it has Ashore" in text and listed(hub, other) == []
    section(hub, other, "ASHORE")
    res = add(hub, section="Ashore")
    refused(res, "which")
    assert ashore in {m["ref"] for m in res["structuredContent"]["matches"][0]["matches"]} and listed(hub, other) == []


def test_it_goes_with_the_other_changes_of_one_call(yard):
    hub, _, other, _ = yard
    made = ok(chat(hub, "all__change_several", {"changes": [
        {"tool": "tasks__create_task", "arguments": {"title": "Print the sign", "owned_by": "Website"}},
        {"tool": "tasks__create_section", "arguments": {"name": "Signs", "owned_by": "Winter storage"}},
        {"tool": "core__add_to_space", "arguments": {"record": "$1", "space": "Winter storage", "section": "$2"}}]}))["results"]
    assert listed(hub, other) == [(made[0]["ref"], made[1]["ref"], None)]


def test_it_is_a_persons_tool_and_never_an_agents(yard):
    hub = yard[0]
    names = lambda who: {t["name"] for t in mcp.tools(hub, mcp.CORE, M(hub, who))}                  # noqa: E731
    assert {"add_to_space", "take_out_of_space"} <= names("bo") and not {"add_to_space", "take_out_of_space"} & names("yard-agent")
