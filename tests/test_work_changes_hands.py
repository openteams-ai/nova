"""Other lists hold for a record than did: its space is given another permission specification, one in force gets a new version, or a list of
Standard is changed (#510, ``Hub.lists_changed``). The open work of whoever may not finish it any more goes to the groups that do it then, and
what somebody can't open any more to somebody who can, as in a move. In the boatyard with the module ``tasks`` (``tests/tasks_yard.py``): Una and
Finn lead it and are its policy owners, Bo is a shipwright, Mel works in the dock office (all invented)."""
import json

import pytest

from conftest import M, notices_told, private
from nova import approved, specifications
from nova import permission_lines as lines
from nova.hub import Denied
from nova.reach import Reach
from nova.space_choice import KIND, ORGANIZATION
from specs import following
from tasks_yard import EVERY, a_yard, go, has, space, status, task, work
from test_by_space import all_of
from test_module_added_pages import _get

LEAD = ["yard-lead"]
LED = {"Task": {**EVERY, "edit": LEAD, "move": LEAD}}   # everybody sees the tasks, and the leads do them
SHUT = {"Task": all_of(LEAD)}                           # nobody else sees them


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory, monkeypatch)


def specification(h, name: str, **types) -> str:
    """One in force beside Standard that says what Standard does, but for these types: only of what a space keeps, so that a person may write it."""
    may = lines.nameable(h)
    said = [{**{k: v for k, v in x.items() if k not in ("lists", "from")}, "types": [t for t in x["types"] if t in may and t not in types]} for x in lines.in_force(h, lines.STANDARD)]
    r, = approved.put(h, [(lines.TYPE, name.lower().replace(" ", "-"), {"name": name, **lines.standard_link(h), "lines": [x for x in said if x["types"]] + _lines(types)})])
    with h._definitions_change():   # (as an approval of one ends)
        pass
    return r


def _lines(types: dict) -> list[dict]:
    return [{"types": [t], "comment": "view", "limit": [], **said} for t, said in types.items() if said]


def follow(h, at: str, to: str) -> None:
    """Finn proposes that ``at`` follows ``to``, and Una approves it."""
    h.propose_space_permissions(M(h, "finn"), at, choice(h, at, to))
    h.approve_policy(M(h, "una"), KIND, at, h.policy_pending(KIND, at)["version"])


def choice(h, at: str, to: str) -> str:
    """What is proposed so that ``at`` follows the permission specification ``to``: a space names a space specification that names it."""
    return to if at == ORGANIZATION else following(h, at, permission_specification=to)


def begun(h, place: str, title: str, who: str = "bo") -> str:
    """A task that ``who`` has and has begun."""
    r = task(h, place, title, who=who)
    go(h, who, r, "begin")
    return r


def unheld(h, r: str, **says) -> str:
    """Its work is with nobody: whoever had it is told of it no more."""
    row = work(h, r)
    h.db.items.set(row["_id"], {"assignee": None, "claimed_by": None, "status": "open", **says})
    h.engine.close_hand_notices(M(h, "finn"), None, item_id=row["_id"])
    return r


def holder(h, r: str) -> str | None:
    return h.engine.holder(h.engine.item(work(h, r)["_id"]))


def key(h, r: str) -> str:
    return h.key_of(r)


def told(h, who: str) -> list[tuple[str, str]]:
    """The open notices a person, or a group (``@group``), has of it: the title, and the words."""
    to = {"role": who[1:]} if who[0] == "@" else {"assignee": who}
    return [(i["title"], (i["output"] or {}).get("summary", "")) for i in notices_told(h, {"kind": "notice", "status": "open", **to}, sort="n")
            if not i["title"].startswith("A change to who may do what") and "since you last looked" not in (i["output"] or {}).get("summary", "")]


def would_go(h, at: str, to: str) -> dict:
    """What is said before of what the change does."""
    return h.work_that_would_go(h.kept_there(at), lines.in_force(h, h.permissions_followed(at)), lines.in_force(h, to))


def again(h, spec: str, **types) -> None:
    """A new version of the specification, in which these types have these lists (none: no line is about them): Finn writes it, Una approves it."""
    finn = M(h, "finn")
    h.move_record(finn, spec, approved.DRAFT)
    now = [{**x, "types": [t for t in x["types"] if t not in types]} for x in lines.in_force(h, spec)]
    h.update_record(finn, spec, {"lines": [x for x in now if x["types"]] + _lines(types)})
    h.move_record(finn, spec, approved.REVIEW)
    h.approve_record(M(h, "una"), spec, approved.IN_FORCE)


CHANGED = "Who may do what was changed."


# ------------------------------------------------------------------------------------------------ a space is given another one
def test_open_work_goes_to_the_groups_that_do_it_by_what_the_space_follows_now(hub):
    home, other = space(hub, "Website"), space(hub, "Winter storage")
    sign, post, hers = begun(hub, home, "Paint the sign"), begun(hub, home, "Dig the post in"), begun(hub, home, "Oil the hinges", "una")
    free, there = unheld(hub, task(hub, home, "Sweep the slip")), begun(hub, other, "Stack the masts")
    late = unheld(hub, task(hub, home, "Order the paint"), role="dock-office")   # passed up to another group
    led = specification(hub, "Led", **LED)
    assert would_go(hub, home, led) == {"work": 2, "records": 0, "nobody": 0}
    follow(hub, home, led)
    assert [holder(hub, r) for r in (sign, post, hers, there)] == [None, None, "una", "bo"]
    assert [work(hub, r)["role"] for r in (sign, free, late, there)] == ["yard-lead", "yard-lead", "dock-office", None]
    assert [status(hub, r) for r in (sign, post)] == ["in-progress"] * 2 and has(hub, sign) == "bo" and hub.may(M(hub, "bo"), "view", sign)
    assert not hub.engine.eligibility(M(hub, "bo"), hub.engine.item(work(hub, sign)["_id"]))[0]
    go(hub, "finn", sign, "finish")
    assert status(hub, sign) == "done"
    # one notice for each: whoever had it, and the group it waits for now
    assert told(hub, "bo") == [("Others go on with work that you had.", f"{CHANGED} Others do the work on them now: {key(hub, sign)} and {key(hub, post)}.")]
    assert told(hub, "@yard-lead") == [(f"2 pieces of work are back in the queue. {CHANGED}", "")] and not told(hub, "una") + told(hub, "mel")


def test_what_somebody_cannot_open_any_more_is_with_whoever_has_the_space(hub):
    home = space(hub, "Website", who="una")
    sign, post, done = begun(hub, home, "Paint the sign"), task(hub, home, "Dig the post in"), begun(hub, home, "Oil the hinges")
    go(hub, "bo", done, "finish")
    hers = begun(hub, home, "Sweep the slip", "una")
    shut = specification(hub, "Shut", **SHUT)
    assert would_go(hub, home, shut) == {"work": 2, "records": 0, "nobody": 0}
    follow(hub, home, shut)
    assert not hub.may(M(hub, "bo"), "view", sign) and [(has(hub, r), holder(hub, r)) for r in (sign, post, hers)] == [("una", "una")] * 3
    assert has(hub, done) == "una"
    ((title, words),) = told(hub, "bo")
    assert title == "Others go on with work that you had." and words == f"{CHANGED} You cannot open {key(hub, sign)} and {key(hub, post)} any more: they are no longer yours."
    ((title, words),) = told(hub, "una")   # she approved it, and is told like anybody
    assert title == "2 records are yours now." and words == f"{CHANGED} They are yours now: {key(hub, sign)} and {key(hub, post)}."
    assert not told(hub, "@yard-lead")


def test_a_group_is_told_of_a_single_piece_by_its_name_and_one_person_of_one_record(hub):
    home = space(hub, "Website")
    sign = begun(hub, home, "Paint the sign")
    follow(hub, home, specification(hub, "Led", **LED))
    assert told(hub, "bo") == [(f"Others do the work on {key(hub, sign)} now.", f"{CHANGED} Others do the work on it now: {key(hub, sign)}.")]
    ((title, _),) = told(hub, "@yard-lead")
    assert title.startswith("Back in the queue: ") and title.endswith("(Bo Zwicker: others do this work now)")


def test_work_that_no_group_does_stays_with_whoever_has_it_and_the_policy_owners_are_told_once(hub):
    home = space(hub, "Website")
    sign, free = begun(hub, home, "Paint the sign"), unheld(hub, task(hub, home, "Sweep the slip"))
    none = specification(hub, "Nobody", Task={**EVERY, "move": []})
    assert would_go(hub, home, none) == {"work": 0, "records": 0, "nobody": 2}
    follow(hub, home, none)
    assert holder(hub, sign) == "bo"
    with pytest.raises(Denied):
        go(hub, "bo", sign, "finish")
    assert status(hub, sign) == "in-progress"
    assert told(hub, "bo") == [(f"Nobody may do the work on {key(hub, sign)} now.", f"{CHANGED} Nobody may do the work on it now, so it waits: {key(hub, sign)}.")]
    said = {who: told(hub, who) for who in ("una", "finn", "bo")}
    assert said["una"] == said["finn"] == [("Nobody may do 2 pieces of open work now.",
                                            f"{CHANGED} Put somebody who can open them on the lists that hold: {key(hub, sign)} and {key(hub, free)}.")]
    follow(hub, home, specification(hub, "Nobody either", Task={**all_of(["yard-lead", "shipwright"]), "move": []}))   # (fewer see them)
    assert holder(hub, sign) == "bo" and {who: told(hub, who) for who in said} == said   # as it was, so nobody hears of it again
    follow(hub, home, specification(hub, "Led", **LED))   # and once a group does it, it is theirs
    assert holder(hub, sign) is None and work(hub, sign)["role"] == work(hub, free)["role"] == "yard-lead"


def test_work_that_nobody_could_do_before_is_not_told_of_by_every_change(hub):
    home = space(hub, "Website")
    unheld(hub, task(hub, home, "Order the paint"), role="dock-office")
    hub.db.members.set("mel", {"status": "disabled"})   # there is nobody else in that group
    led = specification(hub, "Led", **LED)
    assert would_go(hub, home, led) == {"work": 0, "records": 0, "nobody": 0}
    follow(hub, home, led)
    assert not told(hub, "una") + told(hub, "finn")


def test_nothing_changes_hands_where_nobody_loses_anything(hub):
    home = space(hub, "Website")
    sign = begun(hub, home, "Paint the sign")
    before = work(hub, sign)
    same = specification(hub, "The same", Task={**EVERY, "delete": LEAD})
    assert would_go(hub, home, same) == {"work": 0, "records": 0, "nobody": 0}
    follow(hub, home, same)
    assert work(hub, sign) == before and not told(hub, "bo") + told(hub, "@yard-lead") + told(hub, "una")


# ------------------------------------------------------------------------------------------------ records in no space
def test_for_records_in_no_space_it_is_the_same_and_spaces_keep_their_own(hub):
    in_a_space = begun(hub, space(hub, "Website"), "Paint the sign")
    assert hub.kept_there(ORGANIZATION)["type"]["$in"] == sorted(lines.held(hub))
    loose = begun(hub, space(hub, "Winter storage"), "Sweep the slip")
    hub.db.records.update({"_id": loose}, {"$set": {"scope": None}})   # (as a record that says no space is kept)
    led = specification(hub, "Led", **LED)
    assert would_go(hub, ORGANIZATION, led) == {"work": 1, "records": 0, "nobody": 0}
    follow(hub, ORGANIZATION, led)
    assert (holder(hub, loose), work(hub, loose)["role"], holder(hub, in_a_space)) == (None, "yard-lead", "bo")


# ------------------------------------------------------------------------------------------------ a new version of one in force
def test_a_new_version_that_takes_a_group_off_sends_the_work_on_in_the_spaces_that_follow_it(hub):
    spec = specification(hub, "Yard work", Task=dict(EVERY))
    home, other = space(hub, "Website"), space(hub, "Winter storage")
    follow(hub, home, spec)
    sign, there = begun(hub, home, "Paint the sign"), begun(hub, other, "Stack the masts")
    again(hub, spec, **LED)
    assert (holder(hub, sign), work(hub, sign)["role"], holder(hub, there)) == (None, "yard-lead", "bo")
    assert [t for t, _ in told(hub, "bo")] == [f"Others do the work on {key(hub, sign)} now."]
    go(hub, "una", sign, "finish")


def test_a_new_version_of_standard_sends_the_work_on_in_the_spaces_that_follow_it(hub):
    spec, home, other = specification(hub, "Yard work", Task=dict(EVERY)), space(hub, "Website"), space(hub, "Winter storage")
    follow(hub, other, spec)
    sign, there = begun(hub, home, "Paint the sign"), begun(hub, other, "Stack the masts")
    again(hub, lines.STANDARD, Task={**EVERY, "edit": LEAD, "move": LEAD})
    assert (holder(hub, sign), work(hub, sign)["role"], holder(hub, there)) == (None, "yard-lead", "bo")
    assert [t for t, _ in told(hub, "bo")] == [f"Others do the work on {key(hub, sign)} now."]


# ------------------------------------------------------------------------------------------------ what is said before
def test_whoever_proposes_and_approves_it_is_told_how_much_changes_hands_and_never_where(hub):
    home = space(hub, "Website")
    begun(hub, home, "Paint the sign"), begun(hub, home, "Dig the post in")
    led = specification(hub, "Led", **LED)
    to = choice(hub, home, led)
    says = "2 pieces of open work go to others: whoever has them could not finish them, or not open them, any more."
    assert says in _get(hub, "finn", f"/settings/permissions/of/{home}")
    hub.propose_space_permissions(M(hub, "finn"), home, to)
    private(hub, home, ["mel", "bo"])
    page = _get(hub, "una", f"/records/{to}")   # where it is approved
    assert says in page and "It is a space you may not open." in page and "Website" not in page and "Paint the sign" not in page
    draft, other = specification(hub, "Yard work", Task=dict(EVERY)), space(hub, "Winter storage")
    follow(hub, other, draft)
    begun(hub, other, "Stack the masts")
    hub.move_record(M(hub, "finn"), draft, approved.DRAFT)
    assert "of open work" not in _get(hub, "finn", f"/records/{draft}")
    hub.update_record(M(hub, "finn"), draft, {"lines": [{**x, "move": []} if x["types"] == ["Task"] else x for x in lines.in_force(hub, draft)]})
    assert "Nobody could do 1 piece of open work any more." in _get(hub, "finn", f"/records/{draft}")


def test_the_records_a_specification_holds_for_are_those_that_go_by_it(hub):
    spec, home, other = specification(hub, "Yard work", Task=dict(EVERY)), space(hub, "Website"), space(hub, "Winter storage")
    follow(hub, home, spec)
    for at in (home, other):
        task(hub, task(hub, at, "Paint the sign"), "Mix the paint")
    for usual in (lines.STANDARD, spec):
        if usual == spec:
            follow(hub, ORGANIZATION, spec)
        rows, reach = [r["_id"] for r in hub.db.records.find({}, fields=["_id"])], Reach(hub, None)
        for ref in (lines.STANDARD, spec):
            assert {r["_id"] for r in hub.db.records.find(reach.going_by(ref), fields=["_id"])} == {r for r in rows if reach.follows(r) == ref}
        assert {reach.follows(r) for r in rows} == {lines.STANDARD, spec}
    assert specifications.followed(hub, lines.TYPE, hub.records.read(*other.split("/"))) == lines.STANDARD


# ------------------------------------------------------------------------------------------------ what an action of one's own may carry
def own_action(h, **says) -> None:
    """One on tasks, in force: Finn writes it, Una approves it."""
    doc = {"id": "tidy-up", "title": "Tidy up", "record": "Task", "code": "def run(input):\n    return {}\n", **says}
    out = h.propose_action(M(h, "finn"), json.dumps(doc))
    h.approve_action(M(h, "una"), out["action_id"], out["version"])


def refused_from_now(h) -> list[str]:
    return [words for title, words in told(h, "una") if title == "Some actions would be refused now"]


def test_an_action_that_keeps_to_the_record_it_works_on_is_not_told_of(hub):
    """A task stands in one place, so whoever may read what is written on it may read what was read of it, whatever its space follows."""
    home = space(hub, "Website", who="una")
    own_action(hub, reads=["title"], writes={"set": ["description"]})
    follow(hub, home, specification(hub, "Shut", **SHUT))
    assert refused_from_now(hub) == []


def test_an_action_that_would_carry_from_one_task_into_another_s_space_is_told_of_once(hub):
    """What it asks for may be a task of another space, where fewer read: that is refused from now on, and whoever approved the change is told."""
    home = space(hub, "Website", who="una")
    own_action(hub, asks={"Task": ["title"]}, writes={"set": ["description"]}, code="def run(input, nova):\n    return {}\n")
    follow(hub, home, specification(hub, "Shut", **SHUT))
    (words,) = refused_from_now(hub)
    assert words.count("Tidy up would no longer be let to carry what tasks say into tasks.") == 1


def test_an_action_that_would_carry_a_field_to_more_readers_on_the_same_task_is_told_of(hub):
    """One record, two fields: the title is read by the leads alone from now on, and the action writes it where everybody reads."""
    home = space(hub, "Website", who="una")
    own_action(hub, reads=["title"], writes={"set": ["description"]})
    follow(hub, home, specification(hub, "Titles", Task={**EVERY, "fields": {"Task": {"title": {"view": LEAD}}}}))
    (words,) = refused_from_now(hub)
    assert "Tidy up would no longer be let to carry what tasks say into tasks." in words
