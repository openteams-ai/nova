"""Following a record: a person is told, once, when someone else moves, comments on or changes a record they follow
(``nova/following.py``)."""

import pytest

from conftest import M
from nova import schema
from nova.hub import Denied, NotFound
from nova.live import Live
from nova.web.server import App, Redirect
from nova.workflows import DefinitionError

REQUEST = '''id = "Request"
key = "REQ"
scheme = "workshop-service"
followers = ["owner", "reviewers", "helper"]
[[field]]
name = "summary"
[[field]]
name = "owner"
type = "member"
[[field]]
name = "reviewers"
type = "member"
list = true
[[field]]
name = "helper"
type = "member"
agents = true
[[field]]
name = "status"
type = "choice"
choices = ["open", "review", "done"]
[lifecycle]
terminal = ["done"]
field = "status"
initial = "open"
final = ["done"]
[[lifecycle.transition]]
from = ["open"]
to = "review"
[[lifecycle.transition]]
from = ["review"]
to = "done"
[[lifecycle.transition]]
from = ["review"]
to = "open"
'''

SECRET = "the boiler needs replacing in March"


@pytest.fixture
def desk(hub):
    hub.approve(M(hub, "amara"), "type", "Request", hub.propose("type", M(hub, "rana"), REQUEST)["version"])
    hub._live = Live(hub)
    return hub


def _request(hub, **data):
    rec = hub.create_record(M(hub, "amara"), "Request", {"summary": "Order gloves", **data})
    return f"Request/{rec['id']}"


def _told(hub, who, ref=None):
    """The notices about followed records in a person's inbox."""
    return [i for i in hub.engine.inbox(M(hub, who)) if i["kind"] == "notice"
            and (i.get("output") or {}).get("follows") and (ref is None or i["output"]["follows"] == ref)]


def test_a_person_follows_and_unfollows_a_record_they_may_read(desk):
    hub, ref = desk, _request(desk)
    noor = M(hub, "noor")
    assert not hub.following.is_following(noor, ref)
    assert hub.following.follow(noor, ref) is True
    assert hub.following.is_following(noor, ref) and hub.following.follow(noor, ref) is False  # once
    assert hub.db.events.find_one({"action": "follow.added", "subject": ref, "data.member": "noor"})
    assert hub.following.unfollow(noor, ref) is True
    assert not hub.following.is_following(noor, ref) and hub.following.unfollow(noor, ref) is False
    assert hub.db.events.find_one({"action": "follow.removed", "subject": ref, "data.member": "noor"})
    with pytest.raises(Denied, match="you may not read this record, so you cannot follow it"):
        hub.following.follow(M(hub, "sam"), ref)  # billing reads no service records
    with pytest.raises(NotFound, match="there is no record Request/nothing"):
        hub.following.follow(noor, "Request/nothing")


def test_an_agent_cannot_follow_a_record(desk):
    hub, ref = desk, _request(desk)
    agent = M(hub, "scribe-agent")
    with pytest.raises(Denied, match="an agent does not follow records: only people do"):
        hub.following.follow(agent, ref)
    with pytest.raises(Denied, match="an agent does not follow records: only people do"):
        hub.following.unfollow(agent, ref)
    hub.update_record(M(hub, "amara"), ref, {"helper": "scribe-agent"})  # named in a followers field: still no
    hub.update_record(M(hub, "amara"), ref, {"summary": "Order more gloves"})
    assert hub.following.followers(ref) == [] and not hub.db.items.find_one({"assignee": "scribe-agent",
                                                                             "output.follows": ref})
    hub._live.comment(agent, ref, "Noted.")  # nor does commenting make an agent follow
    assert hub.db.follows.find_one({"member": "scribe-agent"}) is None


def test_the_people_a_type_s_followers_fields_name_follow_without_asking(desk):
    hub = desk
    ref = _request(desk, owner="liam", reviewers=["noor", "jo"])
    assert {m["id"] for m in hub.following.followers(ref)} == {"liam", "noor", "jo"} - {"jo"}  # jo reads none
    hub.update_record(M(hub, "amara"), ref, {"summary": "Order more gloves"})
    assert [i["title"] for i in _told(hub, "liam")] == [f"{hub.key_of(ref)}: 1 change"]
    assert len(_told(hub, "noor")) == 1 and _told(hub, "jo") == []
    # they stop by saying so, and a field that names them does not bring them back
    hub.following.unfollow(M(hub, "noor"), ref)
    hub.update_record(M(hub, "amara"), ref, {"summary": "Order gloves again"})
    assert len(_told(hub, "noor")) == 1 and [i["repeats"] for i in _told(hub, "liam")] == [2]
    assert not hub.following.is_following(M(hub, "noor"), ref)
    hub.following.follow(M(hub, "noor"), ref)
    assert hub.following.is_following(M(hub, "noor"), ref)


def test_whoever_comments_follows_unless_they_chose_already(desk):
    hub, ref = desk, _request(desk)
    hub._live.comment(M(hub, "noor"), ref, "Are these the right size?")
    assert hub.following.is_following(M(hub, "noor"), ref)
    assert hub.db.follows.find_one({"member": "noor", "ref": ref})["how"] == "commented"
    hub._live.comment(M(hub, "liam"), ref, "Medium.")  # noor is told; liam is the one who wrote it
    assert [i["title"] for i in _told(hub, "noor")] == [f"{hub.key_of(ref)}: 1 change"] and _told(hub, "liam") == []
    hub.following.unfollow(M(hub, "noor"), ref)
    hub._live.comment(M(hub, "noor"), ref, "Thanks.")  # they chose to stop: commenting does not undo that
    assert not hub.following.is_following(M(hub, "noor"), ref)
    c = hub._live.comment(M(hub, "liam"), ref, "Anything else?")
    hub._live.reply(M(hub, "amara"), ref, c["id"], "No.")  # a reply is a comment too, and its writer follows
    assert hub.following.is_following(M(hub, "amara"), ref) and hub.following.is_following(M(hub, "liam"), ref)


def test_a_move_a_comment_and_a_change_give_one_notice_that_counts_them(desk):
    hub = desk
    ref = _request(desk, owner="liam")
    amara, liam = M(hub, "amara"), M(hub, "liam")
    hub.update_record(amara, ref, {"summary": "Order more gloves"})
    hub.move_record(amara, ref, "review")
    hub._live.comment(amara, ref, "Please look.")
    mine = _told(hub, "liam", ref)
    assert len(mine) == 1  # one notice for this follower and this record, not three
    assert mine[0]["title"] == f"{hub.key_of(ref)}: 3 changes" and mine[0]["repeats"] == 3
    assert len(hub.db.items.find({"output.follows": ref})) == 1
    assert hub.db.events.find_one({"action": "follow.told", "subject": ref, "data.told": ["liam"]})
    hub.engine.acknowledge(liam, mine[0]["id"])  # once they have read it, the next change is a notice of its own
    hub.update_record(amara, ref, {"summary": "Order gloves, medium"})
    again = _told(hub, "liam", ref)
    assert len(again) == 1 and again[0]["id"] != mine[0]["id"] and again[0]["title"] == f"{hub.key_of(ref)}: 1 change"
    # one record's notices are not another's
    other = _request(desk, owner="liam")
    hub.update_record(amara, other, {"summary": "Order masks"})
    assert [i["title"] for i in _told(hub, "liam", other)] == [f"{hub.key_of(other)}: 1 change"]
    assert len(_told(hub, "liam", ref)) == 1


def test_a_person_is_never_told_of_their_own_change(desk):
    hub = desk
    ref = _request(desk, owner="liam", reviewers=["noor"])
    liam = M(hub, "liam")
    hub.update_record(liam, ref, {"summary": "Order masks"})
    hub.move_record(liam, ref, "review")
    hub._live.comment(liam, ref, "Over to you.")
    assert _told(hub, "liam") == []
    assert [i["repeats"] for i in _told(hub, "noor")] == [3]  # the others were told of all three


def test_a_notice_names_the_record_by_its_key_and_never_shows_what_changed(desk):
    hub = desk
    ref = _request(desk, owner="liam", summary="Old words")
    amara = M(hub, "amara")
    hub.update_record(amara, ref, {"summary": SECRET})
    hub.move_record(amara, ref, "review", comment="Moved because of " + SECRET)
    hub._live.comment(amara, ref, SECRET)
    notice = hub.db.items.find_one({"assignee": "liam", "output.follows": ref})
    said = f"{notice['title']} {notice['output']} {hub.db.runs.get(notice['run_id'])['title']}"
    assert hub.key_of(ref) in notice["title"]
    for value in (SECRET, "boiler", "Old words", "review", "Order gloves"):
        assert value not in said, value
    page = App(hub, dev=False).page_item({"me": M(hub, "liam"), "query": {}, "path": f"/items/{notice['id']}"},
                                         notice["id"])
    assert hub.key_of(ref) in page and SECRET not in page and "boiler" not in page


def test_a_follower_who_loses_access_is_told_nothing_more(desk):
    hub = desk
    ref = _request(desk, owner="liam", reviewers=["noor"])
    amara = M(hub, "amara")
    hub.update_record(amara, ref, {"summary": "One"})
    assert len(_told(hub, "noor")) == 1
    hub.set_roles(M(hub, "rana"), "noor", [])  # an assistant no more: she reads no service records
    hub.update_record(amara, ref, {"summary": "Two"})
    hub._live.comment(amara, ref, "Three")
    assert [m["id"] for m in hub.following.followers(ref)] == ["amara", "liam"]  # amara follows: she commented
    kept = hub.db.items.find_one({"assignee": "noor", "output.follows": ref})
    assert kept["repeats"] == 1  # what she was told before stays as it was; nothing after it was added
    # and the one who follows by asking is no different
    hub.following.follow(M(hub, "liam"), ref)
    hub.set_roles(M(hub, "rana"), "liam", [])
    hub.update_record(amara, ref, {"summary": "Four"})
    assert hub.db.items.find_one({"assignee": "liam", "output.follows": ref})["repeats"] == 3  # the three before


def test_the_record_page_offers_follow_and_unfollow_to_people_only(desk):
    hub, ref = desk, _request(desk, owner="liam")
    app, rtype, rid = App(hub, dev=False), *ref.split("/", 1)

    def page(who):
        return str(app.page_record({"me": M(hub, who), "query": {}, "path": "/records/" + ref}, rtype, rid))

    def press(who, verb):
        with pytest.raises(Redirect) as to:
            app.post_follow({"me": M(hub, who), "query": {}, "path": f"/records/{ref}/{verb}", "body": b""},
                            rtype, rid, verb)
        return to.value
    assert f'action="/records/{ref}/follow" class="inline"><button class="btn secondary" aria-pressed="false">Follow' \
        in page("noor")
    assert press("noor", "follow") is not None and hub.following.is_following(M(hub, "noor"), ref)
    assert f'action="/records/{ref}/unfollow"' in page("noor") and ">Unfollow<" in page("noor")
    assert ">Unfollow<" in page("liam")  # named in a followers field: already following
    press("liam", "unfollow")
    assert ">Follow<" in page("liam") and not hub.following.is_following(M(hub, "liam"), ref)
    assert ">Follow<" not in page("scribe-agent") and ">Unfollow<" not in page("scribe-agent")
    with pytest.raises(Denied, match="an agent does not follow records: only people do"):
        press("scribe-agent", "follow")


def test_followers_names_member_fields_of_the_type():
    head = 'id = "Thing"\nscheme = "x"\n'
    fields = ('[[field]]\nname = "owner"\ntype = "member"\n[[field]]\nname = "team"\ntype = "member"\nlist = true\n'
              '[[field]]\nname = "summary"\n[[field]]\nname = "about"\ntype = "reference"\ntarget = ["Thing"]\n')
    assert schema.parse(head + 'followers = ["owner", "team", "owner"]\n' + fields).followers == ["owner", "team"]
    assert schema.parse(head + fields).followers == []
    for said, why in [
            ('followers = ["owner", "nobody"]', "followers: 'nobody' is not a field of Thing"),
            ('followers = ["ownr"]', "followers: 'ownr' is not a field of Thing (did you mean 'owner'?)"),
            ('followers = ["summary"]', "followers: 'summary' is a string field; a follower is named by a member field"),
            ('followers = ["about"]', "followers: 'about' is a reference field; a follower is named by a member field"),
            ('followers = "owner"', "followers: a list of member fields, as in \"followers\": [\"owner\"]: the people "
                                    "in them follow its records without asking"),
            ('followers = [1]', "followers: a list of member fields, as in \"followers\": [\"owner\"]: the people "
                                "in them follow its records without asking")]:
        with pytest.raises(DefinitionError) as exc:
            schema.parse(head + said + "\n" + fields)
        assert why in exc.value.problems, (said, exc.value.problems)


def test_a_type_under_another_follows_as_its_parent_says(desk):
    hub = desk
    child = ('id = "Errand"\nextends = "Request"\nkey = "ERR"\n[[field]]\nname = "where"\n')
    hub.approve(M(hub, "amara"), "type", "Errand", hub.propose("type", M(hub, "rana"), child)["version"])
    assert hub.record_type("Errand").followers == ["owner", "reviewers", "helper"]
    rec = hub.create_record(M(hub, "amara"), "Errand", {"summary": "Collect it", "owner": "liam"})
    ref = f"Errand/{rec['id']}"
    hub.update_record(M(hub, "amara"), ref, {"where": "the depot"})
    assert [i["title"] for i in _told(hub, "liam", ref)] == [f"{hub.key_of(ref)}: 1 change"]


def test_a_records_work_tab_leaves_out_the_notices_that_tell_its_followers_of_a_change(desk):
    """The run a follower's notice hangs on is about the record (it names it) but is the follower's own work, in their
    inbox: the record's Work tab lists no one's, the follower's included."""
    hub, ref = desk, _request(desk, owner="liam")
    hub.update_record(M(hub, "amara"), ref, {"summary": "Order masks"})
    assert len(_told(hub, "liam", ref)) == 1   # the notice, on its run
    key = hub.key_of(ref)
    assert any(r["title"] == f"A record you follow: {key}" for r in hub.engine.runs(mentions=ref))
    app, rtype, rid = App(hub, dev=False), *ref.split("/", 1)
    for who in ("amara", "liam"):
        page = str(app.page_record({"me": M(hub, who), "query": {"tab": "work"}, "path": "/records/" + ref}, rtype, rid))
        assert "A record you follow" not in page and "No work about this record yet." in page
