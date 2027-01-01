"""The rest of the gates Nova brings (#603, phase 2): what each asks, for one that holds and one that does not. What can be
asked of plain data is, through the one function that asks a gate (``edge_refusal``) over a hub that is only that; what reads a
record's history, its signatures or what it is under is asked of the yard."""
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from conftest import M, scheme_delete
from gates_yard import FIELDS, a_yard, job_flow, job_type
from test_gates_asked import KEEPER, by_another, do, facts, other_flow, stored, use
from test_gates_asked import a_job as job_of

from nova import acting, gates, schema
from nova.hub import EVERYONE, Denied, Invalid

MORE = [{"name": "start", "label": "Start", "type": "date"}, {"name": "team", "label": "Team", "type": "string"},
        {"name": "order", "label": "Order no.", "type": "string"}, {"name": "met", "label": "Met", "type": "datetime"}]


# --------------------------------------------------------------------------------------------- asked of plain data
@pytest.mark.parametrize("pattern, fits, not_", [
    ("PO-####", ["PO-0042"], ["PO-42", "PO-00423", "PO-004a", "po-0042", "xPO-0042"]),
    ("*-##", ["-07", "A-1-07"], ["A-1-7", "A-1-070"]), ("A*B*C", ["ABC", "AxBBxC"], ["ACB", "AxBx", "ABCx"]),
    ("?x", ["ax", "xx"], ["x", "axx"]), ("*", ["", "anything"], []), ("", [""], ["x"]), ("a*a", ["aa"], ["a"]),
    ("a.c", ["a.c"], ["abc"])])
def test_a_pattern_is_a_digit_a_character_or_any_number_of_them(pattern, fits, not_):
    assert [t for t in fits + not_ if gates.fits(pattern, t)] == fits


def test_no_pattern_is_slow_to_read(monkeypatch):
    looked = []
    monkeypatch.setattr(gates, "zip", lambda *a: looked.append(1) or zip(*a), raising=False)
    assert not gates.fits("*a" * 12 + "b", "a" * 300)   # a regular expression that says this tries each way to share the a's out
    assert len(looked) < 1000


@pytest.mark.parametrize("day, how, other, days, holds", [
    ("2026-11-20", "before", "2026-11-21", None, True), ("2026-11-20", "before", "2026-11-20", None, False),
    ("2026-11-21", "after", "2026-11-20", None, True), ("2026-11-20", "after", "2026-11-20", 0, False),
    ("2026-11-20", "before", "2026-11-23", 3, True), ("2026-11-21", "before", "2026-11-23", 3, False),
    ("2026-11-23", "after", "2026-11-20", 3, True), ("2026-11-22", "after", "2026-11-20", 3, False),
    ("2026-11-22", "within", "2026-11-20", 2, True), ("2026-11-18", "within", "2026-11-20", 2, True), ("2026-11-17", "within", "2026-11-20", 2, False),
    ("2026-11-20T23:30", "before", "2026-11-21T00:10", None, True), ("2026-11-20T08:00", "before", "2026-11-20T09:00", None, False),
    (None, "before", "2026-11-20", None, False), ("2026-11-20", "after", None, None, False), (None, "within", None, 9, False)])
def test_two_dates_are_compared_by_the_day(day, how, other, days, holds):
    assert gates.date_holds(day, how, other, days) is holds


class Asks(gates.GatesMixin):
    """A hub that is what a gate on plain data reads: a type, who is in which group, and today."""
    former_checks = lambda self, rt: []   # no types' history here
    pack = None
    # nothing is kept from one question to the next, and no earlier version of the type had another field
    _worked_out = lambda self, key, work: {} if key[0] == "fields had" else work()
    db = SimpleNamespace(get_setting=lambda key: None)   # no field was ever in an access list of its own
    engine = SimpleNamespace(now=lambda: datetime(2026, 11, 20, 9, 0))
    groups = {"una": ["yard-lead"], "bo": ["shipwright"], "yard-agent": ["shipwright"]}
    names = {"yard-lead": "Yard lead", "shipwright": "Shipwright"}

    def __init__(self):
        job = job_type(field=[*FIELDS, *MORE])
        self.job = schema.parse(json.dumps({k: v for k, v in job.items() if k not in ("workflow", "lifecycle", "part_of")}))
        self.key_asked: list = []

    def key_for(self, member, groups):   # the organization's key: nobody here holds it
        self.key_asked.append((member["id"], groups))
        return False

    def record_type(self, t):
        return self.job

    def roles_of(self, mid):
        return self.groups.get(mid, [])

    def role(self, rid):
        return {"id": rid, "name": self.names[rid]}

    def role_name(self, rids):
        return " or ".join(self.names[r] for r in rids) + " group"

    def says(self, gate, who="una", kind="person", **record):
        rec = {"resourceType": "Job", "id": "1", "what": "Antifoul", **record}
        no = self.edge_refusal(who and {"id": who, "kind": kind}, None, {"gates": [gate]}, "Job/1", rec, rec)
        return None if no is None else (no.words, no.never)


@pytest.mark.parametrize("gate, holds, not_, words", [
    ({"field": "hours", "is": "above", "value": 4}, {"hours": 4.5}, {"hours": 4}, "Hours has to be above 4"),
    ({"field": "due", "is": "below", "value": "2026-12-01"}, {"due": "2026-11-30"}, {"due": "2026-12-01"}, "Due has to be below 2026-12-01"),
    ({"field": "hours", "is": "below", "value": 4}, {"hours": 0}, {}, "Hours has to be below 4"),
    ({"field": "order", "is": "matches", "value": "PO-###"}, {"order": "PO-118"}, {"order": "118"}, "Order no. has to look like PO-###"),
    ({"field": "order", "is": "matches", "value": "*"}, {"order": "x"}, {}, "Order no. has to look like *"),   # empty looks like nothing
    ({"field": "helpers", "is": "one"}, {"helpers": ["bo"]}, {"helpers": ["bo", "mel"]}, "Helpers has to hold exactly one"),
    ({"field": "parts", "is": "one"}, {"parts": [{"part": "cleat"}]}, {}, "Parts has to hold exactly one")])
def test_what_more_can_be_asked_of_a_field(gate, holds, not_, words):
    hub = Asks()
    assert hub.says({"gate": "field-value", **gate}, **holds) is None
    assert hub.says({"gate": "field-value", **gate}, **not_) == (words, False)


@pytest.mark.parametrize("gate, holds, not_, words", [
    ({"field": "due", "is": "before", "than": "start"}, {"due": "2026-11-01", "start": "2026-11-02"}, {"due": "2026-11-02", "start": "2026-11-02"},
     "Due has to be before Start"),
    ({"field": "due", "is": "after"}, {"due": "2026-11-21"}, {"due": "2026-11-20"}, "Due has to be after today"),   # the clock is stopped
    ({"field": "due", "is": "after", "days": 1}, {"due": "2026-11-21"}, {}, "Due has to be at least 1 day after today"),
    ({"field": "met", "is": "within", "days": 14}, {"met": "2026-11-06T17:00"}, {"met": "2026-11-05T17:00"}, "Met has to be within 14 days of today")])
def test_a_date_is_asked_against_another_or_today(gate, holds, not_, words):
    hub = Asks()
    assert hub.says({"gate": "date-compared", **gate}, **holds) is None
    assert hub.says({"gate": "date-compared", **gate}, **not_) == (words, False)


def test_a_field_may_name_the_group():
    hub, gate = Asks(), {"gate": "in-group", "fields": ["team"]}
    assert hub.says(gate, team="yard-lead") is hub.says(gate, team=" yard Lead ") is None   # by its id or its name
    word = "only someone in the group named in Team makes this move"
    assert hub.says(gate, team="shipwright") == hub.says(gate) == hub.says(gate, team=EVERYONE) == (word, True)
    either = {**gate, "groups": ["yard-lead"]}
    hub.key_asked.clear()
    assert hub.says(either) is hub.says(either, "bo", team="shipwright") is None and hub.key_asked == []   # a group of theirs is enough
    assert hub.says(either, "bo") == ("only the Yard lead group or someone in the group named in Team makes this move", True)
    assert hub.key_asked == [("bo", ["yard-lead"])]


def test_only_a_person_by_their_own_hand():
    hub, gate = Asks(), {"gate": "a-person"}
    assert hub.says(gate) is None
    no = ("Only a person makes this move", True)
    assert hub.says(gate, "yard-agent", "agent") == hub.says(gate, "dock-portal", "service") == no
    token = acting._ACTING.set((("una", "a chat"),))   # a model acts for una here
    try:
        assert hub.says(gate) == no
    finally:
        acting._ACTING.reset(token)


def test_nobody_by_hand_lets_nova_alone_through():
    hub, gate = Asks(), {"gate": "only-nova"}
    assert hub.says(gate, None) is hub.says(gate, "nova", "automation") is None
    assert hub.says(gate) == hub.says(gate, "yard-agent", "agent") == ("only Nova makes this move, by itself", True)


# --------------------------------------------------------------------------------------------- asked of the yard
UNDER = {"name": "under", "label": "Under", "type": "reference", "target": ["Job"], "rel": "under"}
SLIP = "Passed at the slip"
FITTING = {"id": "Fitting", "key": "FIT", "label": "Fitting", "plural": "Fittings", "scheme": "yardwork", "owner": ["Job"], "title": "{what}",
           "field": [{"name": "what", "required": True}, {"name": "state", "type": "choice", "choices": ["open", "fitted"]}],
           "lifecycle": {"field": "state", "initial": "open", "abandoned": {"open": "open"}}, "workflow": {"id": "fitting"}}


def fitting_flow(gate=None):
    edge = {"id": "fit", "label": "Fit it", "from": "open", "to": "fitted", **({"gates": [gate]} if gate else {})}
    return {"id": "fitting", "title": "Fitting", "record": "Fitting", "start": {"to": "open"}, "edge": [edge],
            "state": [{"id": "open", "label": "Open", "work": [{"id": "fit-it", "title": "Fit it", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]},
                      {"id": "fitted", "label": "Fitted", "terminal": True}]}


FILES = {"types/Fitting.json": FITTING, "workflows/fitting.json": fitting_flow(),
         "workflows/yard-push.json": other_flow("yard-push", "record.advance", {"ref": "{{run.record}}", "to": "working"})}


def the_yard(doc):
    doc["access"]["workflows"]["yard-push"] = {"start": ["yard-lead"]}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    job = job_type(field=[*FIELDS, UNDER], parent="under", signature=[{"meaning": SLIP}, {"meaning": "Seen"}])
    return a_yard(tmp_path_factory.getbasetemp() / "stock", monkeypatch, key="gates-stock", job=job, files=FILES, edit=the_yard)


def checking(hub, **data):
    ref = job_of(hub, **data)
    do(hub, "bo", ref)
    return ref


def refused(hub, act, ref, kind=Invalid) -> str:
    before = facts(hub, ref)
    with pytest.raises(kind) as e:
        act()
    assert facts(hub, ref) == before
    return str(e.value)


def test_a_field_changed_since_the_record_came_here(hub):
    use(hub, job_flow([{"gate": "field-value", "field": "due", "is": "changed"}]))
    ref = checking(hub, due="2026-11-20")
    hub.update_record(M(hub, "una"), ref, {"hours": 2})
    passed = lambda: do(hub, "una", ref, "pass")  # noqa: E731
    word = "Can't take 'Pass': Due has to be changed first: it is as it was when the record came here."
    assert refused(hub, passed, ref) == word
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-27"})
    do(hub, "una", ref, "back")                                    # and round again: what was changed before does not count
    do(hub, "bo", ref)
    assert refused(hub, passed, ref) == word
    hub.update_record(M(hub, "una"), ref, {"due": "2026-11-20"})   # what it said the first time is a change now
    passed()
    assert stored(hub, ref)["stage"] == "working"


def test_what_it_is_under_is_in_a_state(hub):
    use(hub, job_flow([{"gate": "place-in-state", "states": ["working", "done"]}], on="finish"))
    top = checking(hub)
    mine = checking(hub, under={"reference": top})
    do(hub, "una", mine, "pass")
    finish = lambda: do(hub, "bo", mine, "finish")  # noqa: E731
    word = "Can't take 'Finish': what it is under has to be in “Being worked on” or “Done”."
    assert refused(hub, finish, mine) == word
    do(hub, "una", top, "pass")
    hub.update_record(M(hub, "una"), mine, {"under": None})
    assert refused(hub, finish, mine) == word                      # under no job, only under its berth holder, which goes through no states
    hub.update_record(M(hub, "una"), mine, {"under": {"reference": top}})
    finish()
    assert stored(hub, mine)["stage"] == "done"


def test_what_it_is_under_may_be_what_owns_it(hub):
    use(hub, fitting_flow({"gate": "place-in-state", "states": ["checking"]}))
    job = job_of(hub)
    cleat = f"Fitting/{hub.create_record(M(hub, 'una'), 'Fitting', {'what': 'A cleat', 'owned_by': {'reference': job}})['id']}"
    assert "has to be in “Checking”" in refused(hub, lambda: do(hub, "bo", cleat), cleat)
    do(hub, "bo", job)
    do(hub, "bo", cleat)
    assert stored(hub, cleat)["state"] == "fitted"


def test_it_is_signed_by_so_many_of_a_group(hub):
    use(hub, job_flow([{"gate": "signed", "count": 2, "groups": ["yard-lead", "shipwright"], "meaning": SLIP}]))
    ref = checking(hub)
    passed = lambda: do(hub, "una", ref, "pass")  # noqa: E731
    word = "it has to be signed by 2 people of the "
    assert word in (said := refused(hub, passed, ref)) and said.endswith(f"as '{SLIP}', as it stands now."), said
    hub.sign_record(M(hub, "una"), ref, SLIP)
    hub.sign_record(M(hub, "una"), ref, "Seen")                    # one person, however often
    hub.sign_record(M(hub, "mel"), ref, SLIP)                      # of another group
    hub.sign_record(M(hub, "bo"), ref, "Seen")                     # as something else
    assert word in refused(hub, passed, ref)
    hub.sign_record(M(hub, "bo"), ref, SLIP)
    hub.update_record(M(hub, "una"), ref, {"hours": 3})            # signed as it was: nobody has signed this
    assert word in refused(hub, passed, ref)
    for who in ("una", "finn"):
        hub.sign_record(M(hub, who), ref, SLIP)
    passed()
    assert stored(hub, ref)["stage"] == "working"


def test_a_decision_is_a_signature_too(hub):
    use(hub, job_flow([{"gate": "signed", "count": 1, "meaning": "I checked this job"}], on="finish"))
    ref = checking(hub)
    do(hub, "bo", ref, "pass")
    do(hub, "bo", ref, "finish")
    assert stored(hub, ref)["stage"] == "done"


def test_only_who_may_edit_or_approve_it(hub):
    hub.authz.write([("exit:yard-job/pass", "taker", "group:yard-lead#member"), ("exit:yard-job/back", "taker", "group:yard-lead#member")])
    hub._defs_reset()
    use(hub, job_flow([{"gate": "may", "may": "approve"}], on="finish"))
    ref = checking(hub)
    do(hub, "una", ref, "pass")
    assert "only someone who may approve it makes this move" in refused(hub, lambda: do(hub, "bo", ref, "finish"), ref, Denied)
    do(hub, "finn", ref, "finish")
    use(hub, job_flow([{"gate": "may", "may": "edit"}]))
    ref = checking(hub)
    scheme_delete(hub, [("scheme:yardwork", "editor", "group:yard-lead#member")])
    hub._defs_reset()
    assert "only someone who may edit it makes this move" in refused(hub, lambda: do(hub, "una", ref, "pass"), ref, Denied)


def test_nobody_is_offered_what_only_nova_makes(hub):
    flow = job_flow([{"gate": "only-nova"}])
    flow["state"][1]["work"] = [{"id": "look", "title": "Look", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]   # a decision is a person's
    use(hub, flow)
    ref = checking(hub)
    run, step = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-job"}), hub.workflow("yard-job")[0].step("look")
    item = hub.db.items.find_one({"run_id": run["id"], "step_id": "look", "status": "open"})
    assert hub.engine.open_outcomes(run, step, M(hub, "una"), item) == ["back"]
    assert "only Nova makes this move" in refused(hub, lambda: do(hub, "una", ref, "pass"), ref, Denied)
    by_another(hub, ref, "yard-push")
    assert stored(hub, ref)["stage"] == "working"


def test_a_gate_that_keeps_all_hands_off_stands_beside_none_about_a_person(hub):
    def said(gates_):
        try:
            hub.check_workflow(json.dumps(job_flow(gates_)))
        except Exception as exc:  # noqa: BLE001 - its problems are what is looked at
            return exc.problems
        return []
    word = "edge pass: gates: only-nova leaves the move to nobody, and named-in asks who makes it: the two never hold together"
    assert said([{"gate": "only-nova"}, KEEPER]) == said([{"any": [KEEPER, {"all": [{"gate": "only-nova"}, KEEPER]}]}]) == [word]
    assert said([{"any": [{"gate": "only-nova"}, KEEPER]}]) == []


@pytest.mark.parametrize("gate, word", [
    ({"gate": "place-in-state", "states": ["fitted"]}, "there is no state 'fitted' (states: asked, checking, working, done, dropped)"),
    ({"gate": "signed", "count": 1, "meaning": "Passed"}, "nobody signs a Yard job as 'Passed' (it is signed as 'Passed at the slip', 'Seen', 'I checked this job')")])
def test_what_a_gate_says_of_the_record_is_there(hub, gate, word):
    with pytest.raises(Exception) as e:
        hub.check_workflow(json.dumps(job_flow([gate])))
    assert len(e.value.problems) == 1 and word in e.value.problems[0], e.value.problems
