"""A workflow says what each of its states does to what is kept in a package (``contents``), which signatures may be given there
(``signatures``), and that a way into a state asks for one (the gate ``signed``) (#768). The binder, its sections and leaves are
those of ``test_package_folder.py``."""
import json

import pytest

from conftest import M, item_for, snapshot_hub
from nova.hub import Denied, Invalid
from nova import workflows as wfmod
from nova.states import compile_states
from nova.web.server import App
from test_check_together import in_force
from test_core_is_neutral import NEUTRAL
from test_package_folder import BINDER, _build, binder, edit, leaf, move, ref, runs_of, sign, state
import tomllib

SIGNED = [{"gate": "signed", "count": 1, "meaning": "approved"}]


def _edge(eid, frm, to, **more):
    return {"id": eid, "label": eid.replace("-", " ").capitalize(), "from": frm, "to": to, **more}


def flow(**said) -> dict:
    """The binder's workflow, every way taken by hand."""
    states = [{"id": "drafting", "contents": "open", **said.get("drafting", {})},
              {"id": "review", "contents": "locked", "signatures": ["approved"], **said.get("review", {})},
              {"id": "released", "contents": "let_go", **said.get("released", {})},
              {"id": "closed", "contents": "frozen", "terminal": True, **said.get("closed", {})}]
    return {"id": "binder-holds", "title": "Hold the binder", "record": "Binder", "start": {"to": "drafting"},
            "state": [{**s, "label": s["id"].capitalize()} for s in states],
            "edge": [_edge("send", "drafting", "review"), _edge("back", "review", "drafting"),
                     _edge("release", "review", "released", gates=SIGNED), _edge("revise", "released", "drafting"),
                     _edge("close", "drafting", "closed", gates=SIGNED), _edge("close-released", "released", "closed")]}


def bare_type() -> dict:
    """The binder's type with no state of its own."""
    doc = tomllib.loads(BINDER)
    del doc["lifecycle"]
    doc["field"] = [f for f in doc["field"] if f["name"] != "status"]
    doc["workflow"] = {"id": "binder-holds"}
    doc["package"] = {"contents": doc["package"]["contents"], "signed": "approved"}
    return doc


def _say(h, kind: str, doc: dict) -> None:
    if kind == "type":
        h.approve(M(h, "finn"), kind, doc["id"], h.propose(kind, M(h, "una"), json.dumps(doc), "holds")["version"])
    else:
        try:
            version = h.propose_workflow(M(h, "una"), json.dumps(doc))["version"]
        except Invalid as exc:
            raise AssertionError(exc.problems) from None
        h.approve_workflow(M(h, "finn"), doc["id"], version)


def _yard(h):
    _build(h)
    _say(h, "type", bare_type())
    _say(h, "workflow", flow())


@pytest.fixture
def yard(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("workflow-holds", NEUTRAL, _yard)


def test_what_is_in_it_is_held_as_the_state_of_its_workflow_says(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    edit(h, a, {"title": "Open"})
    move(h, b, "review")
    with pytest.raises(Invalid, match="not changed while it is"):
        edit(h, a, {"title": "Locked"})
    sign(h, b)
    move(h, b, "released")
    move(h, b, "closed")
    with pytest.raises(Invalid, match="not changed while it is"):
        edit(h, a, {"title": "Frozen"})
    other = binder(h, "Other file")
    kept = leaf(h, other)
    move(h, other, "review")
    sign(h, other)
    move(h, other, "released")
    edit(h, kept, {"title": "Let go"})


def test_every_way_into_a_state_one_way_asks_a_signature_for_asks_it(yard):
    h = yard
    b, other = binder(h), binder(h, "Other file")
    a = leaf(h, b)
    with pytest.raises((Invalid, Denied), match="must be signed 'approved' before it is"):
        move(h, b, "closed")
    move(h, b, "review")
    with pytest.raises((Invalid, Denied), match="must be signed 'approved' before it is"):
        move(h, b, "released")
    sign(h, b)
    move(h, b, "released")
    edit(h, a, {"title": "Changed since"})                            # what was signed is no longer what is there
    with pytest.raises((Invalid, Denied), match="must be signed 'approved' again"):
        move(h, b, "closed")                                          # that way lists no gate itself
    with pytest.raises(Exception, match="(?i)sign"):
        sign(h, other)                                                # it is given where its workflow's state lists it
    assert state(h, b) == "released" and a


def test_a_workflow_written_before_the_type_let_its_states_go_holds_and_asks_as_the_type_did(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")

    def build(h):
        _build(h)
        old = flow()
        for st in old["state"]:
            st.pop("contents", None), st.pop("signatures", None)
        for e in old["edge"]:
            e.pop("gates", None)
        typed = tomllib.loads(BINDER)
        typed["workflow"] = {"id": "binder-holds"}
        typed["signature"][0]["states"] = ["review"]
        _say(h, "type", typed)
        _say(h, "workflow", old)
        _say(h, "type", bare_type())
        # (approved in the same second as the type let its states go: it was there before)
        at = h.db.type_versions.find_one({"type_id": "Binder", "status": "active"})["approved_at"]
        h.db.workflow_versions.update({"workflow_id": "binder-holds"}, {"$set": {"approved_at": at, "created_at": at}})

    h = snapshot_hub("workflow-holds-before", NEUTRAL, build)
    b = binder(h)
    a = leaf(h, b)
    move(h, b, "review")
    with pytest.raises(Invalid, match="not changed while it is"):
        edit(h, a, {"title": "Locked"})
    with pytest.raises((Invalid, Denied), match="must be signed 'approved' before it is"):
        move(h, b, "released")
    sign(h, b)
    move(h, b, "released")
    other = binder(h, "Other file")
    with pytest.raises(Exception, match="(?i)sign"):
        sign(h, other)                                                # still only where the type let it be given


@pytest.mark.parametrize("change,why", [
    ({"state": "drafting", "say": {"contents": "shut"}}, "contents is what the state does"),
    ({"state": "review", "say": {"contents_go_on": True}}, "said beside"),
    ({"state": "review", "say": {"signatures": "approved"}}, "a list of the meanings"),
    ({"edge": "send", "say": {"escalation": "yes"}}, "escalation is true or false"),
    ({"edge": "send", "say": {"out_of_use": "then"}}, "out_of_use is"),
    ({"edge": "send", "say": {"drop_revision": {"clear": []}}}, "to the one that is in force"),
])
def test_what_these_keys_cannot_say(change, why):
    doc = flow()
    if "state" in change:
        next(s for s in doc["state"] if s["id"] == change["state"]).update(change["say"])
    else:
        next(e for e in doc["edge"] if e["id"] == change["edge"]).update(change["say"])
    problems: list = []
    compile_states(doc, problems)
    assert any(why in str(p) for p in problems), problems


def test_contents_and_signatures_are_refused_where_the_type_has_neither(yard):
    h = yard
    doc = {"id": "leaf-holds", "title": "Leaf", "record": "Leaf", "start": {"to": "draft"},
           "state": [{"id": "draft", "label": "Draft", "contents": "locked", "signatures": ["approved"]},
                     {"id": "final", "label": "Final", "terminal": True}],
           "edge": [_edge("finish", "draft", "final")]}
    with pytest.raises(Invalid) as refused:
        h.propose_workflow(M(h, "una"), json.dumps(doc))
    said = " ".join(refused.value.problems)
    assert "keeps no records of its own" in said and "has no signature 'approved'" in said


# ------------------------------------------------------------------------------- the signature given by the decision itself
def test_a_decision_that_signs_meets_the_gate_on_its_way_out(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")

    def build(h):
        _build(h)
        _say(h, "type", bare_type())
        _say(h, "workflow", flow(review={"work": [{"id": "approve", "title": "Release it", "kind": "gate",
                                                   "meaning": "approved", "unsigned": ["back"]}]}))

    h = snapshot_hub("workflow-holds-decided", NEUTRAL, build)
    b = binder(h)
    move(h, b, "review")
    (run,) = [r for r in runs_of(h, b) if r["workflow_id"] == "binder-holds"]
    h.engine.decide(M(h, "finn"), item_for(h, run, "approve"), "release")
    assert state(h, b) == "released"


# ------------------------------------------------------------------------------------ what a way says besides its move
def said_type() -> dict:
    doc = bare_type()
    doc["field"] += [{"name": "keeper", "type": "member"}, {"name": "note", "type": "string"},
                     {"name": "closed_on", "type": "date"},
                     {"name": "replaced_by", "type": "reference", "target": ["Binder"], "rel": "replaced by"}]
    doc["screen"] = [{"id": "send-it", "tab": [{"label": "Sending", "fields": ["note"]}]}]
    return doc


def said_flow() -> dict:
    doc = flow(released={"in_force": True, "locked": True})
    by = {e["id"]: e for e in doc["edge"]}
    by["send"].update(screen="send-it", escalation=True, gates=[{"gate": "named-in", "fields": ["keeper"]}])
    by["back"]["writes"] = "yard.nothing"
    by["close"]["out_of_use"] = by["close-released"]["out_of_use"] = {"on": "closed_on", "by": "replaced_by"}
    doc["edge"].append(_edge("drop", "drafting", "released", drop_revision={"clear": []},
                             gates=[{"gate": "in-group", "groups": ["dock-office"]}]))
    return doc


@pytest.fixture
def said(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")

    def code(h):                                                      # the code one way names: it writes nothing
        monkeypatch.setitem(h.pack.writes, "yard.nothing", lambda record: {})

    def build(h):
        _build(h)
        code(h)
        _say(h, "type", said_type())
        _say(h, "workflow", said_flow())

    h = snapshot_hub("workflow-holds-said", NEUTRAL, build)
    code(h)
    return h


def test_a_move_made_by_hand_asks_its_screen_and_the_escalation_group_may_take_it(said):
    h = said
    lc = h.record_type("Binder").lifecycle
    send = next(t for t in lc["transition"] if t.get("edge") == "send")
    assert send["screens"] == ["send-it"]
    assert next(t for t in lc["transition"] if t.get("edge") == "back")["writes"] == "yard.nothing"
    assert lc["obsolete"] == {"states": ["closed"], "on": "closed_on", "by": "replaced_by"}
    b = binder(h, keeper=h.member("bo")["id"])
    with pytest.raises((Invalid, Denied), match="only someone named in"):
        move(h, b, "review", who="mel")
    move(h, b, "review")                                              # una is in the escalation group
    assert state(h, b) == "review"


def test_a_revision_is_dropped_by_whom_the_ways_gates_name(said):
    h = said
    b = binder(h, keeper=h.member("bo")["id"])
    move(h, b, "review")
    sign(h, b)
    move(h, b, "released")
    move(h, b, "drafting")
    with pytest.raises(Denied, match="may drop a revision"):
        h.drop_revision(M(h, "una"), ref(b), "opened by mistake")
    assert state(h, b) == "drafting"
    h.drop_revision(M(h, "mel"), ref(b), "opened by mistake")
    assert state(h, b) == "released"


def test_the_proposer_and_the_approver_read_what_no_state_or_way_does(yard):
    h = yard
    quiet = flow()
    for st in quiet["state"]:
        st.pop("contents", None), st.pop("signatures", None)
    for e in quiet["edge"]:
        e.pop("gates", None)
    wf = wfmod.parse(json.dumps(quiet))
    said = h.holds_unsaid(wf)
    assert "No state of this workflow locks what a binder holds." in said and "No way asks for its signature." in said
    assert set(said) <= set(h.agent_impact_of(None, wf))
    assert set(said) <= set(App(h)._draft_warnings(json.dumps(quiet)))   # its proposer, in the editor
    assert not any("locks" in x or "asks for its signature" in x for x in h.holds_unsaid(wfmod.parse(json.dumps(flow()))))
    nowhere = flow()
    for st in nowhere["state"]:
        st["signatures"] = []
    assert any("can be given in no state" in x for x in h.holds_unsaid(wfmod.parse(json.dumps(nowhere))))


def test_a_way_that_writes_by_code_that_is_not_there_is_refused_when_proposed(yard):
    doc = flow()
    doc["edge"][0]["writes"] = "binder.no-such-code"
    with pytest.raises(wfmod.DefinitionError) as refused:
        yard.check_workflow(json.dumps(doc))
    assert any("there is no code 'binder.no-such-code'" in p for p in refused.value.problems)


# ------------------------------------------------------------------------- approved in the second the type let its states go
def _quiet() -> dict:
    """The binder's workflow as one written before: it says nothing of what is held or signed."""
    old = flow()
    for st in old["state"]:
        st.pop("contents", None), st.pop("signatures", None)
    for e in old["edge"]:
        e.pop("gates", None)
    return old


def _typed() -> dict:
    typed = tomllib.loads(BINDER)
    typed["workflow"] = {"id": "binder-holds"}
    typed["signature"][0]["states"] = ["review"]
    return typed


def _in_one_second(name: str, *, order: str, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")

    def build(h):
        _build(h)
        _say(h, "type", _typed())
        if order == "together":
            items = [{"kind": k, "id": d["id"], "source": json.dumps(d)} for k, d in (("type", bare_type()), ("workflow", _quiet()))]
            h.approve_together(M(h, "finn"), h.propose_together(M(h, "una"), items)["together"])
        else:
            for kind in ("workflow", "type") if order == "before" else ("type", "workflow"):
                _say(h, kind, _quiet() if kind == "workflow" else bare_type())
        at = "2026-01-02T09:00:00Z"
        h.db.type_versions.update({"type_id": "Binder", "status": "active"}, {"$set": {"approved_at": at}})
        h.db.workflow_versions.update({"workflow_id": "binder-holds"}, {"$set": {"approved_at": at, "created_at": at}}, many=True)

    return snapshot_hub(name, NEUTRAL, build)


def _lent(h) -> tuple[bool, bool]:
    """Whether what is in a binder in review is locked, and whether the type's own move by hand is there."""
    h._defs_reset()
    rt = h.record_type("Binder")
    return h.package_hold(rt, "review") == "locked", any(t.get("label") == "Send for review" for t in rt.lifecycle["transition"])


def test_a_workflow_approved_first_in_that_second_is_lent_the_locks_and_the_moves(monkeypatch):
    assert _lent(_in_one_second("one-second-before", order="before", monkeypatch=monkeypatch)) == (True, True)


def test_one_approved_after_the_type_in_that_second_is_lent_nothing(monkeypatch):
    assert _lent(_in_one_second("one-second-after", order="after", monkeypatch=monkeypatch)) == (False, False)


def test_two_approved_together_count_as_after(monkeypatch):
    assert _lent(_in_one_second("one-second-together", order="together", monkeypatch=monkeypatch)) == (False, False)


def test_where_an_approval_is_not_on_the_track_the_locks_are_lent_and_no_move_by_hand(monkeypatch):
    h = _in_one_second("one-second-untracked", order="before", monkeypatch=monkeypatch)
    trusted = h.track.trusted
    monkeypatch.setattr(h.track, "trusted", lambda flt, **kw: [] if flt.get("action") == "type.approved" else trusted(flt, **kw))
    assert _lent(h) == (True, False)
