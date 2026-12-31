"""The fields of a person's record (#627, phase 3): each is changed by whom it is for, on the page, in a list and in the person's
chat alike; an organization adds fields of its own and changes none of Nova's; a field with an access list of its own is kept from
everyone else, wherever records are read."""
import json
import re
import urllib.parse

import pytest

from conftest import M
from mcp_yard import call
from nova import listing, schema
from nova.hub import HubError
from nova.people import MEMBER_TYPE, PeopleMixin, member_type_source
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn manage members and own policy; bo and mel do not)
from test_person_page import FORM, get, main

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

BO = f"{MEMBER_TYPE}/bo"


def text(*fields):
    return json.dumps({**json.loads(member_type_source()), "field": list(fields)})


def ours(hub, *fields):
    """The organization adds fields to the type, as its form proposes them, and a second policy owner approves."""
    row = hub.propose("type", M(hub, "una"), text(*fields), "ours")
    hub.approve(M(hub, "finn"), "type", MEMBER_TYPE, row["version"])


@pytest.fixture
def app(yard):  # noqa: F811
    return App(yard[0], dev=True)


def said(app, mid="bo"):
    return app.hub.records.read(MEMBER_TYPE, mid)


def send(app, who, path, **form):
    version = said(app, path.split("/")[3])["meta"]["versionId"]
    body = urllib.parse.urlencode({"_version": version, **form}).encode()
    return app.handle("POST", path, {"cookie": f"nova_as={who}", **FORM}, body)[0]


def asked(page):
    return set(re.findall(r'<(?:input|select|textarea)[^>]*name="([a-z]\w*)"', page[page.index('id="edit"'):page.index("</main>")])) \
        if 'id="edit"' in page else set()


def test_the_page_asks_each_reader_only_for_what_they_may_change_and_saves_it(app):
    form = lambda who, whose: asked(get(app, who, f"/records/Member/{whose}?edit=1")[2])  # noqa: E731
    assert form("bo", "bo") == {"phone"} and form("mel", "bo") == set()
    assert form("una", "bo") >= {"title", "phone", "manager"} and "manager" not in form("una", "una")
    assert "manager" not in form("una", "yard-agent") and "title" in form("una", "yard-agent")   # an agent has an owner
    assert "Edit</a>" in main(get(app, "bo", "/records/Member/bo")[2]) and "Edit</a>" not in main(get(app, "mel", "/records/Member/bo")[2])
    assert send(app, "bo", "/records/Member/bo/edit", phone="902 555 0199") == 303 and said(app)["phone"] == "902 555 0199"
    for who, form_ in (("bo", {"manager": "mel"}), ("bo", {"title": "Owner"}), ("mel", {"phone": "1"})):
        assert send(app, who, "/records/Member/bo/edit", **form_) in (403, 422), (who, form_)
    assert send(app, "una", "/records/Member/una/edit", manager="finn") in (403, 422) and "manager" not in said(app, "una")
    assert (said(app)["phone"], said(app).get("manager"), said(app).get("title")) == ("902 555 0199", None, None)


def test_a_value_in_a_list_is_the_same(app):
    me, w, rt = M(app.hub, "bo"), {"type": MEMBER_TYPE, "rows": [said(app), said(app, "mel")]}, app.hub.record_type(MEMBER_TYPE)
    draw = app.cell_changer({"path": "/", "query": {}, "me": me}, me, w)
    own, other = w["rows"]
    assert "Change Phone" in draw(own, {"path": "phone"}, "", False, True)
    assert draw(own, {"path": "manager"}, "x", False, True) == "x" == draw(other, {"path": "phone"}, "x", False, True)
    assert schema.in_place(rt, "name") is None                                   # the account's is offered to nobody
    assert send(app, "bo", "/records/Member/bo/field/phone", phone="902 555 0142") == 303 and said(app)["phone"] == "902 555 0142"
    assert send(app, "bo", "/records/Member/bo/field/manager", manager="mel") == 403 == send(
        app, "bo", "/records/Member/mel/field/phone", phone="1")
    assert "manager" not in said(app) and "phone" not in said(app, "mel")


def test_the_chat_changes_what_its_person_may_and_nothing_else(app):
    from nova import mcp
    hub = app.hub

    def tool(who):
        return next((t for t in mcp.tools(hub, "organization", hub.member(who)) if t["name"] == "update_member"), None)
    assert {"phone"} == set(tool("bo")["inputSchema"]["properties"]) - {"id", "version", "comment"}
    assert {"title", "phone", "manager"} == set(tool("una")["inputSchema"]["properties"]) - {"id", "version", "comment"}
    names = {t["name"] for t in mcp.tools(hub, "organization", hub.member("una"))}
    assert not {"create_member", "delete_member", "move_member"} & names and "search_member" in names
    assert not {t["name"] for t in mcp.tools(hub, "organization", hub.member("yard-agent")) if t["name"].endswith("_member")}

    def change(who, whose="bo", **fields):
        v = str(said(app, whose)["meta"]["versionId"])
        return call(hub, who, "update_member", {"id": whose, "version": v, **fields}, model=True)
    assert not change("bo", phone="902 555 0123")["isError"] and said(app)["phone"] == "902 555 0123"
    for who, whose, fields in (("bo", "bo", {"manager": "mel"}), ("bo", "bo", {"title": "Owner"}), ("bo", "mel", {"phone": "1"}),
                               ("una", "una", {"manager": "finn"}), ("una", "bo", {"status": "disabled"})):
        was = said(app, whose)
        try:
            assert change(who, whose, **fields)["isError"], (who, whose, fields)
        except mcp.RpcError:   # an argument the tool does not have
            pass
        assert said(app, whose) == was


def test_an_organization_adds_fields_and_changes_none_of_novas(app):
    hub = app.hub
    for bad in ({"name": "phone", "label": "Mobile", "type": "string"}, {"name": "badge", "type": "string", "required": True},
                {"name": "photo", "type": "attachment"}):
        with pytest.raises(HubError):
            hub.propose("type", M(hub, "una"), text(bad), "ours")
    ours(hub, {"name": "office", "label": "Office", "type": "choice", "choices": ["pier", "town"], "self_change": True},
         {"name": "roles", "label": "Groups they lead", "type": "string"})
    assert asked(get(app, "bo", "/records/Member/bo?edit=1")[2]) == {"phone", "office"}
    assert send(app, "bo", "/records/Member/bo/edit", office="pier") == 303
    # a field that is called what the account calls its groups is words on the record, and gives nothing
    was = (hub.roles_of("bo"), sorted(map(tuple, hub.authz.read())), hub.db.members.get("bo"))
    hub.update_record(M(hub, "una"), BO, {"roles": "yard-lead"})
    assert said(app)["roles"] == "yard-lead" and said(app)["office"] == "pier"
    assert (hub.roles_of("bo"), sorted(map(tuple, hub.authz.read())), hub.db.members.get("bo")) == was
    page = main(get(app, "mel", "/records/Member/bo")[2])
    assert "Groups they lead" in page and "pier" in page.lower()


def test_a_file_is_no_field_of_a_persons_record():
    bad = schema.parse(text({"name": "photo", "type": "attachment"}))
    assert any("keeps no file" in p for p in PeopleMixin.member_type_problems(None, bad))


def test_a_field_with_a_list_of_its_own_is_nowhere_for_others(app):
    from nova import mcp
    hub, word = app.hub, "Quillfeather"
    hub.db.data_classes.insert({"_id": "pay", "id": "pay", "name": "Pay", "description": "", "module": "", "made_by": None})
    hub.authz.write([("scheme:pay", r, "group:yard-lead#member") for r in ("viewer", "editor")])
    ours(hub, {"name": "payroll", "label": "Payroll name", "type": "string", "scheme": "pay", "self_change": True})
    hub.update_record(M(hub, "una"), BO, {"payroll": word})
    seen = {"una": True, "mel": False, "bo": False}     # bo: not even of their own, though it says they may change it
    for who, sees in seen.items():
        me, rt = M(hub, who), hub.record_type(MEMBER_TYPE)
        pages = [get(app, who, p)[2] for p in ("/records/Member/bo", "/team/bo", "/records/Member?as=list", "/records/Member/bo?tab=history")]
        assert [word in p or "Payroll name" in p for p in pages[:2]] == [sees, sees], who
        assert sees or not any(word in p or "Payroll" in p for p in pages), who
        found = [r["id"] for r in hub.search_records(me, MEMBER_TYPE, text=word)]
        assert found == (["bo"] if sees else []), who
        assert ("payroll" in {f["name"] for f in listing.filterable(hub, me, rt)}) is sees
        for path in ("/records/Member/export?format=csv", "/records/Member/bo/export?format=print"):
            code, _, body = app.handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
            assert code == 200 and (sees or word.encode() not in body), (who, path, code)
        got = call(hub, who, "read_member", {"id": "bo"}, model=True)
        assert (word in json.dumps(got)) is sees, who
        if not sees:
            assert "payroll" not in json.dumps(next((t for t in mcp.tools(hub, "organization", hub.member(who))
                                                     if t["name"] == "update_member"), {}))
    assert send(app, "bo", "/records/Member/bo/edit", payroll="Mine") in (303, 403, 422) and said(app)["payroll"] == word


def test_each_kind_has_its_list_and_everyone_is_the_list_of_members(app):
    code, head, _ = get(app, "mel", "/records/Member?f.kind=person&sort=name")   # the address the list of one kind had
    assert (code, head["Location"]) == (303, "/records/Person?sort=name")
    page = main(get(app, "mel", "/records/Person")[2])
    assert "Bo Zwicker" in page and "Estimating agent" not in page and "MBR-" not in page
    assert "Import" not in page and "/records/Person/new" not in page
    every = main(get(app, "mel", "/records/Member")[2])
    assert "Bo Zwicker" in every and "Estimating agent" in every and "MBR-" not in every and "/records/Member/new" not in every
