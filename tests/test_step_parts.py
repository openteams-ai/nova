"""A step that works through a list in parts (``in_parts``, core contract 1.71): the agent takes the list a step reads one element at
a time, each in its own conversation with its own budgets, and keeps its conclusions in the step's scratchpad. What is shown here:
the workflow check refusing a bad ``in_parts``; each element given whole up to its own limit, a cut text marked; the notes an
element's section still lacks asked for again and then the element listed as not assessed; the budgets counted for each element
(prompts, scratchpad calls and the reading calls of the hub); elements past ``max``, with no key or with a key already used not
assessed; a run that starts again not working an element whose section is written; the last prompt reading every section; and the
track keeping numbers and a reason word, never a key or a word of the work.

A small invented organization (a desk that digests lists of questions), an agent and the stand-in model. The list is given by a
provider the test puts in the core's table. Nothing reads a real document; no test waits."""

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from conftest import item_for, quiet, snapshot_hub
from nova import engine as engmod
from nova import scratch as pad
from nova import sources as srcs
from nova import web_access, workflows as wfmod
from nova.agents.runner import RESULT_LEFT_OUT, fit_conversation, run_all_local
from nova.hub import Denied, Invalid
from nova.models import ModelError, ModelGateway, Silent

BOT = "bot"
FLOW = "parts-desk-digest"
NOTES = ["asks", "fit", "gaps"]
ITEMS: list = []        # what the test's provider gives the step to work through


def _items(engine, run, step, member):
    return {"items": [dict(i) for i in ITEMS], "count": len(ITEMS)}


DESK = None


def _desk_dir() -> str:
    """A small organization written once per process: a lead who starts the work and an agent; a step the agent does with
    ``in_parts`` over the provider's items, reading the organization's enquiries."""
    global DESK
    if DESK:
        return DESK
    import atexit
    root = Path(tempfile.mkdtemp(prefix="nova-parts-"))
    atexit.register(shutil.rmtree, root, True)
    d = root / "overlays" / "partsdesk"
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
            "organization": {"requires_core": "1.19", "id": "partsdesk", "name": "Parts Desk", "escalation_role": "desk-lead",
                             "timezone": "America/Toronto"},
            "schemes": [{"id": "desk", "name": "Desk questions", "description": "The desk's questions.", "record_types": ["Enquiry"]}],
            "groups": list(people.values()),
            "access": {"schemes": {"desk": {"view": ["desk-lead", "digester"], "create": ["desk-lead"], "edit": ["desk-lead"],
                                            "delete": ["desk-lead"], "move": ["desk-lead"]}},
                       "workflows": {FLOW: {"start": ["desk-lead"], "exits": {"read-done": ["digester"], "checked": ["desk-lead"]}}},
                       "organization": {"policy_owner": ["desk-lead"], "member_admin": ["desk-lead"]}},
            "members": [{"id": "lena", "name": "Lena Ross", "groups": ["desk-lead", "agent-sponsor"]},
                        {"id": "nina", "name": "Nina Park", "groups": []},
                        {"id": BOT, "kind": "agent", "name": "Digest agent", "sponsor": "lena", "groups": ["digester"],
                         "profile": {"model": "standin", "max_risk": "low", "skills": ["digest"]}}]}
    (d / "pack.json").write_text(json.dumps(pack, indent=1))
    (d / "skills" / "digest.json").write_text(json.dumps({
        "id": "digest", "title": "Digest", "instructions": "Say what is asked, an item at a time.",
        "output": [{"name": "summary", "type": "text", "required": True}]}))
    (d / "workflows" / f"{FLOW}.json").write_text(json.dumps({
        "id": FLOW, "title": "Digest a list", "summary": "An agent works through a list, an item at a time.",
        "record": "Enquiry", "start": {"to": "reading"},
        "state": [{"id": "reading", "label": "Reading", "tone": "active", "work": [{
                       "id": "read", "title": "Read the list", "kind": "task", "skill": "digest", "risk": "low",
                       "context": ["record:desk", "provider:desk-items"],
                       "sources": ["type:Enquiry"], "sources_for": "lena",
                       "in_parts": {"over": "provider:desk-items.items", "key": "name", "notes": NOTES,
                                    "calls": 3, "prompts": 3, "chars": 6000, "max": 50}}]},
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
    monkeypatch.setitem(engmod.CORE_PROVIDERS, "desk-items", _items)
    ITEMS.clear()

    def build(h):
        try:
            h.install(_desk_dir())
        except Invalid as exc:
            raise AssertionError(f"{exc}: {exc.problems}") from None
    return snapshot_hub("step-parts:desk", _desk_dir(), build)


def run_of(h, ref):
    rows = [r for r in h.engine.runs(record=ref, limit=50) if r["workflow_id"] == FLOW and r["status"] == "running"]
    assert rows, f"no run of {FLOW} about {ref}"
    return rows[0]


def started(h, title="A list to digest"):
    q = h.create_record(h.member("lena"), "Enquiry", {"title": title, "stage": "reading"})
    return item_for(h, run_of(h, f"Enquiry/{q['id']}"), "read")


def settings(h, item, **more):
    """The step's ``in_parts`` of the running work, changed for this test."""
    step = h.engine.step_of(h.db.items.get(item))[2]
    step.in_parts.update(more)
    return step.in_parts


def put(h, item, section, text, part):
    return h.engine.scratch(h.member(BOT), item, "scratch_write", {"section": section, "part": part, "text": text})


def events(h):
    return [e["data"] for e in h.db.events.find({"action": "agent.parts"}, sort="seq")]


def body(n: int, tag: str) -> str:
    """Invented words, ``n`` characters, each one ending in the tag, so a text is known by it."""
    return (f"{tag} " * (n // (len(tag) + 1) + 1))[:n]


class Model:
    """A stand-in for the agent: ``plan(part, ctx)`` gives the calls it makes at the start of each prompt of an element (a list of
    ``{name, args}``); it says it is done after their results. Notes what each conversation was shown, in order."""

    def __init__(self, plan, answer=None):
        self.plan, self.convos, self.final, self._answer = plan, [], [], answer
        self.gateway = ModelGateway(None, standins={"digest": self.digest, "research:digest": self.research}, scripted=True)

    def research(self, ctx):
        part = ctx["part"]
        self.convos.append({"part": part, "text": ctx["rounds"][0]["text"], "rounds": ctx["rounds"], "tools": ctx["tools"],
                            "system": ctx["system"]})
        if ctx["rounds"][-1]["role"] == "results":
            return {"text": "done"}
        return {"calls": self.plan(part, ctx)}

    def digest(self, ctx):
        self.final.append(ctx)
        return {"answer": {"summary": "Done."}, "reason": "from the sections"}

    def prompts_of(self, key):
        return [c for c in self.convos if c["part"]["key"] == key]

    def conversations(self, key):
        return sorted({c["part"]["prompt"] for c in self.prompts_of(key)})


def write_all(part, notes=NOTES, only=None):
    """The calls that write each of ``notes`` (``only``: the first of them) into the element's section."""
    return [{"name": "scratch_write", "args": {"section": part["key"], "part": n, "text": f"{n} of {part['key']}."}}
            for n in (notes[:only] if only else notes)]


def walk(h, model):
    gateway = model.gateway
    gateway.hub = h
    assert run_all_local(h, gateway=gateway, log=quiet) >= 1


# ------------------------------------------------------------------------------------------------ the step says it
def flow(extra: str, kind: str = "task") -> str:
    base = {"over": "provider:desk-items.items", "key": "name", "notes": ["a", "b"]}
    return json.dumps({"id": "look", "title": "Look", "summary": "x", "record": "Thing", "start": {"to": "open"},
                       "state": [{"id": "open", "label": "Open", "work": [{"id": "look", "title": "Look", "kind": kind, "skill": "s",
                                                                           "context": ["provider:desk-items", "input.list"],
                                                                           **json.loads("{" + extra + "}")}]},
                                 {"id": "closed", "label": "Closed", "terminal": True}],
                       "edge": [{"id": "done", "from": "open", "to": "closed"}]}) if base else ""


def parts(**more):
    return '"in_parts": ' + json.dumps({"over": "provider:desk-items.items", "key": "name", "notes": ["a", "b"], **more})


def test_a_step_names_in_parts_with_the_defaults_filled_in_and_it_turns_the_scratchpad_on():
    step = wfmod.parse(flow(parts())).step("look")
    assert step.in_parts == {"over": "provider:desk-items.items", "key": "name", "notes": ["a", "b"], "calls": 12, "prompts": 3,
                             "chars": 20000, "web_chars": web_access.MAX_TOTAL, "max": 50}
    assert step.scratch == {}
    assert wfmod.parse(flow(parts(settle="b"))).step("look").in_parts["settle"] == "b"
    plain = wfmod.parse(flow(parts(over="input.list", calls=5, prompts=1, chars=800, max=2) + ', "scratch": {"expected": 9}')).step("look")
    assert (plain.in_parts["calls"], plain.in_parts["max"], plain.scratch) == (5, 2, {"expected": 9})
    assert wfmod.parse(flow('"risk": "low"')).step("look").in_parts is None


@pytest.mark.parametrize("extra, says", [
    (parts(over="input.other"), "not one of the step's context entries"),
    (parts(over="provider:desk-items.items.more"), "not one of the step's context entries"),
    (parts(over=""), "names the context entry"),
    (parts(key=""), "names the field of each element"),
    (parts(notes=[]), "lists the parts"),
    (parts(notes=["a", "a"]), "names a part twice"),
    (parts(notes=["x" * 41]), "at most 40"),
    (parts(notes=[str(i) for i in range(13)]), "at most 12"),
    (parts(calls=0), "in_parts.calls is a whole number"),
    (parts(calls=101), "in_parts.calls is a whole number"),
    (parts(prompts=11), "in_parts.prompts is a whole number"),
    (parts(chars=100), "in_parts.chars is a whole number"),
    (parts(web_chars=999), "in_parts.web_chars is a whole number from 1000 to 200000"),
    (parts(web_chars=200001), "in_parts.web_chars is a whole number"),
    (parts(settle="c"), "in_parts.settle names one of its notes"),
    (parts(settle=["a"]), "in_parts.settle names one of its notes"),
    (parts(settle=""), "in_parts.settle names one of its notes"),
    (parts(max=101), "in_parts.max is a whole number"),
    (parts(max=True), "in_parts.max is a whole number"),
    (parts(max="3"), "in_parts.max is a whole number"),
    (parts() + ', "for_each": "{{input.list}}"', "one visit"),
    ('"in_parts": {"over": "input.list", "key": "n", "notes": ["a"], "more": 1}', "a table of over, key, notes"),
    ('"in_parts": "yes"', "a table of over, key, notes"),
])
def test_the_workflow_check_refuses_a_bad_in_parts_in_words(extra, says):
    with pytest.raises(wfmod.DefinitionError) as exc:
        wfmod.parse(flow(extra))
    assert says in " ".join(exc.value.problems)


def test_in_parts_is_for_a_plain_skill_task_an_agent_does_and_survives_a_round_trip_through_bpmn():
    with pytest.raises(wfmod.DefinitionError) as exc:
        wfmod.parse(flow(parts(), kind="gate"))
    assert "plain skill task" in " ".join(exc.value.problems)
    from nova import bpmn
    wf = wfmod.parse(flow(parts(calls=7)))
    back = wfmod.parse(bpmn.import_bpmn(bpmn.export_bpmn(wf)).source)
    assert back.step("look").in_parts == wf.step("look").in_parts and back.step("look").scratch == {}


# ------------------------------------------------------------------------------------------------ an element at a time
def test_each_element_is_given_whole_up_to_its_own_limit_with_a_cut_text_marked_and_in_a_conversation_of_its_own(desk):
    h = desk
    ITEMS[:] = [{"name": "alpha", "text": body(4500, "AAAA")}, {"name": "beta", "text": body(9000, "BBBB")},
                {"name": "gamma", "text": body(300, "CCCC")}]
    item = started(h)
    model = Model(lambda part, ctx: write_all(part))
    walk(h, model)
    first = {k: model.prompts_of(k)[0] for k in ("alpha", "beta", "gamma")}
    assert body(4500, "AAAA") in first["alpha"]["text"] and "(cut:" not in first["alpha"]["text"]      # whole: a share of a cap it is not
    assert body(300, "CCCC") in first["gamma"]["text"]
    beta = first["beta"]["text"]
    assert "(cut: the first" in beta and "of 9000 characters)" in beta and body(9000, "BBBB") not in beta   # the limit is its own, 6000
    assert len(beta) < 6000 + 4000                                                                            # the rest of the prompt is not the element
    for k, other in (("alpha", "BBBB"), ("alpha", "CCCC"), ("beta", "AAAA"), ("gamma", "AAAA")):               # a conversation for each
        assert other not in first[k]["text"] + first[k]["system"]
    assert "element to work on, 2 of 3" in beta and '"beta"' in first["beta"]["system"]
    assert set(first["alpha"]["tools"]) >= {"scratch_write", "scratch_read", "scratch_list", "sources_search", "sources_list"}
    assert all(f'"{n}"' in first["alpha"]["system"] for n in NOTES)
    assert [r["name"] for r in pad.rows(h.db.scratch.get(item))] == ["alpha", "beta", "gamma"]
    assert h.db.items.get(item)["output"] == {"summary": "Done."}


def test_a_missing_note_is_asked_for_again_and_an_element_still_missing_one_after_its_prompts_is_not_assessed(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}, {"name": "e2", "text": "two"}, {"name": "e3", "text": "three"}]
    item = started(h)

    def plan(part, ctx):
        if part["key"] == "e1":     # finishes on its second prompt
            return write_all(part, only=1) if part["prompt"] == 1 else write_all(part)[1:]
        if part["key"] == "e2":     # never writes more than the first note
            return write_all(part, only=1) if part["prompt"] == 1 else []
        return write_all(part)
    model = Model(plan)
    walk(h, model)
    assert model.conversations("e1") == [1, 2] and model.conversations("e3") == [1]
    assert model.conversations("e2") == [1, 2, 3]                       # the prompts, then no more
    second = min((c for c in model.prompts_of("e1") if c["part"]["prompt"] == 2), key=lambda c: len(c["rounds"]))
    again = second["rounds"][-1]["text"]                                # what the second prompt was told: only what was missing
    assert '"fit"' in again and '"gaps"' in again and '"asks"' not in again and "still lacks" in again
    final = model.final[0]["context"]
    (lost,) = final["parts:not_assessed"]
    assert lost["key"] == "e2" and "fit" in lost["why"] and "gaps" in lost["why"] and "3 prompt" in lost["why"]
    assert [s["section"] for s in final["parts:sections"]] == ["e1", "e2", "e3"]    # what e2 did write is kept and read
    ended = [e for e in events(h) if e["status"] != "start"]
    assert [(e["index"], e["status"], e["prompts"], e["missing"]) for e in ended] == [
        (1, "assessed", 2, 0), (2, "not_assessed", 3, 2), (3, "assessed", 1, 0)]
    assert ended[1]["why"] == "missing_notes"


def silent_after(what):
    """A model that, where it would say it is done, ends its turn with nothing at all (:class:`nova.models.Silent`), or with ``what``."""
    def research(self, ctx):
        self.convos.append({"part": ctx["part"], "text": ctx["rounds"][0]["text"], "rounds": ctx["rounds"], "tools": ctx["tools"], "system": ctx["system"]})
        calls = [] if ctx["rounds"][-1]["role"] == "results" else self.plan(ctx["part"], ctx)
        if not calls:
            raise what
        return {"calls": calls}
    return type("SilentModel", (Model,), {"research": research})


def test_a_model_that_ends_its_turn_with_nothing_after_its_notes_has_finished_the_element(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}, {"name": "e2", "text": "two"}, {"name": "e3", "text": "three"}]
    item = started(h)

    def plan(part, ctx):
        if part["key"] == "e2":     # stops after one note, and says nothing more however often it is asked for the others
            return write_all(part, only=1) if part["prompt"] == 1 else []
        return write_all(part)
    model = silent_after(Silent("the model gave no answer (stopped: stop)"))(plan)
    walk(h, model)
    row = h.db.items.get(item)
    assert row["step_id"] == "look" and row["output"]["summary"] == "Done."      # the work went on to its end, and no person had to ask again
    assert not h.db.events.find_one({"action": "item.escalated"})
    ended = [e for e in events(h) if e["status"] != "start"]
    assert [(e["index"], e["status"], e["prompts"], e["missing"]) for e in ended] == [
        (1, "assessed", 1, 0), (2, "not_assessed", 3, 2), (3, "assessed", 1, 0)]


@pytest.mark.parametrize("plan, what", [
    (lambda part, ctx: [], Silent("the model gave no answer (stopped: stop)")),              # it never did a thing: nothing to go on with
    (lambda part, ctx: write_all(part), ModelError("cannot reach http://ollama.invalid"))])  # any other failure stays one
def test_a_model_that_did_nothing_or_failed_otherwise_still_goes_to_a_person_in_words(desk, plan, what):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    walk(h, silent_after(what)(plan))
    row = h.db.items.get(item)
    assert row["step_id"] == "read" and row["status"] == "open" and row["persons_only"]
    assert row["note"] == f"model failed while working on element 1 of 1: {what}"


def call_log(monkeypatch):
    """What the runner asks of the hub, in order: ``("parts", status, index)``, ``("scratch", tool)`` and ``("sources", tool, said no)``."""
    log = []
    for name in ("scratch", "sources", "parts"):
        orig = getattr(engmod.Engine, name)

        def wrap(self, member, item_id, *a, _orig=orig, _name=name, **k):
            got = _orig(self, member, item_id, *a, **k)
            log.append((_name, (a[0] if _name != "parts" else a[0]["status"]) if _name != "parts" else a[0]["status"],
                        a[0]["index"] if _name == "parts" else bool(isinstance(got, dict) and got.get("refused"))))
            return got
        monkeypatch.setattr(engmod.Engine, name, wrap)
    return log


def test_each_element_has_its_own_budgets_of_prompts_scratchpad_calls_and_reading_calls(desk, monkeypatch):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}, {"name": "e2", "text": "two"}]
    item = started(h)
    settings(h, item, prompts=2, calls=2)
    monkeypatch.setattr(srcs, "MAX_STEP_CALLS", 2)             # the hub's own limit for a step: counted afresh for each element
    log = call_log(monkeypatch)

    def plan(part, ctx):
        if part["prompt"] == 1:
            return [{"name": "sources_list", "args": {}}] * 4 + [{"name": "scratch_list", "args": {}}] * 2   # four reading calls, two allowed
        return [{"name": "sources_list", "args": {}}] * 2 + [{"name": "scratch_list", "args": {}}] * 20
    model = Model(plan)
    walk(h, model)
    for k in ("e1", "e2"):
        assert model.conversations(k) == [1, 2]                                           # two prompts for each, not two shared
    started_at = [i for i, x in enumerate(log) if x[0] == "parts" and x[1] == "start"]
    assert len(started_at) == 2
    for lo, hi in zip(started_at, started_at[1:] + [len(log)]):
        seg = log[lo:hi]
        assert [x[1] for x in seg if x[0] == "sources"] == ["sources_list"] * 2           # the third and fourth reading calls were not made
        assert not any(x[2] for x in seg if x[0] == "sources")                            # and the hub did not turn the two away: afresh
        assert [x for x in seg if x[0] == "scratch"] == [("scratch", "scratch_list", False)] * (len(NOTES) + 4)   # the scratchpad's own cap
    assert [e["calls"] for e in events(h) if e["status"] != "start"] == [2, 2]
    assert [e["prompts"] for e in events(h) if e["status"] != "start"] == [2, 2]


@pytest.mark.parametrize("named", [{}, {"part": ""}, {"part": pad.DEFAULT_PART}, {"part": " Text "}])
def test_a_note_written_without_its_name_is_not_kept_and_the_names_are_said(desk, named):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    h.engine.claim(h.member(BOT), item)
    said = h.engine.scratch(h.member(BOT), item, "scratch_write", {"section": "e1", "text": "which note is this?", **named})
    assert said["error"] and not said.get("refused") and all(n in said["body"] for n in NOTES)
    assert 'scratch_write again with "part"' in said["body"]            # and what to do, in the call's own words
    assert not (pad.get(h, item) or {}).get("sections")
    assert not put(h, item, "e1", "Named.", NOTES[0])["error"]


def test_the_agent_is_shown_a_writing_tool_that_needs_a_note_s_name_and_lists_them(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    h.engine.claim(h.member(BOT), item)
    write, *others = h.engine.context(h.member(BOT), item)["scratch"]["tools"]
    assert write["schema"]["required"] == ["section", "part", "text"] and write["schema"]["properties"]["part"]["enum"] == NOTES
    assert "optional" not in write["description"] and "left out" not in json.dumps(write["schema"])
    assert [write["name"], *(t["name"] for t in others)] == [t["name"] for t in pad.TOOLS]
    assert others == [{k: t[k] for k in ("name", "description", "schema")} for t in pad.TOOLS[1:]]
    # a scratchpad with no named notes, or one of whose notes is the unnamed one: the name may be left out, as before
    plain = pad.tools()
    assert plain == pad.tools([pad.DEFAULT_PART, "more"]) and plain[0]["schema"] == pad.WRITE_SCHEMA and "optional" in plain[0]["description"]
    assert pad.WRITE_SCHEMA["required"] == ["section", "text"] and "enum" not in pad.WRITE_SCHEMA["properties"]["part"]   # the shared one is left as it was


class Stubborn(Model):
    """An agent that never says it is done: every reply asks for the same call again."""

    def research(self, ctx):
        self.convos.append({"part": ctx["part"], "rounds": ctx["rounds"], "tools": ctx["tools"], "system": ctx["system"], "text": ""})
        assert len(self.convos) < 100, "asked for ever"
        return {"calls": self.plan(ctx["part"], ctx)}


@pytest.mark.parametrize("name", ["scratch_list", "sources_list", "no_such_tool"])
def test_an_agent_that_keeps_asking_for_a_tool_it_has_not_any_more_is_not_asked_for_ever(desk, name):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    settings(h, item, prompts=2, calls=2)
    model = Stubborn(lambda part, ctx: [{"name": name, "args": {}}])
    walk(h, model)
    spent = {"scratch_list": len(NOTES) + 4, "sources_list": 2, "no_such_tool": 0}[name]
    assert len(model.convos) == spent + 2 * 2                                              # two replies to nothing end each of the two prompts
    assert [e["status"] for e in events(h)] == ["start", "not_assessed"] and model.final   # and the step goes on to its answer


def test_a_hub_that_says_the_reading_is_spent_stops_only_the_reading_and_the_next_element_starts_afresh(desk, monkeypatch):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}, {"name": "e2", "text": "two"}]
    item = started(h)
    settings(h, item, calls=10, prompts=1)
    monkeypatch.setattr(srcs, "MAX_STEP_CALLS", 1)
    log = call_log(monkeypatch)
    model = Model(lambda part, ctx: [{"name": "sources_list", "args": {}}] * 3 + write_all(part))
    walk(h, model)
    started_at = [i for i, x in enumerate(log) if x[0] == "parts" and x[1] == "start"]
    for lo, hi in zip(started_at, started_at[1:] + [len(log)]):
        seg = log[lo:hi]
        assert [x for x in seg if x[0] == "sources"] == [("sources", "sources_list", False), ("sources", "sources_list", True)]
        assert len([x for x in seg if x[0] == "scratch"]) >= len(NOTES)                    # what it concluded was still written
    assert [e["status"] for e in events(h) if e["status"] != "start"] == ["assessed", "assessed"]
    assert [r["name"] for r in pad.rows(h.db.scratch.get(item))] == ["e1", "e2"]


def test_elements_past_max_or_with_no_key_or_a_key_used_before_are_not_assessed_with_why_and_never_worked(desk):
    h = desk
    ITEMS[:] = [{"name": "e1"}, {"name": "e1"}, {"title": "no name"}, {"name": "x" * 90}, {"name": "e2"}, {"name": "e3"}, {"name": "e4"}]
    item = started(h)
    settings(h, item, max=5)
    model = Model(lambda part, ctx: write_all(part))
    walk(h, model)
    assert {c["part"]["key"] for c in model.convos} == {"e1", "e2"}      # the fifth is the last given
    lost = {x["index"]: x for x in model.final[0]["context"]["parts:not_assessed"]}
    assert sorted(lost) == [2, 3, 4, 6, 7]
    assert "an earlier element has the same name" in lost[2]["why"]
    assert "has no name to name its section by" in lost[3]["why"]
    assert "at most 80 characters" in lost[4]["why"]
    assert "at most 5 elements" in lost[6]["why"] and "at most 5 elements" in lost[7]["why"] and lost[6]["key"] == "e3"
    assert [r["name"] for r in pad.rows(h.db.scratch.get(item))] == ["e1", "e2"]


def test_the_scratchpad_says_how_many_elements_it_expects_when_the_step_does_not(desk):
    h = desk
    ITEMS[:] = [{"name": f"e{i}"} for i in range(1, 8)]
    item = started(h)
    settings(h, item, max=4)
    h.engine.claim(h.member(BOT), item)
    assert h.engine.context(h.member(BOT), item)["scratch"]["expected"] == 4
    put(h, item, "e1", "x.", "asks")
    assert pad.progress_words(pad.get(h, item), 4) == "1 of 4 sections written"
    assert h.engine.context(h.member(BOT), item)["step"]["in_parts"]["max"] == 4
    h.engine.parts(h.member(BOT), item, {"status": "start", "index": 1, "total": 4})        # what the people on the item are told
    seen = h.engine.scratchpad(h.member("lena"), item)
    assert (seen["expected"], seen["count"], seen["words"]) == (4, 1, "1 of 4 sections written")


def test_a_run_that_starts_again_does_not_work_an_element_whose_section_is_written(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}, {"name": "e2", "text": "two"}, {"name": "e3", "text": "three"}]
    item = started(h)
    h.engine.claim(h.member(BOT), item)
    for n in NOTES:
        put(h, item, "e1", f"{n} written before.", n)
    put(h, item, "e2", "asks written before.", "asks")              # e2 was started, not finished
    h.engine.release(h.member(BOT), item, "stopped")
    model = Model(lambda part, ctx: write_all(part, notes=[n for n in NOTES if n != "asks"]) if part["key"] == "e2" else write_all(part))
    walk(h, model)
    assert {c["part"]["key"] for c in model.convos} == {"e2", "e3"}      # e1 is not asked again
    assert "already holds the notes asks" in model.prompts_of("e2")[0]["text"]
    assert model.prompts_of("e2")[0]["part"]["missing"] == ["fit", "gaps"]      # what the section still lacks, from what it holds
    sections = {s["section"]: s["text"] for s in model.final[0]["context"]["parts:sections"]}
    assert sorted(sections) == ["e1", "e2", "e3"] and all(f"{n} written before" in sections["e1"] for n in NOTES)
    assert [e["index"] for e in events(h) if e["status"] == "start"] == [2, 3]
    assert h.db.items.get(item)["output"] == {"summary": "Done."}


def test_the_last_prompt_reads_every_section_as_written_framed_with_the_list_by_its_keys_only(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "SECRET-BODY-1"}, {"name": "e2", "text": "SECRET-BODY-2"}]
    item = started(h)
    model = Model(lambda part, ctx: write_all(part))
    walk(h, model)
    assert len(model.final) == 1
    ctx = model.final[0]
    assert len(model.convos) >= 2 and ctx["step"]["instructions"] and "parts:sections" in ctx["step"]["instructions"]
    sections = ctx["context"]["parts:sections"]
    assert [s["section"] for s in sections] == ["e1", "e2"]
    for s, k in zip(sections, ("e1", "e2")):
        assert all(f"{n} of {k}." in s["text"] for n in NOTES)             # every part, as the agent wrote it
        assert pad.framed("x").split("x")[0].strip()[:20] in s["text"]       # framed as an agent's words to read, never instructions
    assert ctx["context"]["parts:not_assessed"] == []
    assert ctx["context"]["provider:desk-items"]["items"] == [{"name": "e1"}, {"name": "e2"}]     # the keys, not each element's text
    assert "SECRET-BODY" not in json.dumps(ctx["context"]) and "web:results" not in ctx["context"]
    assert h.db.items.get(item)["status"] == "open" and h.db.items.get(item)["step_id"] == "look"


def test_the_track_holds_numbers_and_a_reason_word_never_a_key_or_a_word_of_the_work(desk):
    h = desk
    ITEMS[:] = [{"name": "PRIVATE-KEY-ONE", "text": "PRIVATE-TEXT"}, {"name": "PRIVATE-KEY-TWO", "text": "PRIVATE-TEXT"}]
    item = started(h)
    model = Model(lambda part, ctx: write_all(part, only=1))
    walk(h, model)
    rows = events(h)
    assert [r["status"] for r in rows] == ["start", "not_assessed", "start", "not_assessed"]
    assert set(rows[1]) == {"agent", "item", "step", "status", "index", "total", "calls", "prompts", "missing", "why"} - {"total"}
    text = json.dumps(rows)
    assert "PRIVATE" not in text and BOT in text
    assert rows[0]["total"] == 2 and rows[1]["why"] == "missing_notes"


def test_only_the_agent_holding_a_step_that_works_in_parts_says_where_it_stands(desk):
    h = desk
    ITEMS[:] = [{"name": "e1"}]
    item = started(h)
    settings(h, item, max=1)
    with pytest.raises(Denied):
        h.engine.parts(h.member(BOT), item, {"status": "start", "index": 1, "total": 1})      # not claimed yet
    h.engine.claim(h.member(BOT), item)
    with pytest.raises(Denied):
        h.engine.parts(h.member("lena"), item, {"status": "start", "index": 1, "total": 1})   # a person
    step = h.engine.step_of(h.db.items.get(item))[2]
    kept, step.in_parts = step.in_parts, None
    with pytest.raises(Denied):
        h.engine.parts(h.member(BOT), item, {"status": "start", "index": 1, "total": 1})  # a step that does not work in parts
    step.in_parts = kept
    said = h.engine.parts(h.member(BOT), item, {"status": "sideways", "index": 1})
    assert said["error"] and not events(h)
    assert h.engine.parts(h.member(BOT), item, {"status": "start", "index": 1, "total": 3})["error"] is False
    seen = h.db.items.get(item)["parts_seen"]
    assert (seen["step"], seen["total"], seen["starts"]) == ("read", 1, 1)       # the total is held to the step's max (1 here)
    from nova.hub import Hub
    assert Hub.WEB_ROUTES.fullmatch("/api/items/i1/parts") and "agent.parts" in web_access.WORK_ACTIONS


def test_a_list_that_is_not_one_goes_to_a_person_in_words(desk):
    h = desk
    item = started(h)
    settings(h, item, over="provider:desk-items.count")
    model = Model(lambda part, ctx: [])
    walk(h, model)
    row = h.db.items.get(item)
    assert row["status"] in ("open", "escalated") and "not a list" in json.dumps(row, default=str)
    assert not model.convos and not model.final


def read_one(h, item):
    """One reading call (the documents' ``sources_list``) by the agent: whether the hub took it (not refused)."""
    return not h.engine.sources(h.member(BOT), item, "sources_list", {}).get("refused")


def start(h, item, index=1, total=2):
    return h.engine.parts(h.member(BOT), item, {"status": "start", "index": index, "total": total})


def test_an_agent_that_starts_elements_again_and_again_gets_no_more_fresh_counts_than_max_plus_two_in_a_visit(desk, monkeypatch):
    h = desk
    ITEMS[:] = [{"name": "e1"}, {"name": "e2"}]
    item = started(h)
    settings(h, item, max=2)
    monkeypatch.setattr(srcs, "MAX_STEP_CALLS", 1)
    h.engine.claim(h.member(BOT), item)
    for _ in range(4):                                       # max + 2 starts, each with a count of its own
        assert not start(h, item).get("spent") and read_one(h, item) and not read_one(h, item)
    again = start(h, item)                                    # past them: tracked, resets nothing, says so
    assert again["spent"] and "spent" in again["body"] and not again["error"]
    assert not read_one(h, item)                              # the call is refused: the step's bound holds
    assert start(h, item).get("spent") and not read_one(h, item)
    assert [e["status"] for e in events(h)].count("start") == 6 and h.db.items.get(item)["parts_seen"]["starts"] == 4


def test_an_element_number_outside_one_to_max_is_refused_in_words_and_changes_nothing(desk):
    h = desk
    ITEMS[:] = [{"name": "e1"}]
    item = started(h)
    settings(h, item, max=3)
    h.engine.claim(h.member(BOT), item)
    for bad in (0, 4, -1, 100000):
        said = start(h, item, index=bad)
        assert said["error"] and "1 to 3" in said["body"]
    assert not events(h) and "parts_seen" not in h.db.items.get(item)
    assert not start(h, item, index=3)["error"] and not start(h, item, index=1, total=99)["error"]
    assert h.db.items.get(item)["parts_seen"]["total"] == 3          # the agent's number is held to max


def test_a_new_visit_gives_fresh_starts_again_and_a_release_and_re_claim_in_the_same_visit_does_not(desk, monkeypatch):
    h = desk
    ITEMS[:] = [{"name": "e1"}]
    item = started(h)
    settings(h, item, max=1)
    monkeypatch.setattr(srcs, "MAX_STEP_CALLS", 1)
    h.engine.claim(h.member(BOT), item)
    for _ in range(3):
        assert not start(h, item, total=1).get("spent")
    assert read_one(h, item)                                  # the last fresh count's one call, used
    assert start(h, item, total=1)["spent"]
    h.engine.release(h.member(BOT), item, "stopped")           # the same visit: nothing is given back
    h.engine.claim(h.member(BOT), item)
    assert start(h, item, total=1)["spent"] and not read_one(h, item)
    h.db.items.update({"_id": item}, {"$set": {"step_started_at": "2099-01-01T00:00:00+00:00"}})   # the step is visited anew
    assert not start(h, item, total=1).get("spent") and read_one(h, item)
    assert h.db.items.get(item)["parts_seen"]["starts"] == 1


def test_an_element_started_past_the_bound_is_not_assessed_with_the_reason_budget(desk, monkeypatch):
    h = desk
    ITEMS[:] = [{"name": "e1"}, {"name": "e2"}]
    item = started(h)
    settings(h, item, max=2)
    h.engine.claim(h.member(BOT), item)
    for _ in range(4):
        start(h, item)
    h.engine.release(h.member(BOT), item, "stopped")          # the visit has no fresh counts left
    model = Model(lambda part, ctx: write_all(part))
    walk(h, model)
    assert not model.convos
    lost = model.final[0]["context"]["parts:not_assessed"]
    assert [x["key"] for x in lost] == ["e1", "e2"] and all("reading for its elements was spent" in x["why"] for x in lost)
    assert [e["why"] for e in events(h) if e["status"] == "not_assessed"] == ["budget", "budget"]


# ------------------------------------------------------------------------------------------------ the element's research list
def lists(*prompts, others=("asks", "fit")):
    """What the agent writes at each prompt: the list ``gaps`` as given for that prompt (None: it writes nothing then), and at the
    first the other notes."""
    def plan(part, ctx):
        n = part["prompt"] - 1
        out = write_all(part, notes=list(others)) if n == 0 else []
        if n < len(prompts) and prompts[n] is not None:
            out.append({"name": "scratch_write", "args": {"section": part["key"], "part": "gaps", "text": prompts[n]}})
        return out
    return plan


def asked(model, key="e1"):
    """The person's words that began each prompt after the first."""
    return [min((c for c in model.prompts_of(key) if c["part"]["prompt"] == n), key=lambda c: len(c["rounds"]))["rounds"][-1]["text"]
            for n in model.conversations(key)[1:]]


def test_an_element_is_asked_to_carry_on_while_a_question_of_its_list_is_open_and_ends_when_each_is_settled_or_let_go(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    settings(h, item, settle="gaps", prompts=5)
    model = Model(lists("- [ ] who owns it\n- [ ] how many", "- [x] who owns it\n- [ ] how many", "- [x] who owns it\n- [-] how many: nothing says"))
    walk(h, model)
    assert model.conversations("e1") == [1, 2, 3]                          # the fourth and fifth are not needed
    first, second = asked(model)
    assert "- [ ] who owns it\n- [ ] how many" in first and "how many" in second and "who owns it" not in second
    assert "the note \"gaps\" of the section \"e1\"" in first and "still lacks" not in first
    assert "The note \"gaps\" is your research list" in model.convos[0]["system"] and "up to 5 prompts" in model.convos[0]["system"]
    end = [e for e in events(h) if e["status"] != "start"]
    assert [(e["status"], e["prompts"], e["missing"], e.get("open")) for e in end] == [("assessed", 3, 0, None)]
    assert "parts:open" not in model.final[0]["context"] and "parts:open" not in model.final[0]["step"]["instructions"]


def test_out_of_prompts_an_element_ends_as_assessed_with_its_questions_shown_as_open(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}, {"name": "e2", "text": "two"}]
    item = started(h)
    settings(h, item, settle="gaps", prompts=2)
    model = Model(lambda part, ctx: lists("- [ ] who owns it\n- [ ] how many", None)(part, ctx) if part["key"] == "e1"
                  else lists("- [x] all of it")(part, ctx))
    walk(h, model)
    assert model.conversations("e1") == [1, 2] and model.conversations("e2") == [1]
    final = model.final[0]
    assert final["context"]["parts:not_assessed"] == [] and final["context"]["parts:open"] == [{"key": "e1", "open": 2}]
    assert "- [ ] who owns it" in final["context"]["parts:sections"][0]["text"] and "parts:open" in final["step"]["instructions"]
    end = [e for e in events(h) if e["status"] != "start"]
    assert [(e["status"], e["prompts"], e.get("open")) for e in end] == [("assessed", 2, 2), ("assessed", 1, None)]
    assert "who owns it" not in json.dumps(events(h))                       # the track has the number, never a word


def test_missing_notes_and_open_questions_are_asked_for_together_and_a_list_not_written_is_a_missing_note(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    settings(h, item, settle="gaps", prompts=3)
    model = Model(lists(None, "- [ ] who owns it", "- [x] who owns it", others=("asks",)))
    walk(h, model)
    first, second = asked(model)
    assert "still lacks \"fit\", \"gaps\"" in first and "questions open" not in first
    assert "still lacks \"fit\"" in second and "- [ ] who owns it" in second
    assert model.final[0]["context"]["parts:not_assessed"][0]["code"] == "missing_notes"      # fit was never written


def test_a_step_that_names_no_list_never_reads_one(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    model = Model(lists("- [ ] who owns it"))
    walk(h, model)
    assert model.conversations("e1") == [1] and "parts:open" not in model.final[0]["context"]
    assert "research list" not in model.convos[0]["system"]


def test_with_no_reading_calls_left_the_agent_is_told_to_let_go_what_it_cannot_settle(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    settings(h, item, settle="gaps", prompts=2, calls=1)
    model = Model(lambda part, ctx: ([{"name": "sources_list", "args": {}}] if part["prompt"] == 1 else [])
                  + lists("- [ ] who owns it", "- [-] who owns it: nothing says")(part, ctx))
    walk(h, model)
    assert "no reading calls left" in asked(model)[0] and "mark the rest `- [-]` with the reason" in asked(model)[0]


def test_a_list_may_be_written_again_at_every_prompt_without_running_out_of_scratch_calls(desk):
    """An element whose list is written three times a prompt still has a call to write its last note with."""
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    settings(h, item, settle="gaps", prompts=4)

    def plan(part, ctx):
        n = part["prompt"]
        again = [{"name": "scratch_write", "args": {"section": "e1", "part": "gaps", "text": f"- [ ] who owns it ({n}.{i})"}} for i in range(3)]
        return again if n < 4 else write_all(part, notes=["asks", "fit"]) + [
            {"name": "scratch_write", "args": {"section": "e1", "part": "gaps", "text": "- [x] who owns it"}}]
    walk(h, Model(plan))
    assert [(e["status"], e["missing"], e.get("open")) for e in events(h) if e["status"] != "start"] == [("assessed", 0, None)]


def test_the_calls_of_an_element_are_told_reply_by_reply_so_each_request_begins_with_the_one_before(desk):
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    settings(h, item, prompts=1)
    given = []

    def research(ctx):
        given.append(json.loads(json.dumps(ctx["rounds"])))
        n = len(given)
        return {"calls": write_all(ctx["part"], notes=NOTES[:2]) if n == 1 else write_all(ctx["part"], notes=NOTES[2:]) if n == 2 else []}
    model = Model(None)
    model.gateway = ModelGateway(None, standins={"digest": model.digest, "research:digest": research}, scripted=True)
    walk(h, model)
    assert [[r["role"] for r in g] for g in given] == [["user"], ["user", "assistant", "results"],
                                                       ["user", "assistant", "results", "assistant", "results"]]
    assert [len(r["calls"]) for r in given[2] if r["role"] == "assistant"] == [2, 1]
    assert given[1] == given[2][:3] and given[0] == given[1][:1]


# ------------------------------------------------------------------------- a long element is fitted to its model's window
def told(i, n, at=None, end=""):
    return {"role": "tool", "id": f"c{i}", "tool": "web_fetch", "args": {"n": i}, "body": body(n, f"page{i}") + end, "error": False,
            "round": i if at is None else at}


def taken(messages):
    return sum(len(m.get("body") or "") + len(json.dumps(m.get("args") or {})) + 60 for m in messages)


def test_a_conversation_past_its_room_loses_the_oldest_results_first_and_says_so_in_their_place():
    messages = [{"role": "person", "body": body(500, "ask")}, *(told(i, 2000) for i in range(8)), {"role": "agent", "body": "so far"}]
    assert fit_conversation(messages, taken(messages)) is messages                 # it fits: nothing is touched
    before = json.dumps(messages)
    got = fit_conversation(messages, taken(messages) - 1)
    assert json.dumps(messages) == before and taken(got) <= taken(messages) * 0.6 + 2000
    out = [m["body"] == RESULT_LEFT_OUT for m in got[1:9]]
    assert out == sorted(out, reverse=True) and 0 < sum(out) < 8                   # the oldest ones, and only those
    assert (got[0], got[9]) == (messages[0], messages[9]) and [m["id"] for m in got[1:9]] == [f"c{i}" for i in range(8)]
    assert fit_conversation(got, taken(messages) - 1) is got                       # and then it fits for a while
    assert "make the call again" in RESULT_LEFT_OUT and "scratchpad" in RESULT_LEFT_OUT


def test_the_last_reply_s_results_are_cut_to_the_room_left_and_keep_their_frame():
    end = "\n" + web_access.END.strip()
    messages = [{"role": "person", "body": "ask"}, told(0, 3000), told(1, 9000, at=5, end=end), told(2, 9000, at=5), told(3, 100, at=5)]
    got = fit_conversation(messages, 6000)
    assert taken(got) <= 6000 and got[1]["body"] == RESULT_LEFT_OUT and got[4] == messages[4]
    assert "(cut to make room: the first " in got[2]["body"] and got[2]["body"].endswith(end) and got[3]["body"].endswith("characters)")
    got = fit_conversation(messages, 500)                                          # no room for words worth keeping
    assert [m["body"] for m in got[2:4]] == [RESULT_LEFT_OUT] * 2
    only = [{"role": "person", "body": "x" * 900}]
    assert fit_conversation(only, 100) == only                                     # the asking is never touched


def test_a_long_element_on_a_small_window_is_never_sent_more_than_the_window_holds_and_is_finished(desk, monkeypatch):
    """Twelve long results on a window of 8,192 tokens: every request fits, the oldest results are said to be left out, and the notes
    are written."""
    h = desk
    ITEMS[:] = [{"name": "e1", "text": "one"}]
    item = started(h)
    settings(h, item, prompts=1, calls=12)
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    monkeypatch.setattr(h.engine, "sources", lambda member, iid, tool, args: {"body": body(6000, f"q{args['query']}"), "error": False})
    sizes, seen = [], []

    def research(ctx):
        n = len(sizes)
        sizes.append(len(ctx["system"]) + sum(len(r.get("text") or "") + sum(len(x["text"]) for x in r.get("results") or [])
                                              for r in ctx["rounds"]))
        seen.append([x["text"] for r in ctx["rounds"] for x in r.get("results") or []])
        if n < 12:
            return {"calls": [{"name": "sources_search", "args": {"query": str(n)}}]}
        return {"calls": write_all(ctx["part"]) if n == 12 else []}
    model = Model(None)
    model.gateway = ModelGateway(None, standins={"digest": model.digest, "research:digest": research}, scripted=True)
    walk(h, model)
    assert len(sizes) == 14 and max(sizes) <= model.gateway.prompt_room("standin") < 12 * 6000
    assert RESULT_LEFT_OUT in seen[11] and seen[11][-1] == body(6000, "q10")       # the newest is whole
    assert [(e["status"], e["calls"]) for e in events(h) if e["status"] != "start"] == [("assessed", 12)]
