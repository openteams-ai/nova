"""The everyday changes a person's chat makes through ``what_can_be_done``, ``do_it`` and ``remove_it`` (``nova/doable_more.py``,
#790): each done once, refused once for who asks, and refused once by the page's own rule."""
from conftest import M, private
from nova.live import live_of
from tasks_yard import space, stored, task, work
from test_doable import call, offered, ok, refused, yard  # noqa: F401 - the fixture
from test_mentions import AGENT, _let_read, _page, notes  # noqa: F401 - the fixture
from test_rules import CHIT, _packet, _type


def do(hub, who, action, of=None, tool="do_it", **given):
    return call(hub, who, tool, action=action, **({"of": of} if of else {}), **({"with": given} if given else {}))


def agreed(hub, who, action, of=None, tool="do_it", **given):
    """The question the page asks, then the same call with its mark."""
    first = ok(do(hub, who, action, of, tool, **given))
    assert first["done"] is False and first["question"], first
    return first, do(hub, who, action, of, tool, confirm=first["confirm"], **given)


def shut_task(hub):
    """A task only Mel may open."""
    return task(hub, space(hub, "Refit", people=["mel"]), "Survey the keel", who="mel")


def kept_out(res):
    """Refused, and the words say nothing of the record."""
    assert res["isError"] and "Survey" not in res["content"][0]["text"], res


def comment(hub, who, ref, words="Is the primer on?"):
    return live_of(hub).comment(M(hub, who), ref, words)["id"]


# ------------------------------------------------------------------------------------------------- comments
def test_a_comment_is_replied_to_resolved_and_opened_again(yard):
    hub, _, sign = yard
    cid = comment(hub, "bo", sign)
    ok(call(hub, "mel", "add_comment", record=sign, body="It is.", thread=cid))
    assert hub.db.live_comments.get(cid)["replies"][0]["model"] is True
    assert cid in offered(hub, "mel", sign)["comment.resolve"]["needs"][0]["choices"]
    assert "comment.reopen" not in offered(hub, "mel", sign)
    ok(do(hub, "mel", "comment.resolve", sign, comment=cid))
    assert hub.db.live_comments.get(cid)["resolved"]
    assert "already resolved" in refused(do(hub, "mel", "comment.resolve", sign, comment=cid), "invalid")
    ok(do(hub, "bo", "comment.reopen", sign, comment=cid))
    assert not hub.db.live_comments.get(cid)["resolved"]
    keel = shut_task(hub)
    theirs = comment(hub, "mel", keel)
    for action in ("comment.resolve", "comment.reopen"):
        kept_out(do(hub, "finn", action, keel, comment=theirs))
    kept_out(call(hub, "finn", "add_comment", record=keel, body="x", thread=theirs))


def test_only_ones_own_comment_is_deleted_and_only_after_the_pages_question(yard):
    hub, _, sign = yard
    cid = comment(hub, "mel", sign)
    reply = live_of(hub).reply(M(hub, "bo"), sign, cid, "Done.")["replies"][0]["id"]
    assert list(offered(hub, "mel", sign)["comment.delete"]["needs"][0]["choices"]) == [cid]
    assert list(offered(hub, "bo", sign)["comment.delete"]["needs"][0]["choices"]) == [f"{cid}/{reply}"]
    asked, res = agreed(hub, "mel", "comment.delete", sign, "remove_it", comment=cid)
    assert asked["question"] == live_of(hub).DELETE_ASK
    ok(res)
    assert hub.db.live_comments.get(cid)["deleted"]
    res = do(hub, "mel", "comment.delete", sign, "remove_it", comment=f"{cid}/{reply}")
    assert "only the person who wrote" in refused(res, "denied")   # (refused, not asked about)
    keel = shut_task(hub)
    kept_out(do(hub, "finn", "comment.delete", keel, "remove_it", comment=comment(hub, "mel", keel), confirm="x"))
    assert refused(do(hub, "mel", "comment.delete", sign, comment=cid), "invalid")   # (not an action of do_it)


def suggestion(hub, ref, cid, words):
    live_of(hub).suggest(M(hub, AGENT), ref, cid, "body", *words)
    return f"{cid}/{hub.db.live_comments.get(cid)['replies'][-1]['id']}"


def test_a_suggested_edit_is_taken_or_turned_down(notes):
    hub = notes
    _let_read(hub)
    ref, rec = _page(hub, "Backups")
    cid = live_of(hub).comment(M(hub, "jo"), ref, f"@{AGENT} tidy this?")["id"]
    taken = suggestion(hub, ref, cid, ("IT only", "the IT contractor only"))
    left = suggestion(hub, ref, cid, ("every night", "every night at 02:00"))
    shown = ok(call(hub, "jo", "read_comments", record=ref))["comments"]
    assert shown[0]["replies"][0]["id"] == taken and shown[0]["replies"][0]["suggests"]["status"] == "open"
    assert set(offered(hub, "jo", ref)["comment.accept"]["needs"][0]["choices"]) == {taken, left}
    ok(do(hub, "jo", "comment.accept", ref, comment=taken))
    now = hub.records.read("Note", rec["id"])
    assert "the IT contractor only" in now["body"] and now["meta"]["kept"]["model"] is True
    assert "already" in refused(do(hub, "jo", "comment.accept", ref, comment=taken), "invalid")
    ok(do(hub, "jo", "comment.reject", ref, comment=left))
    assert "already" in refused(do(hub, "jo", "comment.reject", ref, comment=left), "invalid")
    again = suggestion(hub, ref, cid, ("IT", "our IT"))
    private(hub, ref, ["jo"])
    for action in ("comment.accept", "comment.reject"):
        res = do(hub, "sam", action, ref, comment=again)
        assert res["isError"] and "Backups" not in res["content"][0]["text"], res


# ------------------------------------------------------------------------------------------------- records
def test_who_asked_is_changed_by_who_manages_members(hub):
    amara = M(hub, "amara")
    _type(hub, CHIT, "Chit")
    chit = f"Chit/{hub.create_record(amara, 'Chit', {'amount': 10})['id']}"
    assert "record.reporter" not in offered(hub, "liam", chit)
    assert "manages members" in refused(do(hub, "liam", "record.reporter", chit, to="liam"), "denied")
    hub.authz.write([("organization:main", "member_admin", "member:amara")])
    assert "record.reporter" not in offered(hub, "amara", chit)   # their own, not by a group: not their chat's
    hub.authz.write([("group:keepers", "member", "member:amara"), ("organization:main", "member_admin", "group:keepers#member")])
    assert "record.reporter" in offered(hub, "amara", chit)
    ok(do(hub, "amara", "record.reporter", chit, to=M(hub, "liam")["name"]))
    assert hub.records.read(*chit.split("/"))["meta"]["reporter"] == "liam"
    private(hub, chit, ["amara"])
    assert do(hub, "liam", "record.reporter", chit, to="liam")["isError"]


LINKS = 'id = "Chit"\nkey = "CHT"\nscheme = "workshop-service"\n[[field]]\nname = "amount"\ntype = "number"\n[links]\nrelates = ["Chit"]\n'


def test_a_record_is_linked_and_the_link_taken_off_after_the_pages_question(hub):
    amara = M(hub, "amara")
    _type(hub, LINKS, "Chit")
    one, two = (f"Chit/{hub.create_record(amara, 'Chit', {'amount': n})['id']}" for n in (1, 2))
    assert "relates" in offered(hub, "amara", one)["record.link"]["needs"][0]["choices"]
    ok(do(hub, "amara", "record.link", one, rel="relates", to=two))
    assert hub.db.links.find_one({"from_ref": one, "rel": "relates", "to_ref": two})
    assert "has no link" in refused(do(hub, "amara", "record.link", one, rel="blocks", to=two), "invalid")
    asked, res = agreed(hub, "amara", "record.unlink", one, "remove_it", rel="relates", to=two)
    assert asked["question"].startswith("Unlink ")
    ok(res)
    assert not hub.db.links.find_one({"from_ref": one, "rel": "relates"})
    _, res = agreed(hub, "amara", "record.unlink", one, "remove_it", rel="relates", to=two)
    assert "is not linked" in refused(res, "not_found")
    ok(do(hub, "amara", "record.link", one, rel="relates", to=two))
    private(hub, one, ["amara"])
    for action, tool in (("record.link", "do_it"), ("record.unlink", "remove_it")):
        assert do(hub, "liam", action, one, tool, rel="relates", to=two)["isError"]
    private(hub, two, ["rana"])   # nor is it linked to what one may not open
    assert do(hub, "amara", "record.link", one, rel="relates", to=two)["isError"]


def test_a_pin_is_moved_to_the_newest_version(hub):
    amara, chit, ref = _packet(hub)
    assert "record.repin" not in offered(hub, "amara", ref)
    hub.update_record(amara, chit, {"amount": 11})
    assert offered(hub, "amara", ref)["record.repin"]["needs"][0]["choices"] == {"counted": "Counted"}
    assert "no pinned reference" in refused(do(hub, "amara", "record.repin", ref, field="title"), "invalid")
    private(hub, ref, ["amara"])
    assert do(hub, "liam", "record.repin", ref, field="counted")["isError"]
    ok(do(hub, "amara", "record.repin", ref, field="counted"))
    assert hub.read_record(amara, ref)["counted"][0]["version"] == 2


# ------------------------------------------------------------------------------------------------- work
def test_work_is_taken_from_whoever_has_it(yard):
    hub, _, sign = yard
    item = work(hub, sign)
    run = item["run_id"]
    who = next(m for m in ("finn", "una") if "item.take_over" in offered(hub, m, sign))
    assert offered(hub, who, sign)["item.take_over"]["needs"][0]["choices"][item["id"]]
    assert "only overdue work" in refused(do(hub, who, "item.take_over", run, item=item["id"], note="Bo is away"), "denied")
    assert hub.engine.item(item["id"])["assignee"] == "bo"
    ok(do(hub, who, "item.take_over", run, item=item["id"], note="Bo is away", to="Mel"))
    assert hub.engine.item(item["id"])["assignee"] == "mel"
    other = work(hub, task(hub, stored(hub, sign)["owned_by"]["reference"], "Bail the boat"))
    res = do(hub, who, "item.take_over", run, item=other["id"], note="x", to="me")   # not an item of this work
    assert refused(res, "not_found") == hub.engine.NO_ITEM
    keel = shut_task(hub)
    theirs = work(hub, keel)
    kept_out(do(hub, who, "item.take_over", theirs["run_id"], item=theirs["id"], note="x", to="me"))
    res = do(hub, who, "item.take_over", run, item=theirs["id"], note="x", to="me")   # nor by naming it beside another work
    assert refused(res, "not_found") == hub.engine.NO_ITEM and hub.engine.item(theirs["id"])["assignee"] == "mel"


# ------------------------------------------------------------------------------------------------- one's own
def test_ones_own_filters(yard):
    hub, _, _ = yard
    ok(do(hub, "mel", "filter.save", name="Done work", type="Task", query="?f.status=done"))
    mine = hub.saved_filters("mel")[0]
    assert offered(hub, "mel")["filter.rename"]["needs"][0]["choices"] == {mine["id"]: "Done work"}
    assert "filter.rename" not in offered(hub, "bo") and "no such saved filter" in refused(do(hub, "bo", "filter.rename", filter=mine["id"], name="x"), "not_found")
    assert "there is no record type" in refused(do(hub, "mel", "filter.save", name="x", type="Nothing", query="f.a=b"), "invalid")
    ok(do(hub, "mel", "filter.rename", filter="Done work", name="Finished"))
    assert do(hub, "bo", "filter.delete", tool="remove_it", filter=mine["id"])["isError"]
    ok(do(hub, "mel", "filter.delete", tool="remove_it", filter="Finished"))
    assert hub.saved_filters("mel") == []


def test_ones_own_settings_and_pins(yard):
    hub, _, sign = yard
    keel = shut_task(hub)
    ok(do(hub, "mel", "own.settings", theme="dark"))
    assert hub.preferences("mel")["theme"] == "dark" and hub.preferences("bo")["theme"] == "system"
    assert "choose one of" in refused(do(hub, "mel", "own.settings", theme="plaid"), "invalid")
    assert do(hub, "mel", "own.settings", theme="dark", shirt="x")["isError"]
    space_ref = stored(hub, sign)["owned_by"]["reference"]
    ok(do(hub, "mel", "panel.pin", what=space_ref))
    assert offered(hub, "mel")["panel.unpin"]["needs"][0]["choices"] == {space_ref: space_ref}
    assert "panel.unpin" not in offered(hub, "bo") and "not there" in refused(do(hub, "bo", "panel.unpin", what=space_ref), "not_found")
    shut = stored(hub, keel)["owned_by"]["reference"]
    for what in (shut, "Refit"):
        res = do(hub, "bo", "panel.pin", what=what)   # one kept out of it, by its id or its name
        assert res["isError"], res
    assert hub.panel_kept(M(hub, "bo"))["pins"] == []
    ok(do(hub, "mel", "panel.unpin", what=space_ref))
    assert hub.panel_kept(M(hub, "mel"))["pins"] == []


def test_a_modules_page_is_linked_and_a_lesson_put_off(yard, monkeypatch):
    hub, _, _ = yard
    pages = {"yard.tides": {"title": "Tides", "exists": lambda h: True, "may": lambda h, m: m["id"] == "mel"}}
    monkeypatch.setattr(hub.pack, "pages", pages, raising=False)
    out = ok(do(hub, "mel", "pack.page", page="Tides"))
    assert out["done"] is False and out["link"] == "/pages/yard/tides"
    assert "pack.page" not in offered(hub, "bo") and refused(do(hub, "bo", "pack.page", page="yard.tides"), "not_found")
    if "lesson.later" in offered(hub, "mel"):
        ok(do(hub, "mel", "lesson.later"))
    assert "lesson.later" not in offered(hub, "mel") and "no lesson" in refused(do(hub, "mel", "lesson.later"), "invalid")


def test_a_module_is_added_on_its_page_and_the_chat_gives_the_address(yard):
    hub, _, _ = yard
    before = hub.installed_modules()
    mid = hub.modules_here()[0]
    owners = [m["_id"] for m in hub.db.members.find({"kind": "person"}) if hub.is_policy_owner(M(hub, m["_id"]))]
    assert owners and "bo" not in owners
    who = owners[0]
    out = ok(do(hub, who, "module.add", module=mid))
    assert out["done"] is False and out["link"] == f"/modules/{mid}" and hub.installed_modules() == before
    assert refused(do(hub, who, "module.add", module="no-such"), "not_found")
    assert "module.add" not in offered(hub, "bo") and refused(do(hub, "bo", "module.add", module=mid), "not_found")
