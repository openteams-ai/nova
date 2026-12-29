"""Every record has a reporter beside its assignee, who asked for it (#627): kept by the core as the assignee is, and changed only by
whoever manages members (``nova/reporters.py``). And whose a member's own record is."""
import types

import pytest

from conftest import M
from dmstree import NOVA, folder, ref, space
from nova import acting
from nova.assignees import AssigneesMixin
from nova.hub import Denied, HubError, Invalid
from nova.reporters import ReportersMixin
from test_assignee import ERRAND, desk, errand, given, has, in_force, leaves, page, tree, versions  # noqa: F401 - desk and tree are fixtures
from test_core_is_neutral import yard  # noqa: F401


# ------------------------------------------------------------------------------------------------- who it is, with no database
class Hub(ReportersMixin, AssigneesMixin):
    """People, an agent and what is above a record, as the rule reads them."""

    def __init__(self, above=(), events=None):
        folk = [("sarah", "person", None, "active"), ("mark", "person", None, "active"), ("gone", "person", None, "disabled"),
                ("helper", "agent", "mark", "active")]
        self.members_ = {i: {"id": i, "name": i, "kind": k, "sponsor": s, "status": st} for i, k, s, st in folk}
        events = events or {}
        self.db = types.SimpleNamespace(members=self.members_, events=types.SimpleNamespace(find_one=lambda q, fields=None: events.get(q["seq"])),
                                        runs={"run": {"root_event": 1}})
        self.records = types.SimpleNamespace(report=None)
        self.above = list(above)

    def _above_and_behind(self, rt, rec, actor, cause, run_id):
        yield from self.above
        yield (self.members_.get(actor.get("id")) or {}).get("sponsor")

    def _answering_people(self):
        return [self.members_["sarah"]]


AUTO = {"id": "engine", "kind": "automation"}
HELPER = {"id": "helper", "kind": "agent"}
MOVED = {1: {"actor": "gone", "actor_kind": "person"}, 2: {"actor": "engine", "actor_kind": "automation", "cause": 1},
         3: {"actor": "helper", "actor_kind": "agent"}, 4: {"actor": "engine", "actor_kind": "automation", "cause": 3}}


@pytest.mark.parametrize("why, above, actor, cause, who", [
    ("whoever makes it", ["sarah"], {"id": "mark", "kind": "person", "via_model": "a chat"}, None, "mark"),
    ("an automation: whose act set it going, though they have left", ["sarah"], AUTO, 2, "gone"),
    ("a workflow's step: whose act started its run", ["sarah"], AUTO, "run", "gone"),
    ("an automation on a schedule: whoever has the record above", ["helper", "mark"], AUTO, None, "mark"),
    ("an automation an agent's act set going: whoever has the record above", ["sarah"], AUTO, 4, "sarah"),
    ("the same with nothing above: who the agent works for", [], AUTO, 4, "mark"),
    ("an agent: whoever has the record above", ["sarah"], HELPER, None, "sarah"),
    ("an agent with nothing above: who it works for", [], HELPER, None, "mark"),
    ("nobody at all: the organization's owner", [], AUTO, None, "sarah")])
def test_who_asked_for_a_record_is_always_a_person(why, above, actor, cause, who):
    cause, run = (None, cause) if cause == "run" else (cause, None)
    assert Hub(above, MOVED)._first_reporter(None, {}, actor, cause, run) == who, why


# ------------------------------------------------------------------------------------------------- kept with the record
def asked(hub, r) -> str | None:
    """Who asked for the record: in what it is kept as and in its column, which never differ."""
    row = hub.db.records.get(r if isinstance(r, str) else ref(r))
    assert row["data"]["meta"].get("reporter") == row.get("reporter")
    return row.get("reporter")


def manages(hub) -> dict:
    """Amara, who may open the errands, manages members too."""
    hub.authz.write([("organization:main", "member_admin", "member:amara")])
    return M(hub, "amara")


def test_it_is_kept_when_the_record_is_made_and_stays_through_every_edit_hand_over_and_change_of_kind(desk):  # noqa: F811
    hub = desk
    in_force(hub, {"id": "LongErrand", "label": "Long errand", "extends": "Errand"})
    r = errand(hub, by="noor")
    assert asked(hub, r) == "noor"
    hub.assign(M(hub, "amara"), r, "liam")
    hub.update_record(M(hub, "amara"), r, {"summary": "Order more gloves", "meta": {"reporter": "amara"}})   # no write of a record says it
    hub.move_record(M(hub, "liam"), r, "under-way")
    kind = hub.change_kind(M(hub, "amara"), r, "LongErrand", {})
    assert asked(hub, kind) == "noor" and has(hub, kind) == "liam"
    leaves(hub, "noor")
    assert asked(hub, kind) == "noor"                                              # they still asked for it


def test_a_chat_counts_as_the_person_it_acts_for(desk):  # noqa: F811
    with acting.acting_for(desk, M(desk, "noor"), "a chat") as me:
        assert asked(desk, errand(desk, by=me)) == "noor"


def test_only_who_manages_members_changes_it_with_no_version_and_the_history_says_so(desk):  # noqa: F811
    hub = desk
    in_force(hub, {**ERRAND, "id": "Permit", "key": "PMT", "label": "Permit", "signature": [{"meaning": "I checked this", "roles": []}]})
    r = errand(hub, by="noor", rtype="Permit")
    hub.sign_record(M(hub, "liam"), r, "I checked this")
    boss = manages(hub)
    agent = next(m for m in hub.members("agent"))
    n, reports = versions(hub, r), lambda: hub.db.events.count({"action": "record.reported"})
    for who in (M(hub, "noor"), M(hub, "liam"), NOVA, {**agent, "kind": "agent"}, {**boss, "kind": "automation"}):   # noor asked for it, liam may write it
        with pytest.raises(HubError):
            hub.set_reporter(who, r, "liam")
    for to, why in ((agent["id"], "is not a person"), ("nobody", "is not a person")):
        with pytest.raises(Invalid, match=why):
            hub.set_reporter(boss, r, to)
    assert asked(hub, r) == "noor" and reports() == 0
    hub.set_reporter(boss, r, "liam")
    hub.set_reporter(boss, r, "liam")
    assert asked(hub, r) == "liam" and versions(hub, r) == n and reports() == 1 and hub.signatures(boss, r)[0]["current"] is True
    (row,) = [x for x in hub.history_rows(boss, r) if x["change"] == "Reporter"]
    assert (row["before"], row["after"], row["version"]) == (M(hub, "noor")["name"], M(hub, "liam")["name"], None)
    assert f"Reporter changed to {M(hub, 'liam')['name']}" in [x["text"] for x in hub.record_timeline(boss, r)]


def test_records_from_before_say_who_made_their_first_version_and_a_second_look_writes_nothing(tree):  # noqa: F811
    h = tree
    where = space(h, "Manual")
    one = folder(h, "sam", "One", where)
    auto = h.create_record(NOVA, "DocumentFolder", {"title": "Two", "owned_by": ref(where)})
    act = h.track.append(M(h, "liam"), "thing.asked", "x")
    set_going = h.create_record(NOVA, "DocumentFolder", {"title": "Three", "owned_by": ref(where)}, cause=act)
    h.update_record(M(h, "amara"), ref(one), {"title": "One more"})                # who edited it since did not make it
    every = [ref(x) for x in (where, one, auto, set_going)]
    want = ["rana", "sam", "rana", "liam"]
    assert [asked(h, r) for r in every] == want
    for r in every:
        h.db.records.update({"_id": r}, {"$unset": {"reporter": "", "data.meta.reporter": ""}})
    seq, n = h.track.head()["seq"], [versions(h, r) for r in every]
    assert h._reporters_ready() == 4 and [asked(h, r) for r in every] == want
    assert h._reporters_ready() == 0 and h.track.head()["seq"] == seq and [versions(h, r) for r in every] == n
    assert not h.db.records.exists({"reporter": None})


def test_the_page_says_who_asked_and_only_who_manages_members_is_offered_the_change(desk):  # noqa: F811
    hub = desk
    r = errand(hub, by="noor")
    boss = manages(hub)["id"]
    seen = page(hub, "liam", f"/records/{r}")[2]
    assert f'<th>Reporter</th><td><a href="/records/Person/noor">{M(hub, "noor")["name"]}</a></td>' in seen
    assert f'href="/records/{r}/reporter"' in page(hub, boss, f"/records/{r}")[2]
    assert page(hub, "liam", f"/records/{r}/reporter", "to=liam")[0] == 403 and asked(hub, r) == "noor"
    assert '<option value="noor" selected>' in page(hub, boss, f"/records/{r}/reporter")[2]
    assert page(hub, boss, f"/records/{r}/reporter", "to=liam")[0] == 303 and asked(hub, r) == "liam"


# ------------------------------------------------------------------------------------------------- a member's own record
def test_a_person_has_their_own_record_and_an_agents_owner_the_agents(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    owner = hub.member("yard-agent")["sponsor"]
    other = "finn" if owner != "finn" else "bo"
    assert has(hub, "Person/bo") == "bo" == asked(hub, "Person/bo") and has(hub, "Agent/yard-agent") == owner
    hub.add_member(una, {"id": "liam", "name": "Liam Roy", "kind": "person"})
    assert has(hub, "Person/liam") == "liam" and asked(hub, "Person/liam") == "una"    # it is theirs, and una had it made
    assert hub.records_with("bo") == hub.db.records.count({"assignee": "bo"}) - 1  # their own is not among what they have to do
    for who in (una, M(hub, "bo")):
        with pytest.raises(Denied, match="a person has their own record"):
            hub.assign(who, "Member/bo", "mel")
    hub.set_sponsor(una, "yard-agent", other)
    assert has(hub, "Agent/yard-agent") == other
    hub._set_status(una, hub.member("mel"), "disabled", "left")
    assert has(hub, "Person/mel") not in (None, "mel")
    hub._set_status(una, hub.member("mel"), "active", "back")
    assert has(hub, "Person/mel") == "mel" and asked(hub, "Person/mel") == "mel"


def test_a_start_puts_right_whose_a_persons_record_is_and_the_next_one_writes_nothing(yard):  # noqa: F811
    hub, _ = yard
    owner = hub.member("yard-agent")["sponsor"]
    for mid in ("bo", "yard-agent"):   # as an earlier version left them: with whoever answers for the organization, or with nobody
        hub.records.assign(hub.member_ref_of(mid).split("/")[0], mid, "mel" if mid == "bo" else None)
    seq = hub.track.head()["seq"]
    hub.sync_member_records()
    assert has(hub, "Person/bo") == "bo" and has(hub, "Agent/yard-agent") == owner and hub.track.head()["seq"] == seq
    kept = []
    hub.records.assign = lambda *a: kept.append(a)
    hub.sync_member_records()
    assert not kept
