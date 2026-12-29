"""What is limited for the records of a type stays so when nobody makes them any more (the type is retired) and when a module gives the
type another name: who may open them, find them, count them, read a draft or a file of theirs, and what they hold or keep closed.

One organization has a record of each kind of limit; every question is asked of three people before and after, and nothing may differ."""
import hashlib
import json

import pytest

from conftest import M, tree_org
from dmstree import in_force, link, ref, space
from nova import agent_screens, visibility
from nova.hub import Denied, NotFound
from nova.screens import ANSWER

WHO = ("rana", "sam", "jo")


def kind(tid: str, key: str, *fields: dict, scheme: str = "documents", **more) -> dict:
    return {"id": tid, "key": key, "label": tid, "plural": tid + "s", "scheme": scheme, "title": "{title}",
            "field": [{"name": "title", "required": True}, *fields], **more}


def states(first: str, *then: str, **more) -> dict:
    """A status that goes from the first state to each of the others and back."""
    moves = [{"from": [first], "to": x} for x in then] + [{"from": [x], "to": first} for x in then]
    return {"field": "status", "initial": first, "terminal": [], "transition": moves, **more}


def status(*choices: str) -> dict:
    return {"name": "status", "type": "choice", "choices": list(choices)}


def about(name: str, to: str, **more) -> dict:
    return {"name": name, "type": "reference", "target": [to], **more}


KINDS = [
    kind("Quote", "QTE", status("open", "sent"), scheme="workshop-billing", owner=["Space"], lifecycle=states("open", "sent")),
    kind("RushQuote", "RQT", scheme="workshop-billing", extends="Quote"),
    kind("Crate", "CRA", about("parent", "Crate", rel="parent"), status("open", "shut"), extends="Folder", owner=["Space"], lifecycle=states("open", "shut"),
         package={"contents": ["Slip"], "editable": ["open"], "frozen": ["shut"]}),
    kind("Slip", "SLP", status("draft", "done"), owner=["Crate"], lifecycle=states("draft", "done")),
    kind("HouseRule", "HSR", {"name": "text", "type": "text"}, {"name": "file", "type": "attachment"}, status("draft", "issued", "gone"),
         lifecycle=states("draft", "issued", in_use="issued", obsolete={"states": ["gone"]})
         | {"terminal": ["gone"], "transition": [{"from": ["draft"], "to": "issued"}, {"from": ["issued"], "to": "draft"}, {"from": ["issued"], "to": "gone"}]}),
    kind("Tally", "TLY", {"name": "margin", "type": "text", "scheme": "workshop-billing"}, status("open", "dropped"),
         lifecycle={"field": "status", "initial": "open", "terminal": ["dropped"], "gone": ["dropped"], "transition": [{"from": ["open"], "to": "dropped"}]}),
    kind("Round", "RND", about("quote", "Quote"), {"name": "work", "type": "table", "by": "workflow", "column": [
        about("quote", "Quote"), {"name": "words", "type": "text"}]}),
    kind("Boat", "BOT", extends="Subject", title="{name}") | {"field": []},
    kind("BoatNote", "BTN", about("boat", "Boat", rel="subject")),
    kind("Hush", "HSH", extends="Restriction", title="Hush") | {"field": []},
    kind("Job", "JOB", status("open", "filed"), covers=["Line"], lifecycle=states("open", "filed", locked=["filed"])),
    kind("Line", "LNE", about("job", "Job", required=True), part_of="job"),
    kind("MonthEnd", "MTE", {"name": "through", "type": "date", "required": True}, status("open", "closed"), closing={"through": "through", "states": ["closed"]},
         lifecycle=states("open", "closed") | {"terminal": ["closed"], "transition": [{"from": ["open"], "to": "closed"}]}),
    kind("Entry", "ENT", {"name": "on", "type": "date", "required": True}, period={"closed_by": "MonthEnd", "date": "on"}),
]
AUTO = {"id": "workflow:rounds", "kind": "automation", "name": "Rounds"}


@pytest.fixture
def kept(hub, frozen_clock):
    """``(hub, {name: ref})``: a record of each kind of limit."""
    tree_org(hub)
    alone = [{k: v for k, v in x.items() if k not in ("covers", "package")} for x in KINDS]   # (what one holds is of a type that names it)
    in_force(hub, *alone, *(x for x in KINDS if x not in alone))
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "workshop-billing"])
    hub.approve_roles(M(hub, "amara"), "sam")
    rana, yard = M(hub, "rana"), space(hub, "The yard")
    made = {"yard": ref(yard)}

    def make(name: str, rtype: str, who=rana, /, **data) -> str:
        made[name] = ref(hub.create_record(who, rtype, {"title": f"A {name}", **data} if rtype not in ("Boat", "Hush") else data))
        return made[name]
    billing = M(hub, "sam")
    make("quote", "Quote", billing, owned_by=link(yard))
    make("rush", "RushQuote", billing, owned_by=link(yard))
    make("crate", "Crate", owned_by=link(yard))
    make("slip", "Slip", owned_by=link(made["crate"]))
    hub.move_record(rana, made["crate"], "shut")
    for name in ("rule", "old rule"):
        make(name, "HouseRule", text="Issued words", file=hub.add_file(rana, "HouseRule", b"issued", "issued.txt", "text/plain"))
        hub.move_record(rana, made[name], "issued")
    hub.move_record(rana, made["old rule"], "gone")
    hub.move_record(rana, made["rule"], "draft")
    hub.update_record(rana, made["rule"], {"text": "Drafted words", "file": hub.add_file(rana, "HouseRule", b"drafted", "drafted.txt", "text/plain")})
    make("tally", "Tally", billing, margin="Fortyfold")
    hub.move_record(billing, make("old tally", "Tally", billing), "dropped", comment="Not needed")
    hub.update_record(AUTO, make("round", "Round", quote=link(made["quote"])), {"work": [{"quote": link(made["quote"]), "words": "Mend the hull"}]})
    make("boat", "Boat", name="Gannet")
    make("note", "BoatNote", boat=link(made["boat"]))
    make("hush", "Hush", subject=link(made["boat"]), types=["BoatNote"], members=["rana"])
    make("line", "Line", job=link(make("job", "Job")))
    hub.move_record(rana, made["job"], "filed")
    make("entry", "Entry", on="2026-03-10")
    hub.move_record(rana, make("month", "MonthEnd", through="2026-03-31"), "closed")
    hub.update_record(rana, made["yard"], {"private": True, "people": ["rana"]})   # (who is in the space: Rana alone)
    return hub, made


def answers(hub, made: dict) -> dict:
    """What each of the three is told of every record, and what holds it: ``{(who, record, question): answer}``."""
    out: dict = {}
    hub.restrictions.reset()
    for who in WHO:
        with hub.definitions_read_once():   # as a page of theirs is made
            _asked_by(hub, made, who, out)
    out["", "old rule", "its file"] = hub.mark_obsolete(made["old rule"], b"issued", {"name": "issued.txt"})[1]["name"]
    out["", "rule", "counted as"] = (hub.in_force_states([hub.records.read(*made["rule"].split("/", 1))]), hub.in_force_refs("HouseRule"))
    out["", "slip", "work"] = hub.engine.held_refusal(made["slip"])
    out["", "entry", "closed through"] = hub.closed_through(hub.record_type_for_reading("Entry"), hub.records.read(*made["entry"].split("/", 1)))
    return out


def _asked_by(hub, made: dict, who: str, out: dict) -> None:
    me = M(hub, who)
    reach, found = hub.reach(me), lambda t, **how: [ref(r) for r in hub.search_records(me, t, limit=None, **how)]   # noqa: E731
    for name, r in made.items():
        t = r.split("/")[0]
        rt, rec = hub.record_type_for_reading(t), hub.records.read(*r.split("/", 1))
        say = lambda what, said: out.__setitem__((who, name, what), said)   # noqa: E731, B023
        try:
            say("opens", json.dumps(hub.read_record(me, r), sort_keys=True, default=str))
        except (Denied, NotFound) as no:
            say("opens", type(no).__name__)
        say("shown", json.dumps(hub.face_of(me, rec), sort_keys=True, default=str))
        say("kept", (hub.kept_from(me, r), reach.keeps_from(rec)))
        if hub.may_read(me, t):
            rows = found(t)
            say("listed", (r in rows, hub.count_records(me, t) == len(rows)))
        say("changed", hub.edit_lock_refusal(me, rt, rec))
    out[who, "all", ""] = sorted(found(None))
    for text in ("quote", "Fortyfold", "Mend hull", "Drafted", "Issued", "note"):   # by its words, whatever it is
        out[who, "all", text] = (sorted(found(None, text=text)), hub.count_records(me, None, text=text),
                                 sorted(found(None, text=text, as_seen=True)), hub.count_records(me, None, text=text, as_seen=True))
    for x in ("issued", "drafted"):
        digest = hashlib.sha256(x.encode()).hexdigest()
        try:
            given = hub.read_file(me, made["rule"], digest)[0].decode()
        except NotFound:
            given = None
        out[who, "rule", f"{x} file"] = (hub.may_read_file(me, made["rule"], digest), given)
    out[who, "rule", "in use"] = json.dumps(hub.in_use_version(me, made["rule"]), sort_keys=True, default=str)
    out[who, "rule", "versions"] = json.dumps(hub.record_history(me, made["rule"]), sort_keys=True, default=str)
    out[who, "tally", "an answer"] = agent_screens.readable(hub, me, made["tally"], {ANSWER: {"margin": "Fiftyfold"}})
    out[who, "round", "approved by"] = hub.not_by_refusal(["record.quote.editors"], me, made["round"], you=True)


def retire(hub, tid: str) -> None:
    hub.retire(M(hub, "rana"), "type", tid, "not used any more")
    hub.approve_retirement(M(hub, "amara"), "type", tid)


def differing(was: dict, now: dict) -> dict:
    return {x: (was.get(x), now.get(x)) for x in was.keys() | now.keys() if was.get(x) != now.get(x)}


def test_every_limit_there_is_is_met_by_somebody(kept):
    """The questions below tell something: each limit keeps a thing from one of them that another is given."""
    hub, made = kept
    got = answers(hub, made)
    of = lambda name, what: [got.get((who, name, what)) for who in WHO]   # noqa: E731 - rana, sam, jo
    assert [x[0] for x in of("quote", "kept")] == [False, True, True] == [x[0] for x in of("slip", "kept")] == [x[0] for x in of("rush", "kept")]
    assert of("quote", "listed")[:2] == [(True, True), (False, True)] and of("slip", "listed") == [(True, True), (False, True), (False, True)]
    assert "Drafted words" in of("rule", "opens")[0] and "Issued words" in of("rule", "opens")[2] and "Drafted" not in of("rule", "opens")[2]
    assert of("rule", "drafted file") == [(True, "drafted"), (True, "drafted"), (False, None)] and of("rule", "issued file")[2] == (True, "issued")
    assert all("Issued words" in x for x in of("rule", "in use")) and got["", "rule", "counted as"] == ({made["rule"]: "issued"},) * 2
    assert made["tally"] in of("all", "")[0] and made["old tally"] not in of("all", "")[0]   # (it was put aside)
    assert [len(x[0]) for x in of("all", "Drafted")] == [1, 1, 0] and [len(x[0]) for x in of("all", "Fortyfold")] == [1, 1, 0]
    assert [len(x[0]) for x in of("all", "Mend hull")] == [1, 0, 0]
    assert "Fortyfold" in of("tally", "opens")[1] and "Fortyfold" not in of("tally", "opens")[2]
    assert of("tally", "an answer")[1:] == [{ANSWER: {"margin": "Fiftyfold"}}, {ANSWER: {}}]
    assert "Mend the hull" in of("round", "opens")[0] and "Mend the hull" not in of("round", "opens")[1] + of("round", "opens")[2]
    assert "withheld" not in of("note", "opens")[0] and all("withheld" in x for x in of("note", "opens")[1:])
    assert all("its slips are not changed while it is" in x for x in of("slip", "changed")) and all("is filed" in x for x in of("line", "changed"))
    assert of("round", "approved by")[1].startswith("you wrote or changed") and of("round", "approved by")[2] is None
    assert got["", "old rule", "its file"] == "OBSOLETE - issued.txt" and "no work is started on it" in got["", "slip", "work"]
    assert got["", "entry", "closed through"] == "2026-03-31"


HOLDERS = {"Crate", "Boat", "HouseRule", "MonthEnd", "Hush"}   # what holds a record of another type, or says something of it


@pytest.mark.parametrize("gone", [HOLDERS, {x["id"] for x in KINDS} - HOLDERS, {x["id"] for x in KINDS}], ids=["what holds", "what is held", "all"])
def test_what_is_limited_stays_so_when_its_type_is_retired(kept, gone):
    hub, made = kept
    was = answers(hub, made)
    for tid in (x["id"] for x in reversed(KINDS) if x["id"] in gone):   # (a kind before the type it is under)
        retire(hub, tid)
        assert hub.record_type(tid) is None and hub.record_type_for_reading(tid) is not None
    assert differing(was, answers(hub, made)) == {}


def test_what_is_limited_stays_so_when_its_type_has_another_name(kept):
    """What is history names a record by the name its type had: that too is told only to who may open it."""
    hub, made = kept
    retire(hub, "RushQuote")
    in_force(hub, next(x for x in KINDS if x["id"] == "Quote") | {"id": "Estimate", "key": "EST", "label": "Estimate", "plural": "Estimates"})
    told = lambda who: [e["seq"] for e in visibility.Viewer(hub, M(hub, who)).events(sorted(hub.db.events.find({"subject": made["quote"]}), key=lambda e: e["seq"]))]   # noqa: E731,E501
    named = lambda who: visibility.names_kept(hub, M(hub, who), {"title": f"Sent {made['quote']} to them"})   # noqa: E731
    was = (told("sam"), told("jo"), named("rana"), named("sam"), named("jo"))
    assert was == ([], [], False, True, True) and told("rana")
    hub.retype_records(M(hub, "rana"), {"Estimate": "Quote"})
    retire(hub, "Quote")
    now = made["quote"].replace("Quote/", "Estimate/")
    assert hub.records.read(*now.split("/")) and hub.db.records.get(made["quote"]) is None
    assert (told("sam"), told("jo"), named("rana"), named("sam"), named("jo")) == was and told("rana")
    for who, kept_from in (("rana", False), ("sam", True), ("jo", True)):
        assert {hub.kept_from(M(hub, who), r) for r in (now, made["quote"])} == {kept_from}
        opens = json.dumps(hub.face_of(M(hub, who), hub.records.read(*made["round"].split("/"))))
        assert ("Mend the hull" in opens) is not kept_from


def test_an_update_marks_the_records_of_a_type_that_was_retired_before_it(kept):
    """What an older Nova left: the records of a retired type without the mark of the space they are in, by which lists leave them out."""
    hub, made = kept
    for tid in ("RushQuote", "Quote"):
        retire(hub, tid)
    hub.db.records.update({"type": {"$in": ["RushQuote", "Quote"]}}, {"$unset": {"scope": ""}}, many=True)
    hub.db.set_setting("records_scoped", "by the types that were in force")
    hub._scopes_ready()
    found = {who: {ref(r) for r in hub.search_records(M(hub, who), None, text="quote", limit=None)} for who in WHO}
    assert made["quote"] in found["rana"] and not {made["quote"], made["rush"]} & (found["sam"] | found["jo"])
    assert {hub.db.records.get(made[x])["scope"] for x in ("quote", "rush")} == {made["yard"]} and not hub.records.scope_disagreements()
