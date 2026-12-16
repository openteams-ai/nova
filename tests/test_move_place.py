"""Moving a record to another place (``Hub.place``, #194): where a record is kept is not part of what it says, so a move makes no
version and changes nothing of its content, signatures, approvals or state. It is one ``record.moved`` event on the track,
the History tells it as a move, a past revision keeps the place it had, the edit form no longer asks for the Location, and
the MCP ``move_to_place`` tool (not ``update_``) is how an agent moves one. Everything is invented and built in code
(tests/dmstree.py)."""
import json

import pytest

from nova.hub import Denied, Invalid

from conftest import M, snapshot_onto
from dmstree import build_dms, decide, doc, folder, pdf, proposal_template, read, ref, release, space, target
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def versions(h, r: str) -> int:
    t, _, i = r.partition("/")
    return h.db.record_versions.count({"type": t, "id": i})


def moves(h, r: str) -> list[dict]:
    return h.db.events.find({"action": "record.moved", "subject": r}, sort=[("seq", 1)])


def content(rec: dict) -> dict:
    """What a record says: all of it but where it is kept."""
    return {k: v for k, v in rec.items() if k not in ("owned_by", "parent")}


def test_a_move_changes_only_the_place_and_makes_no_version(dms, frozen_clock):
    h = dms
    where = space(h, "Manual")
    one, two = folder(h, "rana", "One", where), folder(h, "rana", "Two", where)
    d = ref(doc(h, "rana", "Hand washing", one, body="Words."))
    before, n = read(h, d), versions(h, d)
    events = h.db.events.count({"action": {"$in": ["record.updated", "record.transitioned", "record.signed"]}, "subject": d})
    got = h.place(M(h, "rana"), d, ref(two))
    now = read(h, d)
    assert target(now["owned_by"]) == ref(two) and target(now["parent"]) == ref(two)   # the parent follows
    assert content(now) == content(before) and now["meta"] == before["meta"]          # version, time and key as they were
    assert got["meta"]["versionId"] == before["meta"]["versionId"]
    assert versions(h, d) == n
    assert h.db.events.count({"action": {"$in": ["record.updated", "record.transitioned", "record.signed"]}, "subject": d}) == events
    (ev,) = moves(h, d)
    assert ev["data"]["from"] == ref(one) and ev["data"]["to"] == ref(two) and ev["actor"] == "rana"
    assert h.track.verify()["ok"]


def test_a_move_to_the_top_of_a_space_and_into_another_space(dms):
    h = dms
    a, b = space(h, "Alpha"), space(h, "Beta")
    inner = folder(h, "rana", "Inner", a)
    d = ref(doc(h, "rana", "Plan", inner))
    h.place(M(h, "rana"), d, ref(a))
    top = read(h, d)
    assert target(top["owned_by"]) == ref(a) and not top.get("parent")      # at the top: no folder
    h.place(M(h, "rana"), d, ref(b))
    assert target(read(h, d)["owned_by"]) == ref(b)
    h.place(M(h, "rana"), d, ref(folder(h, "rana", "Elsewhere", b)))
    assert [e["data"]["to"] for e in moves(h, d)][:2] == [ref(a), ref(b)] and len(moves(h, d)) == 3
    # a folder moves with what is in it
    f = folder(h, "rana", "Whole", b)
    below = ref(doc(h, "rana", "Below", f))
    h.place(M(h, "rana"), ref(f), ref(a))
    assert target(read(h, ref(f))["owned_by"]) == ref(a) and h.owner_chain(read(h, below)) == [ref(f), ref(a)]


def test_a_document_in_force_moves_with_its_revision_and_signatures_as_they_were(dms):
    h = dms
    sam = M(h, "sam")
    one, two = space(h, "Policies"), space(h, "Archive")
    d = ref(doc(h, "sam", "Sharps", one, ("Sharps.pdf", pdf("sharps")), keeper="sam"))
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    before, n = read(h, d), versions(h, d)
    assert before["status"] == "released" and before["revision"] == 1
    signed = h.db.events.count({"action": "record.signed", "subject": d})
    h.place(M(h, "rana"), d, ref(two))     # no revision needed
    now = read(h, d)
    assert target(now["owned_by"]) == ref(two)
    assert content(now) == content(before) and now["status"] == "released" and now["revision"] == 1
    assert versions(h, d) == n and h.db.events.count({"action": "record.signed", "subject": d}) == signed
    assert [r["state"] for r in h.revisions(M(h, "liam"), d)] == ["in_force"]      # still the one revision in force


def test_a_move_where_it_already_is_changes_nothing(dms):
    h = dms
    where = space(h, "Manual")
    d = ref(doc(h, "rana", "Same", where))
    h.place(M(h, "rana"), d, ref(where))
    assert not moves(h, d)


def test_a_folder_is_not_moved_into_itself_or_what_is_inside_it(dms):
    h = dms
    where = space(h, "Manual")
    top = folder(h, "rana", "Top", where)
    inside = folder(h, "rana", "Inside", top)
    for to in (ref(top), ref(inside)):
        with pytest.raises(Invalid, match="itself, or inside it"):
            h.place(M(h, "rana"), ref(top), to)
    assert target(read(h, ref(top))["owned_by"]) == ref(where) and not moves(h, ref(top))


def test_a_place_a_package_locks_and_one_that_is_closed_refuse_in_words(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    where = space(h, "Work")
    d = ref(doc(h, "rana", "Loose", where))
    with pytest.raises(Invalid, match="[Ll]ocked"):
        h.place(M(h, "rana"), d, t["vol1"])                       # into a folder the released template locks
    with pytest.raises(Invalid, match="not moved out"):
        h.place(M(h, "rana"), t["cover"], ref(where))             # and one of its documents does not leave it
    assert target(read(h, d)["owned_by"]) == ref(where) and not moves(h, d)
    # a package is never put below another
    mine, draft = proposal_template(h, where=space(h, "More")), proposal_template(h, where=space(h, "Third"))
    with pytest.raises(Invalid, match="package"):
        h.place(M(h, "rana"), mine["template"], draft["deep"])     # (a draft's folders are not locked: the rule is the package's)


def test_someone_who_may_not_edit_it_does_not_move_it(dms):
    h = dms
    where = space(h, "Manual")
    other = folder(h, "rana", "Other", where)
    d = ref(doc(h, "rana", "Mine", where))
    with pytest.raises(Denied):   # (a draft is edited by its writers: its own rule)
        h.place(M(h, "liam"), d, ref(other))
    h.update_record(M(h, "rana"), d, {"file": h.add_file(M(h, "rana"), "Document", pdf("words"), "Mine.pdf", "application/pdf")})
    h.update_record(M(h, "rana"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    with pytest.raises(Denied, match="may not"):   # and one in force: the type's Edit list
        h.place(M(h, "liam"), d, ref(other))
    assert target(read(h, d)["owned_by"]) == ref(where) and not moves(h, d)


def test_the_history_tells_a_move_as_a_move_and_a_past_revision_keeps_its_place(dms):
    h = dms
    where = space(h, "Manual")
    one, two = folder(h, "rana", "One", where), folder(h, "rana", "Two", where)
    d = ref(doc(h, "rana", "Hand washing", one, body="Words."))
    h.place(M(h, "rana"), d, ref(two))
    rows = h.record_timeline(M(h, "rana"), d)
    (said,) = [r for r in rows if r["text"].startswith("Moved from")]
    assert "One" in said["text"] and "Two" in said["text"] and said["who"]
    assert not any(r["text"].startswith("Changed") and "Location" in r["text"] for r in rows)
    first = h.record_history(M(h, "rana"), d)      # the revisions: the one made before the move still names its old place
    assert [target(v["data"]["owned_by"]) for v in first] == [ref(one)]
    journey = h.record_journey(M(h, "rana"), d)
    lines = [ln for st in journey["stages"] for ln in st["lines"] if ln["kind"] == "relocated"]
    assert len(lines) == 1 and "One" in lines[0]["from"] and "Two" in lines[0]["to"]
    page = h.history_rows(M(h, "rana"), d)
    assert any(r["change"] == "Moved" and "One" in r["before"] and "Two" in r["after"] for r in page)


def test_the_edit_form_does_not_ask_for_the_location_and_a_save_does_not_take_it(dms, server):
    h = dms
    rana = token(h, "rana")
    where = space(h, "Manual")
    one, two = folder(h, "rana", "One", where), folder(h, "rana", "Two", where)
    d = ref(doc(h, "rana", "Hand washing", one))
    code, html = call(server, "GET", f"/records/{d}?edit=1", rana)
    assert code == 200 and 'name="owned_by"' not in html and 'name="parent"' not in html
    code, html = call(server, "GET", "/records/Document/new", rana)   # the create form still asks
    assert code == 200 and '<select name="owned_by"' in html
    version = read(h, d)["meta"]["versionId"]
    code, _ = call(server, "POST", f"/records/{d}/edit", rana, form={"_version": str(version), "owned_by": ref(two), "title": "Renamed"})
    now = read(h, d)
    assert code == 303 and now["title"] == "Renamed" and target(now["owned_by"]) == ref(one)    # the title saved, the place not


def test_the_place_endpoint_moves_one_and_answers_in_json_with_the_new_path_or_the_refusal(dms, server):
    h = dms
    rana, liam = token(h, "rana"), token(h, "liam")
    where = space(h, "Manual")
    one, two = folder(h, "rana", "One", where), folder(h, "rana", "Two", where)
    d = ref(doc(h, "rana", "Hand washing", one))
    code, body = call(server, "POST", f"/records/{d}/place", rana, form={"to": ref(two)})
    assert code == 200
    got = json.loads(body) if isinstance(body, str) else body
    assert got["ok"] and got["to"] == ref(two) and got["from"] == ref(one) and got["path"].startswith("Manual › Two")
    assert target(read(h, d)["owned_by"]) == ref(two) and len(moves(h, d)) == 1
    code, body = call(server, "POST", f"/records/{ref(two)}/place", rana, form={"to": ref(two)})   # into itself
    got = json.loads(body) if isinstance(body, str) else body
    assert code == 422 and not got["ok"] and "itself" in got["error"]
    code, body = call(server, "POST", f"/records/{d}/place", liam, form={"to": ref(one)})          # no Edit
    got = json.loads(body) if isinstance(body, str) else body
    assert code == 403 and not got["ok"] and target(read(h, d)["owned_by"]) == ref(two)
