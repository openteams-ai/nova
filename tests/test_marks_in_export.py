"""The marks that say an agent wrote a record's words (``meta.unread``, ``nova/agent_writes.py``; ``meta.kept``, ``nova/keep.py``) go out
with the record's JSON and come back with an import or a seed: loading never takes one off, and names nothing the exporter was not given."""
import json

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, rec
from conftest import M, _workshop, snapshot_hub, workshop_overlay
from nova import acting, agent_writes, export, importer, visibility
from nova.hub import Invalid

UNREAD = {"by": "Admin agent", "step": "Keep it", "run": "run-elsewhere", "at": "2026-03-02T10:00:00Z", "n": 3,
          "fields": ["summary"], "words": False}
KEPT = {"by": "Admin agent", "at": "2026-03-01T09:00:00Z", "outside": True, "fetched": True}


@pytest.fixture
def marked(hub):
    refs = world.build(hub)
    hub.update_record(M(hub, "amara"), refs["sheet"], {"summary": "Order the brooms"})
    hub.records.mark_unread(*refs["sheet"].split("/"), dict(UNREAD))
    hub.records.mark_kept(*refs["sheet"].split("/"), dict(KEPT))
    return hub, refs


def line(hub, ref, member="amara") -> dict:
    """The record's line in an export of everything."""
    files, _ = export.everything(hub, M(hub, member), "ndjson")
    rtype, rid = ref.split("/")
    return next(x for x in map(json.loads, files[f"{rtype}.ndjson"].decode().splitlines()) if x["id"] == rid)


def mapping(batch, **over) -> dict:
    return {"type": "Sheet", "format": "ndjson", "columns": {"title": "title", "summary": "summary", "status": "status"},
            "set": {"owned_by": batch}, **over}


def bring(hub, rows, **over):
    if "columns" not in over:   # (a file has every column its mapping reads)
        rows = [{"summary": "", "status": "draft", **r} for r in rows]
    batch = f"Batch/{hub.create_record(M(hub, 'amara'), 'Batch', {'title': 'Arrivals'})['id']}"
    return importer.run(hub, M(hub, "amara"), mapping(batch, **over), "".join(json.dumps(r) + "\n" for r in rows).encode())


def elsewhere():
    """An organization of its own, with the types and no sheet of the one exported from."""
    other = snapshot_hub("workshop", workshop_overlay(), _workshop)
    world.build(other)
    return other


def test_an_export_carries_both_marks_and_the_import_of_it_restores_them(marked):
    hub, refs = marked
    row = line(hub, refs["sheet"])
    assert row["meta"]["unread"] == UNREAD and row["meta"]["kept"] == KEPT
    other = elsewhere()
    got = bring(other, [row])
    assert got["written"], got["problems"]
    (ref,) = got["created"]
    assert rec(other, ref)["meta"]["unread"] == UNREAD and rec(other, ref)["meta"]["kept"] == KEPT
    with pytest.raises(Invalid, match="nobody has read it yet"):   # not without a person
        other.update_record(M(other, "amara"), ref, {**rec(other, ref), "status": "released"}, run_id="run-elsewhere")
    with acting.at_a_page(M(other, "amara")):
        other.move_record(M(other, "amara"), ref, "released")   # a person's own move, on a page
    assert agent_writes.mark_of(rec(other, ref)) is None


def test_a_records_own_json_and_an_export_read_again_say_the_marks(marked):
    hub, refs = marked
    got = json.loads(export.record(hub, M(hub, "amara"), refs["sheet"], "json").body)
    assert got["meta"]["unread"] == UNREAD and got["meta"]["kept"] == KEPT


def test_an_export_made_before_the_marks_loads_as_before(marked):
    hub, refs = marked
    row = line(hub, refs["sheet"])
    row["meta"] = {k: v for k, v in row["meta"].items() if k not in ("unread", "kept")}
    got = bring(hub, [row, {"title": "Bare"}])
    assert got["written"], got["problems"]
    for ref in got["created"]:
        assert not {"unread", "kept"} & set(rec(hub, ref)["meta"])


@pytest.mark.parametrize("said", [True, "yes", {}, {"by": ["x"], "n": "many", "fields": "all"}, {"fields": ["no_such_field"]}])
def test_a_mark_that_does_not_read_still_counts(marked, said):
    hub, _ = marked
    got = bring(hub, [{"title": "Odd", "meta": {"unread": said, "kept": True}}])
    assert got["written"], got["problems"]
    meta = rec(hub, got["created"][0])["meta"]
    assert meta["unread"]["words"] is True and meta["unread"]["fields"] == [] and meta["unread"]["n"] == 1
    assert meta["unread"]["by"] == agent_writes.SOMEONE and meta["kept"]["outside"] is True


def test_a_new_record_nobody_has_read_is_not_brought_in_as_in_force(marked):
    hub, refs = marked
    typed = {**world.SHEET, "id": "Card", "label": "Card",   # one whose records are in force as soon as they are made
             "lifecycle": {**world.SHEET["lifecycle"], "initial": "released"}}
    hub.approve(M(hub, "amara"), "type", "Card", hub.propose("type", M(hub, "rana"), json.dumps(typed), "Card")["version"])
    spec = mapping(refs["mine"], type="Card")
    got = importer.run(hub, M(hub, "amara"), spec, json.dumps(
        {"title": "Forged", "summary": "x", "status": "released", "meta": {"unread": UNREAD}}).encode())
    assert not got["written"] and "nobody has read it yet" in got["problems"][0], got
    assert not hub.records.search("Card", limit=None)


def test_an_import_by_the_command_line_writes_an_unread_record_and_does_not_put_it_into_force(marked):
    """``nova import`` is on no page: what it changes of an unread record is written, and a row that would release it is refused, with
    nothing written."""
    hub, refs = marked
    rid = refs["sheet"].split("/")[1]
    spec = {"match": "id", "on_match": "update", "columns": {"id": "id", "summary": "summary", "status": "status"}, "set": {}}
    got = bring(hub, [{"id": rid, "summary": "Order the mops", "status": "draft"}], **spec)
    assert got["written"] and rec(hub, refs["sheet"])["summary"] == "Order the mops", got
    got = bring(hub, [{"id": rid, "summary": "Order the pails", "status": "released"}], **spec)
    assert not got["written"] and "nobody has read it yet" in got["problems"][0], got
    assert rec(hub, refs["sheet"])["summary"] == "Order the mops" and agent_writes.mark_of(rec(hub, refs["sheet"]))


def test_an_import_onto_a_record_adds_a_mark_and_takes_none_off(marked):
    hub, refs = marked
    rid = refs["sheet"].split("/")[1]
    spec = {"match": "id", "on_match": "update", "columns": {"id": "id", "summary": "summary", "status": "status"}, "set": {}}
    got = bring(hub, [{"id": rid, "summary": "Order the mops", "status": "draft", "meta": {}}], **spec)
    assert got["updated"], got
    assert agent_writes.mark_of(rec(hub, refs["sheet"])) == UNREAD   # the row carries none
    got = bring(hub, [{"id": rid, "summary": "Order pails", "status": "draft", "meta": {"unread": {**UNREAD, "by": "Another", "fields": ["title"]},
                                                                    "kept": {"by": "Another", "outside": False}}}], **spec)
    assert got["updated"], got
    found = rec(hub, refs["sheet"])["meta"]
    assert found["unread"] == {**UNREAD, "fields": ["summary", "title"], "n": 4} and found["kept"] == KEPT

    # a row that puts it into force, without a mark of its own: loading takes none off
    got = bring(hub, [{"id": rid, "summary": "Order pails", "status": "released", "meta": {}}], **spec)
    assert not got["written"] and "nobody has read it yet" in got["problems"][0], got
    assert rec(hub, refs["sheet"])["status"] == "draft" and agent_writes.mark_of(rec(hub, refs["sheet"]))["n"] == 4
    hub.records.mark_unread(*refs["sheet"].split("/"), None)
    got = bring(hub, [{"id": rid, "summary": "Order pails", "status": "released", "meta": {"unread": UNREAD}}], **spec)
    assert not got["written"] and "nobody has read it yet" in got["problems"][0], got
    assert rec(hub, refs["sheet"])["status"] == "draft" and agent_writes.mark_of(rec(hub, refs["sheet"])) is None


@pytest.mark.parametrize("hidden", ["run", "step"])
def test_a_mark_does_not_name_a_source_the_exporter_may_not_see(marked, monkeypatch, hidden):
    hub, refs = marked
    world.seat(hub, "later")
    run = hub.engine.start(M(hub, "rana"), "later", record=refs["sheet"])
    hub.records.mark_unread(*refs["sheet"].split("/"), {**UNREAD, "run": run["id"], "step": "Write"})
    assert line(hub, refs["sheet"])["meta"]["unread"]["by"] == "Admin agent"
    if hidden == "run":
        monkeypatch.setattr(visibility, "may_see_run", lambda *a, **k: False)
    else:
        monkeypatch.setattr(visibility.Viewer, "step_visible", lambda *a, **k: (False, ["Sheet"]))
    said = line(hub, refs["sheet"])["meta"]["unread"]
    assert (said["by"], said["step"], said["run"]) == (agent_writes.SOMEONE, agent_writes.SOME_STEP, "")
    assert said["n"] == 3 and said["fields"] == ["summary"]


def test_a_mark_does_not_name_a_field_the_exporter_may_not_read_and_still_counts(marked, monkeypatch):
    hub, refs = marked
    real = visibility.may_field
    monkeypatch.setattr(visibility, "may_field", lambda h, m, rt, f, **k: f["name"] != "summary" and real(h, m, rt, f, **k))
    said = line(hub, refs["sheet"])["meta"]["unread"]
    assert said["fields"] == [] and said["words"] is True


def test_a_record_withheld_whole_keeps_its_marks_and_names_nobody(marked):
    hub, refs = marked
    held = rec(hub, refs["sheet"])
    held = {**held, "meta": {**held["meta"], "withheld": {"whole": True, "note": "Withheld", "fields": []}}}
    said = export.plain_json(hub, M(hub, "amara"), held)["meta"]
    assert said["kept"]["by"] == agent_writes.SOMEONE and said["kept"]["outside"] is True
    assert said["unread"]["by"] == agent_writes.SOMEONE and said["unread"]["step"] == agent_writes.SOME_STEP
    assert said["unread"]["run"] == "" and said["unread"]["fields"] == [] and said["unread"]["words"] is True


def test_the_revision_in_force_shown_in_a_drafts_place_has_no_unread_mark(marked, monkeypatch):
    hub, refs = marked
    ref = refs["sheet"]
    with acting.at_a_page(M(hub, "amara")):   # (released: which takes the mark off)
        hub.move_record(M(hub, "amara"), ref, "released")
    hub.move_record(M(hub, "amara"), ref, "draft")
    hub.update_record(M(hub, "amara"), ref, {"summary": "Words of the draft"})
    hub.records.mark_unread(*ref.split("/"), dict(UNREAD))
    assert line(hub, ref)["meta"]["unread"] == UNREAD   # whoever writes it is given the draft, and its mark
    monkeypatch.setattr(hub, "sees_draft", lambda *a: False)   # one who does not write it, and has no work on it
    monkeypatch.setattr(hub, "those", lambda *a: set())
    monkeypatch.setattr(hub, "holds_work_on", lambda *a: False)
    for row in (line(hub, ref), json.loads(export.record(hub, M(hub, "amara"), ref, "json").body)):
        assert row["summary"] == "Order the brooms" and "unread" not in row["meta"] and row["meta"]["kept"] == KEPT


def test_a_seed_carries_both_marks(marked, tmp_path, monkeypatch):
    pytest.importorskip("h5py")
    from test_seed_export import restore
    from nova import seed
    hub, refs = marked
    path = tmp_path / "seed.h5"
    path.write_bytes(seed.export(hub, M(hub, "amara"))[0])
    name = f"{hub.db.name}_marks"
    try:
        other = restore(path, monkeypatch, tmp_path, name)
        assert rec(other, refs["sheet"])["meta"]["unread"] == UNREAD and rec(other, refs["sheet"])["meta"]["kept"] == KEPT
        with pytest.raises(Invalid, match="nobody has read it yet"):
            other.update_record(M(other, "amara"), refs["sheet"], {**rec(other, refs["sheet"]), "status": "released"}, run_id="x")
    finally:
        hub.db.client.drop_database(name)
