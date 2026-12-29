"""Deleting and restoring what document control keeps (#231, #126), by the core's one function (``nova/deletion.py``): a draft
document and a folder are put aside by their own lifecycle's move, with its checks and its reason; a space, a watched page, a
template and a package, which have no such state, get the mark. Everything is invented and built in code (tests/dmstree.py)."""
from datetime import timedelta

import pytest

from conftest import M, tree_org
from dmstree import decide, doc, folder, office, package, read, ref, release, space, status, template
from nova.hub import Denied, Invalid
from test_dms_page_watch import T0, baseline, dms as watching, site, watch  # noqa: F401 - fixtures
from test_module_workflows import open_run
from test_seed_export import restore, target  # noqa: F401 - target is a fixture

WHY = "Made twice"


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def shown(h, who="rana") -> set[str]:
    def walk(node):
        yield node["ref"]
        for k in node["kids"]:
            yield from walk(k)
    return {r for top in h.outline(M(h, who), "DocumentSpace") for r in walk(top)}


def refused(h, r, who="rana") -> str:
    """The words Delete is refused with, the same its dialog says before anyone types; the record is as it was."""
    before, asked = read(h, r), h.delete_refusal(M(h, who), r)
    with pytest.raises((Denied, Invalid)) as no:
        h.delete_record(M(h, who), r, WHY)
    said = [str(no.value), *(getattr(no.value, "problems", None) or [])]
    assert read(h, r) == before and asked and any(asked.rstrip(".") in s or s.rstrip(".") in asked for s in said), (asked, said)
    return asked


# ------------------------------------------------------------------------------------------------ by the lifecycle's own move
def test_deleting_a_draft_document_discards_it_with_the_reason_where_its_move_asks_it_and_restoring_makes_it_a_draft(dms):
    h = dms
    sam, amara = M(h, "sam"), M(h, "amara")
    sp = ref(space(h))
    d = ref(doc(h, "sam", "Field notes", sp, keeper="sam"))
    before = read(h, d)
    h.delete_record(sam, d, WHY)
    got = read(h, d)
    assert got["status"] == "discarded" and got["discarded_because"] == WHY and "deleted" not in got["meta"]
    assert d not in shown(h) and h.holds(sp) == {}
    (row,) = h.deleted_records(amara)["rows"]
    assert (row["ref"], row["by"], row["why"], row["from"], row["refusal"]) == (d, "sam", WHY, "draft", None)
    head = h.track.head()["seq"]
    h.restore_record(amara, d, "It is wanted")
    now = read(h, d)
    assert now["status"] == "draft" and not now.get("discarded_because") and d in shown(h)
    assert {k: v for k, v in now.items() if k != "meta"} == {k: v for k, v in before.items() if k != "meta"}
    acts = [e["action"] for e in h.db.events.find({"seq": {"$gt": head}, "subject": d}, sort=[("seq", 1)])]
    assert [a for a in acts if a != "record.viewed"][:3] == ["record.restored", "record.updated", "record.transitioned"]
    assert len(h.db.record_versions.find({"type": "Document", "id": d.split("/")[1]})) == 3   # made, discarded, restored
    assert open_run(h, "dms-document", d)                      # its work is open again, where it was
    h.update_record(sam, d, {"title": "Field notes, second try"})
    assert h.verify()["ok"]


def test_a_document_with_the_number_of_a_discarded_one_is_the_one_its_number_finds(dms):
    h, sam = dms, M(dms, "sam")
    sp = ref(space(h))
    new = ref(doc(h, "sam", "Field notes, new", sp, number="FN-1"))
    h.update_record(sam, new, {"number": "FN-2"})
    old = ref(doc(h, "sam", "Field notes", sp, number="FN-1"))
    h.delete_record(sam, old, WHY)                          # the last one written, and put aside by its own move
    assert h.find_key(sam, "FN-1")["ref"] == old and h.find_listed(sam, "FN-1") is None
    h.update_record(sam, new, {"number": "FN-1"})
    h.db.records.update({"_id": old}, {"$set": {"updated_at": "9999-01-01T00:00:00Z"}})
    assert h.find_key(sam, "FN-1")["ref"] == h.find_listed(sam, "FN-1")["ref"] == new


def test_a_released_document_is_not_deleted_and_neither_is_a_draft_of_one(dms):
    h = dms
    d = ref(doc(h, "sam", "Field notes", space(h), ("Field notes.docx", office("docx", "notes")), keeper="sam"))
    h.move_record(M(h, "sam"), d, "review", {"change_summary": "First issue"})
    assert "in review" in refused(h, d)
    decide(h, d, "approve", workflow="dms-document")
    assert status(h, d) == "released"
    assert "released" in refused(h, d)
    h.move_record(M(h, "sam"), d, "draft", {"revision_reason": "A better text"})
    with pytest.raises((Denied, Invalid)) as no:
        h.delete_record(M(h, "sam"), d, WHY)
    assert "it was released once" in str(no.value)


def test_an_empty_folder_of_a_space_is_deleted_and_comes_back_only_into_a_folder_that_is_there(dms):
    h = dms
    outer = ref(folder(h, "sam", "Outer", space(h)))
    inner = ref(folder(h, "sam", "Inner", outer))
    assert refused(h, outer) == "It still holds 1 document folder. Move or delete it first."
    h.delete_record(M(h, "rana"), inner, WHY)
    h.delete_record(M(h, "rana"), outer, WHY)
    assert read(h, inner)["status"] == read(h, outer)["status"] == "removed" and not {inner, outer} & shown(h)
    with pytest.raises(Invalid) as no:
        h.restore_record(M(h, "amara"), inner)
    assert str(no.value) == "Outer, which it was kept in, is deleted too: restore that first."
    h.restore_record(M(h, "amara"), outer)
    h.restore_record(M(h, "amara"), inner)
    assert {inner, outer} <= shown(h) and read(h, inner)["status"] == "active"


def test_who_restored_a_folder_of_a_released_template_does_not_release_the_next_revision(dms):
    h = dms
    t = ref(template(h, "sam", "Bid pack", space(h)))
    f = ref(folder(h, "sam", "Final", t))
    ref(doc(h, "sam", "Report", t))
    h.delete_record(M(h, "sam"), f, WHY)
    release(h, t)
    assert "released" in refused_restore(h, f)          # nothing comes back into what was signed
    h.update_record(M(h, "sam"), t, {"status": "draft"}, comment="A new edition")
    h.restore_record(M(h, "amara"), f)
    assert f in h.package_contents(t)
    since = h._released_at(t, "I release this template for use")
    assert "amara" in h.package_writers(t, since=since)
    h.update_record(M(h, "sam"), t, {"status": "review"})
    with pytest.raises((Denied, Invalid)):
        decide(h, t, "approve", "amara")
    decide(h, t, "approve", "rana")
    assert status(h, t) == "released"


def refused_restore(h, r) -> str:
    before = read(h, r)
    with pytest.raises((Denied, Invalid)) as no:
        h.restore_record(M(h, "amara"), r)
    assert read(h, r) == before
    return str(no.value)


# ------------------------------------------------------------------------------------------------ by the mark
def test_an_empty_space_is_deleted_and_is_no_place_to_keep_anything_and_one_that_holds_something_says_what(dms):
    h = dms
    full, empty = ref(space(h, "Full")), ref(space(h, "Empty"))
    d, f = ref(doc(h, "sam", "Notes", full)), ref(folder(h, "sam", "Drafts", full))
    assert refused(h, full) == "It still holds 1 controlled document and 1 document folder. Move or delete them first."
    assert empty in shown(h)
    h.delete_record(M(h, "rana"), empty, WHY)
    assert empty not in shown(h) and read(h, empty)["meta"]["deleted"]["why"] == WHY
    assert h.places().problem(h.record_type("Document"), empty) == "There is no such place."
    with pytest.raises(Invalid):
        doc(h, "sam", "Late", empty)
    with pytest.raises(Invalid):
        h.place(M(h, "sam"), f, empty)
    assert h.direct_owner(read(h, d)) == full
    h.restore_record(M(h, "amara"), empty)
    assert empty in shown(h) and ref(doc(h, "sam", "Late", empty)) in shown(h)


def test_a_watched_page_that_was_deleted_is_not_read_again_until_it_is_restored(watching, site):  # noqa: F811
    h = watching
    w = watch(h, site)
    baseline(h, w)
    assert len(site.hits) == 1
    h.delete_record(M(h, "sam"), w, "The page moved")
    site.stage = "Open"
    h.engine.tick(T0 + timedelta(days=2))
    assert len(site.hits) == 1 and w not in {ref(r) for r in h.search_records(M(h, "sam"), "WatchedPage")}
    h.restore_record(M(h, "amara"), w)
    h.engine.tick(T0 + timedelta(days=3))
    assert len(site.hits) == 2 and read(h, w)["changes"] == 1


def test_a_template_released_once_is_kept_as_is_all_a_released_package_holds(dms):
    h = dms
    t = ref(template(h, "sam", "Bid pack", space(h)))
    ref(doc(h, "sam", "Report", t))
    release(h, t)
    assert "released" in refused(h, t)
    h.update_record(M(h, "sam"), t, {"status": "draft"}, comment="A new edition")   # its next revision is a draft, and people still use the released one
    assert refused(h, t) == "It was released once, so it is kept: take it out of use instead."


def test_a_draft_template_or_package_is_deleted_once_it_is_empty_and_its_work_is_ended(dms):
    h = dms
    for r, wid in ((ref(template(h, "sam", "Bid pack", space(h))), "dms-template"),
                   (ref(package(h, "September file", space(h, "Work"))), "dms-package")):
        for run in h.db.runs.find({"record": r, "status": "running"}):
            assert "Finish or cancel that work first." in refused(h, r)
            h.engine.cancel(M(h, "rana"), run["id"], "Not wanted")
        h.delete_record(M(h, "rana"), r, WHY)
        assert r not in shown(h) and h.is_gone(read(h, r)), wid
        with pytest.raises(Invalid) as no:   # nor is it moved while it is deleted
            h.place(M(h, "sam"), r, ref(space(h, f"Elsewhere {wid}")))
        assert "was deleted: it is not moved unless it is restored first" in str(no.value)


# ------------------------------------------------------------------------------------------------ an export, and another instance
def test_an_export_of_the_organization_keeps_what_was_deleted_and_it_is_restored_there(dms, tmp_path, monkeypatch, target):  # noqa: F811
    from nova import seed as seedmod
    h = dms
    empty = ref(space(h, "Empty"))
    d = ref(doc(h, "sam", "Notes", space(h, "Full"), keeper="sam"))
    h.delete_record(M(h, "rana"), empty, WHY)
    h.delete_record(M(h, "sam"), d, WHY)
    h._keep_links(empty, [{"from_ref": d, "rel": "beside", "to_ref": empty}])   # a link by hand, kept with the record
    body, _name = seedmod.export(h, M(h, "rana"))
    path = tmp_path / "export.h5"
    path.write_bytes(body)
    other = restore(path, monkeypatch, tmp_path, target())
    assert other.verify()["ok"]
    assert read(other, empty) == read(h, empty) and read(other, d) == read(h, d)
    assert other.db.records.get(empty)["links_kept"] == h.db.records.get(empty)["links_kept"] != []
    assert not {empty, d} & shown(other)
    assert {r["ref"]: r["why"] for r in other.deleted_records(M(other, "amara"))["rows"]} == {empty: WHY, d: WHY}
    other.restore_record(M(other, "amara"), empty)
    other.restore_record(M(other, "amara"), d)
    assert {empty, d} <= shown(other)
