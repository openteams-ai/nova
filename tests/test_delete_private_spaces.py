"""Deleting in a private space (#231): what was deleted in it is there for nobody who could not reach it before, an
administrator of the organization included, and one that is restored is where it was, for the same people. The space and what it holds
are invented and built in code (tests/dmstree.py)."""
import json
import re

import pytest

from conftest import M
from dmstree import doc, folder, link, package, read, ref, template
from nova import export, mcp
from nova.hub import Denied
from test_dms_private_spaces import make_space, org, sees  # noqa: F401 - org is a fixture
from test_web import call, server, token  # noqa: F401 - server is a fixture

WHY = "Voted down"   # as private as the record it is about
NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}


def delete(h, *refs, who="rana"):
    for r in refs:
        for run in h.db.runs.find({"record": r, "status": "running"}):   # a draft template's or package's work, ended as a person does
            if r.startswith(("Template/", "DocumentPackage/")):
                h.engine.cancel(M(h, who), run["id"], "Not wanted")
        h.delete_record(M(h, who), r, WHY)
        assert h.is_gone(read(h, r)), r


def one_of_each(h, space) -> list[str]:
    """A document, a folder, a template and a package in ``space``, each with "Merger" in its name: the first two are put aside by
    their own lifecycle when they are deleted, the others by the core's mark."""
    return [ref(doc(h, "rana", "Merger memo", space)), ref(folder(h, "rana", "Merger folder", space)),
            ref(template(h, "rana", "Merger form", space)), ref(package(h, "Merger file", space, who="rana"))]


def columns(h, refs) -> dict:
    return {r: {k: v for k, v in h.db.records.get(r).items() if k.startswith("scope")} for r in refs}


def in_deleted(h, who) -> set[str]:
    return {row["ref"] for row in h.deleted_records(M(h, who))["rows"]}


def silent(words) -> bool:
    return "Merger" not in str(words) and WHY not in str(words)


def test_who_may_not_reach_a_private_space_learns_nothing_of_what_was_deleted_in_it(org, server):  # noqa: F811
    """Amara owns policy and is a document controller, Noor reads documents: the space lists neither."""
    h, amara = org, M(org, "amara")
    mine = make_space(h, "Board papers", private=True, people=["rana", "liam"])
    counted = {t: h.count_records(amara, t) for t in ("Document", "DocumentFolder", "Template", "DocumentPackage")}
    refs = one_of_each(h, mine)
    delete(h, *refs)
    assert in_deleted(h, "rana") == set(refs)          # who owns the organization and is listed has them all

    assert h.may_restore(amara) and h.deleted_records(amara) == {"rows": [], "n": 0, "hidden": False}
    main = call(server, "GET", "/settings/deleted", token(h, "amara"))[1].split("<main", 1)[1]
    assert "Nothing is deleted." in main and "kept from you" not in main and silent(main)
    for who in ("amara", "noor"):
        me, tok = M(h, who), token(h, who)
        for r in refs:
            rtype, rid = r.split("/")
            for ask in (lambda r=r: h.read_record(me, r), lambda r=r: h.delete_record(me, r, "Mine now")):
                with pytest.raises(Denied) as no:   # (never "it was deleted already")
                    ask()
                assert silent(no.value)
            for path in (f"/records/{r}", f"/records/{r}?tab=history", f"/records/{r}/delete"):
                code, html = call(server, "GET", path, tok)
                assert code == 403 and silent(html), path
            code, said = call(server, "POST", f"/api/records/{r}/restore", tok, body={})
            assert code == 403 and silent(said) and h.is_gone(read(h, r))
            assert h.find_listed(me, read(h, r)["meta"]["key"]) is None
            assert rid not in {x["id"] for x in h.search_records(me, rtype, limit=None)} and h.kept_from(me, r)
            for tool, args in ((f"read_{rtype.lower()}", {"id": rid}), (f"search_{rtype.lower()}", {"text": "Merger"}),
                               (f"delete_{rtype.lower()}", {"id": rid, "version": "1", "reason": "Mine now"})):
                got = json.dumps(mcp.call_tool(h, "organization", me, tool, args)).replace('"Merger"', "")
                assert silent(got) and "It was deleted already" not in got, tool
        found = call(server, "GET", "/search?q=Merger", tok)[1].split("<main", 1)[1]
        assert not re.search(r"Merger (memo|folder|form|file)", found) and not [r for r in refs if r in found]
    assert {t: h.count_records(amara, t) for t in counted} == counted
    files, manifest = export.everything(h, amara)
    assert silent(files) and not [x for x in manifest["left_out"] if x.get("reason") == "deleted"]
    loose = ref(folder(h, "rana", "Old forms", make_space(h, "Forms")))
    delete(h, loose)                                    # one in an open space is counted, and that one alone
    _, manifest = export.everything(h, amara)
    assert [x for x in manifest["left_out"] if x.get("reason") == "deleted"] == [{"type": "DocumentFolder", "count": 1, "reason": "deleted"}]
    assert in_deleted(h, "amara") == {loose}


def test_what_is_restored_in_a_private_space_is_where_it_was_for_the_same_people(org):  # noqa: F811
    h = org
    mine = make_space(h, "Board papers", private=True, people=["rana", "liam"])
    refs = one_of_each(h, mine)
    had, owned = columns(h, refs), {r: read(h, r)["owned_by"] for r in refs}
    delete(h, *refs)
    assert columns(h, refs) == had and h.scope_problems() == []
    for r in refs:
        with pytest.raises(Denied):
            h.restore_record(M(h, "amara"), r)
        h.restore_record(M(h, "rana"), r)
    assert columns(h, refs) == had and {r: read(h, r)["owned_by"] for r in refs} == owned
    assert sees(h, "liam", refs) and sees(h, "rana", refs)
    assert not sees(h, "amara", refs) and not sees(h, "noor", refs)
    assert h.scope_problems() == [] and h.verify()["problems"] == []


@pytest.mark.parametrize("how", ["moved into it", "marked private"])
def test_what_was_deleted_goes_out_of_sight_with_the_place_it_was_in(org, how):  # noqa: F811
    """A folder that is moved into a private space, or the space it is in marked private, takes what was deleted in it along: one put
    aside by the mark too, whose links are out of the index, and what that one still owns (a discarded draft)."""
    h = org
    mine, open_ = make_space(h, "Board papers", private=True, people=["rana", "liam"]), make_space(h, "Forms")
    top = ref(folder(h, "rana", "Merger plans", open_))
    kept = ref(doc(h, "rana", "Merger letter", top))
    form = ref(template(h, "rana", "Merger form", top))
    cover = ref(doc(h, "rana", "Merger cover", form))
    memo = ref(doc(h, "rana", "Merger memo", top))
    refs = (cover, form, memo)
    delete(h, *refs)
    assert in_deleted(h, "amara") == set(refs) and h.read_record(M(h, "noor"), form)   # the space is open: so are they
    if how == "moved into it":
        h.place(M(h, "rana"), top, ref(mine), agreed=True)   # (what it asks first: tests/test_move_space.py)
    else:
        h.update_record(M(h, "rana"), ref(open_), {"private": True, "people": ["rana", "liam"]})
    where = ref(mine) if how == "moved into it" else ref(open_)
    assert {r: h.db.records.get(r)["scope"] for r in (top, kept, *refs)} == dict.fromkeys((top, kept, *refs), where)
    for who in ("amara", "noor"):
        for r in refs:
            with pytest.raises(Denied):
                h.read_record(M(h, who), r)
    assert in_deleted(h, "amara") == set() and in_deleted(h, "rana") == set(refs) and h.scope_problems() == []
    for r in (form, cover, memo):
        h.restore_record(M(h, "rana"), r)
    assert sees(h, "liam", [top, kept, *refs]) and not sees(h, "amara", [top, kept, *refs]) and h.scope_problems() == []


def test_a_deleted_record_stays_private_when_its_folder_changed_kind_and_is_restored_in_it(org):  # noqa: F811
    """It names its folder by the kind that had then: its scope is still found, when every record's is worked out anew (an upgrade)."""
    h = org
    p = h.propose("type", M(h, "rana"), json.dumps({"id": "Drawer", "extends": "DocumentFolder", "key": "DRAWER", "label": "Drawer",
                                                    "plural": "Drawers", "navigator": {"hide": ["removed"]}}), "a kind of folder")
    h.approve(M(h, "amara"), "type", "Drawer", p["version"])
    mine = make_space(h, "Board papers", private=True, people=["rana", "liam"])
    top = folder(h, "rana", "Merger plans", mine)
    form = ref(template(h, "rana", "Merger form", ref(top)))
    delete(h, form)
    h.convert_record(NOVA, ref(top), "Drawer", {"title": "Merger plans", "owned_by": link(mine)}, carry=True)
    h.records.give_scopes()
    assert h.db.records.get(form)["scope"] == ref(mine) and h.scope_problems() == []
    with pytest.raises(Denied):
        h.read_record(M(h, "noor"), form)
    h.restore_record(M(h, "rana"), form)
    assert sees(h, "liam", [form]) and not sees(h, "noor", [form]) and form in h.owned_directly(f"Drawer/{top['id']}")
