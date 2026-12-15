"""The History tab follows the draft rule in every half: a reader with no part in a revision is told what happened up to the
revision in force and nothing of the draft's moves, work, values or edited fields. A writer is told all of it, and the signer
too while they have work on it."""
from conftest import M
from test_dms_revision import _released_then_revised, dms  # noqa: F401 - dms is a fixture


def _all(h, who: str, d: str) -> dict:
    me = M(h, who)
    j = h.record_journey(me, d)
    return {"changes": h._record_changes(me, h.record_type("Document"), d), "activity": h.record_activity(me, d),
            "timeline": [r["text"] for r in h.record_timeline(me, d)],
            "moves": [(m["label"], m["to_label"]) for st in j["stages"] for m in st["moves"]],
            "lines": [(x.get("kind"), x.get("title")) for st in j["stages"] for x in st["lines"]],
            "notes": [(x["what"], x["title"]) for st in j["stages"] for x in st["lines"] if x["kind"] == "note"],
            "work": [(x["title"], x["status"]) for st in j["stages"] for x in st["lines"] if x["kind"] == "work"],
            "rows": h.history_rows(me, d)}


def _revisions(told: dict) -> int:
    return sum(1 for m in told["activity"] if m["label"] == "Revise") + sum(1 for m in told["moves"] if m[0] == "Revise") \
        + sum(1 for t in told["timeline"] if "Revise”" in t or "from released to draft" in t)


def test_a_reader_is_told_nothing_of_the_drafts_moves_work_or_values_in_any_half_and_a_writer_is(dms):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    liam, sam = _all(h, "liam", d), _all(h, "sam", d)
    assert "Gloves" not in str(liam) and "Gloves" in str(sam)
    assert _revisions(liam) == 0 and _revisions(sam) > 0
    assert [m["label"] for m in liam["activity"]] == ["Taken under control", "Send for review", "Approve"]
    assert [t for t in liam["timeline"] if "started" in t and "Write the revision" in t] == \
        ["'Write the revision and send it for review' started, for the Document author group"]   # once: the first draft's
    assert [t for t in liam["timeline"] if "Control a document' " in t] == ["'Control a document' started"]
    assert liam["timeline"][-1] == "'In force until revised or superseded' waiting"
    assert liam["notes"] == [("began", "Control a document")]   # no end of it, and no second start: the draft did both
    assert liam["work"][-1] == ("In force until revised or superseded", "waiting")
    assert [r["after"] for r in liam["rows"] if r["kind"] == "move"][-1] == "Released"
    assert [c["seq"] for c in liam["changes"]] == [c["seq"] for c in sam["changes"]][:len(liam["changes"])]


def test_once_the_draft_is_in_review_the_reader_is_still_told_nothing_of_it_and_the_signer_is(dms):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    h.update_record(M(h, "sam"), d, {"status": "review"})
    liam, amara = _all(h, "liam", d), _all(h, "amara", d)
    assert _revisions(liam) == 0 and "Gloves" not in str(liam)
    assert len([t for t in liam["timeline"] if t.startswith("'Approve the document for use' started")]) == 1
    assert [x for x in liam["lines"] if x[1] == "Approve the document for use" and x[0] == "work"] == [("work", "Approve the document for use")]
    assert _revisions(amara) > 0 and "Gloves" in str(amara)
    assert len([t for t in amara["timeline"] if t.startswith("'Approve the document for use' started")]) == 2


def test_a_version_written_with_no_event_does_not_shift_where_the_draft_begins(dms):
    from test_dms_revision import _released_then_revised  # noqa: F401
    h = dms
    real = h.update_record
    sam = M(h, "sam")

    def eventless(member, ref, changes, *a, **k):
        if changes == {"status": "review"} and not done:   # one version with no event, before the release (a link's swap)
            done.append(True)
            rtype, _, rid = ref.partition("/")
            h._write_version(h.record_type(rtype), h.records.read(rtype, rid), sam, None)
        return real(member, ref, changes, *a, **k)
    done: list = []
    h.update_record = eventless
    try:
        d, _first, _draft = _released_then_revised(h)
    finally:
        del h.update_record
    liam = _all(h, "liam", d)
    assert done and _revisions(liam) == 0 and "Gloves" not in str(liam)
    assert [r["after"] for r in liam["rows"] if r["kind"] == "move"][-1] == "Released"
    assert liam["timeline"][-1] == "'In force until revised or superseded' waiting"


def test_the_history_token_of_a_reader_does_not_change_with_the_draft(dms):
    h = dms
    d, _first, _draft = _released_then_revised(h)
    liam, sam = h.record_journey_token(M(h, "liam"), d), h.record_journey_token(M(h, "sam"), d)
    h.update_record(M(h, "sam"), d, {"change_summary": "Gloves and goggles are now required"})
    assert h.record_journey_token(M(h, "liam"), d) == liam
    assert h.record_journey_token(M(h, "sam"), d) != sam


def test_what_a_model_thought_after_the_revision_began_is_not_the_readers(dms):
    from nova.hub import utcnow
    h = dms
    d, _first, _draft = _released_then_revised(h)
    run = sorted(h.db.runs.find({"record": d}), key=lambda r: r.get("n") or 0)[0]   # the one that released it
    now = utcnow()
    h.db.thoughts.insert({"_id": "t:1", "item": "t", "run_id": run["id"], "step_id": "in-force", "member": "scribe-agent",
                          "attempt": 1, "claim": 0, "started_at": now, "at": now, "text": "Gloves thinking", "cut": 0,
                          "end": "answered", "tick": 1})
    assert "Gloves thinking" not in str(h.record_journey(M(h, "liam"), d))
    assert "Gloves thinking" in str(h.record_journey(M(h, "sam"), d))
