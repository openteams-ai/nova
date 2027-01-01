"""dms 83, Remove folder (#352): an empty folder of a template or a document package is removed while that is a draft. It is put
aside, never erased: it is out of the tree, the lists, the places offered and the next release, and a revision already released
reads back with it, as it was signed. The first test is the whole way by the API: revise a template, move a document up, remove
the folders, release it again. Everything is invented and built in code (tests/dmstree.py)."""
import json
import re

import pytest

from conftest import M, item_for, off_the_list, tree_org
from dmstree import (decide, doc, folder, from_folder, lib, link, package, proposal_template, read, ref, release, release_contents,
                     space, status, template, tree_of, use)
from nova import mcp
from nova.hub import Denied, Invalid
from nova.panel import Here
from panel_lines import lines
from test_module_workflows import open_run
from test_seed_export import restore, target  # noqa: F401 - target is a fixture
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def walk(node):
    yield node
    for k in node["kids"]:
        yield from walk(k)


def shown(h, who: str = "rana") -> set[str]:
    return {n["ref"] for top in h.outline(M(h, who), "Space") for n in walk(top)}


def remove(h, r: str, who: str = "sam") -> dict:
    return h.move_record(M(h, who), r, "removed", comment="Not needed any more")


def why(h, r: str, who: str = "sam") -> str:
    """The words Remove folder is refused with; the folder is as it was."""
    before = read(h, r)
    with pytest.raises((Denied, Invalid)) as no:
        remove(h, r, who)
    assert read(h, r) == before
    return str(no.value)


def layout(h) -> dict:
    """A template laid out as a shared drive was: a folder that holds a working folder (with the document) and a final one."""
    where = space(h)
    t = template(h, "sam", "Bid pack", where)
    outer = folder(h, "sam", "Proposal", t)
    working, final = folder(h, "sam", "Working", outer), folder(h, "sam", "Final", outer)
    d = doc(h, "sam", "Technical volume", working)
    return {"where": ref(where), "template": ref(t), "outer": ref(outer), "working": ref(working), "final": ref(final), "doc": ref(d)}


def signature(h, tpl: str) -> dict:
    return next(s for s in h._signatures_of(tpl, read(h, tpl)) if s["manifest"] is not None and s["valid"])


# ------------------------------------------------------------------------------------------------ the whole way, by the API
def test_a_released_template_loses_its_empty_folders_by_the_api_and_the_revision_before_reads_back_with_them(dms, server):
    h = dms
    t = layout(h)
    release(h, t["template"])
    sam, amara = token(h, "sam"), token(h, "amara")
    first = signature(h, t["template"])
    signed = json.dumps(h.package_as_signed(M(h, "rana"), t["template"], first), sort_keys=True)
    assert {t["outer"], t["working"], t["final"], t["doc"]} == set(json.loads(signed))
    version = h.record_version(t["doc"])

    def patch(who, r, change):
        now = json.loads(call(server, "GET", f"/api/records/{r}", who)[1])
        code, body = call(server, "PATCH", f"/api/records/{r}", who, body={**change, "_version": now["meta"]["versionId"]})
        return code, json.loads(body)
    # 1. a new revision of the template
    code, body = patch(sam, t["template"], {"status": "draft", "_comment": "A new edition"})
    assert code == 200 and body["status"] == "draft", body
    # 2. the document up to the template itself: no new version of it
    code, body = call(server, "POST", f"/records/{t['doc']}/place", sam, form={"to": t["template"]})
    assert code == 200 and json.loads(body)["to"] == t["template"], body
    assert h.record_version(t["doc"]) == version
    # 3. the folders, the inner ones first
    for r in (t["working"], t["final"], t["outer"]):
        code, body = patch(sam, r, {"status": "removed"})
        assert code == 422 and "Say why it is deleted" in str(body), body
        code, body = patch(sam, r, {"status": "removed", "_comment": "Left over from the shared drive"})
        assert code == 200 and body["status"] == "removed", body
    # 4. released again: sent for review, then a controller who wrote none of it signs
    code, body = patch(sam, t["template"], {"status": "review", "change_summary": "The folders of the shared drive are gone"})
    assert code == 200, body
    item = item_for(h, open_run(h, "dms-template", t["template"]), "approve")
    assert call(server, "POST", f"/api/items/{item}/claim", amara, body={})[0] == 200
    seen = json.loads(call(server, "GET", f"/api/items/{item}/context", amara)[1])["seen"]
    code, body = call(server, "POST", f"/api/items/{item}/decide", amara, body={"outcome": "approve", "comment": "", "seen": seen})
    assert code == 200, body
    assert status(h, t["template"]) == "released" and read(h, t["template"])["revision"] == 2

    second = signature(h, t["template"])
    assert set(second["manifest"]) == {t["doc"]} and second["current"]
    # the revision before is read back byte for byte, with its folders
    assert json.dumps(h.package_as_signed(M(h, "rana"), t["template"], first), sort_keys=True) == signed
    _run, got = use(h, t["template"])
    assert got["revision"] == 2 and got["folders"] == 0 and set(tree_of(h, got["package"])) == {("Technical volume",)}
    assert h.verify()["ok"]


def test_while_the_next_revision_is_a_draft_a_package_is_still_made_with_the_folders_of_the_one_in_force(dms):
    h = dms
    t = layout(h)
    release(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    remove(h, t["final"])
    _run, got = use(h, t["template"])
    assert ("Proposal", "Final") in tree_of(h, got["package"])


# ------------------------------------------------------------------------------------------------ what is refused, and why
def test_a_folder_that_holds_something_is_refused_and_says_what_and_one_that_holds_only_removed_ones_is_empty(dms):
    h = dms
    t = layout(h)
    assert why(h, t["outer"]) == "It still holds 2 document folders. Move or delete them first."
    assert why(h, t["working"]) == "It still holds 1 controlled document. Move or delete it first."
    ref(doc(h, "sam", "Notes", t["outer"]))
    assert why(h, t["outer"]) == "It still holds 1 controlled document and 2 document folders. Move or delete them first."
    remove(h, t["final"])
    h.update_record(M(h, "sam"), t["doc"], {"keeper": "sam"})
    h.move_record(M(h, "sam"), t["doc"], "discarded", {"discarded_because": "Not wanted"})
    remove(h, t["working"])   # a discarded draft is not in it any more
    assert why(h, t["outer"]) == "It still holds 1 controlled document. Move or delete it first."
    h.place(M(h, "sam"), next(r for r in h.owned_directly(t["outer"]) if r.startswith("Document/")), t["template"])
    assert remove(h, t["outer"])["status"] == "removed"


def test_an_empty_folder_of_a_space_is_removed_and_one_of_a_template_only_while_that_is_a_draft(dms):
    h = dms
    t = layout(h)
    loose = ref(folder(h, "sam", "Loose", space(h, "Manual")))
    inner = ref(folder(h, "sam", "Inner", loose))
    assert why(h, loose) == "It still holds 1 document folder. Move or delete it first."
    assert remove(h, inner)["status"] == "removed" and remove(h, loose)["status"] == "removed"   # in no template: nothing locks it
    release_contents(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    key = h.key_of(t["template"])
    assert why(h, t["final"]).startswith(f"Locked: part of the template {key}, which is in review.")
    decide(h, t["template"], "approve")
    assert why(h, t["final"]) == f"Locked: part of the template {key}, which is released. Revise {key} to change it."
    with pytest.raises((Denied, Invalid)) as no:   # written as an edit of its status, with no reason: the same answer
        h.update_record(M(h, "sam"), t["final"], {"status": "removed"})
    assert f"Revise {key} to change it" in str(no.value)


def test_a_draft_package_loses_an_empty_folder_and_a_released_one_does_not(dms):
    h = dms
    p = ref(package(h, "September file", space(h, "Work")))
    a, b = ref(folder(h, "sam", "Final", p)), ref(folder(h, "sam", "Working", p))
    ref(doc(h, "sam", "Report", p))
    assert remove(h, a)["status"] == "removed"
    assert a not in h.package_contents(p) and b in h.package_contents(p)
    rec = read(h, p)
    h.db.records.set(p, {"data": {**rec, "status": "released"}})   # let go: as its release leaves it
    assert why(h, b) == f"{h.key_of(p)} is released: a folder is removed only while what it is in is a draft."


def test_only_who_is_on_the_delete_list_removes_a_folder_by_any_way_of_writing_it_and_need_not_be_on_the_move_list(dms, monkeypatch):
    h = dms
    t = layout(h)
    assert "for the" in why(h, t["final"], "liam")   # he reads documents and writes none
    with monkeypatch.context() as now:
        off_the_list(h, now, {"DocumentFolder"}, "sam", act="delete")   # sam moves and edits, and is not on Delete
        assert why(h, t["final"]).startswith("putting a document folder aside is for the")
        with pytest.raises(Denied) as no:   # the API's and the tools' way: an edit of the status
            h.update_record(M(h, "sam"), t["final"], {"status": "removed"}, comment="Not needed")
        assert "for the" in str(no.value) and read(h, t["final"])["status"] == "active"
    off_the_list(h, monkeypatch, {"DocumentFolder"}, "sam", act="move")   # on Delete, and not on Move
    assert h.update_record(M(h, "sam"), t["final"], {"status": "removed"}, comment="Not needed")["status"] == "removed"


def test_who_removed_a_folder_of_a_released_template_does_not_release_the_next_revision(dms):
    h = dms
    t = layout(h)
    release(h, t["template"])
    h.update_record(M(h, "rana"), t["template"], {"status": "draft"}, comment="A new edition")
    remove(h, t["final"], "rana")
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    assert "rana" in h.package_writers(t["template"], since=h._released_at(t["template"], "I release this template for use"))
    with pytest.raises((Denied, Invalid)):
        decide(h, t["template"], "approve", "rana")
    decide(h, t["template"], "approve", "amara")
    assert status(h, t["template"]) == "released"


# ------------------------------------------------------------------------------------------------ gone from everywhere it is listed
def test_a_removed_folder_is_out_of_the_tree_the_left_panel_the_lists_the_search_and_the_places_offered(dms, server):
    h = dms
    t = layout(h)
    rana, who = M(h, "rana"), token(h, "rana")
    title = "Quarterly outtakes"
    gone = ref(folder(h, "sam", title, t["outer"]))
    listed = lambda **k: {ref(r) for r in h.search_records(rana, "DocumentFolder", **k)}
    beside = lambda: lines(h, rana, Here(ref=t["doc"]))
    assert gone in shown(h) and beside()[gone] == t["outer"] and gone in listed() and gone in listed(text="outtakes")
    n = h.count_records(rana, "DocumentFolder")
    remove(h, gone)
    assert gone not in shown(h) and t["final"] in shown(h)
    assert gone not in beside() and beside()[t["final"]] == t["outer"]   # nor in the left panel, however far it is opened
    assert gone not in lines(h, rana, Here(ref=gone))                    # nor on its own page
    assert gone not in listed() and gone not in listed(text="outtakes") and h.count_records(rana, "DocumentFolder") == n - 1
    assert gone not in {ref(r) for r in h.search_records(rana, None, text="outtakes")}
    assert gone in listed(aside=True)                                    # asked for, it is there
    assert gone in listed(match={"$eq": ["$data.status", "removed"]})    # and to a list that asks about the state
    for path in (f"/records/{t['outer']}", "/records/DocumentFolder?as=list", "/search?q=outtakes", "/records/Document/new",
                 f"/records/{t['template']}"):
        code, html = call(server, "GET", path, who)
        assert code == 200 and gone not in html, path
    assert "nothing new" in h.places().problem(h.record_type("Document"), gone)
    with pytest.raises(Invalid) as no:
        doc(h, "sam", "Late", gone)
    assert no.value.problems == [f"{title} was removed: keep it in another folder."]
    with pytest.raises(Invalid):
        h.place(M(h, "sam"), t["doc"], gone)
    # still on record, and it opens by its link
    code, html = call(server, "GET", f"/records/{gone}", who)
    assert code == 200 and title in html and "Removed" in html and "Add a document" not in html
    assert read(h, gone)["owned_by"] == link(t["outer"])


def test_nothing_is_made_from_a_removed_folder_and_a_name_finds_only_the_ones_there(dms):
    h = dms
    t = layout(h)
    sp = space(h, "Work")
    there = ref(folder(h, "sam", "Final", sp))
    remove(h, t["final"])
    maker = M(h, "sam")
    assert lib(h).find_container(h, "Final", maker, None, False) == (there, "")
    with pytest.raises(Invalid) as no:
        from_folder(h, t["final"], "From a removed one")
    assert "was removed, so no template is made from it" in str(no.value) + " ".join(getattr(no.value, "problems", None) or [])
    # a template made from the folder above leaves it out
    _run, got = from_folder(h, t["outer"], "From the folder")
    assert set(tree_of(h, got["template"])) == {("Working",), ("Working", "Technical volume")}


def test_what_was_made_from_a_removed_folder_keeps_its_link_and_is_unharmed(dms, server):
    h = dms
    t = layout(h)
    release(h, t["template"])
    _run, got = use(h, t["template"])
    made = next(ref(r) for p, r in tree_of(h, got["package"]).items() if p[-1] == "Final")
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    remove(h, t["final"])
    assert read(h, made)["made_from"] == link(t["final"])
    h.update_record(M(h, "sam"), made, {"title": "Final copies"})   # it is still written
    code, html = call(server, "GET", f"/records/{made}", token(h, "rana"))
    assert code == 200 and "Final copies" in html


# ------------------------------------------------------------------------------------------------ a folder made before it had a status
def test_a_folder_made_before_it_had_a_status_is_removed_and_the_release_that_holds_it_is_still_current(dms):
    h = dms
    t = layout(h)

    def as_before(r):   # as an earlier version of the module wrote it: no status, in the record and in its versions
        rec = read(h, r)
        rec.pop("status")
        h.db.records.set(r, {"data": rec})
        for v in h.db.record_versions.find({"type": "DocumentFolder", "id": r.split("/", 1)[1]}):
            h.db.record_versions.set(v["_id"], {"data": {k: x for k, x in v["data"].items() if k != "status"}})
    plain = {k: v for k, v in read(h, t["final"]).items() if k not in ("meta", "status")}
    from nova.track import canonical
    import hashlib
    for r in (t["outer"], t["working"], t["final"]):
        as_before(r)
    # what a signature covers of it is what it covered when the type had no status at all
    assert h._own_digest(read(h, t["final"])) == hashlib.sha256(canonical(plain).encode()).hexdigest()
    release(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    screen = h.transition_screen(M(h, "sam"), t["final"])
    assert [m["label"] for m in screen["may"]] == ["Back to draft", "Archive", "Remove folder"]
    before = h._own_digest(read(h, t["outer"]))
    h.update_record(M(h, "sam"), t["outer"], {"title": "Proposal"})   # any write gives it its first state
    assert h._own_digest({**read(h, t["outer"]), "status": "active"}) == before
    assert remove(h, t["final"])["status"] == "removed"


# ------------------------------------------------------------------------------------------------ the page, the tree and the tools
def test_the_button_is_on_the_page_and_the_row_only_when_it_may_be_pressed(dms, server):
    h = dms
    t = layout(h)
    sam, liam = token(h, "sam"), token(h, "liam")
    page = lambda r, who=sam: call(server, "GET", f"/records/{r}", who)[1]
    row = lambda html, r: f'class="ot-away" href="/records/{r}/delete' in html
    assert not row(page(t["final"]), t["final"])   # a folder that is closed in the left panel may hold something: its line says it once it is open
    for who in ("sam", "liam"):
        h.panel_fold(M(h, who), [t["final"], t["working"]])
    html = page(t["final"])
    assert "Remove folder…</a>" in html and row(html, t["final"])
    assert 'class="wf-strip"' in html and "Archive" in html and "Back to draft" in html   # where it is, and its ways from there
    html = page(t["working"])                     # it holds a document: no button, and why is said
    assert "Remove folder…</a>" not in html and not row(html, t["working"]) and f'href="/records/{t["working"]}/not-allowed"' in html
    assert "It still holds 1 controlled document" in page(f"{t['working']}/not-allowed")
    html = page(t["final"], liam)                 # he may not
    assert "Remove folder…</a>" not in html and "ot-away" not in html
    loose = ref(folder(h, "sam", "Loose", space(h, "Manual")))
    h.panel_fold(M(h, "sam"), [h.owner_chain(read(h, loose))[-1], loose])
    html = page(loose)                            # in no template: removed as any empty folder is
    assert "Remove folder…</a>" in html and row(html, loose)
    # pressed in the tree: its dialog asks why, and comes back to where the folder was
    html = call(server, "GET", f"/records/{t['final']}/delete?_back=/records/{t['outer']}", sam)[1]
    assert "Final leaves every list" in html and "the next release is without it" in html and 'name="reason"' in html and f'name="_back" value="/records/{t["outer"]}"' in html
    from test_web import opener
    import urllib.error
    import urllib.request
    form = f"reason=Not+needed&_back=/records/{t['outer']}".encode()
    req = urllib.request.Request(f"{server}/records/{t['final']}/delete", data=form, method="POST",
                                 headers={"Authorization": f"Bearer {sam}", "Content-Type": "application/x-www-form-urlencoded"})
    with pytest.raises(urllib.error.HTTPError) as went:
        opener.open(req)
    assert went.value.code == 303 and went.value.headers["Location"].endswith(f"/records/{t['outer']}")
    assert read(h, t["final"])["status"] == "removed"
    release(h, t["template"])
    html = page(t["working"])                     # released: nothing is offered in it (the loose folder is in the panel beside it)
    assert "Remove folder…</a>" not in html
    assert row(html, loose) and html.count('class="ot-away"') == 1


def test_the_tools_move_it_as_any_other_record_and_a_refusal_is_in_the_same_words(dms):
    h = dms
    t = layout(h)
    who = M(h, "sam")
    tool = next(x for x in mcp.tools(h, "dms", who) if x["name"] == "move_documentfolder")
    assert sorted(tool["inputSchema"]["properties"]["to"]["enum"]) == ["active", "archived", "draft", "removed"] and "Remove folder" in tool["description"]
    go = lambda r, **more: mcp.call_tool(h, "dms", who, "move_documentfolder",
                                 {"id": r.split("/", 1)[1], "version": read(h, r)["meta"]["versionId"], "to": "removed", **more})
    assert "Say why it is deleted" in json.dumps(go(t["final"]))
    assert not go(t["final"], comment="Not needed").get("isError") and read(h, t["final"])["status"] == "removed"
    got = go(t["working"], comment="Not needed")
    assert got["isError"] and "It still holds 1 controlled document. Move or delete it first." in json.dumps(got)
    assert read(h, t["working"])["status"] == "active"


def test_it_is_one_change_on_the_track_with_who_what_and_where_it_was(dms):
    h = dms
    t = layout(h)
    head = h.track.head()["seq"]
    remove(h, t["final"])
    moved = [e for e in h.db.events.find({"seq": {"$gt": head}, "action": "record.transitioned"})]
    assert len(moved) == 1
    assert (moved[0]["subject"], moved[0]["actor"], moved[0]["data"]["to"]) == (t["final"], "sam", "removed")
    last = h.db.record_versions.find_one({"type": "DocumentFolder", "id": t["final"].split("/", 1)[1], "data.status": "removed"})
    assert last["data"]["owned_by"] == link(t["outer"]) and last["data"]["title"] == "Final"


# ------------------------------------------------------------------------------------------------ an export, and another instance
def test_an_export_with_a_removed_folder_loads_and_the_folder_is_still_removed_and_still_in_the_first_revision(
        dms, tmp_path, monkeypatch, target):  # noqa: F811
    from nova import seed as seedmod
    h = dms
    t = layout(h)
    release(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    remove(h, t["final"])
    first = json.dumps(h.package_as_signed(M(h, "rana"), t["template"], signature(h, t["template"])), sort_keys=True)
    body, _name = seedmod.export(h, M(h, "rana"))
    path = tmp_path / "export.h5"
    path.write_bytes(body)
    other = restore(path, monkeypatch, tmp_path, target())
    assert other.verify()["ok"]
    assert read(other, t["final"]) == read(h, t["final"]) and read(other, t["final"])["status"] == "removed"
    assert t["final"] not in shown(other) and t["working"] in shown(other)
    assert json.dumps(other.package_as_signed(M(other, "rana"), t["template"], signature(other, t["template"])), sort_keys=True) == first
    remove(other, _emptied(other, t))
    release(other, t["template"])
    assert set(signature(other, t["template"])["manifest"]) == {t["outer"], t["doc"]}


def _emptied(h, t: dict) -> str:
    h.place(M(h, "sam"), t["doc"], t["template"])
    return t["working"]


def test_a_list_export_of_every_folder_leaves_the_removed_ones_out_as_the_list_does(dms):
    from nova import export
    h = dms
    t = layout(h)
    remove(h, t["final"])
    n = h.count_records(M(h, "rana"), "DocumentFolder")
    got = export.records_list(h, M(h, "rana"), "DocumentFolder", "csv", every=True)
    assert "Final" not in got.body.decode() and got.count == n and got.left_out == 0
    assert export.records_list(h, M(h, "rana"), "DocumentFolder", "csv").count == n
