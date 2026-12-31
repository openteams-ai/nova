"""``Hub.may(member, action, what)``: whether a member may, about a record or a type, and what was asked to say so (#682)."""
import json

import pytest

import access_records
from conftest import M, private
from nova import acting, permissions, specifications
from test_access_same import BEFORE, world


def rules(answer) -> list[tuple[str, bool]]:
    return [(s.rule, s.ok) for s in answer.steps]


@pytest.fixture
def org(hub):
    records, _ = world(hub)
    return hub, records


def test_it_never_says_no_to_what_someone_can_do_and_says_who_may_open_each_record(org):
    """Held against what each member could do, found out by trying (``access_records``). A member's record is left out of the changes: it
    is changed field by field, by the rules of ``nova/people.py`` and no list."""
    hub, records = org
    before = json.loads(BEFORE.read_text())
    for name, member, chat in access_records.members_of(hub):
        for act in access_records.ACTS:
            could = [n for n in (before[name].get(act) or {}).get("yes", []) if (act != "edit" or n != "Member")
                     and n not in specifications.REPLACED]   # (a new organization has neither of the two kinds a record specification took in)
            if chat:
                with acting.acting_for(hub, member, chat) as held:
                    may = {n for n, ref in records.items() if hub.may(held, act, ref)}
            else:
                may = {n for n, ref in records.items() if hub.may(member, act, ref)}
            assert set(could) <= may, (name, act)
            if act == "view":
                assert may == set(could), name


def test_a_record_out_of_reach_is_a_no_and_its_type_is_not(org):
    hub, records = org
    liam, sam, shut, seen = M(hub, "liam"), M(hub, "sam"), records["private document"], records["open document"]
    assert hub.may(liam, "view", "Document") and hub.may(liam, "view", seen) and not hub.may(liam, "view", shut)
    assert rules(hub.may(liam, "view", shut)) == [(permissions.LIST, True), (permissions.REACH, True), (permissions.LIMIT, False)]
    assert hub.may(liam, "view", shut).stopped.of == records["private space"]   # (told to who asks why alone, and named to nobody who may not open it)
    assert hub.may(sam, "edit", shut) and hub.may(sam, "edit", shut).stopped is None
    # the record itself says the same as its reference, and a new one is asked of by where it would be kept
    assert not hub.may(liam, "view", hub.records.read(*shut.split("/", 1)))
    assert hub.may(sam, "create", "Document", at=records["private space"])
    hub.set_roles(M(hub, "rana"), "noor", ["document-author"])
    noor = M(hub, "noor")
    assert hub.may(noor, "create", "Document") and hub.may(noor, "create", "Document", at=records["open space"])
    assert not hub.may(noor, "create", "Document", at=records["private space"])
    assert hub.may_create(noor, "Document") and not hub.may_create(noor, "Document", records["private space"])


def test_it_stops_at_the_first_no_unless_every_step_is_asked_for(org):
    hub, records = org
    jo, shut = M(hub, "jo"), records["private document"]
    assert rules(hub.may(jo, "delete", shut)) == [(permissions.LIST, False)]
    assert rules(hub.may(jo, "delete", shut, every=True)) == [
        (permissions.LIST, False), (permissions.BY_HAND, True), (permissions.KEPT, True), (permissions.REACH, True), (permissions.LIMIT, False)]
    with pytest.raises(ValueError, match="not an action on records"):
        hub.may(jo, "erase", shut)


def test_an_agent_without_direct_writes_changes_a_record_through_its_work_only(org):
    hub, records = org
    agent = next(m for m in hub.members("agent") if hub.allowed(m, "edit", ("type", "Customer")) or hub.allowed(m, "edit", ("type", "Visit")))
    ref = records["Customer"] if hub.allowed(agent, "edit", ("type", "Customer")) else records["Visit"]
    assert not hub.writes_directly(agent)
    assert hub.may(agent, "edit", ref).stopped.rule == permissions.BY_HAND
    assert hub.may(agent, "edit", ref, by_hand=False) and hub.may(agent, "view", ref) and hub.may(agent, "comment", ref)


def test_a_members_record_is_never_made_moved_or_deleted_by_hand(org):
    hub, records = org
    for m in hub.members("person"):
        for act in ("create", "move", "delete"):
            answer = hub.may(M(hub, m["id"]), act, records["Member"] if act != "create" else "Member", every=True)
            assert (permissions.KEPT, False) in rules(answer) and not answer


def test_asked_of_many_records_it_says_what_it_says_of_each(org):
    hub, records = org
    recs = [hub.records.read(*ref.split("/", 1)) for ref in records.values()]
    for mid in ("sam", "liam", "rana", "jo"):
        for act in ("view", "edit", "delete"):
            member = M(hub, mid)
            assert hub.those(member, act, recs) == {ref for ref in records.values() if hub.may(member, act, ref)}, (mid, act)


def test_what_a_request_keeps_of_its_readers_reach_ends_when_a_record_is_written(org):
    """A page asks of many records and reads their spaces once; someone taken off a space is out of it at the very next question."""
    hub, records = org
    sam, rana, shut, space = M(hub, "sam"), M(hub, "rana"), records["private document"], records["private space"]
    with hub.definitions_read_once():
        hub.read_as(sam)
        assert hub.may(sam, "view", shut) and hub._reach_now(sam) is hub._reach_now(sam)
        assert hub._reach_now(rana) is not hub._reach_now(rana)   # kept for the reader alone
        private(hub, space, ["rana"], ["workshop-manager"])
        assert not hub.may(sam, "view", shut)


def test_what_a_request_keeps_ends_when_who_is_in_a_group_is_written_too(org):
    hub, records = org
    noor, shut = M(hub, "noor"), records["private document"]
    private(hub, records["private space"], ["rana", "sam"], ["document-author"])
    with hub.definitions_read_once():
        hub.read_as(noor)
        assert hub._reach_now(noor).keeps_from(records["private space"])
        hub.authz.write([("group:document-author", "member", "member:noor")])
        assert not hub._reach_now(noor).keeps_from(records["private space"]) and hub.may(M(hub, "noor"), "view", shut)


def test_what_is_read_at_once_within_somebodys_reading_goes_on_for_them(org):
    """A tool's answer is no page: what it reads at once is a part of it, and a title said in it, or after it, is still said for its reader. A
    request of the web server's begins for no one."""
    hub, records = org
    noor = M(hub, "noor")
    with hub.reading_as(noor):
        with hub.definitions_read_once():
            assert hub.reader_now() == noor
        assert hub.reader_now() == noor
        with hub.definitions_read_once(request=True):
            assert hub.reader_now() is None
    assert hub.reader_now() is None
    with hub.definitions_read_once():
        hub.read_as(noor)
    assert hub.reader_now() is None   # what a request was told of its reader ends with it


def test_a_write_made_while_reading_as_someone_else_ends_what_was_kept_for_the_reader(org):
    """``reading_as``, and a model acting for a person, give the reader back with what was kept for them: never with a reach from
    before a write."""
    hub, records = org
    sam, rana, shut, space = M(hub, "sam"), M(hub, "rana"), records["private document"], records["private space"]
    with hub.definitions_read_once():
        hub.read_as(sam)
        kept = hub._reach_now(sam)
        with hub.reading_as(rana):
            hub._reach_now(rana)
        assert hub._reach_now(sam) is kept   # nothing was written: it is given back
        with hub.reading_as(rana):
            private(hub, space, ["rana"], ["workshop-manager"])
        assert not hub.may(sam, "view", shut)
        private(hub, space, ["rana", "sam"], ["workshop-manager"])
        assert hub.may(sam, "view", shut)
        with acting.acting_for(hub, rana, "a-chat") as held:
            hub.write_limit(held, space, "see", ["rana"], ["workshop-manager"])
        assert not hub.may(sam, "view", shut)


def test_who_wrote_something_is_named_by_the_lists_also_once_they_are_out_of_the_space(org):
    """Naming a version's authors asks the lists alone: someone taken off a space since still wrote what they wrote, and the
    two-person rule goes on counting them."""
    hub, records = org
    rana, space, shut = M(hub, "rana"), records["private space"], records["private document"]
    private(hub, space, ["rana"], ["workshop-manager"])
    sam = M(hub, "sam")
    assert hub.listed(sam, "edit", shut) and not hub.may(sam, "edit", shut) and not hub.listed(M(hub, "liam"), "edit", shut)
    hub.update_record(rana, shut, {"title": "Site plan, as Sam left it"}, authors=["sam", "rana"])
    assert "sam" in hub.db.record_versions.find({"type": "Document", "id": shut.split("/")[1]}, sort=[("version", -1)], limit=1)[0]["authors"]


def test_a_move_out_of_reach_is_not_refused_as_a_list_they_are_on(org):
    """The words of a refusal name the list only when that is what stops them."""
    hub, records = org
    rana, shut = M(hub, "rana"), records["private document"]
    rec = hub.records.read(*shut.split("/", 1))
    private(hub, records["private space"], ["sam"])
    rt = hub.type_for(hub.record_type("Document"), rec)
    assert not hub.may(M(hub, "rana"), "move", shut) and hub.listed(M(hub, "rana"), "move", shut)
    whys = [hub.move_refusal(M(hub, "rana"), rt, shut, rec, t, bare=True) or "" for t in rt.lifecycle["transition"] if t["by"] != "workflow"]
    assert whys and not any(hub._who_words("move", rt.data_class, "x").split("x", 1)[1] in w for w in whys)
