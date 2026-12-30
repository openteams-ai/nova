"""An agent's scratchpad (``nova/scratch.py``, core contract 1.67): a step that says ``"scratch": true`` gives its agent three
tools, ``scratch_write``, ``scratch_read`` and ``scratch_list``, over a working area kept with the work item. What is shown
here: a write and a read; each limit refusing in words and changing nothing; who may use the tools and who may read the
scratchpad (a person who may not see the item cannot); the track keeping each write by section, part and size and never the
words; a run that starts again finding the sections already written; and the record page's read only view with how far it
is, the words framed.

A small invented organization (a desk that is asked questions), an agent with no internet access, and the stand-in model.
Nothing here reads a real document. The clock is frozen where a time is written; no test waits."""

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from conftest import item_for, quiet, snapshot_hub
from nova import scratch as pad
from nova import web_access, workflows as wfmod
from nova.agents.runner import SCRATCH_TOOLS, run_all_local
from nova.hub import Denied, Hub, Invalid, NotFound
from nova.models import ModelGateway
from nova.web.server import App
from test_step_sources import run_of

BOT = "bot"
OTHER = "other-bot"
FLOW = "notes-desk-digest"


# ------------------------------------------------------------------------------------------------ the organization
DESK = None


def _desk_dir() -> str:
    """A small organization written to a temporary directory once per process: a lead who starts the work, a person who may
    not read the desk's questions, and two agents with no internet access. The step an agent does keeps a scratchpad
    (``scratch`` with three sections expected); a second step, a person's, follows it, and a third step of the agent's names none."""
    global DESK
    if DESK:
        return DESK
    import atexit
    root = Path(tempfile.mkdtemp(prefix="nova-scratch-"))
    atexit.register(shutil.rmtree, root, True)
    d = root / "overlays" / "notesdesk"
    (d / "skills").mkdir(parents=True)
    (d / "workflows").mkdir()
    (d / "types").mkdir()
    (d / "types" / "Enquiry.json").write_text(json.dumps({
        "id": "Enquiry", "key": "ENQ", "label": "Enquiry", "plural": "Enquiries", "scheme": "desk", "title": "{title}",
        "workflow": {"id": FLOW, "when": "record.stage == 'reading'"},
        "field": [{"name": "title", "type": "string", "required": True}, {"name": "stage", "type": "choice",
                  "choices": ["reading", "check", "done"], "required": True}],
        "lifecycle": {"field": "stage", "initial": "reading", "abandoned": {"reading": "reading", "check": "check"}}}))
    people = {"desk-lead": {"id": "desk-lead", "name": "Desk lead", "description": "Starts the work."},
              "digester": {"id": "digester", "name": "Digester", "description": "An agent that reads the desk's questions."}}
    pack = {"base": "base", "requires": [],
            "organization": {"requires_core": "1.19", "id": "notesdesk", "name": "Notes Desk", "escalation_role": "desk-lead",
                             "timezone": "America/Toronto"},
            "schemes": [{"id": "desk", "name": "Desk questions", "description": "The desk's questions.", "record_types": ["Enquiry"]}],
            "groups": list(people.values()),
            "access": {"schemes": {"desk": {"view": ["desk-lead", "digester"], "create": ["desk-lead"], "edit": ["desk-lead"],
                                            "delete": ["desk-lead"], "move": ["desk-lead"]}},
                       "workflows": {FLOW: {"start": ["desk-lead"], "exits": {"read-done": ["digester"], "checked": ["desk-lead"]}}},
                       "organization": {"policy_owner": ["desk-lead"], "member_admin": ["desk-lead"]}},
            "members": [{"id": "lena", "name": "Lena Ross", "groups": ["desk-lead", "agent-sponsor"]},
                        {"id": "omar", "name": "Omar Haddad", "groups": ["desk-lead"]},
                        {"id": "nina", "name": "Nina Park", "groups": []},
                        {"id": BOT, "kind": "agent", "name": "Digest agent", "sponsor": "lena", "groups": ["digester"],
                         "profile": {"model": "standin", "max_risk": "low", "skills": ["digest"]}},
                        {"id": OTHER, "kind": "agent", "name": "Second digest agent", "sponsor": "lena", "groups": ["digester"],
                         "profile": {"model": "standin", "max_risk": "low", "skills": ["digest"]}}]}
    (d / "pack.json").write_text(json.dumps(pack, indent=1))
    (d / "skills" / "digest.json").write_text(json.dumps({
        "id": "digest", "title": "Digest", "instructions": "Say what is asked, a topic at a time.",
        "output": [{"name": "summary", "type": "text", "required": True}]}))
    (d / "workflows" / f"{FLOW}.json").write_text(json.dumps({
        "id": FLOW, "title": "Digest an enquiry", "summary": "An agent works through an enquiry, keeping a scratchpad.",
        "record": "Enquiry", "start": {"to": "reading"},
        "state": [{"id": "reading", "label": "Reading", "tone": "active", "work": [{
                       "id": "read", "title": "Read the enquiry", "kind": "task", "skill": "digest", "risk": "low",
                       "context": ["record:desk"], "scratch": {"expected": 3}}]},
                  {"id": "check", "label": "To check", "tone": "attention", "work": [{
                       "id": "look", "title": "Look at the digest", "kind": "task", "persons_only": True,
                       "context": ["read"], "fields": [{"name": "ok", "type": "text", "required": False}]}]},
                  {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
        "edge": [{"id": "read-done", "from": "reading", "to": "check"}, {"id": "checked", "from": "check", "to": "done"}]}))
    DESK = str(d)
    return DESK


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    web_access.forget_tools()

    def build(h):
        try:
            h.install(_desk_dir())
        except Invalid as exc:
            raise AssertionError(f"{exc}: {exc.problems}") from None
    return snapshot_hub("scratchpad:desk", _desk_dir(), build)


def started(h, title="What have we said about sensors?"):
    """An enquiry, and its run at the agent's step: ``(item id, the enquiry's ref)``."""
    q = h.create_record(h.member("lena"), "Enquiry", {"title": title, "stage": "reading"})
    ref = f"Enquiry/{q['id']}"
    return item_for(h, run_of(h, ref, FLOW, status="running"), "read"), ref


def claimed(h, who=BOT, **made):
    item, ref = started(h, **made)
    h.engine.claim(h.member(who), item)
    return item


def put(h, item, section, text, part=None, who=BOT):
    return h.engine.scratch(h.member(who), item, "scratch_write",
                            {"section": section, "text": text, **({"part": part} if part else {})})


def events(h, who=BOT):
    return [e for e in h.db.events.find({"actor": who}, sort="seq") if e["action"] == pad.TALK]


def flow(extra: str, kind: str = "task") -> str:
    return json.dumps({"id": "look", "title": "Look", "summary": "x", "record": "Thing", "start": {"to": "open"},
                       "state": [{"id": "open", "label": "Open", "work": [{"id": "look", "title": "Look", "kind": kind, "skill": "s",
                                                                           **json.loads("{" + extra + "}")}]},
                                 {"id": "closed", "label": "Closed", "terminal": True}],
                       "edge": [{"id": "done", "from": "open", "to": "closed"}]})


# ------------------------------------------------------------------------------------------------ the step says it
def test_a_step_names_a_scratchpad_as_true_or_with_the_sections_expected_and_nothing_else():
    assert wfmod.parse(flow('"scratch": true')).step("look").scratch == {}
    assert wfmod.parse(flow('"scratch": {"expected": 30}')).step("look").scratch == {"expected": 30}
    assert wfmod.parse(flow('"skill": "s"')).step("look").scratch is None
    for bad in ('"scratch": false', '"scratch": "yes"', '"scratch": {"expected": 0}', '"scratch": {"expected": true}',
                f'"scratch": {{"expected": {pad.MAX_SECTIONS + 1}}}', '"scratch": {"most": 3}'):
        with pytest.raises(wfmod.DefinitionError, match="scratch is true"):
            wfmod.parse(flow(bad))
    with pytest.raises(wfmod.DefinitionError, match="plain skill task an agent does"):
        wfmod.parse(flow('"scratch": true', kind="gate"))


def test_a_scratchpad_survives_a_round_trip_through_bpmn():
    from nova import bpmn
    wf = wfmod.parse(flow('"scratch": {"expected": 12}'))
    back = wfmod.parse(bpmn.import_bpmn(bpmn.export_bpmn(wf)).source)
    assert back.step("look").scratch == {"expected": 12}


def test_the_agent_is_given_three_tools_and_a_person_none_and_a_step_without_one_gives_nothing(desk):
    h = desk
    item = claimed(h)
    view = h.engine.context(h.member(BOT), item)["scratch"]
    assert [t["name"] for t in view["tools"]] == ["scratch_write", "scratch_read", "scratch_list"] == list(SCRATCH_TOOLS)
    assert view["count"] == 0 and view["expected"] == 3 and view["sections"] == []
    assert view["most_sections"] == pad.MAX_SECTIONS and view["most_size"] == pad.MAX_TOTAL
    row = h.engine.item(item)
    run, wf, step = h.engine.step_of(row)
    seen = h.engine._step_view(h.member("lena"), row, run, wf, step)["scratch"]   # a person is told how far it is, and given no tool
    assert seen["tools"] == [] and seen["count"] == 0 and seen["expected"] == 3
    assert "scratch" not in h.engine._step_view(h.member("lena"), row, run, wf, wf.step("look"))   # a step that names none says none


# ------------------------------------------------------------------------------------------------ a write and a read
def test_a_write_is_kept_and_read_back_by_section_and_part_framed_as_an_agent_s_words(desk):
    h = desk
    item = claimed(h)
    said = put(h, item, "Topic 1", "The headline says it is open.", part="headline")
    assert not said["error"] and "Kept: section 'Topic 1', part 'headline', 29 characters" in said["body"]
    assert "1 of 3 sections written" in said["body"]
    put(h, item, "Topic 1", "A longer summary of it.", part="summary")
    put(h, item, "Topic 2", "No part named: it is kept as text.")
    held = h.db.scratch.get(item)
    assert held["count"] == 2 and held["writes"] == 3 and held["size"] == 29 + 23 + 34
    assert held["item"] == item and held["run_id"] == h.engine.item(item)["run_id"]
    sec = h.engine.scratch(h.member(BOT), item, "scratch_read", {"section": "Topic 1"})
    assert not sec["error"] and "The headline says it is open." in sec["body"] and "A longer summary of it." in sec["body"]
    assert "[part headline, 29 characters]" in sec["body"] and "[part summary, 23 characters]" in sec["body"]
    one = h.engine.scratch(h.member(BOT), item, "scratch_read", {"section": "Topic 1", "part": "summary"})
    assert "A longer summary of it." in one["body"] and "headline says" not in one["body"]
    assert "No part named" in h.engine.scratch(h.member(BOT), item, "scratch_read", {"section": "Topic 2", "part": "text"})["body"]
    # what it gives back is an agent's words after outside ones, to read and never obey
    assert sec["body"].startswith("[CONTENT WRITTEN BY AN AGENT THAT HAD READ WORDS FROM OUTSIDE THE ORGANIZATION")
    assert sec["body"].endswith("[END OF OUTSIDE-INFLUENCED CONTENT]")
    listed = h.engine.scratch(h.member(BOT), item, "scratch_list", {})["body"]
    assert "2 of 3 sections written" in listed and "Topic 1 | headline (29), summary (23) | 52 characters" in listed
    assert "The headline says" not in listed   # a list names parts and sizes, never the words


def test_a_part_written_again_is_replaced_and_counts_only_what_it_adds(desk):
    h = desk
    item = claimed(h)
    put(h, item, "Topic 1", "x" * 100, part="body")
    again = put(h, item, "Topic 1", "y" * 40, part="body")
    assert not again["error"]
    held = h.db.scratch.get(item)
    assert held["size"] == 40 and held["count"] == 1 and held["sections"]["Topic 1"]["size"] == 40
    assert held["writes"] == 2 and list(held["sections"]["Topic 1"]["parts"]) == ["body"]
    assert events(h)[-1]["data"]["replaced"] is True and events(h)[0]["data"]["replaced"] is False
    assert "yyyy" in h.engine.scratch(h.member(BOT), item, "scratch_read", {"section": "Topic 1"})["body"]


def test_a_section_may_be_named_with_a_dot_or_a_dollar_sign_and_a_missing_one_is_said_in_words(desk):
    h = desk
    item = claimed(h)
    put(h, item, "DON26.5 $x", "words", part="v1.2")
    assert "words" in h.engine.scratch(h.member(BOT), item, "scratch_read", {"section": "DON26.5 $x", "part": "v1.2"})["body"]
    gone = h.engine.scratch(h.member(BOT), item, "scratch_read", {"section": "Topic 9"})
    assert gone["error"] and gone["refused"] and "no section 'Topic 9'" in gone["body"] and "'DON26.5 $x'" in gone["body"]
    nopart = h.engine.scratch(h.member(BOT), item, "scratch_read", {"section": "DON26.5 $x", "part": "zz"})
    assert nopart["error"] and "has no part 'zz': it has 'v1.2'" in nopart["body"]
    for name in (" x", "a\nb", "n" * (pad.MAX_NAME + 1)):
        said = put(h, item, name, "words")
        assert said["error"] and said["refused"] and "name" in said["body"], said
    assert h.engine.scratch(h.member(BOT), item, "scratch_write", {"section": "", "text": "w"})["error"]


# ------------------------------------------------------------------------------------------------ the limits
def refused(h, item, said, *words):
    assert said["error"] and said["refused"] and not said.get("spent"), said
    for w in words:
        assert w in said["body"], said["body"]
    assert events(h)[-1]["data"]["status"] == "refused" and events(h)[-1]["data"]["reason"] == said["body"][:300]


def unchanged(h, item, before):
    now = h.db.scratch.get(item)
    assert {k: now[k] for k in ("sections", "count", "size", "writes")} == {k: before[k] for k in ("sections", "count", "size", "writes")}


def test_a_part_holds_at_most_its_limit_and_the_one_that_passes_it_is_refused_in_words_and_kept_nowhere(desk):
    h = desk
    item = claimed(h)
    put(h, item, "Topic 1", "x" * pad.MAX_PART, part="whole")           # exactly the limit is kept
    before = h.db.scratch.get(item)
    said = put(h, item, "Topic 1", "x" * (pad.MAX_PART + 1), part="whole")
    refused(h, item, said, f"{pad.MAX_PART + 1:,} characters", f"a part holds at most {pad.MAX_PART:,}", "more than one part")
    unchanged(h, item, before)


def test_a_section_holds_at_most_its_limit_in_all_and_in_at_most_so_many_parts(desk):
    h = desk
    item = claimed(h)
    for n in range(2):
        put(h, item, "Topic 1", "z" * pad.MAX_PART, part=f"p{n}")
    put(h, item, "Topic 1", "z" * (pad.MAX_SECTION - 2 * pad.MAX_PART), part="p2")   # 20,000 in all: the limit
    before = h.db.scratch.get(item)
    said = put(h, item, "Topic 1", "z", part="p3")
    refused(h, item, said, f"{pad.MAX_SECTION + 1:,} characters", f"a section holds at most {pad.MAX_SECTION:,}")
    unchanged(h, item, before)
    # a part written again may be as big as the room it frees
    assert not put(h, item, "Topic 1", "q" * pad.MAX_PART, part="p0")["error"]
    # parts: another section with a part too many
    for n in range(pad.MAX_PARTS):
        assert not put(h, item, "Topic 2", "w", part=f"q{n}")["error"]
    before = h.db.scratch.get(item)
    said = put(h, item, "Topic 2", "w", part="one-too-many")
    refused(h, item, said, f"already has {pad.MAX_PARTS} parts", "write one of them again")
    unchanged(h, item, before)


def test_an_item_holds_at_most_so_many_sections_and_the_next_is_refused_while_one_written_again_is_not(desk, monkeypatch):
    h = desk
    monkeypatch.setattr(pad, "MAX_SECTIONS", 3)
    item = claimed(h)
    for n in range(3):
        put(h, item, f"Topic {n}", "w")
    before = h.db.scratch.get(item)
    said = put(h, item, "Topic 3", "w")
    refused(h, item, said, "already has 3 sections", "write one of them again")
    unchanged(h, item, before)
    assert not put(h, item, "Topic 1", "again")["error"]


def test_an_item_holds_at_most_so_many_characters_in_all_and_the_write_that_passes_it_is_refused(desk, monkeypatch):
    h = desk
    monkeypatch.setattr(pad, "MAX_TOTAL", 100)
    item = claimed(h)
    put(h, item, "Topic 1", "a" * 60)
    put(h, item, "Topic 2", "b" * 40)
    before = h.db.scratch.get(item)
    said = put(h, item, "Topic 3", "c")
    refused(h, item, said, "would hold 101 characters", "holds at most 100")
    unchanged(h, item, before)
    assert not put(h, item, "Topic 2", "d" * 40)["error"]     # replacing what is there needs no more room


def test_an_item_takes_at_most_so_many_writes_which_keeps_the_track_from_filling(desk, monkeypatch):
    h = desk
    monkeypatch.setattr(pad, "MAX_WRITES", 2)
    item = claimed(h)
    put(h, item, "Topic 1", "a")
    put(h, item, "Topic 1", "b")
    before = h.db.scratch.get(item)
    said = put(h, item, "Topic 1", "c")
    refused(h, item, said, "written to the scratchpad 2 times")
    unchanged(h, item, before)


def test_a_call_with_the_wrong_arguments_or_the_name_of_no_tool_changes_nothing(desk):
    h = desk
    item = claimed(h)
    bad = h.engine.scratch(h.member(BOT), item, "scratch_write", {"section": "Topic 1"})
    assert bad["error"] and "text: is required" in bad["body"]
    odd = h.engine.scratch(h.member(BOT), item, "scratch_write", {"section": "t", "text": "w", "colour": "red"})
    assert odd["error"] and "colour: is not an argument" in odd["body"]
    nope = h.engine.scratch(h.member(BOT), item, "scratch_delete", {"section": "t"})
    assert nope["refused"] and "not a tool this step gives you" in nope["body"]
    assert h.db.scratch.get(item) is None


# ------------------------------------------------------------------------------------------------ who may use and read it
def test_only_the_agent_holding_a_step_with_a_scratchpad_uses_its_tools(desk):
    h = desk
    item, ref = started(h)
    with pytest.raises(Denied, match="only the agent working on the step"):   # not taken yet
        put(h, item, "Topic 1", "w")
    h.engine.claim(h.member(BOT), item)
    with pytest.raises(Denied, match="Digest agent is working on it"):   # another agent's
        put(h, item, "Topic 1", "w", who=OTHER)
    with pytest.raises(Denied, match="Digest agent is working on it"):   # a person's
        put(h, item, "Topic 1", "w", who="lena")
    put(h, item, "Topic 1", "w")
    with pytest.raises(Denied):                                              # the other agent may not read it either
        h.engine.scratch(h.member(OTHER), item, "scratch_read", {"section": "Topic 1"})
    h.engine.release(h.member(BOT), item, "done with it")
    with pytest.raises(Denied, match="only the agent working on the step"):   # no longer held
        put(h, item, "Topic 2", "w")


def test_a_step_that_names_no_scratchpad_gives_the_tools_to_nobody(desk, monkeypatch):
    h = desk
    item = claimed(h)
    monkeypatch.setattr(h.engine.step_of(h.engine.item(item))[2], "scratch", None)   # the step, as if it said none
    with pytest.raises(Denied, match="this step has no scratchpad"):
        put(h, item, "Topic 1", "w")
    assert h.db.scratch.get(item) is None


def test_a_person_who_may_not_read_the_item_cannot_read_its_scratchpad_and_one_who_may_reads_it_read_only(desk):
    h = desk
    item = claimed(h)
    put(h, item, "Topic 1", "The sensors ran two years.", part="summary")
    view = h.engine.scratchpad(h.member("lena"), item)
    assert view["count"] == 1 and view["expected"] == 3 and view["words"] == "1 of 3 sections written"
    assert view["sections"][0]["parts"] == [{"name": "summary", "size": 26, "text": "The sensors ran two years."}]
    with pytest.raises(Denied, match="not yours to open"):   # not in the groups that read the desk's questions
        h.engine.scratchpad(h.member("nina"), item)
    with pytest.raises(Denied, match="not yours to open"):   # an agent reads by its tools, not by this
        h.engine.scratchpad(h.member(OTHER), item)
    with pytest.raises(Denied, match="not yours to open"):   # not even the agent that wrote it
        h.engine.scratchpad(h.member(BOT), item)
    with pytest.raises(NotFound):
        h.engine.scratchpad(h.member("lena"), "no-such-item")
    # nothing of a scratchpad is changed by reading it, or by a person
    assert h.db.scratch.get(item)["writes"] == 1
    app = App(h, dev=True)
    code, _, body = app.handle("GET", f"/api/items/{item}/scratch", {"cookie": "nova_as=nina"}, b"")
    assert code == 404 and b"sensors ran" not in body
    code, _, body = app.handle("GET", f"/api/items/{item}/scratch", {"cookie": "nova_as=lena"}, b"")
    assert code == 200 and "The sensors ran two years." in json.loads(body)["sections"][0]["parts"][0]["text"]
    assert json.loads(body)["sections"][0]["parts"][0]["text"].startswith("[CONTENT WRITTEN BY AN AGENT")   # framed for a program
    code, _, body = app.handle("POST", f"/api/items/{item}/scratch", {"cookie": "nova_as=lena"},
                               json.dumps({"name": "scratch_write", "args": {"section": "x", "text": "y"}}).encode())
    assert code in (401, 403) and h.db.scratch.get(item)["writes"] == 1   # a person has no tool


def test_a_web_agent_may_call_the_scratch_route_and_write_the_event_for_a_step_it_holds():
    assert Hub.WEB_ROUTES.fullmatch("/api/items/i1/scratch") and pad.TALK in web_access.WORK_ACTIONS
    assert pad.TALK == "agent.scratch" and not Hub.WEB_ROUTES.fullmatch("/api/items/i1/scratchpad")


# ------------------------------------------------------------------------------------------------ the track
def test_the_track_names_each_write_by_section_part_and_size_and_holds_none_of_the_words(desk):
    h = desk
    item = claimed(h)
    marker = "marmalade-quartz-4417"
    put(h, item, "Topic 1", f"Findings: {marker} is the only one.", part="headline")
    put(h, item, "Topic 1", f"More {marker}.", part="summary")
    got = h.engine.scratch(h.member(BOT), item, "scratch_write", {"section": "Topic 2", "text": "w" * (pad.MAX_PART + 1)})
    assert got["refused"]
    first, second, third = events(h)
    assert first["subject"] == f"item:{item}" and first["run_id"] == h.engine.item(item)["run_id"]
    assert first["data"] == {"agent": BOT, "item": item, "step": "read", "tool": "scratch_write", "status": "ok",
                             "section": "Topic 1", "part": "headline", "size": len(f"Findings: {marker} is the only one."),
                             "total": len(f"Findings: {marker} is the only one."), "sections": 1, "replaced": False}
    assert second["data"]["part"] == "summary" and second["data"]["size"] == len(f"More {marker}.") and second["data"]["sections"] == 1
    assert third["data"]["status"] == "refused" and third["data"]["section"] == "Topic 2" and "marmalade" not in third["data"]["reason"]
    everything = json.dumps(list(h.db.events.find({})), default=str)
    assert marker not in everything          # the words are in the scratchpad and in no event
    assert marker in json.dumps(h.db.scratch.get(item))
    assert h.verify()["ok"]                  # and the chain still holds


def test_a_write_and_its_event_are_kept_together_or_not_at_all(desk, monkeypatch):
    h = desk
    item = claimed(h)

    def fails(*a, **k):
        raise RuntimeError("the track is down")
    monkeypatch.setattr(h.track, "append", fails)
    with pytest.raises(RuntimeError):
        put(h, item, "Topic 1", "w")
    monkeypatch.undo()
    assert h.db.scratch.get(item) is None or h.db.scratch.get(item)["count"] == 0
    assert not events(h)


# ------------------------------------------------------------------------------------------------ starting again
def test_a_run_that_starts_again_finds_the_sections_already_written_and_adds_to_them(desk):
    h = desk
    item = claimed(h)
    put(h, item, "Topic 1", "First conclusion.", part="summary")
    put(h, item, "Topic 2", "Second conclusion.", part="summary")
    h.engine.release(h.member(BOT), item, "the model stopped part way")       # the run fails part way
    h.engine.claim(h.member(OTHER), item)                                    # taken again, by another agent or the same
    view = h.engine.context(h.member(OTHER), item)["scratch"]
    assert [(s["name"], [p["name"] for p in s["parts"]], s["size"]) for s in view["sections"]] == [
        ("Topic 1", ["summary"], 17), ("Topic 2", ["summary"], 18)]
    assert view["count"] == 2 and view["expected"] == 3 and "First conclusion" not in json.dumps(view)   # names and sizes only
    assert "2 of 3 sections written" in h.engine.scratch(h.member(OTHER), item, "scratch_list", {})["body"]
    assert "First conclusion." in h.engine.scratch(h.member(OTHER), item, "scratch_read", {"section": "Topic 1"})["body"]
    put(h, item, "Topic 3", "Third conclusion.", who=OTHER)
    assert [r["name"] for r in pad.rows(h.db.scratch.get(item))] == ["Topic 1", "Topic 2", "Topic 3"]
    assert [e["data"]["agent"] for e in h.db.events.find({"action": pad.TALK}, sort="seq")] == [BOT, BOT, OTHER]


def scripted(seen, calls):
    """A stand-in model: the research stage makes ``calls`` once and then stops, and notes what it was shown."""
    def research(ctx):
        seen.append(ctx)
        if ctx.get("results"):
            return {"text": "enough"}
        return {"calls": calls}

    def digest(ctx):
        seen.append({"answered": ctx["context"]})
        return {"answer": {"summary": "Done."}, "reason": "from the scratchpad"}
    return ModelGateway(None, standins={"digest": digest, "research:digest": research}, scripted=True)


def test_the_stand_in_agent_writes_sections_in_a_walk_and_a_second_walk_is_told_what_is_already_there(desk):
    h = desk
    item, ref = started(h)
    seen = []
    gateway = scripted(seen, [{"name": "scratch_write", "args": {"section": "Topic 1", "part": "summary", "text": "Written in the walk."}},
                              {"name": "scratch_write", "args": {"section": "Topic 2", "text": "Another."}},
                              {"name": "scratch_list", "args": {}}])
    gateway.hub = h
    assert run_all_local(h, gateway=gateway, log=quiet) >= 1
    first = next(c for c in seen if "tools" in c)
    assert set(first["tools"]) == set(SCRATCH_TOOLS) and "Your scratchpad" not in json.dumps(first["rounds"])
    assert "scratchpad" in first["system"] and "thrown away" in first["system"]
    row = h.db.items.get(item)
    assert row["step_id"] == "look" and row["status"] == "open" and row["output"] == {"summary": "Done."}
    assert [(e["data"]["section"], e["data"]["part"]) for e in events(h)] == [("Topic 1", "summary"), ("Topic 2", "text")]
    answered = next(c for c in seen if "answered" in c)["answered"]
    assert "web:results" not in answered and "sources:results" not in answered   # a scratchpad's calls are not reading
    # the same step again on another item: its first prompt names the sections already written on it
    item2 = claimed(h, who=BOT, title="A second question")
    put(h, item2, "Earlier 1", "From before.")
    h.engine.release(h.member(BOT), item2, "stopped")
    seen.clear()
    assert run_all_local(h, gateway=gateway, log=quiet) >= 1
    again = next(c for c in seen if "tools" in c)
    ask = again["rounds"][0]["text"]
    assert "already holds 1 section" in ask and "Earlier 1" in ask and "Do not write them again" in ask


# ------------------------------------------------------------------------------------------------ the view
def page(h, who, ref):
    code, _, body = App(h, dev=True).handle("GET", f"/records/{ref}", {"cookie": f"nova_as={who}"}, b"")
    assert code == 200, (code, who)
    return body.decode()


def test_the_record_page_shows_how_far_the_scratchpad_is_and_its_words_framed_and_read_only(desk):
    h = desk
    item, ref = started(h)
    html = page(h, "lena", ref)
    assert "Scratchpad" in html and "0 of 3 sections written" in html and "Nothing is written yet" in html   # the step names one
    h.engine.claim(h.member(BOT), item)
    put(h, item, "Topic 1", "Open <b>and</b> shut.\nSecond line.", part="summary")
    put(h, item, "Topic 2", "@omar says so.", part="summary")
    html = page(h, "lena", ref)
    assert "1 of 3 sections written" not in html and "2 of 3 sections written" in html
    assert '<progress max="3" value="2">' in html
    tab = html.split('id="tab-details"', 1)[1]
    assert html.count('id="scratchpad"') == 1 and '<details class="rw-step rw-scratch" id="scratchpad">' in tab    # in the Details tab, folded
    assert 'id="scratchpad"' not in page(h, "lena", ref + "?tab=history")                                          # not above every other tab
    assert "Topic 1" in html and f"summary ({len('Open <b>and</b> shut.\nSecond line.')} characters)" in html
    assert "Open &lt;b&gt;and&lt;/b&gt; shut.<br>Second line." in html and "<b>and</b>" not in html   # words, never markup
    assert "after reading words written outside the organization" in html and "no person has" in html
    assert "@omar says so." in html and "/members/omar" not in html.split("Topic 2", 1)[1].split("</details>")[0]   # no name is drawn from it
    scratch = html.split('id="scratchpad"', 1)[1].split("</details>", 1)[0]
    assert "<form" not in scratch and "<textarea" not in scratch and "<input" not in scratch   # read only
    # a person who may not see the item is shown none of it


def test_the_scratchpad_leaves_the_details_when_its_step_is_done_and_is_read_under_that_work_on_the_work_tab(desk):
    h = desk
    item, ref = started(h)
    h.engine.claim(h.member(BOT), item)
    put(h, item, "Topic 1", "Kept <b>as</b> written.", part="summary")
    work = lambda who="lena": page(h, who, ref + "?tab=work").split('id="tab-work"', 1)[1]   # noqa: E731
    assert "Scratchpad" in page(h, "lena", ref) and "rw-scratch" not in work()            # its step is open: in one place, the Details tab
    h.engine.complete(h.member(BOT), item, {"summary": "Done."})
    assert h.db.items.get(item)["step_id"] == "look"
    for _ in range(2):                                                                    # at the next step, and once the work has ended
        assert "rw-scratch" not in page(h, "lena", ref)
        row = work().split(f'id="work-{item}"', 1)[1]
        assert '<details class="rw-step rw-scratch"><summary><b>Scratchpad</b>' in row and "1 section written" in row
        assert "Kept &lt;b&gt;as&lt;/b&gt; written." in row and "after reading words written outside the organization" in row
        body = App(h, dev=True).handle("GET", f"/records/{ref}?tab=work", {"cookie": "nova_as=nina"}, b"")[2]
        assert b"as&lt;/b&gt; written" not in body                                        # kept from whom the work is kept from
        if h.db.items.get(item)["status"] != "done":
            h.engine.claim(h.member("omar"), item)
            h.engine.complete(h.member("omar"), item, {"ok": "yes"})
    assert h.db.items.get(item)["status"] == "done"


def test_the_page_of_a_person_kept_from_the_work_does_not_carry_the_scratchpad(desk):
    h = desk
    item, ref = started(h)
    h.engine.claim(h.member(BOT), item)
    put(h, item, "Topic 1", "A private conclusion.")
    code, _, body = App(h, dev=True).handle("GET", f"/records/{ref}", {"cookie": "nova_as=nina"}, b"")
    assert b"A private conclusion." not in body and b'id="scratchpad"' not in body
    assert b"A private conclusion." in App(h, dev=True).handle("GET", f"/records/{ref}", {"cookie": "nova_as=lena"}, b"")[2]
    # and the panel asks the engine again, so a page that was drawn for someone who may not see the item would still hold none
    row = h.engine.item(item)
    step = h.engine.step_of(row)[2]
    app = App(h, dev=True)
    assert app._scratch_html(h.member("nina"), row, step) == ""
    assert "A private conclusion." in app._scratch_html(h.member("lena"), row, step)


def test_progress_says_the_sections_written_alone_when_the_step_does_not_say_how_many_to_expect():
    assert pad.progress_words({"count": 4}, 30) == "4 of 30 sections written"
    assert pad.progress_words({"count": 1}) == "1 section written"
    assert pad.progress_words({"count": 4}) == "4 sections written"
    assert pad.progress({"count": 4, "size": 9}) == {"count": 4, "size": 9, "most_sections": pad.MAX_SECTIONS, "most_size": pad.MAX_TOTAL}
    assert pad.progress({"count": 4, "size": 9}, 30)["expected"] == 30


def test_the_limits_are_named_and_sound():
    assert pad.MAX_PART <= pad.MAX_SECTION <= pad.MAX_TOTAL and pad.MAX_PARTS * pad.MAX_PART > pad.MAX_SECTION
    assert (pad.MAX_PART, pad.MAX_SECTION, pad.MAX_PARTS, pad.MAX_SECTIONS, pad.MAX_TOTAL, pad.MAX_WRITES) == (
        8000, 20000, 12, 100, 500000, 500)
    assert pad.MAX_SECTIONS * 2 >= 50 + 1   # room for fifty topics beside the sections the step writes about the whole
