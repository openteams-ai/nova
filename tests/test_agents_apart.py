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
        "field": [{"name": "title", "type": "string", "required": True}, {"name": "stage", "type": "choice",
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
        "members": [{"id": "lena", "name": "Lena Ross", "groups": ["lead"]}, bot(FIRST, "First agent", "reviewer"),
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
                  {"id": "again", "label": "Again", "tone": "active", "work": work("redo", "Review it again", "review", scratch=True)},
                  {"id": "check", "label": "To check", "tone": "attention", "work": [{
                      "id": "look", "title": "Look at it", "kind": "task", "persons_only": True, "context": ["review", "find"],
                      "fields": [{"name": "ok", "type": "text", "required": False}]}]},
                  {"id": "done", "label": "Done", "tone": "done"}],
        "edge": [{"id": "reviewed", "from": "reviewing", "to": "looking-up"}, {"id": "found", "from": "looking-up", "to": "again"},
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
    full = pad_call(h, SECOND, item, "scratch_write", section="Mast", text="four")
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
