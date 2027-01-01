"""Gates asked (#603): what has to hold before a record takes a way out is asked of every way a record is moved, in one
place, before anything is kept or signed. The first half is what each gate lets through and what a refusal says. The second
moves a record in every way there is (``WAYS``): with the gate shut nothing changes, with it open the same call moves the
record, so a way that goes round a gate, or one that is no way at all, fails here."""
import ast
import json
import re
from pathlib import Path

import pytest
from conftest import M
from gates_yard import FIELDS, a_task, a_yard, job_flow, job_type
from test_web import call, follow, passphrase, server, token  # noqa: F401 - server is a fixture

from nova import importer, mcp
from nova.hub import Denied, Invalid
from nova.web.server import App

LEAD = {"gate": "in-group", "groups": ["yard-lead"]}
KEEPER = {"gate": "named-in", "fields": ["keeper"]}
DUE = {"gate": "field-value", "field": "due", "is": "filled"}
SLIP = "Passed at the slip"
ESTIMATE = {"hours": 3, "summary": "Two coats"}
HAND = [{"from": ["asked"], "to": "checking", "label": "Take it in"}, {"from": ["checking"], "to": "working", "label": "Wave it through"}]
TIDE = {"id": "yard-tide", "title": "The tide is right", "about": "record", "types": ["Job"], "code": "yard.tide",
        "settings": [{"name": "says", "type": "value"}], "message": "The tide is too low."}
MATE = {"id": "yard-mate", "title": "The mate agrees", "about": "person", "types": ["Record"], "code": "yard.mate", "message": "Ask the mate."}
SCRIPT = '''
def tide(record, settings, today=None):
    if settings.get("says") == "fail":
        raise ValueError(record["what"])
    return {"yes": True, "no": False, "words": "Wait for the tide."}.get(settings.get("says"), 1)


def mate(record, settings, member=None, ref=None):
    return member["id"] == "una" and ref.startswith("Job/")


GATES = {"yard.tide": tide, "yard.mate": mate}
'''


def the_yard(doc):
    """A scheme only the yard lead reads, for a field the others are not to know of."""
    doc["schemes"].append({"id": "books", "name": "Books", "record_types": []})
    doc["access"]["schemes"]["books"] = {k: ["yard-lead"] for k in ("view", "create", "edit", "delete", "move")}
    next(m for m in doc["members"] if m["id"] == "yard-agent")["profile"]["max_risk"] = "high"
    for wid in ("yard-push", "yard-write"):
        doc["access"]["workflows"][wid] = {"start": ["yard-lead"]}


def other_flow(wid, action, params):
    """A workflow of the yard's that moves a job another workflow walks."""
    return {"id": wid, "title": wid, "record": "Job", "start": {"label": "Go", "do": [{"id": "go", "title": "Move it on", "action": action, "params": params}]}}


def the_job():
    """A job a person may also move by hand, or by signing it, along the ways out of its workflow. A blue one is walked by no
    run."""
    return job_type(field=[*FIELDS, {"name": "rate", "label": "Day rate", "type": "number", "scheme": "books"}],
                    lifecycle={**job_type()["lifecycle"], "transition": HAND},
                    workflow={"id": "yard-job", "when": "record.stage == 'asked' and record.paint != 'blue'"},
                    signature=[{"meaning": SLIP, "states": ["checking"], "moves_to": "working",
                               "roles": ["yard-lead", "shipwright", "dock-office"]}])


BIG = {"id": "BigJob", "key": "BIG", "extends": "Job", "label": "Big job", "plural": "Big jobs", "scheme": "yardwork", "strict": True}
FILES = {"types/BigJob.json": BIG, "gates/yard-tide.json": TIDE, "gates/yard-mate.json": MATE, "scripts/tide.py": SCRIPT}
FILES |= {f"workflows/{f['id']}.json": f for f in (
    other_flow("yard-push", "record.advance", {"ref": "{{run.record}}", "to": "working"}),
    other_flow("yard-write", "record.update", {"set": {"stage": "working"}}))}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "asked", monkeypatch, key="gates-asked", job=the_job(), files=FILES, edit=the_yard)


def use(hub, flow):
    out = hub.propose_workflow(M(hub, "una"), json.dumps(flow))
    hub.approve_workflow(M(hub, "finn"), flow["id"], out["version"])


def a_job(hub, **data):
    mel = M(hub, "mel")
    holder = hub.create_record(mel, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    rec = hub.create_record(mel, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull", "stage": "asked", **data})
    return f"Job/{rec['id']}"


def stored(hub, ref):
    return hub.records.read(*ref.split("/", 1))


def the_item(hub, ref, step=None):
    return hub.db.items.find_one({"record": ref, "status": {"$in": ["open", "claimed", "held"]}, "kind": {"$in": ["task", "gate"]},
                                  **({"step_id": step} if step else {})}) or \
        next(i for r in hub.db.runs.find({"record": ref, "status": "running"}) for i in hub.db.items.find(
            {"run_id": r["id"], "status": {"$in": ["open", "claimed", "held"]}, "kind": {"$in": ["task", "gate"]},
             **({"step_id": step} if step else {})}))


def do(hub, who, ref, outcome=None, step=None, **output):
    it = the_item(hub, ref, step)
    if it["kind"] == "gate":
        return hub.engine.decide(M(hub, who), it["id"], outcome)
    return hub.engine.complete(M(hub, who), it["id"], {**({"outcome": outcome} if outcome else {}), "note": "so", **output})


def to_checking(hub, **data):
    ref = a_job(hub, **data)
    do(hub, "bo", ref)
    assert stored(hub, ref)["stage"] == "checking"
    return ref


def facts(hub, ref):
    """Everything a refused move leaves as it was: the record, its runs and their work, and what is signed or answered."""
    rid = {r["id"]: r for r in hub.db.runs.find({"record": ref, "workflow_id": "yard-job"})}   # not one that tried to move it
    return (stored(hub, ref), {k: (r["status"], r["steps"], r.get("at"), r["ctx"]) for k, r in rid.items()},
            sorted((i["id"], i["status"], i.get("claimed_by")) for i in hub.db.items.find({"run_id": {"$in": list(rid)}, "kind": {"$ne": "notice"}})),
            hub.db.events.count({"action": {"$in": ["record.signed", "gate.decided", "hold.decided", "item.completed", "item.claimed", "record.transitioned",
                                                    "record.updated", "record.converted", "run.cancelled"]}}))


# ---------------------------------------------------------------------------------------- what each gate lets through
@pytest.mark.parametrize("gate, kept, words, let", [
    (KEEPER, "mel", "only someone named in Keeper makes this move", "bo"),
    ({"gate": "named-in", "fields": ["keeper", "helpers"]}, "una", "only someone named in Keeper or Helpers makes this move", "mel"),
    (LEAD, "bo", "only the Yard lead", "una"),
    ({"gate": "in-group", "groups": ["dock-office", "yard-lead"]}, "bo", "Dock office", "mel"),
    ({"gate": "not-earlier", "work": ["ask-for"]}, "bo", "whoever did 'Ask-for' does not also make this move", "una"),
    ({"gate": "yard-mate"}, "bo", "Ask the mate", "una"),   # code: not True is not a yes, and its message says why
])
def test_a_gate_about_the_person_lets_the_right_one_through(hub, gate, kept, words, let):
    use(hub, job_flow([gate]))
    ref = to_checking(hub, keeper="bo", helpers=["mel"])
    before = facts(hub, ref)
    with pytest.raises(Denied) as e:
        do(hub, kept, ref, "pass")
    assert "may not take 'Pass': " in str(e.value) and words in str(e.value), str(e.value)
    assert facts(hub, ref) == before   # nothing is written or signed, and the work is open for who may
    do(hub, let, ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


@pytest.mark.parametrize("gate, has, words, then", [
    (DUE, {}, "Due has to be filled in", {"due": "2026-11-20"}),
    ({"gate": "field-value", "field": "due", "is": "empty"}, {"due": "2026-11-20"}, "Due has to be empty", {"due": None}),
    ({"gate": "field-value", "field": "paint", "is": "equals", "value": "red"}, {}, "Paint has to be red", {"paint": "red"}),
    ({"gate": "field-value", "field": "paint", "is": "not", "value": "red"}, {"paint": "red"}, "Paint may not be red", {"paint": None}),
    ({"gate": "field-value", "field": "hours", "is": "at-least", "value": 4}, {"hours": 3.5}, "Hours has to be at least 4", {"hours": 4}),
    ({"gate": "field-value", "field": "due", "is": "at-most", "value": "2026-12-01"}, {"due": "2026-12-02"},
     "Due has to be at most 2026-12-01", {"due": "2026-12-01"}),
    ({"gate": "field-value", "field": "hours", "is": "at-most", "value": 4}, {}, "Hours has to be at most 4", {"hours": 1}),   # empty is not little
    ({"gate": "field-value", "field": "insured", "is": "equals", "value": True}, {"insured": False}, "Insured has to be yes", {"insured": True}),
    ({"gate": "yard-tide", "says": "no"}, {}, "The tide is too low", None),
    ({"gate": "yard-tide", "says": "words"}, {}, "Wait for the tide", None),
    ({"gate": "yard-tide"}, {}, "The tide is too low", None),   # 1 is not True: only a plain yes is one
    ({"gate": "yard-tide", "says": "fail"}, {}, "the tide is right: that cannot be asked now", None),
    ({"gate": "been-in", "states": ["working"]}, {}, "it has to have been in “Being worked on” before", None),
    ({"gate": "been-in", "states": ["asked"], "never": True}, {}, "it may not have been in “Asked”", None),
])
def test_a_gate_about_the_record_waits_for_what_it_asks(hub, gate, has, words, then):
    use(hub, job_flow([gate]))
    ref = to_checking(hub, **has)
    before = facts(hub, ref)
    with pytest.raises(Invalid) as e:
        do(hub, "una", ref, "pass")
    assert str(e.value).startswith("Can't take 'Pass': ") and words in str(e.value) and "Antifoul" not in str(e.value), str(e.value)
    assert facts(hub, ref) == before
    if then is not None:
        hub.update_record(M(hub, "una"), ref, then)
        do(hub, "una", ref, "pass")
        assert stored(hub, ref)["stage"] == "working"


@pytest.mark.parametrize("gate", [{"gate": "yard-tide", "says": "yes"}, {"gate": "been-in", "states": ["asked"]},
                                  {"gate": "been-in", "states": ["working"], "never": True}])
def test_a_gate_about_the_record_that_holds_lets_it_through(hub, gate):
    use(hub, job_flow([gate]))
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_all_of_the_list_hold_and_any_is_one_of_its_own(hub):
    use(hub, job_flow([DUE, {"any": [KEEPER, {"all": [LEAD, {"gate": "field-value", "field": "hours", "is": "filled"}]}]}]))
    ref = to_checking(hub, keeper="bo")
    said = lambda who, kind: str(pytest.raises(kind, do, hub, who, ref, "pass").value)  # noqa: E731
    assert said("bo", Invalid) == "Can't take 'Pass': Due has to be filled in."   # its keeper: only the date is left
    # neither the keeper nor a lead: what is about them is said, and nothing of what they could never mend
    assert said("mel", Denied).endswith("may not take 'Pass': either only someone named in Keeper makes this move, or only the "
                                        + hub.role_name(["yard-lead"]) + " makes this move")
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    assert said("una", Invalid) == "Can't take 'Pass': either only someone named in Keeper makes this move, or Hours has to be filled in."
    hub.update_record(M(hub, "una"), ref, {"hours": 2})
    do(hub, "una", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_an_organizations_own_gate_reads_me_and_my_groups(hub):
    def own(gid, must, about="person"):
        out = hub.propose("gate", M(hub, "una"), json.dumps({"id": gid, "title": gid, "about": about, "types": ["Job"], "must": must,
                                                             "message": f"No: {gid}."}))
        hub.approve(M(hub, "finn"), "gate", gid, out["version"])
    own("keeper-only", "record.keeper == me")
    own("not-the-office", "not ('dock-office' in me.groups)")
    own("due-soon", "record.due != null and record.due > run.today", "record")
    use(hub, job_flow([{"gate": "keeper-only"}, {"gate": "not-the-office"}, {"gate": "due-soon"}]))
    ref = to_checking(hub, keeper="mel")
    assert str(pytest.raises(Denied, do, hub, "bo", ref, "pass").value).endswith("may not take 'Pass': No: keeper-only")
    assert str(pytest.raises(Denied, do, hub, "mel", ref, "pass").value).endswith("may not take 'Pass': No: not-the-office")
    hub.update_record(M(hub, "una"), ref, {"keeper": "member:bo"})   # as a field may also hold a member
    assert "No: due-soon" in str(pytest.raises(Invalid, do, hub, "bo", ref, "pass").value)
    hub.update_record(M(hub, "una"), ref, {"due": "2199-01-01"})
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_who_makes_the_move_is_judged_by_the_record_as_it_stood(hub):
    """Nobody names themself keeper in the very write that moves it."""
    use(hub, job_flow([KEEPER]))
    ref = a_job(hub, paint="blue", keeper="mel")
    hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
    with pytest.raises(Denied, match="only someone named in Keeper"):
        hub.update_record(M(hub, "bo"), ref, {"stage": "working", "keeper": "bo"})
    assert stored(hub, ref)["keeper"] == "mel"


def test_a_gate_only_narrows_what_the_access_lists_let_through(hub):
    """The way out is the yard lead's by its list, and its keeper's by its gate: the one who is both takes it."""
    use(hub, job_flow([KEEPER]))
    hub.authz.write([("exit:yard-job/pass", "taker", "group:yard-lead#member")])
    hub._defs_reset()
    ref = to_checking(hub, keeper="bo")
    assert "it is for the" in str(pytest.raises(Denied, do, hub, "bo", ref, "pass").value)   # named, and kept out by the list
    assert "only someone named in Keeper" in str(pytest.raises(Denied, do, hub, "una", ref, "pass").value)
    hub.update_record(M(hub, "una"), ref, {"keeper": "una"})
    do(hub, "una", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_a_refusal_names_no_field_the_reader_may_not_see(hub):
    use(hub, job_flow([{"gate": "field-value", "field": "rate", "is": "at-least", "value": 400}]))
    ref = to_checking(hub)
    hub.update_record(M(hub, "una"), ref, {"rate": 390})
    told = {who: str(pytest.raises(Invalid, do, hub, who, ref, "pass").value) for who in ("bo", "una")}
    assert told["una"] == "Can't take 'Pass': Day rate has to be at least 400."
    assert told["bo"] == "Can't take 'Pass': A field of the record does not have the value this move needs."


def test_a_gate_that_cannot_be_asked_is_not_a_yes(hub, monkeypatch):
    use(hub, job_flow([{"gate": "yard-tide", "says": "yes"}]))
    ref = to_checking(hub)
    with monkeypatch.context() as m:
        m.setattr(hub.pack, "gates", {})   # its code waits for review
        assert "that cannot be asked now" in str(pytest.raises(Invalid, do, hub, "una", ref, "pass").value)
    no = hub.edge_refusal(M(hub, "una"), hub.workflow("yard-job")[0], {"gates": [{"gate": "gone"}]}, ref, stored(hub, ref), stored(hub, ref))
    assert no.words == "the gate 'gone' on it cannot be asked now"
    do(hub, "una", ref, "pass")


def test_work_under_way_is_asked_a_gate_its_newer_workflow_dropped(hub):
    out = hub.propose("gate", M(hub, "una"), json.dumps({"id": "own", "title": "Own", "about": "record", "types": ["Job"], "must": "record.due != null",
                                                         "message": "No date."}))
    hub.approve(M(hub, "finn"), "gate", "own", out["version"])
    use(hub, job_flow([{"gate": "own"}]))
    ref = to_checking(hub)
    use(hub, job_flow())
    hub.retire(M(hub, "una"), "gate", "own", "not asked any more")
    hub.approve_retirement(M(hub, "finn"), "gate", "own")
    assert hub.gate("own") is None
    with pytest.raises(Invalid, match="No date"):
        do(hub, "una", ref, "pass")


# ----------------------------------------------------------------------------------- every way a record is moved
def by_hand(hub, ref, who):
    hub.move_record(M(hub, who), ref, "working")


def written(hub, ref, who):
    hub.update_record(M(hub, who), ref, {"stage": "working"})


def ok(got):
    """What a page, the API or a tool answered: refused, it raises as a call in Python does."""
    code, text = got if isinstance(got, tuple) else (400 if got.get("isError") else 200, json.dumps(got))
    if code >= 400 or "did not go through" in text:
        raise Invalid(text)


def form(hub, base, ref, who, path, **body):
    ok(call(base, "POST", path, token(hub, who), form=body))


def words(hub, who):
    said = hub.__dict__.setdefault("said_in_this_test", {})   # a passphrase is set once
    return said.get(who) or said.setdefault(who, passphrase(hub, who))


def shown(hub, ref, who):
    return hub.engine.shown_digest(M(hub, who), the_item(hub, ref)["id"])


def api(hub, base, ref, who, method, path, body):
    ok(call(base, method, path, token(hub, who), body=body))


def tool(hub, ref, who, name, **args):
    ok(mcp.call_tool(hub, "core" if name == "complete_item" else "organization", hub.member(who), name, args))


def version(hub, ref):
    return stored(hub, ref)["meta"]["versionId"]


def import_it(hub, ref, who):
    spec = {"type": "Job", "format": "csv", "match": "id", "on_match": "update", "columns": {"id": "Id", "stage": "Stage"}}
    got = importer.run(hub, M(hub, who), json.dumps(spec), f"Id,Stage\n{ref.split('/')[1]},working\n".encode())
    if got["problems"]:
        raise Invalid(json.dumps(got["problems"]))


# way -> (the way out it takes, the act). ``hand``: of a job no run walks (``taken in``: its first move, as a tool makes none that a
# signature also makes); ``moves``: while its work is open. The act raises when refused
WAYS = {
    "a decision": ("pass", lambda h, b, r, w: do(h, w, r, "pass")),
    "a decision on its page": ("pass", lambda h, b, r, w: form(h, b, r, w, f"/items/{the_item(h, r)['id']}/decide", outcome="pass",
                                                               seen=shown(h, r, w), passphrase=words(h, w))),
    "a decision by the API": ("pass", lambda h, b, r, w: api(h, b, r, w, "POST", f"/api/items/{the_item(h, r)['id']}/decide",
                                                             {"outcome": "pass", "seen": shown(h, r, w)})),
    "work that is done": ("finish", lambda h, b, r, w: do(h, w, r, "finish")),
    "work done by the API": ("finish", lambda h, b, r, w: api(h, b, r, w, "POST", f"/api/items/{the_item(h, r)['id']}/complete",
                                                             {"output": {"outcome": "finish", "note": "so"}})),
    "a move by hand": ("hand", lambda h, b, r, w: by_hand(h, r, w)),
    "a move on its page": ("hand", lambda h, b, r, w: form(h, b, r, w, f"/records/{r}/move", to="working")),
    "a write of its state": ("hand", lambda h, b, r, w: written(h, r, w)),
    "a write by the API": ("hand", lambda h, b, r, w: api(h, b, r, w, "PATCH", f"/api/records/{r}",
                                                            {"stage": "working", "_version": version(h, r)})),
    "a move by a tool": ("taken in", lambda h, b, r, w: tool(h, r, w, "move_job", id=r.split("/")[1], to="checking", version=version(h, r),
                                                             assign=M(h, "una")["name"])),
    "its work done by a tool that moves it": ("finish", lambda h, b, r, w: tool(h, r, w, "move_job", id=r.split("/")[1], to="done",
                                                                                version=version(h, r), answer={"note": "so"})),
    "a move while its work is open": ("moves", lambda h, b, r, w: by_hand(h, r, w)),
    "a signature that moves it": ("hand", lambda h, b, r, w: h.sign_record(M(h, w), r, SLIP)),
    "an import": ("hand", lambda h, b, r, w: import_it(h, r, w)),
    "its work cancelled": ("drop", lambda h, b, r, w: h.engine.cancel(M(h, w), h.db.runs.find_one({"record": r, "status": "running"})["id"], "no")),
}


def ready(hub, way, gates, **data):
    """A job where the way starts, in a workflow with these gates on the way out it takes."""
    on = WAYS[way][0]
    flow = job_flow(gates, {"hand": "pass", "moves": "pass", "taken in": "ask"}.get(on, on))
    if on == "moves":
        flow["state"][1]["work"][0]["moves"] = ["working"]
    use(hub, flow)
    if on in ("hand", "taken in"):
        ref = a_job(hub, paint="blue", **data)
        if on == "taken in":
            return ref
        hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
        assert not hub.db.runs.exists({"record": ref, "status": "running"})
        return ref
    ref = to_checking(hub, **data)
    if on in ("finish", "drop"):
        do(hub, "bo", ref, "pass")
    return ref


@pytest.mark.parametrize("way", WAYS)
def test_no_way_goes_round_a_gate_about_the_record(hub, server, way):  # noqa: F811
    act = WAYS[way][1]
    ref = ready(hub, way, [DUE])
    before = facts(hub, ref)
    with pytest.raises((Denied, Invalid)) as e:
        act(hub, server, ref, "una")
    assert "Due has to be filled in" in str(e.value), str(e.value)
    assert facts(hub, ref) == before
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    act(hub, server, ref, "una")   # the very same act, once the gate holds: so it is a way, and the gate is what kept it
    assert stored(hub, ref)["stage"] != before[0]["stage"]


@pytest.mark.parametrize("way", WAYS)
def test_no_way_goes_round_a_gate_about_the_person(hub, server, way):  # noqa: F811
    act = WAYS[way][1]
    ref = ready(hub, way, [{"gate": "named-in", "fields": ["keeper"]}], keeper="finn")
    before = facts(hub, ref)
    with pytest.raises((Denied, Invalid)) as e:
        act(hub, server, ref, "una")
    assert "only someone named in keeper" in str(e.value).lower(), str(e.value)   # (a page says it as a sentence)
    assert facts(hub, ref) == before
    act(hub, server, ref, "finn")
    assert stored(hub, ref)["stage"] != before[0]["stage"]


def by_another(hub, ref, wid):
    """Another workflow moves it: who starts that one is not who makes the move."""
    run = hub.engine.run(hub.engine.start(M(hub, "una"), wid, record=ref)["id"])
    st = run["steps"]["go"]
    if st["state"] == "failed":
        raise Invalid(st["error"])
    assert st["state"] == "done", st


# what no person does: way -> (the flow before the way out with the gate, the act)
BY_ITSELF = {"another workflow finishes its work": lambda hub, ref: by_another(hub, ref, "yard-push"),
             "another workflow writes its state": lambda hub, ref: by_another(hub, ref, "yard-write")}


def a_job_nova_moves(hub, way, gates, **data):
    if way == "another workflow writes its state":   # no work of its own is open: else its state is that work's to write
        use(hub, job_flow(gates))
        ref = a_job(hub, paint="blue", **data)
        hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
        return ref
    flow = job_flow(gates)
    flow["state"][1]["work"] = [a_task("look")]   # a task: no workflow takes a decision
    use(hub, flow)
    return to_checking(hub, **data)


@pytest.mark.parametrize("way", BY_ITSELF)
def test_what_nova_does_by_itself_is_asked_the_gates_about_the_record(hub, way):
    ref = a_job_nova_moves(hub, way, [DUE])
    before = facts(hub, ref)
    with pytest.raises(Invalid, match="Due has to be filled in"):
        BY_ITSELF[way](hub, ref)
    assert facts(hub, ref) == before
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    BY_ITSELF[way](hub, ref)
    assert stored(hub, ref)["stage"] == "working"


@pytest.mark.parametrize("way", BY_ITSELF)
def test_what_nova_does_by_itself_never_passes_a_gate_about_a_person(hub, way):
    ref = a_job_nova_moves(hub, way, [KEEPER], keeper="una")   # una starts it: the move is Nova's all the same
    before = facts(hub, ref)
    with pytest.raises(Invalid, match="nobody is making this move"):
        BY_ITSELF[way](hub, ref)
    assert facts(hub, ref) == before


# what writes a record beside ``Hub.update_record``, and why nothing there takes a way out of a state. A new one goes through
# update_record, or says here why it moves nothing
WRITES = {
    ("nova/hub.py", "Hub.update_record"): "the one write that moves a record: it asks (require_gates)",
    ("nova/hub.py", "Hub.convert_record"): "an upgrade's, and change_kind's, which refuses another state",
    ("nova/permission_lines.py", "_write"): "Nova keeps the lines of Standard's next version in step: never its state",
    ("nova/hub.py", "Hub._place_at"): "where a record is kept, not its state",
    ("nova/hub.py", "Hub._give_code"): "the code of the record above, which had none: never its state",
    ("nova/hub.py", "Hub._parts_follow_scope"): "who may read it",
    ("nova/limits.py", "_write"): "which limits hold for it, beside the record",
    ("nova/limits.py", "renamed"): "which limits hold for it, beside the record",
    ("nova/limits.py", "LimitsMixin.write_limit"): "who may see or change it, beside the record",
    ("nova/limits.py", "LimitsMixin.take_limit_off"): "who may see or change it, beside the record",
    ("nova/limits.py", "LimitsMixin._limit_all_as_said"): "who may see it, as its own fields say, beside the record",
    ("nova/limits.py", "LimitsMixin._limits_of_their_own"): "who may see it, as its own fields said, beside the record",
    ("nova/hub.py", "Hub._scopes_ready"): "columns beside the record that nothing reads any more",
    ("nova/limits.py", "LimitsMixin.open_limit"): "who may see or change it, beside the record",
    ("nova/limits.py", "LimitsMixin._limits_carried"): "who may see or change it, beside the record",
    ("nova/deletion.py", "DeletionMixin._keep_links"): "the links of a deleted record",
    ("nova/deletion.py", "DeletionMixin._back_in_indexes"): "the links of a restored record",
    ("nova/deletion.py", "DeletionMixin._deleted_follow_scope"): "who may read it",
    ("nova/deletion.py", "DeletionMixin._back_to_its_state"): "a restored record takes no way out: it is back where it was",
    ("nova/records.py", "LocalRecordStore.reindex"): "the store's own index",
    ("nova/records.py", "LocalRecordStore.create"): "a new record",
    ("nova/records.py", "LocalRecordStore.person_acted"): "a mark beside the record",
    ("nova/records.py", "LocalRecordStore.pin"): "which workflow it follows",
    ("nova/records.py", "LocalRecordStore.mark_kept"): "a mark beside the record",
    ("nova/records.py", "LocalRecordStore.set_deleted"): "a mark beside the record",
    ("nova/records.py", "LocalRecordStore.give_series"): "its number",
    ("nova/records.py", "LocalRecordStore.give_scopes.put"): "who may read it",
    ("nova/records.py", "LocalRecordStore.give_keys"): "its key",
    ("nova/records.py", "LocalRecordStore.update"): "what every write here goes through: its callers are in this list",
    ("nova/records.py", "LocalRecordStore.place"): "where a record is kept, not its state",
    ("nova/records.py", "LocalRecordStore.moved_over"): "its key and which workflow it follows in the space it was moved to: never its state",
    ("nova/hub.py", "Hub.rewrite_record"): "a pack's upgrade step, keeping a record as its new definitions say it; never one in a final state",
    ("nova/hub.py", "Hub._write_listed"): "its place in a list and the section it is in, a reference: never its state",
    ("nova/approved.py", "put_again"): "what Nova itself keeps in force (the standard permission specification), and leaves in force",
    ("nova/plain.py", "_change_lines"): "an upgrade's: a workflow specification being written names what the one in force now names; its state is what it was",
    ("nova/plain.py", "_take_up"): "a record whose type has a workflow of its own loses the word of plain's state it was in, active, and nothing else",
    ("nova/plain.py", "_move_as_edit"): "an upgrade's: a permission specification being written says what the one in force now says; its state is what it was",
    ("nova/specifications.py", "give"): "the specifications a space follows, references: never its state",
    ("nova/specification_join.py", "_save"): "an upgrade's: a specification says what others said; nothing is written when one answer would differ",
    ("nova/permission_lines.py", "_name.write"): "an upgrade's: a permission specification is given the name of its record specification, not another state",
    ("nova/specification_link.py", "_point"): "an upgrade's: each space names its space specification, a reference, never its state",
    ("nova/space_choice.py", "SpaceChoiceMixin._give_space"): "the permission specification a space follows, a reference, once a second policy owner approved it",
    ("nova/records.py", "LocalRecordStore.assign"): "who has it, not its state",
    ("nova/records.py", "LocalRecordStore.draft_by"): "a mark beside the record: the agent that writes a draft for whoever has it",
    ("nova/records.py", "LocalRecordStore.report"): "who asked for it, not its state",
    ("nova/records.py", "LocalRecordStore.mark_unread"): "a mark beside the record: an agent wrote into it and nobody has read that; not its state",
    ("nova/reporters.py", "ReportersMixin._reporters_ready"): "who asked for an older record, not its state",
    ("nova/records.py", "LocalRecordStore.give_workflow"): "the workflow an older record follows already",
    ("nova/people.py", "PeopleMixin._write_member_record"): "a member's record, which has no states",
    ("nova/definition_records.py", "DefinitionRecordsMixin._keep_definition_records"):
        "where a definition's versions stand already: the gates of its way into force were asked of the version (Hub.approve_refusal)",
    ("nova/module_records.py", "ModuleRecordsMixin._keep_records_of"):
        "what was done with a module already: its review and who puts it in force were asked there (Hub._require_code_review)",
    ("nova/setup_space.py", "SetupSpaceMixin._setup_space_ready"): "the name of the one space Setup, which has no states",
    ("nova/setup_flow.py", "SetupFlowMixin._setup_flow_taken_up"):
        "a specification waiting in a state that Setup's workflow no longer has begins again at the first one: every way on from there asks its gates",
    ("nova/pull_back.py", "PullBackMixin.take_back"): "whoever sent it on: the gates of a way out between the two states are asked (Hub.require_gates)",
    ("nova/revisions.py", "DropRevisionMixin.drop_revision"): "what is in use already is the record again, as it was let through then: nothing of the draft is released",
    ("nova/retype.py", "RetypeMixin._retype_type"): "an upgrade's: the type is renamed",
    ("nova/retype.py", "RetypeMixin._rename_what_is_not_records"): "an upgrade's: the type is renamed",
    ("nova/view_records.py", "ViewRecordsMixin._view_column"): "in which space a view is found, beside the record",
    ("nova/view_records.py", "ViewRecordsMixin._view_goes_by_limit"): "an upgrade's: whom the view is for is its limit; a view has no states",
    ("nova/view_records.py", "ViewRecordsMixin._views_say_types"): "an upgrade's: the views name the type by its new name; a view has no states",
    ("nova/workflow_naming.py", "withdraw"): "a specification sent for review with a workflow goes back to the draft that says what is in force, when that "
                                             "change is declined or taken back: Nova's own, whoever declines, who needs no right to write it",
    ("nova/specifications.py", "take_on"): "which specification a space names; a space's state is not touched",
    ("nova/specification_pick.py", "_point"): "an upgrade's: which specification a space names",
    ("nova/specification_split.py", "_point"): "an upgrade's: which specifications a space names",
    ("nova/seed_owner.py", "_hand_records"): "an imported organization's records are given their owner",
    ("nova/seed_owner.py", "_hand_assigned"): "who has them, not their state",
    ("nova/field_schemes.py", "_write.write"): "an upgrade's: a permission specification says of a field what its access list did; its state is what it was",
    ("modules/dms/pack.py", "upgrade_documents_to_pages"): "an upgrade's",
    ("modules/dms/pack.py", "upgrade_spaces"): "an upgrade's",
    ("modules/dms/pack.py", "upgrade_fields_from_file"): "an upgrade's",
    ("modules/dms/lib/scores.py", "upgrade_fields"): "an upgrade's: a package's score, in the fields its page shows it by, which are a workflow's notes; never "
                                                     "its state",
}


def test_nothing_else_writes_a_record():
    top, found = Path(__file__).resolve().parents[1], set()

    def walk(node, path, name):
        for c in ast.iter_child_nodes(node):
            inside = f"{name}.{c.name}".strip(".") if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else name
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in WRITING \
                    and getattr(c.func.value, "attr", getattr(c.func.value, "id", "")) == "records":
                found.add((path, inside))
            walk(c, path, inside)
    for d in ("nova", "modules", "overlays"):
        for f in sorted((top / d).rglob("*.py")):
            walk(ast.parse(f.read_text()), str(f.relative_to(top)), "")
    assert found - set(WRITES) == set(), "a write of a record that may go round its gates: use Hub.update_record"
    assert set(WRITES) - found == set(), "no longer there"


WRITING = ("update", "set", "replace", "insert", "place", "update_many")


@pytest.mark.parametrize("way", ["a decision", "a signature that moves it", "an agent's work let through"])
def test_a_gate_is_asked_before_anything_is_signed(hub, monkeypatch, way):
    if way == "an agent's work let through":
        use(hub, held_work([DUE]))
        ref = to_checking(hub, due="2026-11-20")
        do(hub, "bo", ref, "pass")
        hub.engine.complete(hub.member("yard-agent"), the_item(hub, ref)["id"], {"outcome": "finish", **ESTIMATE})
        hub.update_record(M(hub, "una"), ref, {"due": None})
        act = lambda: hub.engine.decide(M(hub, "una"), hub.db.items.find_one({"kind": "hold", "status": "open"})["id"], "approve")  # noqa: E731
    else:
        ref = ready(hub, way, [DUE])
        act = lambda: WAYS[way][1](hub, None, ref, "una")  # noqa: E731
    append, signed = hub.track.append, []
    monkeypatch.setattr(hub.track, "append", lambda *a, **k: (signed.append(a[1]) if k.get("signed") else None, append(*a, **k))[1])
    with pytest.raises(Invalid, match="Due has to be filled in"):
        act()
    assert signed == []   # not signed and taken back: never signed
    hub.update_record(M(hub, "bo"), ref, {"due": "2026-11-20"})
    act()
    assert len(signed) == 1


def test_changing_a_records_kind_does_not_move_it(hub):
    use(hub, job_flow([DUE]))
    ref = a_job(hub, paint="blue")
    hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
    before = facts(hub, ref)
    with pytest.raises(Invalid, match="does not move it"):
        hub.change_kind(M(hub, "una"), ref, "BigJob", {"stage": "working"})
    assert facts(hub, ref) == before
    assert hub.change_kind(M(hub, "una"), ref, "BigJob", {})["stage"] == "checking"


# ---------------------------------------------------------------------------------------------- work, step by step
def held_work(gates):
    """The last work done by an agent, and let through by the person who answers for it."""
    flow = job_flow(gates, on="finish")
    flow["state"][2]["work"] = [{"id": "work", "title": "Work", "kind": "task", "risk": "high", "skill": "job-estimate"}]
    return flow


def test_an_agent_is_refused_as_a_person_is_and_who_lets_its_work_through_does_not_stand_in_for_it(hub):
    use(hub, held_work([{"gate": "in-group", "groups": ["shipwright"]}, DUE]))
    ref = to_checking(hub, due="2026-11-20")
    do(hub, "bo", ref, "pass")
    hub.update_record(M(hub, "una"), ref, {"due": None})
    answer = {"outcome": "finish", **ESTIMATE}
    before = facts(hub, ref)
    with pytest.raises(Invalid, match="Due has to be filled in"):
        hub.engine.complete(hub.member("yard-agent"), the_item(hub, ref)["id"], answer)
    with pytest.raises(Invalid, match="Due has to be filled in"):
        tool(hub, ref, "yard-agent", "complete_item", item=the_item(hub, ref)["id"], output=answer)
    assert facts(hub, ref) == before
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    hub.engine.complete(hub.member("yard-agent"), the_item(hub, ref)["id"], answer)
    hold = hub.db.items.find_one({"kind": "hold", "status": "open"})
    assert hold and stored(hub, ref)["stage"] == "working"
    hub.update_record(M(hub, "una"), ref, {"due": None})   # changed while the work waits
    before = facts(hub, ref)
    with pytest.raises(Invalid, match="Due has to be filled in"):
        hub.engine.decide(M(hub, "una"), hold["id"], "approve")
    assert facts(hub, ref) == before
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    hub.engine.decide(M(hub, "una"), hold["id"], "approve")   # a yard lead, no shipwright: the move is the agent's
    assert stored(hub, ref)["stage"] == "done"


def automated(gates, **edge):
    """A job that Nova itself takes on from being checked: a script does the work there."""
    flow = job_flow(gates)
    flow["state"][1]["work"] = [{"id": "weigh", "title": "Weigh it", "kind": "automation", "action": "record.update", "params": {"set": {"hours": 2}}}]
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "back"]
    next(e for e in flow["edge"] if e["id"] == "pass").update(edge)
    return flow


def the_run(hub, ref):
    return hub.db.runs.find_one({"record": ref, "workflow_id": "yard-job"}, sort=[("_id", -1)])


def failed(run):
    return {k: st["error"] for k, st in run["steps"].items() if st["state"] == "failed"}


def test_a_way_out_nova_takes_waits_for_its_gates_and_is_tried_again(hub):
    use(hub, automated([DUE], do=[{"id": "tell", "title": "Colour it", "action": "record.update", "params": {"set": {"paint": "red"}},
                                   "on_fail": "dropped"}]))
    ref = to_checking(hub)   # finishing the work before it is not refused for a gate further on
    run = the_run(hub, ref)
    stuck = failed(run)
    assert len(stuck) == 1 and "Can't take 'Pass': Due has to be filled in." in next(iter(stuck.values()))
    assert stored(hub, ref)["stage"] == "checking" and stored(hub, ref).get("paint") is None   # neither written nor sent where a failure goes
    step = next(iter(stuck))
    hub.engine.retry(M(hub, "una"), run["id"], step)
    assert failed(the_run(hub, ref)) == stuck and stored(hub, ref)["stage"] == "checking"   # asked over, and still not there
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    hub.engine.retry(M(hub, "una"), run["id"], step)
    assert stored(hub, ref)["stage"] == "working" and stored(hub, ref)["paint"] == "red"


def test_what_the_way_out_itself_writes_is_not_asked_over(hub):
    """Asked before its automations run: one that empties the field afterwards does not leave the record half on its way."""
    flow = job_flow([DUE])
    next(e for e in flow["edge"] if e["id"] == "pass")["do"] = [
        {"id": "clear", "title": "Clear the date", "action": "record.update", "params": {"set": {"due": None}}},
        {"id": "paint-it", "title": "Paint it", "action": "record.update", "params": {"set": {"paint": "red"}}}]
    use(hub, flow)
    ref = to_checking(hub, due="2026-11-20")
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working" and stored(hub, ref).get("due") is None and not failed(the_run(hub, ref))
    assert stored(hub, ref)["paint"] == "red"


def test_nothing_on_the_way_out_is_done_before_its_gates_are_asked(hub):
    flow = job_flow([DUE])
    next(e for e in flow["edge"] if e["id"] == "pass")["do"] = [
        {"id": "date-it", "title": "Date it", "action": "record.update", "params": {"set": {"due": "2026-11-20"}}}]
    use(hub, flow)
    ref = to_checking(hub)
    with pytest.raises(Invalid, match="Due has to be filled in"):   # not mended by what the way out would write
        do(hub, "bo", ref, "pass")
    assert stored(hub, ref).get("due") is None


def test_nothing_on_the_way_out_nova_takes_is_done_first(hub):
    use(hub, automated([DUE], do=[{"id": "date-it", "title": "Date it", "action": "record.update", "params": {"set": {"due": "2026-11-20"}}}]))
    ref = to_checking(hub)
    assert stored(hub, ref)["stage"] == "checking" and stored(hub, ref).get("due") is None
    assert "Due has to be filled in" in next(iter(failed(the_run(hub, ref)).values()))


def test_a_record_that_comes_round_again_is_asked_again(hub):
    flow = job_flow([DUE])
    flow["edge"].append({"id": "again", "label": "Again", "from": "working", "to": "asked"})
    use(hub, flow)
    ref = to_checking(hub, due="2026-11-20")
    do(hub, "bo", ref, "pass")
    do(hub, "bo", ref, "again")
    hub.update_record(M(hub, "una"), ref, {"due": None})
    do(hub, "bo", ref)
    with pytest.raises(Invalid, match="Due has to be filled in"):
        do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "checking"


def test_whoever_finishes_the_last_work_takes_the_way_out(hub):
    flow = job_flow([KEEPER], on="finish")
    # its answer is kept by a script first, so the way out is asked of whoever the run says took it, not only as it is given
    flow["state"][2]["work"].append({**a_task("clean"), "save": {"id": "keep", "title": "Keep it", "action": "record.update", "params": {"set": {"paint": "red"}}}})
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "drop"]
    use(hub, flow)
    ref = to_checking(hub, keeper="bo")
    do(hub, "bo", ref, "pass")
    do(hub, "mel", ref, step="work")   # not its keeper, and not the one who takes it on: the other work is still open
    with pytest.raises(Denied, match="only someone named in Keeper"):
        do(hub, "mel", ref, step="clean")
    assert stored(hub, ref)["stage"] == "working"
    do(hub, "bo", ref, step="clean")
    assert stored(hub, ref)["stage"] == "done"


def test_an_answer_that_is_kept_first_is_undone_with_the_refusal(hub):
    """The answer fills the field the gate reads: asked once it is kept, and when it still does not hold nothing of it is."""
    flow = job_flow([DUE], on="finish")
    flow["state"][2]["work"] = [{"id": "work", "title": "Work", "kind": "task", "fields": [{"name": "until", "type": "date"}, {"name": "note", "type": "text"}],
                                 "save": {"id": "keep", "title": "Keep the date", "action": "record.update",
                                          "params": {"set": {"due": "{{work.until}}", "paint": "blue"}}}}]
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "drop"]
    use(hub, flow)
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass")
    before = facts(hub, ref)
    with pytest.raises(Invalid, match="Due has to be filled in"):
        do(hub, "bo", ref)
    assert facts(hub, ref) == before and stored(hub, ref).get("paint") is None
    do(hub, "bo", ref, until="2026-11-20")
    assert stored(hub, ref)["stage"] == "done" and stored(hub, ref)["due"] == "2026-11-20"


def test_who_answers_is_who_takes_the_way_out_also_when_the_answer_is_kept_first(hub):
    flow = job_flow([KEEPER], on="finish")
    flow["state"][2]["work"][0]["save"] = {"id": "keep", "title": "Keep it", "action": "record.update", "params": {"set": {"paint": "red"}}}
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "drop"]
    use(hub, flow)
    ref = to_checking(hub, keeper="bo")
    do(hub, "una", ref, "pass")
    before = facts(hub, ref)
    with pytest.raises(Denied, match="only someone named in Keeper"):
        do(hub, "mel", ref)
    assert facts(hub, ref) == before
    do(hub, "bo", ref)
    assert stored(hub, ref)["stage"] == "done"


def test_an_answer_that_cannot_be_kept_sends_the_record_where_that_says_and_takes_no_way_out(hub):
    flow = job_flow([DUE], on="finish")
    flow["state"][2]["work"][0]["save"] = {"id": "keep", "title": "Keep it", "action": "record.update", "params": {"set": {"paint": "{{work.note}}"}},
                                           "on_fail": "dropped"}
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "drop"]
    use(hub, flow)
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass")
    do(hub, "bo", ref)   # "so" is no colour of paint: it is not kept, and the way out with the gate is not the one taken
    assert stored(hub, ref)["stage"] == "dropped"


def test_a_record_its_work_left_behind_is_not_closed_past_a_gate(hub):
    """A run that ends without moving its record has it put where given-up work goes, unless a gate keeps it from there."""
    use(hub, job_flow([DUE], on="drop"))
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass")
    run = the_run(hub, ref)
    hub.engine._abandon(run, 0, stranded_only=True)
    assert stored(hub, ref)["stage"] == "working"
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    hub.engine._abandon(run, 0, stranded_only=True)
    assert stored(hub, ref)["stage"] == "dropped"


def test_a_new_record_is_not_left_behind_by_what_ends_before_its_own_workflow_begins(tmp_path, monkeypatch):
    """Whatever listens for a new job hears of it first. Its end is not the job's, which nobody but its workflow moves here: nothing is
    written, and the job's own workflow finds it as it was made. Once that has walked it and left it, it is put away as before."""
    hears = {**other_flow("yard-push", "context.set", {"seen": "yes"}), "trigger": {"event": "record.created:Job"}}
    hub = a_yard(tmp_path, monkeypatch, files={"workflows/yard-push.json": hears}, edit=the_yard)
    ref = a_job(hub)
    side = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-push"})
    assert side["status"] == "completed" and the_run(hub, ref)["status"] == "running"
    assert stored(hub, ref)["stage"] == "asked" and hub.db.record_versions.count({"type": "Job", "id": ref.split("/")[1]}) == 1
    assert not hub.db.events.find_one({"action": "record.transitioned", "subject": ref})
    hub.db.runs.set(the_run(hub, ref)["id"], {"status": "completed"})
    hub.engine._abandon(side, 0, stranded_only=True)
    assert stored(hub, ref)["stage"] == "dropped"


def test_an_open_editors_text_is_not_made_a_version_for_a_move_that_is_refused(hub, monkeypatch):
    use(hub, job_flow([DUE]))
    ref = a_job(hub, paint="blue")
    hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
    kept = []
    monkeypatch.setattr("nova.hub.hooks.commits", lambda pack: [lambda *a, **k: kept.append(a)])
    with pytest.raises(Invalid, match="Due has to be filled in"):
        written(hub, ref, "bo")
    assert kept == []


def test_a_way_with_no_gate_between_the_same_states_stays_open(hub):
    flow = job_flow([DUE])
    flow["edge"].append({"id": "wave", "label": "Wave through", "from": "checking", "to": "working"})
    use(hub, flow)
    ref = to_checking(hub)
    with pytest.raises(Invalid, match="Due has to be filled in"):
        do(hub, "bo", ref, "pass")
    do(hub, "bo", ref, "wave")
    assert stored(hub, ref)["stage"] == "working"
    ref = a_job(hub, paint="blue")   # by hand: no gate is on every way there
    hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
    by_hand(hub, ref, "bo")
    assert stored(hub, ref)["stage"] == "working"


def test_a_workflow_with_no_gates_is_asked_nothing(hub, monkeypatch):
    monkeypatch.setattr(type(hub), "_all_hold", lambda *a: pytest.fail("asked"))
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass")
    hub.engine.cancel(M(hub, "una"), the_run(hub, ref)["id"], "no")
    assert stored(hub, ref)["stage"] == "dropped"


# ------------------------------------------------------------------------------------------------- what is offered
def page(hub, base, who, ref):
    code, text = follow(base, f"/records/{ref}", token(hub, who))
    assert code == 200, text
    return text


def greyed(text, label) -> bool:
    """Whether the record's strip draws the way out as one that can't be taken yet, with the line that says why."""
    return bool(re.search(rf'<button type="button" class="secondary" aria-disabled="true" aria-describedby="[\w-]+">{label}</button>', text))


def test_a_way_out_that_is_not_yours_is_not_offered_and_the_page_says_whose_it_is(hub, server):  # noqa: F811
    use(hub, job_flow([KEEPER]))
    ref = to_checking(hub, keeper="bo")
    item, step = the_item(hub, ref), hub.workflow("yard-job")[0].step("check")
    run = the_run(hub, ref)
    assert hub.engine.open_outcomes(run, step, M(hub, "bo"), item) == ["pass", "back"]
    assert hub.engine.open_outcomes(run, step, M(hub, "mel"), item) == ["back"]
    mine, theirs = page(hub, server, "bo", ref), page(hub, server, "mel", ref)
    assert ">Pass…</a>" in mine and "only someone named in Keeper" not in mine
    assert ">Pass…</a>" not in theirs and ">Send back…</a>" in theirs and 'aria-disabled="true"' not in theirs
    assert "Pass: only someone named in Keeper makes this move." in theirs and "Bo Zwicker makes" not in theirs
    assert theirs.count("only someone named in Keeper") == 1   # not again among the moves by hand: it is the same move
    flow = job_flow([KEEPER], on="finish")   # the state's one way out: no choice, a button all the same
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "drop"]
    use(hub, flow)
    ref = to_checking(hub, keeper="bo")
    do(hub, "bo", ref, "pass")
    mine, theirs = page(hub, server, "bo", ref), page(hub, server, "mel", ref)
    assert ">Finish…</a>" in mine and ">Finish…</a>" not in theirs and 'aria-disabled="true"' not in theirs   # nor grey: it never opens to them
    assert "Finish: only someone named in Keeper makes this move." in theirs


def test_a_way_out_that_waits_for_the_record_is_grey_with_what_it_waits_for(hub, server):  # noqa: F811
    use(hub, job_flow([DUE]))
    ref = to_checking(hub)
    text = page(hub, server, "bo", ref)
    assert greyed(text, "Pass") and ">Pass…</a>" not in text
    assert "Pass: Due has to be filled in." in text
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    text = page(hub, server, "bo", ref)
    assert ">Pass…</a>" in text and "Due has to be filled in" not in text


def test_a_way_out_made_on_the_press_waits_for_its_gate_too(hub, server):  # noqa: F811
    """Work that asks for nothing ends on the press of its button: a button there is none of while the gate is shut."""
    flow = job_flow([DUE], on="finish")
    flow["state"][2]["work"] = [{"id": "work", "title": "Work", "kind": "task", "persons_only": True}]
    flow["edge"] = [e for e in flow["edge"] if e["id"] != "drop"]
    use(hub, flow)
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass")
    text = page(hub, server, "bo", ref)
    assert greyed(text, "Finish") and "Finish: Due has to be filled in." in text
    item = the_item(hub, ref)["id"]
    before = facts(hub, ref)
    with pytest.raises(Invalid, match="Due has to be filled in"):   # as a page drawn before would send it
        form(hub, server, ref, "bo", f"/items/{item}/complete")
    assert facts(hub, ref) == before
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    text = page(hub, server, "bo", ref)
    assert ">Finish</button>" in text and not greyed(text, "Finish")
    form(hub, server, ref, "bo", f"/items/{item}/complete")
    assert stored(hub, ref)["stage"] == "done"


def test_a_move_by_hand_a_gate_keeps_is_listed_with_why(hub):
    use(hub, job_flow([DUE]))
    ref = a_job(hub, paint="blue")
    hub.update_record(M(hub, "bo"), ref, {"stage": "checking"})
    moves = lambda: hub.transition_screen(M(hub, "bo"), ref)  # noqa: E731
    assert [m["to"] for m in moves()["may"]] == [] and "Due has to be filled in" in moves()["may_not"][0]["why"]
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    assert [m["to"] for m in moves()["may"]] == ["working"]


def test_a_board_offers_no_way_a_gate_keeps_shut_and_the_record_says_why(hub):
    use(hub, job_flow([DUE], on="back"))
    ref, bo = to_checking(hub), M(hub, "bo")
    rt = hub.record_type("Job")
    ways = lambda: App(hub, dev=False)._edge_moves(rt, stored(hub, ref), bo)  # noqa: E731
    kept = lambda: [m["why"] for m in hub.transition_screen(bo, ref)["may_not"] if m["to"] == "asked"]  # noqa: E731
    assert "asked" not in ways() and kept() == ["Due has to be filled in"]
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})
    assert "asked" in ways() and kept() == []
