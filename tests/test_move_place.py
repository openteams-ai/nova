"""Moving a record to another place (``Hub.place``, #194): where a record is kept is not part of what it says, so a move makes no
version and changes nothing of its content, signatures, approvals or state. It is one ``record.moved`` event on the track,
the History tells it as a move, a past revision keeps the place it had, the edit form no longer asks for the Location, and
the MCP ``move_to_place`` tool (not ``update_``) is how an agent moves one. A record that sits under its own kind (a note, an
errand) is moved the same way (#572). Everything is invented and built in code (tests/dmstree.py, tests/notes.py)."""
import json

import pytest

from nova.hub import Denied, Invalid, member_ref
from nova.places import is_folder_tree, moves_by_place

from conftest import M, tree_org
from dmstree import ERRAND, decide, doc, errand, folder, in_force, link, pdf, proposal_template, read, ref, release, space, target
from notes import named, notes  # noqa: F401 - a fixture: dms and its test data, with a few notes in notebooks
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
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
    d = ref(doc(h, "rana", "Hand washing", one))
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
    h.place(M(h, "rana"), d, ref(b), agreed=True)   # (what it asks first: tests/test_move_space.py)
    assert target(read(h, d)["owned_by"]) == ref(b)
    h.place(M(h, "rana"), d, ref(folder(h, "rana", "Elsewhere", b)))
    assert [e["data"]["to"] for e in moves(h, d)][:2] == [ref(a), ref(b)] and len(moves(h, d)) == 3
    # a folder moves with what is in it
    f = folder(h, "rana", "Whole", b)
    below = ref(doc(h, "rana", "Below", f))
    h.place(M(h, "rana"), ref(f), ref(a), agreed=True)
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
    h.place(M(h, "rana"), d, ref(two), agreed=True)     # no revision needed
    now = read(h, d)
    assert target(now["owned_by"]) == ref(two)
    assert content(now) == content(before) and now["status"] == "released" and now["revision"] == 1
    assert versions(h, d) == n and h.db.events.count({"action": "record.signed", "subject": d}) == signed
    assert [r["state"] for r in h.revisions(M(h, "liam"), d)] == ["in_force"]      # still the one revision in force


def test_what_somebody_signed_covers_the_record_wherever_it_is_moved_until_it_says_something_else(dms):
    h = dms
    rana = M(h, "rana")
    where = space(h, "Manual")
    one, two = folder(h, "rana", "One", where), folder(h, "rana", "Two", where)
    f = ref(folder(h, "rana", "Hand washing", one))
    signed = lambda: [s["current"] for s in h.signatures(rana, f)]   # noqa: E731
    h.sign_record(rana, f, "I read this", seen=h.record_digest(rana, f))
    h.place(rana, f, ref(two))
    assert signed() == [True]
    h.sign_record(rana, f, "I read it again", seen=h.record_digest(rana, f))   # signed where a move had put it
    h.place(rana, f, ref(where))
    h.place(rana, f, ref(one))
    assert signed() == [True, True]
    h.update_record(rana, f, {"title": "Washing hands"})
    assert signed() == [False, False]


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
    d = ref(doc(h, "rana", "Hand washing", one))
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


# ------------------------------------------------------------------------------------------------ a record under its own kind (#572)
def kept(h, r: str) -> tuple:
    """The record's owner and its parent."""
    rec = read(h, r)
    return target(rec["owned_by"]), target(rec.get("parent"))


def note(h, title: str, owner, **more) -> str:
    return ref(h.create_record(M(h, "rana"), "Note", {"title": title, "owned_by": link(owner), **more}))


def answered(server, h, r: str, to: str, who: str = "rana", **beside) -> tuple[int, dict]:
    """What the server says to a move; to another space, once its question is agreed to."""
    code, body = call(server, "POST", f"/records/{r}/place", token(h, who), form={"to": to, **beside})
    got = json.loads(body) if isinstance(body, str) else body
    return answered(server, h, r, to, who, **beside, agreed=got["ask"]["mark"]) if "ask" in got else (code, got)


# owned by a space alone and sitting under its own kind: its owner and its parent are two different things
STAGE = {"id": "Stage", "extends": "Page", "owner": "Space", "key": "STG", "label": "Stage", "plural": "Stages", "scheme": "documents",
         "field": [{"name": "parent", "type": "reference", "target": ["Stage"], "rel": "parent"}]}
# its parent may be any page, most of which may not own it
SCRAP = {**STAGE, "id": "Scrap", "owner": ["Space", "Scrap"], "key": "SCR", "label": "Scrap", "plural": "Scraps", "field": []}
# its owners are its tree
ROUND = {"id": "Round", "owner": ["Space", "Round"], "parent": "owned_by", "key": "RND", "label": "Round", "plural": "Rounds",
         "scheme": "documents", "title": "{title}", "field": [{"name": "title", "required": True}]}


def test_which_types_are_moved_is_read_from_the_type(notes):  # noqa: F811
    h = notes[0]
    in_force(h, ERRAND, STAGE, SCRAP, ROUND)
    moved = {t for t, rt in h.record_types().items() if moves_by_place(h, rt)}
    trees = {t for t, rt in h.record_types().items() if is_folder_tree(h, rt)}
    assert trees == {"Document", "DocumentFolder", "DocumentPackage", "Template"} and moved == trees | {"Note", "Errand", "Round"}


def test_a_note_moves_under_another_and_back_to_its_notebook_both_links_and_no_version(notes, server):  # noqa: F811
    h = notes[0]
    book = named(h, "Workshop handbook")["owned_by"]["reference"]
    a, b = note(h, "Paint", book), note(h, "Brushes", book)
    c = note(h, "Prices", b)
    before, n = read(h, b), versions(h, b)
    code, got = answered(server, h, b, a)
    now = read(h, b)
    assert code == 200 and got["ok"] and got["from"] == book and got["to"] == a and "Paint" in got["path"]
    assert kept(h, b) == (a, a) and content(now) == content(before) and now["meta"] == before["meta"] and versions(h, b) == n
    assert kept(h, c) == (b, b) and h.owner_chain(read(h, c)) == [b, a, book]                      # what is under it comes along
    (ev,) = moves(h, b)
    assert ev["data"] == {"from": book, "to": a, "field": "owned_by"} and ev["actor"] == "rana"
    assert not h.db.events.count({"action": {"$in": ["record.updated", "record.owner_changed"]}, "subject": b})
    (said,) = [r for r in h.history_rows(M(h, "rana"), b) if r["change"] == "Moved"]
    assert "Workshop" in said["before"] and "Paint" in said["after"]
    code, got = answered(server, h, b, got["from"])                                                # Undo: at the top of the notebook
    assert code == 200 and got["from"] == a and kept(h, b) == (book, None) and versions(h, b) == n
    h.place(M(h, "rana"), b, book)
    assert len(moves(h, b)) == 2                                                                   # there already: nothing to do


def test_a_note_is_not_moved_into_itself_or_under_what_is_below_it(notes, server):  # noqa: F811
    h = notes[0]
    book = named(h, "Workshop handbook")["owned_by"]["reference"]
    a = note(h, "Paint", book)
    b = note(h, "Brushes", a)
    c = note(h, "Prices", b)
    for to in (a, b, c):
        code, got = answered(server, h, a, to)
        assert code == 422 and not got["ok"] and "itself, or inside it" in got["error"]
    assert kept(h, a) == (book, None) and not moves(h, a)


def test_a_record_that_is_done_takes_none_and_what_never_holds_it_says_so(dms):
    h = dms
    in_force(h, ERRAND)
    where = space(h, "Work")
    a, done = ref(errand(h, "Paint the shed", where)), ref(errand(h, "Old one", where))
    h.update_record(M(h, "rana"), done, {"status": "done"})
    top, d = ref(folder(h, "rana", "Top", where)), ref(doc(h, "rana", "Hand washing", where))
    for r, to, why in ((a, done, "takes nothing new: it is closed"), (a, top, "is not a place an errand may be kept in"),
                       (a, d, "is not a place an errand may be kept in"), (d, a, "is not a place a controlled document may be kept in")):
        with pytest.raises(Invalid, match=why):
            h.place(M(h, "rana"), r, to)
    assert kept(h, a) == (ref(where), None) and kept(h, d) == (ref(where), None) and not moves(h, a) and not moves(h, d)


def test_someone_who_may_not_edit_a_note_does_not_move_it(notes, server):  # noqa: F811
    h = notes[0]
    book = named(h, "Workshop handbook")["owned_by"]["reference"]
    a, b = note(h, "Paint", book), note(h, "Brushes", book)
    h.authz.delete([("group:document-author", "member", member_ref("liam"))])
    code, got = answered(server, h, b, a, who="liam")
    assert code == 403 and not got["ok"] and kept(h, b) == (book, None) and not moves(h, b)


def test_a_move_puts_right_an_owner_and_a_parent_that_differ(notes, server):  # noqa: F811
    h = notes[0]
    book, other = (named(h, t)["owned_by"]["reference"] for t in ("Workshop handbook", "IT and systems"))
    a, b = note(h, "Paint", book), note(h, "Brushes", book)
    for to, now in ((other, (other, None)), (book, (book, None)), (b, (b, b)), (a, (a, a))):
        r = note(h, "Prices", book, parent=link(a))
        assert kept(h, r) == (book, a)                      # made with both: its notebook owns it, and it is shown under a note
        code, got = answered(server, h, r, to)
        assert code == 200 and kept(h, r) == now and got["from"] == a, to
        assert [(e["data"]["from"], e["data"]["to"]) for e in moves(h, r)] == [(a, to)]
        code, got = answered(server, h, r, got["from"])     # Undo: under the note, where it was shown
        assert code == 200 and kept(h, r) == (a, a)


def test_a_record_whose_owners_are_its_tree_moves_and_one_whose_parent_is_not_its_owner_does_not(dms):
    h = dms
    in_force(h, STAGE, SCRAP, ROUND)
    rana, where = M(h, "rana"), space(h, "Work")
    make = lambda t, title: ref(h.create_record(rana, t, {"title": title, "owned_by": link(where)}))  # noqa: E731
    one, two = make("Round", "Morning"), make("Round", "Evening")
    h.place(rana, two, one)
    assert target(read(h, two)["owned_by"]) == one and len(moves(h, two)) == 1
    for t in ("Stage", "Scrap"):
        first, second = make(t, "First"), make(t, "Second")
        with pytest.raises(Invalid, match="does not sit under the record that owns it"):
            h.place(rana, second, first)
        assert not moves(h, second)


def test_the_edit_form_of_a_note_asks_neither_place_field_and_a_save_changes_neither(notes, server):  # noqa: F811
    h = notes[0]
    rana = token(h, "rana")
    book = named(h, "Workshop handbook")["owned_by"]["reference"]
    a, b = note(h, "Paint", book), note(h, "Brushes", book)
    code, html = call(server, "GET", f"/records/{b}?edit=1", rana)
    assert code == 200 and 'name="title"' in html and 'name="owned_by"' not in html and 'name="parent"' not in html
    code, html = call(server, "GET", "/records/Note/new", rana)        # the create form still asks, once
    assert code == 200 and 'name="owned_by"' in html and 'name="parent"' not in html
    form = {"_version": str(read(h, b)["meta"]["versionId"]), "title": "Renamed", "owned_by": a, "parent": a}
    code, _ = call(server, "POST", f"/records/{b}/edit", rana, form=form)
    assert code == 303 and read(h, b)["title"] == "Renamed" and kept(h, b) == (book, None)


def test_a_type_no_side_tree_draws_keeps_its_place_on_its_edit_form(dms, server):
    h = dms
    # an owner that is no space of the tree beside document control's records: a case, with jobs under it and under each other
    case = {"id": "Casefile", "key": "CSF", "label": "Case file", "plural": "Case files", "scheme": "documents", "title": "{name}",
            "field": [{"name": "name", "required": True}]}
    job = {**ERRAND, "id": "Subjob", "owner": ["Casefile", "Subjob"], "key": "SJB", "label": "Job", "plural": "Jobs",
           "field": [{**ERRAND["field"][0], "target": ["Subjob"]}, ERRAND["field"][1]]}
    in_force(h, ERRAND, case, job)
    assert h.side_tree_types() >= {"Document", "DocumentFolder", "DocumentPackage", "Template", "Errand"} and "Subjob" not in h.side_tree_types()
    rana = M(h, "rana")
    one = ref(h.create_record(rana, "Casefile", {"name": "Shed"}))
    a, b = (ref(h.create_record(rana, "Subjob", {"title": t, "owned_by": link(one)})) for t in ("Paint", "Brushes"))
    code, html = call(server, "GET", f"/records/{b}?edit=1", token(h, "rana"))
    assert code == 200 and 'name="owned_by"' in html and 'name="parent"' not in html   # its one Location
    form = {"_version": str(read(h, b)["meta"]["versionId"]), "title": "Brushes", "owned_by": a}
    code, _ = call(server, "POST", f"/records/{b}/edit", token(h, "rana"), form=form)
    assert code == 303 and kept(h, b) == (a, a)
