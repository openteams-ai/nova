"""One work item walks the steps of a run, and the agents that do its steps are kept apart (core contract 1.90): an agent that takes
the item after another is given nothing of what the first kept in its scratchpad: not its words, nor the names, counts and sizes of
its sections, in the step's view, in the tools or in a refusal, and it cannot replace any of it. The first agent, back at a later
step, still finds its own; an agent that takes a step over from another finds what was done at that step; a person sees all of it.

A small invented organization (a boathouse): one agent reviews what the house holds, a second one, in a group of its own, looks
things up after it, and the first writes the review again. The stand-in model only; no test waits."""

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from conftest import item_for, quiet, snapshot_hub
from nova import engine as engmod
from nova import scratch as pad
from nova import web_access
from nova.agents.runner import run_all_local
from nova.hub import Invalid
from nova.models import ModelGateway
from nova.visibility import Viewer
from nova.web.server import App

FIRST, RELIEF, SECOND = "first-bot", "relief-bot", "second-bot"
FLOW = "boathouse-review"
SECRET = "marmalade-quartz-4417"
NOTES = ["asks", "fit"]
ITEMS: list = []
HOUSE = None


def _items(engine, run, step, member):
    return {"items": [dict(i) for i in ITEMS]}


def _house_dir() -> str:
    global HOUSE
    if HOUSE:
        return HOUSE
    import atexit
    root = Path(tempfile.mkdtemp(prefix="nova-apart-"))
    atexit.register(shutil.rmtree, root, True)
    d = root / "overlays" / "boathouse"
    for sub in ("skills", "workflows", "types"):
        (d / sub).mkdir(parents=True)
    (d / "types" / "Enquiry.json").write_text(json.dumps({
        "id": "Enquiry", "key": "ENQ", "label": "Enquiry", "plural": "Enquiries", "scheme": "desk", "title": "{title}",
        "workflow": {"id": FLOW, "when": "record.stage == 'reviewing'"},
        "field": [{"name": "title", "type": "string", "required": True},
                  {"name": "found", "type": "text"}, {"name": "stage", "type": "choice",
                  "choices": ["reviewing", "looking-up", "again", "check", "done"], "required": True}],
        "lifecycle": {"field": "stage", "initial": "reviewing", "abandoned": {
            "reviewing": "reviewing", "looking-up": "looking-up", "again": "again", "check": "check"}}}))
    groups = [{"id": "lead", "name": "Lead", "description": "Starts the work."},
              {"id": "reviewer", "name": "Reviewer", "description": "An agent that reviews what the house holds."},
              {"id": "finder", "name": "Finder", "description": "An agent that looks things up."}]

    def bot(aid, name, group):
        return {"id": aid, "kind": "agent", "name": name, "sponsor": "lena", "groups": [group],
                "profile": {"model": "standin", "max_risk": "low", "skills": ["review", "find"]}}
    (d / "pack.json").write_text(json.dumps({
        "base": "base", "requires": [],
        "organization": {"requires_core": "1.19", "id": "boathouse", "name": "Boathouse", "escalation_role": "lead",
                         "timezone": "America/Toronto"},
        "schemes": [{"id": "desk", "name": "Desk questions", "description": "The desk's questions.", "record_types": ["Enquiry"]}],
        "groups": groups,
        "access": {"schemes": {"desk": {"view": ["lead", "reviewer", "finder"], "create": ["lead"], "edit": ["lead"],
                                        "delete": ["lead"], "move": ["lead"]}},
                   "workflows": {FLOW: {"start": ["lead"], "exits": {"reviewed": ["reviewer"], "found": ["finder"],
                                                                     "again-done": ["reviewer"], "checked": ["lead"]}}},
                   "organization": {"policy_owner": ["lead"], "member_admin": ["lead"]}},
        "members": [{"id": "lena", "name": "Lena Ross", "groups": ["lead", "agent-sponsor"]}, bot(FIRST, "First agent", "reviewer"),
                    bot(RELIEF, "Relief agent", "reviewer"), bot(SECOND, "Second agent", "finder")]}, indent=1))
    for sid in ("review", "find"):
        (d / "skills" / f"{sid}.json").write_text(json.dumps({
            "id": sid, "title": sid.title(), "instructions": "Say what you found.",
            "output": [{"name": "summary", "type": "text", "required": True}]}))

    def work(wid, title, skill, **more):
        return [{"id": wid, "title": title, "kind": "task", "skill": skill, "risk": "low", "context": ["record:desk"], **more}]
    (d / "workflows" / f"{FLOW}.json").write_text(json.dumps({
        "id": FLOW, "title": "Review an enquiry", "summary": "One agent reviews, another looks things up.",
        "record": "Enquiry", "start": {"to": "reviewing"},
        "state": [{"id": "reviewing", "label": "Reviewing", "tone": "active", "work": work("review", "Review it", "review", scratch=True)},
                  {"id": "looking-up", "label": "Looking up", "tone": "active", "work": [{
                      **work("find", "Look things up", "find")[0], "context": ["provider:house-items"],
                      "in_parts": {"over": "provider:house-items.items", "key": "name", "notes": NOTES, "prompts": 1}}]},
                  {"id": "again", "label": "Again", "tone": "active", "work": [{
                      **work("redo", "Review it again", "review", scratch=True)[0], "context": ["record:desk", "find"]}]},
                  {"id": "check", "label": "To check", "tone": "attention", "work": [{
                      "id": "look", "title": "Look at it", "kind": "task", "persons_only": True, "context": ["review", "find"],
                      "fields": [{"name": "ok", "type": "text", "required": False}]}]},
                  {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
        "edge": [{"id": "reviewed", "from": "reviewing", "to": "looking-up", "do": [{
                      "id": "say", "title": "Say what the review found", "action": "record.update",
                      "params": {"ref": "{{run.record}}", "set": {"found": "{{review.summary}}"}}}]}, {"id": "found", "from": "looking-up", "to": "again"},
                 {"id": "again-done", "from": "again", "to": "check"}, {"id": "checked", "from": "check", "to": "done"}]}))
    HOUSE = str(d)
    return HOUSE


@pytest.fixture
def house(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    monkeypatch.setitem(engmod.CORE_PROVIDERS, "house-items", _items)
    ITEMS[:] = [{"name": "Hull", "text": "The hull."}]

    def build(h):
        try:
            h.install(_house_dir())
        except Invalid as exc:
            raise AssertionError(f"{exc}: {exc.problems}") from None
    return snapshot_hub("agents-apart:house", _house_dir(), build)


def pad_call(h, who, item, tool, **args):
    return h.engine.scratch(h.member(who), item, tool, args)


def reviewed(h):
    """The work item with the first agent's review kept and answered: it stands at the second agent's step, claimed by it."""
    q = h.create_record(h.member("lena"), "Enquiry", {"title": "How is the hull?", "stage": "reviewing"})
    run = next(r for r in h.engine.runs(record=f"Enquiry/{q['id']}", limit=5) if r["workflow_id"] == FLOW)
    item = item_for(h, run, "review")
    h.engine.claim(h.member(FIRST), item)
    for section, part in (("Hull", "asks"), (f"About {SECRET}", "text")):
        assert not pad_call(h, FIRST, item, "scratch_write", section=section, part=part, text=f"Only the house knows {SECRET}.")["error"]
    h.engine.complete(h.member(FIRST), item, {"summary": f"It is {SECRET}."})
    row = h.db.items.get(item)
    assert row["step_id"] == "find" and row["status"] == "open"      # the same item, at the next agent's step
    return item


def test_an_agent_is_given_nothing_of_what_another_kept_at_another_step_of_the_item(house):
    h, item = house, reviewed(house)
    h.engine.claim(h.member(SECOND), item)
    view = h.engine.context(h.member(SECOND), item)["scratch"]
    assert (view["sections"], view["count"], view["size"]) == ([], 0, 0)
    listed = pad_call(h, SECOND, item, "scratch_list")["body"]
    assert "Nothing is written yet" in listed and "Hull" not in listed and SECRET not in listed
    for args in ({"section": "Hull"}, {"section": "Hull", "part": "asks"}):
        said = pad_call(h, SECOND, item, "scratch_read", **args)
        assert said["refused"] and "it holds nothing yet" in said["body"] and SECRET not in said["body"]
    # its own part in a section of the same name: read, listed and counted without the other's
    kept = pad_call(h, SECOND, item, "scratch_write", section="Hull", part="fit", text="Mine.")
    assert not kept["error"] and "(1 section written)" in kept["body"]
    assert h.engine.context(h.member(SECOND), item)["scratch"]["sections"][0]["parts"] == [{"name": "fit", "size": 5}]
    read = pad_call(h, SECOND, item, "scratch_read", section="Hull")["body"]
    assert "Mine." in read and SECRET not in read and "asks" not in read
    gone = pad_call(h, SECOND, item, "scratch_read", section="Hull", part="asks")
    assert gone["refused"] and "it has 'fit'" in gone["body"] and SECRET not in gone["body"]
    listed = pad_call(h, SECOND, item, "scratch_list")["body"]
    assert "Hull | fit (5) | 5 characters" in listed and "5 of 500,000 characters" in listed and SECRET not in listed


def test_an_agent_cannot_replace_what_another_kept_and_is_told_neither_what_it_is_nor_whose(house, monkeypatch):
    h, item = house, reviewed(house)
    h.engine.claim(h.member(SECOND), item)
    before = h.db.scratch.get(item)
    said = pad_call(h, SECOND, item, "scratch_write", section="Hull", part="asks", text="Replaced.")
    assert said["refused"] and "you cannot write part 'asks' of section 'Hull'" in said["body"]
    assert not any(w in said["body"] for w in (SECRET, "First agent", FIRST, "Only the house"))
    assert h.db.scratch.get(item)["sections"] == before["sections"] and h.db.scratch.get(item)["writes"] == before["writes"]
    # the limits are the whole item's, and a refusal for one names nothing the agent was not given
    size = len(f"Only the house knows {SECRET}.")
    monkeypatch.setattr(pad, "MAX_SECTION", size + 3)
    full = pad_call(h, SECOND, item, "scratch_write", section="Hull", part="fit", text="four")
    assert full["refused"] and "no room left" in full["body"] and str(size) not in full["body"]
    monkeypatch.setattr(pad, "MAX_TOTAL", 2 * size + 3)
    full = pad_call(h, SECOND, item, "scratch_write", section="Mast", part="fit", text="four")
    assert full["refused"] and "holds at most" in full["body"] and SECRET not in full["body"] and "Hull" not in full["body"]
    assert h.db.scratch.get(item)["sections"] == before["sections"]


def test_the_first_agent_back_at_a_later_step_finds_its_own_and_a_person_sees_everything(house):
    h, item = house, reviewed(house)
    h.engine.claim(h.member(SECOND), item)
    pad_call(h, SECOND, item, "scratch_write", section="Hull", part="fit", text="Looked up outside.")
    h.engine.complete(h.member(SECOND), item, {"summary": "Found."})
    assert h.db.items.get(item)["step_id"] == "redo"
    h.engine.claim(h.member(FIRST), item)
    view = h.engine.context(h.member(FIRST), item)["scratch"]
    assert [(s["name"], [p["name"] for p in s["parts"]]) for s in view["sections"]] == [("Hull", ["asks"]), (f"About {SECRET}", ["text"])]
    assert SECRET in pad_call(h, FIRST, item, "scratch_read", section="Hull")["body"]
    assert "Looked up" not in pad_call(h, FIRST, item, "scratch_read", section="Hull")["body"]
    whole = h.engine.scratchpad(h.member("lena"), item)
    assert [(s["name"], [p["name"] for p in s["parts"]]) for s in whole["sections"]] == [
        ("Hull", ["asks", "fit"]), (f"About {SECRET}", ["text"])] and whole["count"] == 2


def test_an_agent_that_takes_a_step_over_finds_what_was_kept_at_that_step_and_may_go_on_with_it(house):
    h = house
    q = h.create_record(h.member("lena"), "Enquiry", {"title": "Two of them", "stage": "reviewing"})
    run = next(r for r in h.engine.runs(record=f"Enquiry/{q['id']}", limit=5) if r["workflow_id"] == FLOW)
    item = item_for(h, run, "review")
    h.engine.claim(h.member(FIRST), item)
    pad_call(h, FIRST, item, "scratch_write", section="Hull", text="Half done.")
    h.engine.release(h.member(FIRST), item, "stopped")
    h.engine.claim(h.member(RELIEF), item)
    assert "Half done." in pad_call(h, RELIEF, item, "scratch_read", section="Hull")["body"]
    assert not pad_call(h, RELIEF, item, "scratch_write", section="Hull", text="All done.")["error"]


def test_another_agent_s_section_of_the_same_name_never_counts_as_an_element_s_work_done(house):
    """The first agent's section holds every note the second agent's element is to have: the element is worked all the same, its
    prompt names nothing the first kept, and the answer is made from the second agent's own sections only."""
    h = house
    ITEMS[:] = [{"name": "Hull", "text": "The hull."}, {"name": "Mast", "text": "The mast."}]
    item = reviewed(h)
    row = h.db.scratch.get(item)
    held = row["sections"]["Hull"]["parts"]["asks"]
    h.db.scratch.set(item, {"sections.Hull.parts.fit": {**held, "name": "fit", "n": 1}})
    seen, final = [], []

    def research(ctx):
        seen.append(ctx)
        part = ctx["part"]
        if part["key"] != "Mast" or ctx["rounds"][-1]["role"] == "results":
            return {"text": "done"}
        return {"calls": [{"name": "scratch_write", "args": {"section": "Mast", "part": n, "text": f"{n} of the mast."}} for n in NOTES]}

    def answer(ctx):
        final.append(ctx)
        return {"answer": {"summary": "Done."}, "reason": "from the sections"}
    gateway = ModelGateway(h, standins={"find": answer, "research:find": research, "review": answer}, scripted=True)
    run_all_local(h, gateway=gateway, log=quiet, rounds=1)
    assert [c["part"]["key"] for c in seen][0] == "Hull"                 # worked, though a section of that name holds both notes
    assert seen[0]["part"]["missing"] == NOTES
    assert SECRET not in json.dumps([c["rounds"] for c in seen], default=str) + json.dumps([c["system"] for c in seen])
    told = next(c["context"] for c in final if "parts:sections" in c["context"])
    assert [s["section"] for s in told["parts:sections"]] == ["Mast"] and SECRET not in json.dumps(told, default=str)
    assert [x["key"] for x in told["parts:not_assessed"]] == ["Hull"]


# ------------------------------------------------------------------------------------------------ the item, the run and the track
def over_http(h, who, path, body=None):
    """What an agent's own API token gives it: the JSON of a page of the API, asked as that member."""
    token = h.issue_token(h.member("lena"), who) if h.member(who)["kind"] == "agent" else None
    headers = {"authorization": f"Bearer {token}"} if token else {"cookie": f"nova_as={who}"}
    code, _, got = App(h, dev=True).handle("POST" if body is not None else "GET", path, headers,
                                           json.dumps(body).encode() if body is not None else b"")
    assert code == 200, (code, got[:300])
    return json.loads(got)


def test_an_agent_is_told_nothing_of_another_step_s_answer_or_automation_by_the_item_the_run_or_the_track(house):
    """The first agent's answer is in its ``item.completed`` event, on the item and in the parameters of the automation that acts on
    it; the second agent, whose step does not list it, finds it in none of them. A person's view is whole."""
    h, item = house, reviewed(house)
    run = h.db.items.get(item)["run_id"]
    h.db.items.update({"_id": item}, {"$set": {"sources_seen": {"since": "an earlier visit", "step": "review", "calls": 1, "warmed": True,
                                                               "docs": [{"doc": "d", "ref": "r", "key": "", "number": "", "title": SECRET}]}}})
    ran = h.db.events.find_one({"run_id": run, "action": "action.ran", "subject": "step:say"})
    assert SECRET in json.dumps(ran["data"]["params"]) and SECRET in json.dumps(h.db.items.get(item)["output"])
    given = [over_http(h, SECOND, f"/api/items/{item}/claim", {}), over_http(h, SECOND, f"/api/items/{item}/context"),
             over_http(h, SECOND, "/api/inbox"), over_http(h, SECOND, "/api/queue"),
             over_http(h, SECOND, f"/api/runs/{run}"), over_http(h, SECOND, "/api/runs"),
             over_http(h, SECOND, f"/api/events?run={run}"), over_http(h, SECOND, "/api/events?limit=2000")]
    for got in given:
        assert SECRET not in json.dumps(got), json.dumps(got)[:2000]
    row, track = given[1]["item"], given[6]["events"]
    assert row["output"] is None and "sources_seen" not in row and [e["step"] for e in row["history"]] == ["find"]
    # the events are there, each saying only that a step that is not its own went on; its own are whole
    assert not [e for e in track if e["action"] in ("item.completed", "action.ran") and "output" in e["data"]]
    assert any("work that is another's" in str(e["data"].get("hidden")) for e in track if e["action"] == "action.ran")
    assert any(e["action"] == "item.claimed" and e["data"].get("step") == "find" for e in track)
    assert set(given[4]["steps"]) == {"find"}
    whole = json.dumps([over_http(h, "lena", f"/api/runs/{run}"), over_http(h, "lena", "/api/queue")])
    assert whole.count(SECRET) >= 3 and "work that is another's" not in whole     # a person's view is as it was


def test_an_agent_sees_its_own_steps_and_those_its_step_lists_whole_in_context_and_none_an_automation_does(house):
    h, item = house, reviewed(house)
    wf = h.workflow(FLOW)[0]
    seen = lambda who: {s.id for s in wf.steps if Viewer(h, h.member(who)).step_visible(wf, s.id)[0]}  # noqa: E731
    assert seen(SECOND) == {"find"}
    assert seen(FIRST) == {"review", "redo", "find"}                   # its own two, and the one its second lists
    assert {"review", "find", "redo", "look", "say"} <= seen("lena")
    view = Viewer(h, h.member(FIRST))
    assert not view.full(wf) and Viewer(h, h.member("lena")).full(wf)
    run = h.db.items.get(item)["run_id"]
    # its own answer is still its own to read, on the item it is no longer working on too
    assert SECRET in json.dumps(over_http(h, FIRST, f"/api/events?run={run}")) and SECRET in json.dumps(over_http(h, FIRST, "/api/queue"))


def test_a_context_entry_that_names_one_field_of_a_step_discloses_nothing_more_of_the_step(house):
    h, item = house, reviewed(house)
    wf = h.workflow(FLOW)[0]
    step = wf.step("find")
    kept = list(step.context)
    try:
        step.context[:] = [*kept, "review.summary"]
        assert not Viewer(h, h.member(SECOND)).step_visible(wf, "review")[0]
        step.context[:] = [*kept, "review"]
        assert Viewer(h, h.member(SECOND)).step_visible(wf, "review")[0]
    finally:
        step.context[:] = kept


def test_a_draft_a_send_back_or_a_note_another_agent_left_on_the_item_is_not_handed_on(house):
    h, item = house, reviewed(house)
    row = {**h.engine.item(item), "agent_draft": {"by": FIRST, "step": "review", "answer": {"summary": SECRET}},
           "asked_again": {"step": "review", "by": "Lena Ross", "note": SECRET, "agent_note": SECRET}, "note": f"Note from First agent: {SECRET}"}
    got = h.engine.item_given(h.member(SECOND), row)
    assert SECRET not in json.dumps(got, default=str) and got["title"] == row["title"]
    assert h.engine.item_given(h.member("lena"), row) is row
    own = h.engine.item_given(h.member(FIRST), row)                    # the first agent reads what it left
    assert own["agent_draft"] == row["agent_draft"] and own["output"] == row["output"]


def test_the_note_another_agent_left_is_on_no_page_of_the_web_for_the_next_agent_and_on_a_person_s_as_it_was(house, monkeypatch):
    """The work pages read the item themselves: the inbox, the board, the item's own page and the record's show the Note on it."""
    h, item = house, reviewed(house)
    said = "zinc-harbour-2291"                                             # not in the record itself, which this agent may read
    h.db.items.set(item, {"note": f"Note from First agent: {said}"})
    ref = h.db.runs.get(h.db.items.get(item)["run_id"])["record"]
    monkeypatch.setattr(App, "_item_home", lambda self, *a, **kw: None)   # the item's own page, as for one who may not open the record
    app, token = App(h, dev=True), h.issue_token(h.member("lena"), SECOND)

    def pages(headers):
        out = {}
        for path in ("/", "/board", f"/items/{item}", f"/records/{ref}"):
            code, _, got = app.handle("GET", path, headers, b"")
            assert code == 200, (path, code)
            out[path] = said in (got if isinstance(got, str) else got.decode())
        return out
    agent = {"authorization": f"Bearer {token}"}
    assert not any(pages(agent).values()), pages(agent)                 # while it waits for the agent
    h.engine.claim(h.member(SECOND), item)
    assert not any(pages(agent).values()), pages(agent)                 # and while the agent holds it
    told = pages({"cookie": "nova_as=lena"})
    assert told["/board"] and told[f"/items/{item}"] and told[f"/records/{ref}"]


def test_what_is_kept_from_an_agent_is_worked_out_for_no_person_s_list(house, monkeypatch):
    h, item = house, reviewed(house)
    h.db.items.set(item, {"note": f"Note from First agent: {SECRET}"})
    asked = []
    real = h.engine._note_given
    monkeypatch.setattr(App, "_item_home", lambda self, *a, **kw: None)
    monkeypatch.setattr(h.engine, "_note_given", lambda member, *a: asked.append(member["id"]) or real(member, *a))
    for page in ("/", "/board", f"/items/{item}"):
        assert App(h, dev=True).handle("GET", page, {"cookie": "nova_as=lena"}, b"")[0] == 200
    assert asked == []
    h.engine.inbox(h.member(SECOND))
    assert set(asked) == {SECOND}
