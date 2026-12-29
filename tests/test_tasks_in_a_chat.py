"""The module ``tasks`` in a chat (#510, phase 12): what a person asks for in plain words is one or a few calls that name things as people
do, with the result and the refusal of the page; and the ready-made prompts that start one. The chat is connected to every server it may
open, at one address, and acts for Mel of the dock office. In the neutral boatyard (``tests/tasks_yard.py``), where there are two Sarahs."""
import json
import re
from datetime import timedelta

import pytest

from conftest import M
from nova import acting, mcp, prompts, query
from nova import pack as packmod
from nova.hub import Denied, Invalid
from tasks_yard import a_yard, go, has, reviewed, space, status, stored, task, work
from test_module_added_pages import _get

SHIPPED = {p.stem: prompts.parse(p.read_text()) for p in sorted((packmod.MODULES_DIR / "tasks" / "prompts").glob("*.json"))}
ASKED = {"space": "Website", "goal": "A new website"}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["members"] += [{"id": "sarah", "name": "Sarah Martin", "groups": ["shipwright"]}, {"id": "s-chen", "name": "Sarah Chen", "groups": ["dock-office"]}]
    return a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-chat")


def chat(hub, tool, args, who="mel"):
    """One call of the chat's: what it answers."""
    with acting.acting_for(hub, M(hub, who), "desk-model") as me:
        return mcp.call_tool(hub, mcp.ALL, me, tool, args, ts=mcp.all_tools(hub, me, ["core", "spaces", "tasks"]))


def ok(res) -> dict:
    assert not res["isError"], res["content"][0]["text"]
    return res["structuredContent"]


def refused(res, kind) -> str:
    assert res["isError"] and res["structuredContent"]["error"] == kind, res["structuredContent"]
    return res["content"][0]["text"]


def several(hub, *changes, who="mel"):
    return chat(hub, "all__change_several", {"changes": [{"tool": t, "arguments": a} for t, a in changes]}, who)


def day(hub, n=0) -> str:
    return (hub.engine.now().date() + timedelta(days=n)).isoformat()


# ------------------------------------------------------------------------------------------ in plain words
def test_a_space_with_ten_tasks_is_made_in_one_go_or_not_at_all(hub):
    """ "Set up a website space with these ten tasks." """
    titles = ["Agree the pages", "Write the text", "Choose the pictures", "Draw the header", "Draw the footer", "Build the pages",
              "Move the address", "Test it on a phone", "Tell the customers", "Take the old one down"]
    plan = [("spaces__create_space", {"name": "Website"}),
            *(("tasks__create_task", {"title": t, "owned_by": "$1" if n < 6 else "$2"}) for n, t in enumerate(titles))]   # four are part of the first
    text = refused(several(hub, *plan[:-1], ("tasks__create_task", {"title": "x" * 201, "owned_by": "$1"})), "invalid")
    assert "change 11 (tasks__create_task)" in text and hub.records.count("Space") == hub.records.count("Task") == 0
    made = ok(several(hub, *plan))["results"]
    assert [r["key"] for r in made[1:]] == [f"WEB-{n}" for n in range(1, 11)]
    assert {stored(hub, r["ref"])["owned_by"]["reference"] for r in made[7:]} == {made[1]["ref"]} and has(hub, made[1]["ref"]) == "mel"
    site = stored(hub, made[0]["ref"])                                                      # it is set up as the page's own form starts one
    assert {k: site[k] for k in hub.space_defaults("Space")} == hub.space_defaults("Space")
    listed = _get(hub, "bo", "/records/Task")
    assert all(t in listed for t in titles)


def test_give_it_to_someone_with_a_date_and_start_it(hub):
    """ "Give WEB-1 to Sarah, due Friday, and start it." """
    ref, friday = task(hub, space(hub)), day(hub, 3)

    def asked(to, who="bo"):
        return several(hub, ("tasks__update_task", {"id": "WEB-1", "version": "1", "due": friday}), ("tasks__move_task", {"id": "WEB-1", "version": "1", "to": "in-progress"}),
                       ("core__assign_record", {"record": "WEB-1", "to": to}), who=who)
    res = asked("Sarah")                                                                    # which one? nothing is done until that is said
    assert "Sarah Martin" in refused(res, "which") and {m["id"] for m in res["structuredContent"]["matches"][0]["matches"]} == {"member:sarah", "member:s-chen"}
    assert (has(hub, ref), status(hub, ref), stored(hub, ref).get("due")) == ("bo", "to-do", None)
    assert "is assigned to Bo Zwicker" in refused(asked("member:sarah", "mel"), "invalid") and status(hub, ref) == "to-do"   # Bo has it: starting it is Bo's
    given = ("core__assign_record", {"record": "WEB-1", "to": "member:sarah"})             # in the order it is said it is Sarah's to start by then
    text = refused(several(hub, given, ("tasks__move_task", {"id": "WEB-1", "version": "1", "to": "in-progress"}), who="bo"), "invalid")
    said = refused(chat(hub, "tasks__move_task", {"id": "WEB-1", "version": "1", "to": "nowhere"}, "bo"), "invalid")
    assert said.count("does not move to 'nowhere'") == 1 and "“Start” (in-progress)" in said   # why, once
    assert "is assigned to Sarah Martin (change 1 gave it to someone else: a move that is yours to make goes before that change)" in text and has(hub, ref) == "bo"
    ok(asked("member:sarah"))
    assert (has(hub, ref), status(hub, ref), stored(hub, ref)["due"], work(hub, ref)["assignee"]) == ("sarah", "in-progress", friday, "sarah")


def test_put_one_task_under_another(hub):
    """ "Put the header task under the design task." """
    web = space(hub)
    design, header = task(hub, web, "Design the site"), task(hub, web, "Draw the header")
    ok(chat(hub, "tasks__move_to_place", {"ref": "Draw the header", "to": "Design the site"}))
    now = stored(hub, header)
    assert hub.direct_owner(now) == design and hub.key_of(header) == "WEB-2" and now["meta"]["versionId"] == "1"
    res = chat(hub, "tasks__move_to_place", {"ref": "Design the site", "to": "Draw the header"})
    with pytest.raises((Denied, Invalid)) as page:
        hub.place(M(hub, "mel"), design, header)
    assert str(page.value) in refused(res, "invalid")


def test_what_is_late_and_who_has_it(hub):
    """ "What's late in Website, and who has it?" """
    web, other = space(hub), space(hub, "Refit", private=True, people=["bo"], who="bo")
    late = task(hub, web, "Draw the header", due=day(hub, -4))
    under = task(hub, late, "Choose the colours", who="mel", due=day(hub, -1))
    for title, n in (("Draw the footer", 0), ("Build the pages", 5)):
        task(hub, web, title, due=day(hub, n))
    go(hub, "bo", task(hub, web, "Agree the pages", due=day(hub, -9)), "begin", "finish")
    task(hub, other, "Survey the keel", due=day(hub, -4))
    asked = {"query": 'under "Website" AND due < today AND NOT finished ORDER BY due', "columns": ["assignee", "due"]}
    got = ok(chat(hub, "core__query_records", asked))
    assert [(r["ref"], r["fields"]) for r in got["records"]] == [
        (late, {"assignee": M(hub, "bo")["name"], "due": day(hub, -4)}), (under, {"assignee": M(hub, "mel")["name"], "due": day(hub, -1)})]
    (tool,) = [t for t in mcp.all_tools(hub, M(hub, "mel"), ["core", "spaces", "tasks"]) if t["name"] == "core__query_records"]   # and a chat is told so: by the owner it finds one
    assert 'under "name" (all that a space, a folder or another record holds, however deep' in tool["description"]
    everywhere = {"query": "due < today AND NOT finished"}
    assert {r["ref"] for r in ok(chat(hub, "core__query_records", everywhere))["records"]} == {late, under}
    assert len(ok(chat(hub, "core__query_records", everywhere, "bo"))["records"]) == 3      # Bo's own space is Bo's to see


def test_a_chat_sends_for_review_and_a_person_approves_on_the_page(hub):
    ref = task(hub, reviewed(hub))
    ok(chat(hub, "tasks__move_task", {"id": "WEB-1", "version": "1", "to": "in-progress"}, "bo"))
    now = stored(hub, ref)["meta"]["versionId"]
    sent = ok(chat(hub, "tasks__move_task", {"id": "WEB-1", "version": now, "to": "in-review", "assign": "Mel"}, "bo"))
    assert (status(hub, ref), sent["link"], work(hub, ref)["assignee"]) == ("in-review", f"/records/{ref}", "mel")
    res = chat(hub, "tasks__move_task", {"id": "WEB-1", "version": sent["version"], "to": "done"}, "mel")
    assert "a person's to decide" in refused(res, "denied") and res["structuredContent"]["link"] == f"/records/{ref}"
    assert status(hub, ref) == "in-review"


def test_it_is_refused_what_its_page_refuses_in_the_same_words(hub):
    ref = task(hub, space(hub), "Design the site")
    task(hub, ref, "Draw the header")
    go(hub, "bo", ref, "begin")
    with pytest.raises((Denied, Invalid)) as page:
        go(hub, "bo", ref, "finish")
    text = refused(chat(hub, "tasks__move_task", {"id": "WEB-1", "version": stored(hub, ref)["meta"]["versionId"], "to": "done"}, "bo"), "invalid")
    assert str(page.value) in text and "1" in text and status(hub, ref) == "in-progress"


# ------------------------------------------------------------------------------------------ the prompts
def test_four_prompts_are_offered_by_the_modules_server(hub):
    assert {p["title"] for p in SHIPPED.values()} == {"Plan a project", "What's on my plate", "What's late", "Weekly update"}
    listed = mcp.prompts_list(hub, "tasks", None)
    assert {p["name"] for p in listed} == set(SHIPPED) and all(i.startswith("tasks-") for i in SHIPPED)


@pytest.mark.parametrize("pid", sorted(SHIPPED))
def test_each_query_a_prompt_gives_is_one_nova_reads(hub, pid):
    task(hub, space(hub), due=day(hub, -1))
    words = prompts.words(SHIPPED[pid], ASKED)
    asked = [q for q in re.findall(r"`([^`]+)`", words) if " AND " in q]
    assert len(asked) == {"tasks-plan": 0, "tasks-weekly": 3}.get(pid, 1) and "{" not in words
    for q in asked:
        found = query.run(hub, M(hub, "bo"), q, limit=10)
        assert [r["resourceType"] for r in found.rows] == ["Task"] * ("< today" in q or "assignee" in q)


def test_what_is_on_my_plate_is_what_i_have_and_have_not_finished(hub):
    web = space(hub, who="bo")                                                              # Bo has the space too: a space is not work
    first, second = task(hub, web, "Draw the header", due=day(hub, 2)), task(hub, web, "Draw the footer", due=day(hub, 1))
    go(hub, "bo", task(hub, web, "Agree the pages"), "begin", "finish")
    task(hub, web, "Choose the pictures", who="mel")
    (asked,) = re.findall(r"`([^`]+)`", SHIPPED["tasks-plate"]["text"])
    assert [r["ref"] for r in ok(chat(hub, "core__query_records", {"query": asked}, "bo"))["records"]] == [second, first]


def test_every_tool_of_the_chat_says_what_it_is_for(hub):
    with acting.acting_for(hub, M(hub, "mel"), "desk-model") as me:
        got = {t["name"]: t for t in mcp.tools(hub, "tasks", me)}
    assert {"search_task", "read_task", "create_task", "update_task", "move_task", "delete_task", "move_to_place", "change_several"} <= set(got)
    assert len([n for n in got if "section" not in n]) <= 12, json.dumps(sorted(got))       # few, and named for the work
    assert got["move_task"]["annotations"]["destructiveHint"] is False


def test_the_tasks_module_says_it_of_what_its_assignee_does():
    from nova.pack import MODULES_DIR
    for name, keys in (("tasks-simple", 2), ("tasks-review", 2)):
        doc = json.loads((MODULES_DIR / f"tasks/workflows/{name}.json").read_text())
        works = [w for s in doc["state"] for w in s.get("work") or []]
        assert sum(w.get("from_their_chat") is True for w in works) == keys and not any(w.get("from_their_chat") for w in works if w["kind"] == "gate")
