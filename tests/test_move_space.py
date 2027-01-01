"""A record is moved to another space with everything under it (``nova/move_space.py``, #510): it is asked first, in plain words, and then it
has the key and the workflow of that space, and the old key goes on finding it. In the boatyard with the module ``tasks``
(``tests/tasks_yard.py``): Website and Winter storage are open to everybody."""
import json

import pytest

from conftest import M, notices_told
from nova import approved, limits, move_words, schema, specifications
from nova import pack as packmod
from nova.hub import Denied, Invalid, MoveAsks
from nova.owners import MAX_OWNER_DEPTH
from tasks_yard import a_yard, go, has, reviewed, space, status, stored, task, work
from specs import space_specification
from test_by_space import NOVA, specification


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory, monkeypatch)


@pytest.fixture
def two(hub):
    return hub, space(hub, "Website"), space(hub, "Winter storage")


def asked(hub, who, ref, to, **how) -> dict:
    """The question before the move, which changes nothing."""
    before = (hub.db.events.count({}), hub.db.records.find({}, sort="_id"), hub.db.counters.find({}, sort="_id"))
    with pytest.raises(MoveAsks) as asks:
        hub.place(M(hub, who), ref, to, **how)
    assert (hub.db.events.count({}), hub.db.records.find({}, sort="_id"), hub.db.counters.find({}, sort="_id")) == before
    return asks.value.ask


def chosen(ask: dict) -> dict:
    """The states as the page shows them chosen beforehand (the one of the same name), for whoever presses Move."""
    return {x["key"]: x["chosen"] for x in ask["states"] if x["chosen"]}


def over(hub, who, ref, to, states=None, **how) -> dict:
    """The record moved, by someone who read the question and said yes: with what was chosen beforehand, and ``states`` said."""
    ask = asked(hub, who, ref, to)
    return hub.place(M(hub, who), ref, to, agreed=ask["mark"], states={**chosen(ask), **(states or {})} or None, **how)


def options(ask: dict) -> dict:
    """``{key: (the state chosen beforehand, the choices)}``."""
    return {x["key"]: (x["chosen"], [c["id"] for c in x["choices"]]) for x in ask["states"]}


def said(ask: dict) -> str:
    return " ".join(ask["says"])


def moved(hub, ref) -> list[dict]:
    return [e["data"] for e in hub.db.events.find({"action": "record.moved", "subject": ref}, sort="seq")]


def told(hub, who) -> list[tuple[str, str]]:
    return [(i["title"], i["output"]["summary"]) for i in notices_told(hub, {"kind": "notice", "assignee": who, "status": "open"}, sort="n")
            if " moved " in i["title"]]


def flow(hub, ref) -> tuple[str, str | None, list[str]]:
    """The workflow it follows, the one it follows from its next change on, and those under way on it."""
    meta = stored(hub, ref)["meta"]
    return meta["workflow"], meta.get("then_workflow"), [r["workflow_id"] for r in hub.db.runs.find({"record": ref, "status": "running"})]


def in_force(hub, kind: str, doc: dict) -> None:
    """A definition of the yard's own: Finn writes it and Una approves it."""
    if kind == "type":
        propose, approve = (lambda: hub.propose(kind, M(hub, "finn"), json.dumps(doc))), (lambda v: hub.approve(M(hub, "una"), kind, doc["id"], v))
    else:
        propose, approve = (lambda: hub.propose_workflow(M(hub, "finn"), json.dumps(doc))), (lambda v: hub.approve_workflow(M(hub, "una"), doc["id"], v))
    try:
        approve(propose()["version"])
    except Invalid as exc:
        pytest.fail(f"{doc['id']}: {exc.problems}")
    if kind == "workflow":
        assert not hub.other_workflow_problems(doc["record"], doc["id"])


def ways(wid: str, title: str, work: dict, doing: str = "do") -> dict:
    """The module's workflow with a review, of which nobody is asked anything on the way to it: ``work`` is what is done there, and
    ``doing`` what its step before that is called."""
    text = (packmod.MODULES_DIR / "tasks" / "workflows" / "tasks-review.json").read_text()
    doc = {**json.loads(text.replace("{{do.by}}", f"{{{{{doing}.by}}}}")), "id": wid, "title": title}
    for st in doc["state"]:
        if st["id"] == "in-progress":
            st["work"][0]["id"] = doing
        if st["id"] == "in-review":
            st["work"] = [work]
    for edge in doc["edge"]:
        edge.pop("gates", None)
    return doc


# ------------------------------------------------------------------------------------------------ the question
def test_nothing_moves_until_the_question_is_answered_and_the_answer_is_to_that_question(two):
    hub, home, other = two
    sign = task(hub, home, "Paint the sign")
    post = task(hub, sign, "Dig the post in")
    ask = asked(hub, "bo", sign, other)
    assert ask["title"] == "Move “Paint the sign” to the space “Winter storage”?" and ask["keep"] == "Website" and not ask["lock_out"]
    assert ask["says"] == [
        "What is under it goes with it: 1 record.",
        "Its key WEB-1 becomes WS-1, or the next one free by then, and 1 record under it gets a new key. The old keys still find them.",
        "The workflow stays the same, and the work on it goes on.",
        "Everyone here can open it, as now.",
        "“Website” no longer lists it, unless you ask for that."]
    assert asked(hub, "bo", sign, other, agreed="no such mark") == ask
    also = task(hub, sign, "Measure the board")   # more goes with it than was agreed to
    assert asked(hub, "bo", sign, other, agreed=ask["mark"])["mark"] != ask["mark"]
    task(hub, other, "Clear the shed")   # (another record is given the number it would have had: that is no other question)
    got = hub.place(M(hub, "bo"), sign, other, agreed=asked(hub, "bo", sign, other)["mark"])
    assert got["meta"]["key"] == "WS-2" and hub.direct_owner(stored(hub, sign)) == other
    assert [hub.key_of(r) for r in (post, also)] == ["WS-3", "WS-4"]


def test_a_move_within_the_space_asks_nothing(two, monkeypatch):
    hub, home, _ = two
    sign, post = task(hub, home, "Paint the sign"), task(hub, home, "Dig the post in")
    monkeypatch.setattr(hub, "_moved_over", lambda *a, **k: pytest.fail("what goes with it was read, and nothing of it changes"))
    hub.place(M(hub, "bo"), post, sign)
    assert hub.direct_owner(stored(hub, post)) == sign and hub.key_of(post) == "WEB-2"
    assert moved(hub, post) == [{"from": home, "to": sign, "field": "owned_by"}]


# ------------------------------------------------------------------------------------------------ the key
def test_the_old_keys_go_on_finding_what_moved_and_nothing_has_a_new_version(two):
    hub, home, other = two
    task(hub, other, "Clear the shed")
    sign = task(hub, home, "Paint the sign")
    post = task(hub, sign, "Dig the post in")
    hole = task(hub, post, "Mark the hole")
    kept = {r: hub.db.record_versions.count({"id": r.split("/")[1]}) for r in (sign, post, hole)}
    said_ = {r: {k: v for k, v in stored(hub, r).items() if k not in ("meta", "owned_by")} for r in (sign, post, hole)}
    over(hub, "bo", sign, other)
    bo = M(hub, "bo")
    for ref, was, now in ((sign, "WEB-1", "WS-2"), (post, "WEB-2", "WS-3"), (hole, "WEB-3", "WS-4")):
        assert hub.key_of(ref) == now and hub.find_key(bo, was) == {"key": now, "ref": ref, "was": was} and hub.find_key(bo, now)["ref"] == ref
    assert {r: hub.db.record_versions.count({"id": r.split("/")[1]}) for r in kept} == kept
    assert {r: {k: v for k, v in stored(hub, r).items() if k not in ("meta", "owned_by")} for r in said_} == said_
    (one,) = moved(hub, sign)
    assert one == {"from": home, "to": other, "field": "owned_by", "spaces": {"from": home, "to": other}, "from_key": "WEB-1", "key": "WS-2"}
    assert not moved(hub, post) and [e["data"]["key"] for e in hub.db.events.find({"action": "record.rekeyed"}, sort="seq")] == ["WS-3", "WS-4"]
    assert hub.track.verify()["ok"]
    # back again, each has the number it had there, and every key it ever had finds it
    assert "Its key WS-2 becomes WEB-1" in said(asked(hub, "bo", sign, home))
    over(hub, "bo", sign, home)
    assert [hub.key_of(r) for r in (sign, post, hole)] == ["WEB-1", "WEB-2", "WEB-3"]
    assert [hub.find_key(bo, k)["ref"] for k in ("WS-2", "WS-3", "WS-4", "WEB-1")] == [sign, post, hole, sign]
    assert hub.key_of(task(hub, home)) == "WEB-4" and hub.key_of(task(hub, other)) == "WS-5"   # (and no number is given twice)


def test_a_deleted_record_goes_with_what_it_was_under(two):
    hub, home, other = two
    sign = task(hub, home, "Paint the sign")
    post = task(hub, sign, "Dig the post in")
    go(hub, "bo", post, "begin", "finish")
    hub.delete_record(M(hub, "bo"), post, "Not needed")
    assert not any("under it" in s for s in asked(hub, "bo", sign, other)["says"])   # nothing is said of it
    over(hub, "bo", sign, other)
    hub.restore_record(M(hub, "una"), post)
    assert hub.key_of(post) == "WS-2" and hub.find_key(M(hub, "bo"), "WEB-2")["ref"] == post


# ------------------------------------------------------------------------------------------------ the workflow
def test_what_has_not_begun_begins_there_and_what_is_under_way_goes_on_from_where_it_is(hub):
    home, other = space(hub, "Website"), reviewed(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    post, hole = task(hub, sign, "Dig the post in"), task(hub, sign, "Mark the hole")
    go(hub, "bo", post, "begin")
    go(hub, "bo", hole, "begin", "finish")
    old, told_before = {r: work(hub, r)["_id"] for r in (sign, post)}, hub.db.items.count({"kind": "notice", "assignee": "bo"})
    ask = said(asked(hub, "mel", sign, other))
    assert "It follows “Task with review” there, not “Task”, and begins at “To do”." in ask
    assert "Under it, 2 tasks follow “Task with review” there, not “Task”: 1 goes on from the state it is in and 1 is finished, signed or in " \
           "force, and follows it from its next change on." in ask
    over(hub, "mel", sign, other)
    assert flow(hub, sign) == flow(hub, post) == ("tasks-review", None, ["tasks-review"])
    assert flow(hub, hole) == ("tasks-simple", "tasks-review", [])
    assert [status(hub, r) for r in (sign, post, hole)] == ["to-do", "in-progress", "done"]
    assert all(hub.db.items.get(i)["status"] == "cancelled" for i in old.values())
    stopped = hub.db.events.find({"action": "run.stopped"}, sort="seq")
    assert [e["subject"] for e in stopped] == [sign, post]
    assert {e["data"]["reason"] for e in stopped} == {"moved to “Winter storage”, where tasks follow “Task with review”"}
    # the same person has it, and is told once of both; whoever moved it is told nothing
    assert has(hub, sign) == has(hub, post) == "bo" and {hub.engine.holder(hub.engine.item(work(hub, r)["_id"])) for r in (sign, post)} == {"bo"}
    ((title, words),) = told(hub, "bo")
    assert hub.db.items.count({"kind": "notice", "assignee": "bo"}) == told_before + 1
    assert title == "Mel Tanner moved 2 records you have to “Winter storage”."
    assert words == "The work on them is yours there too: WS-1 (it was WEB-1) and WS-2 (it was WEB-2)." and not told(hub, "mel")
    go(hub, "bo", post, "send")
    assert status(hub, post) == "in-review"


def test_one_whose_state_the_new_workflow_has_not_is_named_and_nothing_moves(hub):
    home, other = reviewed(hub, "Website"), space(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    post = task(hub, sign, "Dig the post in")
    go(hub, "bo", post, "begin", "send")
    before = hub.db.events.count({}), stored(hub, sign), stored(hub, post)
    named = "WEB-2, “Dig the post in”, is “In review”: say which state of “Task” it goes to, “To do”."   # (the rest: behind work)
    with pytest.raises(MoveAsks) as no:
        hub.place(M(hub, "mel"), sign, other)
    assert named in str(no.value) and "Nothing has moved yet." in str(no.value)
    # no state has that name there, so none is chosen for it; agreeing without saying one moves nothing
    ask = no.value.ask
    assert options(ask)["Task|tasks-review|in-review"] == ("", ["to-do"])
    with pytest.raises(Invalid) as no:
        hub.place(M(hub, "mel"), sign, other, agreed=ask["mark"], states=chosen(ask))
    assert not isinstance(no.value, MoveAsks) and str(no.value) == f"{named} Nothing was moved."
    assert (hub.db.events.count({}), stored(hub, sign), stored(hub, post)) == before and work(hub, post)["kind"] == "gate"
    go(hub, "mel", post, "send-back", comment="The hole is too shallow")
    over(hub, "mel", sign, other)
    assert flow(hub, post) == ("tasks-simple", None, ["tasks-simple"]) and status(hub, post) == "in-progress"


def test_a_state_that_asks_somebody_on_the_way_is_not_gone_on_from(hub):
    doc = json.loads((packmod.MODULES_DIR / "tasks" / "workflows" / "tasks-simple.json").read_text())
    doc.pop("usual")   # (one workflow's alone to say)
    doc["state"][0]["work"] = [{"id": "agree", "title": "Agree to it", "kind": "gate", "signer": "person", "meaning": "We do this", "unsigned": ["drop"]}]
    in_force(hub, "workflow", {**doc, "id": "yard-agreed", "title": "Agreed to first"})
    home, other = space(hub, "Website"), reviewed(hub, "Winter storage", workflow="yard-agreed")
    sign = task(hub, home, "Paint the sign")
    go(hub, "bo", sign, "begin")
    ask = asked(hub, "bo", sign, other)
    assert options(ask) == {"Task|tasks-simple|in-progress": ("", ["to-do"])}   # "In progress" is not offered
    for said_ in (None, {"Task|tasks-simple|in-progress": "in-progress"}):
        with pytest.raises(Invalid) as no:
            hub.place(M(hub, "bo"), sign, other, agreed=ask["mark"], states=said_)
        assert str(no.value).startswith("WEB-1, “Paint the sign”") and hub.key_of(sign) == "WEB-1" and status(hub, sign) == "in-progress"
    go(hub, "bo", sign, "put-back")
    over(hub, "mel", sign, other)
    assert flow(hub, sign) == ("yard-agreed", None, ["yard-agreed"]) and work(hub, sign)["kind"] == "gate"


def test_records_that_need_a_state_move_all_together_or_not_at_all_and_their_history_says_it(hub):
    home, other = reviewed(hub, "Website"), space(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    post, hole = task(hub, sign, "Dig the post in"), task(hub, sign, "Mark the hole")
    for r in (post, hole):
        go(hub, "bo", r, "begin", "send")
    go(hub, "bo", sign, "begin")
    ask = asked(hub, "mel", sign, other)
    (mine, theirs) = ask["states"]
    assert (mine["key"], mine["chosen"], theirs["key"], theirs["chosen"], theirs["count"]) == \
        ("Task|tasks-review|in-progress", "in-progress", "Task|tasks-review|in-review", "", "2 tasks")
    said_ = "Under it, 2 tasks follow “Task” there, not “Task with review”: 2 go to the state said for them."
    assert said_ in ask["says"]
    before = hub.db.events.count({}), [stored(hub, r) for r in (sign, post, hole)]
    with pytest.raises(Invalid, match="and 1 more like it is “In review”"):
        hub.place(M(hub, "mel"), sign, other, agreed=ask["mark"], states={mine["key"]: "to-do"})
    assert (hub.db.events.count({}), [stored(hub, r) for r in (sign, post, hole)]) == before
    over(hub, "mel", sign, other, states={theirs["key"]: "to-do"})
    assert [status(hub, r) for r in (sign, post, hole)] == ["in-progress", "to-do", "to-do"]
    assert flow(hub, sign) == ("tasks-simple", None, ["tasks-simple"]) and flow(hub, post) == ("tasks-simple", None, ["tasks-simple"])
    (went,) = hub.db.events.find({"action": "record.transitioned", "subject": post, "data.to": "to-do"})
    assert (went["actor"], went["data"]) == ("mel", {"from": "in-review", "to": "to-do"})
    (handed,) = hub.db.events.find({"action": "record.handed_over", "subject": post})
    assert (handed["data"]["from_state"], handed["data"]["to_state"]) == ("in-review", "to-do")
    assert hub.track.verify()["ok"]


def test_a_place_in_another_space_is_given_by_whoever_may_make_one_there(tmp_path_factory, monkeypatch):
    def few(doc):
        doc["access"]["schemes"]["tasks"]["create"] = ["dock-office"]   # Mel's, not Bo's
    hub = a_yard(tmp_path_factory, monkeypatch, edit=few, key="tasks-yard-create")
    home, other = space(hub, "Website"), space(hub, "Winter storage")
    sign, post = task(hub, home, "Paint the sign", who="mel"), task(hub, home, "Dig the post in", who="mel")
    hub.place(M(hub, "bo"), post, sign)   # in its space whoever may change it moves it
    with pytest.raises(Denied, match="put tasks in that space"):
        hub.place(M(hub, "bo"), post, other, agreed=True)
    with pytest.raises(Denied, match="put tasks in that space"):
        hub.update_record(M(hub, "bo"), sign, {"owned_by": {"reference": other}})
    assert hub.key_of(post) == "WEB-2" and hub.key_of(sign) == "WEB-1"
    over(hub, "mel", sign, other)
    assert hub.key_of(sign) == "WS-1"


def test_what_is_finished_keeps_its_state_until_it_is_changed_and_then_works_as_its_space_says(hub):
    home, other = space(hub, "Website"), reviewed(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    go(hub, "bo", sign, "begin", "finish")
    ask = said(asked(hub, "mel", sign, other))
    assert "It stays “Done”, with what was signed, and follows “Task with review” from its next change on." in ask
    over(hub, "mel", sign, other)
    assert (status(hub, sign), flow(hub, sign)) == ("done", ("tasks-simple", "tasks-review", [])) and not told(hub, "bo")
    hub.move_record(M(hub, "bo"), sign, "in-progress", comment="The paint ran")
    assert flow(hub, sign) == ("tasks-review", None, ["tasks-review"]) and status(hub, sign) == "in-progress"
    go(hub, "bo", sign, "send")
    assert status(hub, sign) == "in-review"


def test_what_somebody_signed_is_signed_as_before(hub):
    home, other = reviewed(hub, "Website"), space(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    go(hub, "bo", sign, "begin", "send")
    go(hub, "mel", sign, "approve")
    signed = lambda: [(s["meaning"], s["by"], s["valid"], s["current"]) for s in hub.signatures(M(hub, "bo"), sign)]   # noqa: E731
    before, n = signed(), hub.db.events.count({"action": {"$regex": "signed|attested|decided"}})
    assert len(before) == 1 and before[0][1:] == ("mel", True, True)
    assert "It stays “Done”, with what was signed, and follows “Task” from its next change on." in said(asked(hub, "bo", sign, other))
    over(hub, "bo", sign, other)
    assert signed() == before and hub.db.events.count({"action": {"$regex": "signed|attested|decided"}}) == n
    assert status(hub, sign) == "done" and flow(hub, sign) == ("tasks-review", "tasks-simple", [])


def test_what_is_signed_under_way_keeps_its_state(hub):
    home, other = space(hub, "Website"), reviewed(hub, "Winter storage")
    sign, bo = task(hub, home, "Paint the sign"), M(hub, "bo")
    go(hub, "bo", sign, "begin")
    hub.sign_record(bo, sign, "I measured it twice", seen=hub.record_digest(bo, sign))
    assert "It stays “In progress”, with what was signed, and follows “Task with review” from its next change on." in said(asked(hub, "mel", sign, other))
    over(hub, "mel", sign, other)
    assert flow(hub, sign) == ("tasks-simple", "tasks-review", ["tasks-simple"]) and [s["current"] for s in hub.signatures(bo, sign)] == [True]
    hub.update_record(bo, sign, {"due": "2027-03-04"})   # its next change
    assert flow(hub, sign) == ("tasks-review", None, ["tasks-review"]) and status(hub, sign) == "in-progress"


def test_whoever_did_the_work_before_the_move_does_not_approve_it_after_and_whoever_moved_it_may(hub):
    who = "{{record.meta.assignee}}"
    in_force(hub, "workflow", ways("yard-look", "Looked at", {"id": "look", "title": "Look at it", "kind": "task", "assign_to": who}))
    in_force(hub, "workflow", ways("yard-two", "By two people", {
        "id": "review", "title": "Review it", "kind": "gate", "signer": "person", "meaning": "I looked at this work, and it is done",
        "unsigned": ["send-back"], "say_why": ["send-back"], "gates": [{"gate": "not-earlier", "work": ["make"], "started": True}]}, doing="make"))
    home, other = reviewed(hub, "Website", workflow="yard-look"), reviewed(hub, "Winter storage", workflow="yard-two")
    sign = task(hub, home, "Paint the sign", who="una")
    hub.assign(M(hub, "una"), sign, "bo")
    go(hub, "bo", sign, "begin", "send")
    over(hub, "mel", sign, other)
    assert flow(hub, sign) == ("yard-two", None, ["yard-two"]) and status(hub, sign) == "in-review" and work(hub, sign)["kind"] == "gate"
    assert hub.engine.holder(hub.engine.item(work(hub, sign)["_id"])) is None   # Bo had it in hand, and may not have this
    for who, why in (("bo", "whoever did 'Do it'"), ("una", "whoever started this")):
        with pytest.raises(Denied, match=why):
            go(hub, who, sign, "approve")
    go(hub, "mel", sign, "approve")
    assert status(hub, sign) == "done"


def test_what_is_finished_and_moved_back_before_it_changed_goes_on_as_it_was(hub):
    home, other = space(hub, "Website"), reviewed(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    go(hub, "bo", sign, "begin", "finish")
    over(hub, "mel", sign, other)
    over(hub, "mel", sign, home)
    assert flow(hub, sign) == ("tasks-simple", None, [])


# ------------------------------------------------------------------------------------------------ who may open it
def test_whoever_cannot_open_it_there_is_said_loses_it_and_is_not_told_where_it_went(two):
    hub, home, _ = two
    shut = space(hub, "Refit", people=["mel", "una"])
    sign = task(hub, home, "Paint the sign")
    go(hub, "bo", sign, "begin")
    ask = said(asked(hub, "mel", sign, shut))
    names = {i: hub.member(i)["name"] for i in ("mel", "una", "bo", "finn")}
    assert f"Afterwards {' and '.join(sorted((names['mel'], names['una'])))} can open it." in ask and "no longer can." in ask and names["finn"] in ask
    assert f"It is with {names['bo']}, who cannot open it there: it goes to {names['mel']}." in ask
    over(hub, "mel", sign, shut)
    assert has(hub, sign) == "mel" and hub.engine.holder(hub.engine.item(work(hub, sign)["_id"])) == "mel" and status(hub, sign) == "in-progress"
    assert told(hub, "bo") == []   # a limit keeps it from them there, and a record like that isn't there for them
    assert hub.find_key(M(hub, "bo"), "WEB-1") is None and hub.find_key(M(hub, "una"), "WEB-1")["key"] == hub.key_of(sign)


def test_what_only_a_workflow_makes_is_moved_by_whoever_may_edit_it_there(two):
    hub, home, other = two
    in_force(hub, "type", {"id": "Claim", "owner": ["Space", "Task"], "parent": "owned_by", "scheme": "tasks", "label": "Claim", "plural": "Claims", "title": "{name}",
                           "field": [{"name": "name", "required": True}], "made_by": {"workflow": "yard-claims", "says": "the yard's claims round makes each"}})
    round_ = {"id": "workflow:yard-claims", "kind": "automation", "name": "Claims round", "status": "active"}
    sign = task(hub, home, "Paint the sign")
    claim, under = (f"Claim/{hub.create_record(round_, 'Claim', {'name': 'Overcharged', 'owned_by': {'reference': at}})['id']}" for at in (home, sign))
    every = {a: ["everyone"] for a in ("view", "create", "edit", "move", "delete")}
    shut, open_ = with_lists(hub, "Refit", Claim={**every, "edit": ["yard-lead"]}), with_lists(hub, "Slipway", Claim={**every, "create": []})
    with pytest.raises(Denied, match="may not move claims into this space: only Yard lead may"):   # (that everyone is on its Create list is nothing to go by)
        hub.place(M(hub, "bo"), claim, shut)
    with pytest.raises(Denied, match="it holds something they may not add there"):
        hub.place(M(hub, "bo"), sign, shut)
    assert [schema.ref_of(stored(hub, r)["owned_by"]) for r in (claim, sign, under)] == [home, home, sign]
    over(hub, "bo", sign, open_)   # with what is under it
    for who, to in (("bo", open_), ("bo", other), ("una", shut)):
        over(hub, who, claim, to)   # (asked first, as any move is)
        assert schema.ref_of(stored(hub, claim)["owned_by"]) == to


def with_lists(hub, name: str, Claim: dict | None = None, **task) -> str:
    """A space in which other lists hold for tasks (or claims) than anywhere else."""
    by = specification(hub, name, Task={a: ["everyone"] for a in ("view", "create", "edit", "move", "delete")} | task, **({"Claim": Claim} if Claim else {}))
    return f"Space/{hub.create_record(NOVA, 'Space', {'name': name, 'space_specification': {'reference': space_specification(hub, permission_specification=by)}})['id']}"


def test_who_can_open_it_afterwards_is_said_by_the_lists_of_the_new_space(two):
    hub, home, _ = two
    shut = with_lists(hub, "Refit", **{a: ["yard-lead"] for a in ("view", "create", "edit", "move", "delete")})
    sign = task(hub, home, "Paint the sign")
    names = {i: hub.member(i)["name"] for i in ("mel", "una", "bo", "finn")}
    ask = said(asked(hub, "una", sign, shut))
    assert f"Afterwards {' and '.join(sorted((names['finn'], names['una'])))} can open it." in ask and "no longer can." in ask and names["bo"] in ask
    lead = has(hub, shut)   # whoever has the space it is in then
    assert f"It is with {names['bo']}, who cannot open it there: it goes to {names[lead]}." in ask
    over(hub, "una", sign, shut)
    assert has(hub, sign) == lead != "bo" and not hub.may(M(hub, "bo"), "view", sign)
    ((title, words),) = told(hub, "bo")   # the lists of the space keep it from them: they are told, and not where it went
    assert title == f"{names['una']} moved WEB-1 you had." and words == "WEB-1 went where you cannot open it: it is no longer yours."
    assert "Refit" not in title + words


def test_work_that_goes_on_is_theirs_only_where_the_lists_of_the_space_let_them_do_it(two):
    hub, home, other = two
    yard = with_lists(hub, "Refit", edit=["yard-lead"], move=["yard-lead"])
    sign, post = task(hub, home, "Paint the sign"), task(hub, home, "Dig the post in")
    for r in (sign, post):
        go(hub, "bo", r, "begin")
    over(hub, "mel", post, other)   # the same lists: it is Bo's as before
    assert hub.engine.holder(hub.engine.item(work(hub, post)["_id"])) == "bo" and not told(hub, "bo")
    over(hub, "mel", sign, yard)
    item = hub.engine.item(work(hub, sign)["_id"])
    assert hub.may(M(hub, "bo"), "view", sign) and status(hub, sign) == "in-progress" and hub.engine.holder(item) is None
    assert not hub.engine.eligibility(M(hub, "bo"), item)[0] and hub.engine.eligibility(M(hub, "una"), item)[0]
    ((title, words),) = told(hub, "bo")
    assert title == "Mel Tanner moved REF-1 (it was WEB-1) to “Refit”." and words == "Others do the work on it there: REF-1 (it was WEB-1)."
    go(hub, "una", sign, "finish")
    assert status(hub, sign) == "done"
    # one of those who do it there keeps what they had, work that nobody had yet waits for them too, and what was passed up stays where it is
    kept, free, late = task(hub, home, "Oil the hinges", who="una"), task(hub, home, "Sweep the slip"), task(hub, home, "Order the paint")
    go(hub, "una", kept, "begin")
    hub.db.items.set(work(hub, free)["_id"], {"assignee": None})
    hub.db.items.set(work(hub, late)["_id"], {"assignee": None, "role": "dock-office"})
    for r in (kept, free, late):
        over(hub, "mel", r, yard)
    assert hub.engine.holder(hub.engine.item(work(hub, kept)["_id"])) == "una"
    assert (work(hub, free)["role"], work(hub, late)["role"]) == ("yard-lead", "dock-office")
    go(hub, "una", kept, "finish")
    assert hub.engine.eligibility(M(hub, "finn"), hub.engine.item(work(hub, free)["_id"]))[0]


def test_it_leaves_the_limit_it_was_under_which_is_said_and_takes_its_own_along(two, at_a_page):
    hub, home, other = two
    hub.authz.write([(hub.lists_for("Task"), "limiter", "group:yard-lead#member")])
    una = M(hub, "una")
    sign = task(hub, home, "Paint the sign", who="una")
    post = task(hub, sign, "Dig the post in", who="una")
    hub.set_limit(una, sign, limits.SEE, people=["una", "mel"])
    assert not hub.may(M(hub, "bo"), "view", post)
    assert "Afterwards everyone here can open it." in said(asked(hub, "una", post, other))   # (not "as now")
    over(hub, "una", post, other)
    assert hub.may(M(hub, "bo"), "view", post)
    ask = said(asked(hub, "una", sign, other))
    assert "The same people can open it as now: Mel Tanner and Una Falk." in ask
    over(hub, "una", sign, other)
    assert not hub.may(M(hub, "bo"), "view", sign) and hub.key_of(sign) == "WS-2"


def test_who_can_open_what_is_under_it_is_asked_of_the_limited_ones_and_of_the_others(two, at_a_page):
    hub, home, _ = two
    in_force(hub, "type", {"id": "Claim", "extends": "Task", "scheme": "tasks", "label": "Claim", "plural": "Claims"})
    hub.authz.write([(hub.lists_for("Claim"), "limiter", "group:yard-lead#member")])
    sign = task(hub, home, "Paint the sign")
    first, _ = (f"Claim/{hub.create_record(M(hub, 'una'), 'Claim', {'title': t, 'owned_by': {'reference': sign}})['id']}" for t in ("Overcharged", "Late"))
    hub.set_limit(M(hub, "una"), first, limits.SEE, people=["una"])
    leads = {a: ["yard-lead"] for a in ("view", "create", "edit", "move", "delete")}
    yard = with_lists(hub, "Refit", Claim=leads)
    ask = said(asked(hub, "una", sign, yard))
    assert "Everyone here can open it, as now." in ask and "Bo Zwicker" in ask and "can no longer open the claims under it." in ask


def quiet(tmp_path_factory, monkeypatch):
    """The yard, with records only its leads may open: Una and Finn, not Bo."""
    def edit(doc):
        doc["access"]["schemes"]["quiet"] = {a: ["yard-lead"] for a in ("view", "create", "edit", "delete", "move")}
        doc["schemes"].append({"id": "quiet", "name": "Kept quiet", "record_types": []})
    return a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-quiet")


def test_what_is_under_it_and_hidden_from_whoever_moves_it_is_said_without_a_count_and_never_named(tmp_path_factory, monkeypatch):
    hub = quiet(tmp_path_factory, monkeypatch)
    in_force(hub, "type", {"id": "Claim", "extends": "Task", "scheme": "quiet", "label": "Claim", "plural": "Claims"})
    home, other = reviewed(hub, "Website", types=("Task", "Claim")), space(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    claims = [f"Claim/{hub.create_record(M(hub, 'una'), 'Claim', {'title': 'Overcharged', 'owned_by': {'reference': sign}})['id']}" for _ in (1, 2)]
    assert "Something under it that you cannot open goes with it." in said(asked(hub, "bo", sign, other)) and "Overcharged" not in said(asked(hub, "bo", sign, other))
    task(hub, sign, "Dig the post in")
    ask = said(asked(hub, "bo", sign, other))
    assert "What is under it goes with it: 1 record, and something you cannot open." in ask and "claim" not in ask.lower()
    assert "2 claims" in said(asked(hub, "una", sign, other))   # whoever may open them is told
    go(hub, "una", claims[0], "begin", "send")
    with pytest.raises(Invalid) as no:
        hub.place(M(hub, "bo"), sign, other)
    assert "Something under it that you cannot open is under way, and cannot go on there as it is" in str(no.value)
    assert not any(x in str(no.value) for x in ("Overcharged", "laim", "WEB-2")) and hub.key_of(sign) == "WEB-1"
    with pytest.raises(Invalid, match="WEB-2, “Overcharged”, is “In review”"):
        hub.place(M(hub, "una"), sign, other)


# ------------------------------------------------------------------------------------------------ what stays behind
def test_it_leaves_its_section_and_the_old_space_lists_it_only_when_somebody_asks(two):
    hub, home, other = two
    mel = M(hub, "mel")
    part = f"Section/{hub.create_record(mel, 'Section', {'name': 'Before the season', 'owned_by': {'reference': home}})['id']}"
    sign, post = task(hub, home, "Paint the sign", section={"reference": part}), task(hub, home, "Dig the post in")
    hub.add_to_space(mel, sign, other)   # Winter storage listed it before it held it
    assert "It leaves the section “Before the season”." in said(asked(hub, "mel", sign, other))
    over(hub, "mel", sign, other)
    over(hub, "mel", sign, space(hub, "Refit"))
    assert "section" not in stored(hub, sign) and hub.spaces_listing(mel, sign) == ([], False)   # nor does it list it once it has gone on
    over(hub, "mel", post, other, keep_listed=True)
    assert [hub.title(x["space"]) for x in hub.spaces_listing(mel, post)[0]] == ["Website"]


# ------------------------------------------------------------------------------------------------ what is refused before anything is asked
def test_what_the_space_does_not_take_is_refused_and_not_asked(two):
    hub, home, _ = two
    in_force(hub, "type", {"id": "Buoy", "label": "Buoy", "plural": "Buoys", "owner": ["Space"], "scheme": "tasks", "title": "{name}", "field": [{"name": "name"}]})
    kind = specifications.RECORDS
    spec = f"{kind}/{hub.create_record(M(hub, 'finn'), kind, {'name': 'Buoys only', 'offers': specifications.LISTED, 'types': [{'type': 'Buoy'}]})['id']}"
    hub.move_record(M(hub, "finn"), spec, approved.REVIEW)
    hub.approve_record(M(hub, "una"), spec, approved.IN_FORCE)
    sign = task(hub, home, "Paint the sign")
    with pytest.raises(Invalid, match="does not offer tasks") as no:
        hub.place(M(hub, "bo"), sign, space(hub, "Moorings", record_specification={"reference": spec}))
    assert not isinstance(no.value, MoveAsks)
    shut = space(hub, "Refit", people=["mel"])
    with pytest.raises(Denied, match="limited to other people"):
        hub.place(M(hub, "bo"), sign, shut)
    deep = home
    for _ in range(MAX_OWNER_DEPTH - 1):
        deep = task(hub, deep)
    pair = task(hub, space(hub, "Yard"), "Two levels")
    task(hub, pair)
    with pytest.raises(Invalid, match="at most 16 levels deep"):
        hub.place(M(hub, "bo"), pair, deep)
    assert hub.key_of(sign) == "WEB-1" and not moved(hub, sign) and not moved(hub, pair)


# ------------------------------------------------------------------------------------------------ the other ways to say where it is kept
def test_a_change_that_names_another_space_is_that_move_and_the_rest_is_written_there(two):
    hub, home, other = two
    sign = task(hub, home, "Paint the sign")
    change = {"title": "Paint the big sign", "owned_by": {"reference": other}}
    with pytest.raises(MoveAsks) as asks:
        hub.update_record(M(hub, "bo"), sign, change)
    assert stored(hub, sign)["title"] == "Paint the sign" and hub.key_of(sign) == "WEB-1"
    n = hub.record_version(sign)
    hub.update_record(M(hub, "bo"), sign, change, agreed=asks.value.ask["mark"])
    assert (hub.key_of(sign), stored(hub, sign)["title"], hub.direct_owner(stored(hub, sign))) == ("WS-1", "Paint the big sign", other)
    assert hub.record_version(sign) == n + 1 and len(moved(hub, sign)) == 1   # one version, of what it says
    over_ = {"owned_by": {"reference": home}}
    with pytest.raises(MoveAsks) as asks:
        hub.update_record(M(hub, "bo"), sign, over_)
    hub.update_record(M(hub, "bo"), sign, over_, agreed=asks.value.ask["mark"])
    assert hub.record_version(sign) == n + 1 and hub.key_of(sign) == "WEB-1"   # nothing else was changed: no version


def test_what_a_type_has_to_say_is_part_of_the_question_and_of_what_is_agreed_to(two, monkeypatch):
    hub, home, other = two
    sign = task(hub, home, "Paint the sign")
    plain = asked(hub, "bo", sign, other)
    monkeypatch.setitem(move_words.ANSWERS, "Task", lambda hub, member, recs, there: [f"{len(recs)} task is counted in {hub.title(there)}."])
    ask = asked(hub, "bo", sign, other)
    assert ask["says"] == [*plain["says"], "1 task is counted in Winter storage."] and ask["mark"] != plain["mark"]


# ------------------------------------------------------------------------------- types with no states of their own: the space's workflow
NOTE = {"id": "Note", "label": "Note", "plural": "Notes", "scheme": "tasks", "title": "{name}", "owner": ["Space"], "parent": "owned_by",
        "field": [{"name": "name", "label": "Name", "required": True}]}


def threads(wid: str, title: str, *states: str) -> dict:
    return {"id": wid, "title": title, "record": "Note", "start": {"to": states[0]},
            "state": [{"id": x, "label": x.capitalize(), "terminal": x == states[-1]} for x in states],
            "edge": [{"id": f"to-{b}", "label": f"To {b}", "from": a, "to": b} for a, b in zip(states, states[1:])]}


@pytest.fixture
def noted(hub):
    """Notes, which have no states: "plain" in a space that says nothing of them, and threads or ropes where one does."""
    in_force(hub, "type", NOTE)
    in_force(hub, "workflow", threads("threads", "Threads", "spun", "wound"))
    in_force(hub, "workflow", threads("ropes", "Ropes", "spun", "tied", "wound"))
    return hub, space(hub, "Website"), reviewed(hub, "Loft", "threads", ("Note",)), reviewed(hub, "Dock", "ropes", ("Note",))


def note(hub, where: str, name: str = "Wool") -> str:
    return f"Note/{hub.create_record(M(hub, 'mel'), 'Note', {'name': name, 'owned_by': {'reference': where}})['id']}"


def at(hub, ref: str) -> tuple:
    rec = stored(hub, ref)
    return rec["meta"].get("workflow"), rec.get("status")


def test_a_note_says_its_state_when_it_leaves_plain_for_a_space_s_workflow_and_back(noted):
    hub, home, loft, _ = noted
    wool = note(hub, home)
    assert at(hub, wool) == ("plain", "active")
    ask = asked(hub, "mel", wool, loft)
    assert options(ask) == {"Note|plain|active": ("", ["spun", "wound"])} and "Threads" in said(ask)
    with pytest.raises(Invalid, match="say which state of “Threads” it goes to, “Spun” or “Wound”. Nothing was moved."):
        hub.place(M(hub, "mel"), wool, loft, agreed=ask["mark"])
    assert at(hub, wool) == ("plain", "active")
    over(hub, "mel", wool, loft, states={"Note|plain|active": "spun"})
    assert at(hub, wool) == ("threads", "spun")
    ask = asked(hub, "mel", wool, home)
    key, = options(ask)
    assert key == "Note|threads|spun" and options(ask)[key][0] == "" and "“Draft, active, archived”" in said(ask)
    over(hub, "mel", wool, home, states={key: options(ask)[key][1][0]})
    assert at(hub, wool)[0] == "plain"


def test_between_two_space_workflows_a_state_of_the_same_name_is_chosen_beforehand(noted):
    hub, _, loft, dock = noted
    wool = note(hub, loft)
    assert at(hub, wool) == ("threads", "spun")
    ask = asked(hub, "mel", wool, dock)
    assert "Ropes" in said(ask) and "Threads" in said(ask)
    over(hub, "mel", wool, dock)
    assert at(hub, wool) == ("ropes", "spun")


def test_a_change_that_names_the_space_asks_the_same_of_a_note(noted):
    hub, home, loft, _ = noted
    wool = note(hub, home)
    change = {"owned_by": {"reference": loft}}
    with pytest.raises(MoveAsks) as asks:
        hub.update_record(M(hub, "mel"), wool, change)
    assert options(asks.value.ask) == {"Note|plain|active": ("", ["spun", "wound"])} and at(hub, wool) == ("plain", "active")
    hub.update_record(M(hub, "mel"), wool, change, agreed=asks.value.ask["mark"], states={"Note|plain|active": "spun"})
    assert at(hub, wool) == ("threads", "spun")
