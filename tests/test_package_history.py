"""What a document's package did to it (#89): which packages it was below, from when to when (``Hub.package_spans``), and what
each did meanwhile, told on the document's own History (``Hub.package_moves``): by stage, in the list and in its CSV. Who may not
open the package is told nothing of it there."""

import csv
import html
import io
import json
import re
from pathlib import Path

import pytest

import station
from conftest import M, item_for, off_the_list, tree_org
from dmstree import (decide, doc, folder, link, open_run, package, pdf, proposal_template, read, ref, release, release_document, space, status,
                     take_off_gate, target, use)
from nova import export, mcp
from nova.hub import Invalid, MoveAsks
from nova.store import RUNS_OLDEST
from nova.visibility import Viewer
from nova.web.server import App
from measure_page import _measure
from station import firm  # noqa: F401 - the fixture
from test_dms_packages import a_package, send
from test_web import token


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def seqs(h, *refs, action: str = "record.moved") -> list[int]:
    return [e["seq"] for e in h.db.events.find({"action": action, "subject": {"$in": list(refs)}}, sort=[("seq", 1)])]


def spans(h, r: str) -> list[tuple]:
    """Each span as ``(package, the first event of it, the first event after it)``."""
    return [(s["package"], s["since"]["seq"], (s["until"] or {}).get("seq")) for s in h.package_spans(r)]


def to_another_space(h, who: str, r: str, to: str) -> None:
    """``who`` moves it there, and says yes to what they are asked first."""
    with pytest.raises(MoveAsks) as asks:
        h.place(M(h, who), r, to)
    h.place(M(h, who), r, to, agreed=asks.value.ask["mark"])


# ------------------------------------------------------------------ which packages, from when to when
def test_a_document_made_in_a_package_is_below_it_from_its_making_on(dms):
    h = dms
    p = a_package(h)
    made, = seqs(h, p["one"], action="record.created")
    assert spans(h, p["one"]) == [(p["package"], made, None)]
    assert h.package_spans(p["one"])[0]["since"]["at"]   # each bound says when, as the track does
    deep, = seqs(h, p["two"], action="record.created")
    assert spans(h, p["two"]) == [(p["package"], deep, None)]          # in a folder of it, all the same
    assert h.package_spans(p["package"]) == []                         # a package is below none


def beside(h, p: dict) -> str:
    """Another package, in the space the package ``p`` is in."""
    return ref(package(h, "April review", target(read(h, p["package"])["owned_by"])))


def test_a_document_put_into_a_package_later_is_below_it_from_then(dms):
    h = dms
    p = a_package(h)
    april = beside(h, p)
    d = ref(doc(h, "sam", "Carried over", april))
    made, = seqs(h, d, action="record.created")
    h.place(M(h, "sam"), d, p["folder"])
    into, = seqs(h, d)
    assert spans(h, d) == [(april, made, into), (p["package"], into, None)]
    h.place(M(h, "sam"), d, p["package"])                              # from one folder of it to another: the same stay
    assert spans(h, d) == [(april, made, into), (p["package"], into, None)]


def test_a_document_taken_out_of_a_package_was_below_it_until_then(dms):
    h = dms
    p, where = a_package(h), ref(space(h, "Plain"))
    made, = seqs(h, p["one"], action="record.created")
    to_another_space(h, "sam", p["one"], where)
    out, = seqs(h, p["one"])
    assert spans(h, p["one"]) == [(p["package"], made, out)]
    assert h.package_spans(ref(doc(h, "sam", "Loose", where))) == []   # one that never was in any


def test_a_document_given_to_another_owner_by_an_edit_is_told_the_same(dms):
    """Moved by dragging it makes no version; given to another folder on its form does. Both are on the track."""
    h = dms
    p = a_package(h)
    april = beside(h, p)
    made, = seqs(h, p["one"], action="record.created")
    h.update_record(M(h, "sam"), p["one"], {"owned_by": link(april), "parent": link(april)})
    into, = seqs(h, p["one"], action="record.owner_changed")
    assert spans(h, p["one"]) == [(p["package"], made, into), (april, into, None)]


def test_a_folder_taken_out_of_a_package_takes_its_document_with_it(dms):
    h = dms
    p, where = a_package(h), ref(space(h, "Plain"))
    made, = seqs(h, p["two"], action="record.created")
    to_another_space(h, "sam", p["folder"], where)
    out, = seqs(h, p["folder"])
    assert not seqs(h, p["two"])                                       # the document itself was never moved
    assert spans(h, p["two"]) == [(p["package"], made, out)]
    late = ref(doc(h, "sam", "After", p["folder"], ("After.pdf", pdf("after"))))
    assert h.package_spans(late) == []                                 # put in the folder after it had left


def test_a_folder_that_joined_a_package_counts_from_then_and_what_is_made_in_it_from_its_making(dms):
    h = dms
    p, where = a_package(h), ref(space(h, "Plain"))
    f = ref(folder(h, "sam", "Section B", where))
    to_another_space(h, "sam", f, p["package"])
    joined, = seqs(h, f)
    late = ref(doc(h, "sam", "Late", f))
    made, = seqs(h, late, action="record.created")
    assert spans(h, f) == [(p["package"], joined, None)]
    assert spans(h, late) == [(p["package"], made, None)]


# ------------------------------------------------------------------ what it did, by stage
SIGNED = "I approve these documents for release"


def told(h, who: str, r: str) -> list[tuple[str, dict]]:
    """The package's lines on the record's journey, each with the stage it stands in."""
    return [(st["label"], ln) for st in h.record_journey(M(h, who), r)["stages"] for ln in st["lines"] if ln["kind"] == "package"]


def back(h, p: dict, why: str) -> None:
    decide(h, p["package"], "return", note=why, workflow="dms-package")


def approve(h, p: dict) -> None:
    decide(h, p["package"], "approve", workflow="dms-package")


def sends_as_it_is(h, p: dict, who: str = "sam") -> None:
    """The package sent for review with its documents as they are, drafts too."""
    h.update_record(M(h, who), p["package"], {"status": "review"})


@pytest.mark.parametrize("together", [False, True], ids=["each released by itself first", "released with the package"])
def test_a_document_tells_each_move_its_package_made_with_its_note_and_what_its_signature_covers(dms, together):
    h = dms
    p = a_package(h)
    if together:                                                       # an organization whose package releases what it holds
        take_off_gate(h, "dms-package")
    sends = sends_as_it_is if together else send
    sends(h, p)
    back(h, p, "Detail is missing a section")
    sends(h, p)
    approve(h, p)
    name = f"{h.key_of(p['package'])} March review"
    for d in (p["one"], p["two"]):                                     # at its top, and in a folder of it
        lines = told(h, "sam", d)
        assert [(ln["move"]["label"], ln["move"]["to_label"]) for _, ln in lines] == [
            ("Send for review", "In review"), ("Return to the owner", "Drafting"), ("Send for review", "In review"),
            ("Approve", "Approved"), ("Release", "Released")]
        assert {ln["package"]["name"] for _, ln in lines} == {name} and lines[0][1]["package"]["label"] == "Document package"
        assert [(ln["by"] or {}).get("id") for _, ln in lines] == ["sam", "amara", "sam", "amara", None]
        assert [(ln["move"]["note"] or {}).get("text") for _, ln in lines] == [None, "Detail is missing a section", None, None, None]
        assert lines[1][1]["move"]["note"]["by"]["id"] == "amara"
        assert [ln["covers"] for _, ln in lines] == [False, False, False, True, False]
        assert lines[3][1]["move"]["signed"]["meaning"] == SIGNED and lines[3][1]["move"]["signed"]["by"]["id"] == "amara"
        # each move stands in the stage the document was in then: released before the package was sent, or by its approval, the package last
        assert [stage for stage, _ in lines] == (["Draft"] * 4 + ["Released"] if together else ["Released"] * 5)
        assert status(h, d) == "released"
        times = [ln["at"] for st in h.record_journey(M(h, "sam"), d)["stages"] for ln in st["lines"] if ln["kind"] != "work"]
        assert times == sorted(times)
    assert not told(h, "sam", p["package"])                            # its own moves are its own


def test_a_document_is_told_only_what_its_package_did_while_it_was_in_it(dms):
    h = dms
    p = a_package(h)
    send(h, p)
    back(h, p, "Not yet")
    d = ref(doc(h, "sam", "Carried over", beside(h, p)))
    h.place(M(h, "sam"), d, p["package"])                              # put in after a first round
    h.place(M(h, "sam"), p["one"], beside(h, p))                       # and another taken out before the second
    send(h, p)
    assert [ln["move"]["label"] for _, ln in told(h, "sam", d)] == ["Send for review"]
    assert [ln["move"]["label"] for _, ln in told(h, "sam", p["one"])] == ["Send for review", "Return to the owner"]
    assert [ln["move"]["label"] for _, ln in told(h, "sam", p["two"])] == ["Send for review", "Return to the owner", "Send for review"]


def test_a_signature_given_over_the_package_by_hand_is_told_on_what_it_covers(dms):
    h = dms
    p = a_package(h)
    send(h, p)
    h.sign_record(M(h, "amara"), p["package"], SIGNED)
    (_, sent), (_, ln) = told(h, "sam", p["two"])
    assert ln["covers"] and ln["move"]["label"] is None and ln["move"]["signed"]["meaning"] == SIGNED and not sent["covers"]


# ------------------------------------------------------------------ on the page, and in the file
def text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def panel(h, who: str, r: str, **query) -> str:
    """The History tab of a record as ``who`` reads it (``hv="stages"``: by stage)."""
    return App(h, dev=False)._history_panel(M(h, who), h.record_type(r.split("/", 1)[0]), r, query)


def sheet(h, who: str, r: str, **query) -> list[dict]:
    return list(csv.DictReader(io.StringIO(export.history(h, M(h, who), r, query).body.decode("utf-8-sig"))))


def reviewed(h) -> tuple[dict, str]:
    """A package sent, returned, sent again and approved, and its name."""
    p = a_package(h)
    send(h, p)
    back(h, p, "Detail is missing a section")
    send(h, p)
    approve(h, p)
    return p, f"{h.key_of(p['package'])} March review"


def test_both_views_say_what_came_through_the_package_and_link_to_it(dms):
    h = dms
    p, name = reviewed(h)
    link_ = f'<a href="/records/{p["package"]}">{name}</a>'
    staged = panel(h, "sam", p["two"], hv="stages")
    lines = re.findall(r'<li class="jr-line jr-edit jr-package">.*?</li>', staged, re.S)
    assert len(lines) == 5 and all(link_ in x for x in lines)
    assert text(lines[1]).startswith(f"📦 Return to the owner → Drafting, with its document package {name}")
    assert "Note from" in lines[1] and "Detail is missing a section" in lines[1]
    assert f"signed “{SIGNED}”, which covers this controlled document" in text(lines[3])
    listed = panel(h, "sam", p["two"], order="oldest")
    rows = [x for x in re.findall(r"<tr>.*?</tr>", listed, re.S) if "</span> Package</span>" in x]
    assert len(rows) == 5 and all(link_ in x for x in rows)
    assert f"Return to the owner , with its document package {name} “Detail is missing a section” In review Drafting" in text(rows[1])
    assert "Amara" in text(rows[1]) and "the Release a document package workflow" in text(rows[4])


def test_a_document_whose_work_opens_again_after_its_package_came_back_is_not_said_to_have_begun_again(dms):
    """Its workflow is taken up in the state the document is in, so nothing of its start was done."""
    h = dms
    p, _ = reviewed(h)
    assert len(list(h.db.runs.find({"record": p["two"], "workflow_id": "dms-document"}))) > 1
    for who in ("sam", "noor"):                                        # who is told every step, and who is not
        staged = text(panel(h, who, p["two"], hv="stages"))
        assert "Walk it from" not in staged and "Taken under control" not in staged and "you may not see" not in staged, who


@pytest.mark.integration   # a browser
def test_on_a_phone_the_words_of_a_line_begin_beside_its_icon(dms):
    h = dms
    p, _ = reviewed(h)
    page = App(h, dev=False).handle("GET", f"/records/{p['two']}?tab=history&hv=stages", {"authorization": f"Bearer {token(h, 'sam')}"}, b"")[2].decode()
    lines = _measure(page, 390, """return [...document.querySelectorAll('.jr-line')].map((li) => {
        const mark = li.querySelector(':scope > .jr-mark'), words = document.createRange();
        if (!mark || !li.getClientRects().length) return null;
        words.setStartAfter(mark); words.setEndAfter(li.lastChild);
        const all = [...words.getClientRects()].filter((r) => r.width > 1), first = all[0], m = mark.getBoundingClientRect();
        return {beside: first.top < m.bottom && first.left >= m.right, lines: new Set(all.map((r) => Math.round(r.top))).size};
    }).filter(Boolean)""")
    assert len(lines) > 5 and max(x["lines"] for x in lines) > 1 and all(x["beside"] for x in lines), lines


def test_the_list_filters_what_came_through_the_package_like_any_other_change(dms):
    h = dms
    p, name = reviewed(h)
    only = panel(h, "sam", p["two"], kind="package")
    assert "5 entries." in text(only) and '<option value="package" selected>Package</option>' in only
    loose = ref(doc(h, "sam", "Loose", space(h, "Plain")))
    assert 'value="package"' not in panel(h, "sam", loose)             # offered where there is something to find
    rows = sheet(h, "sam", p["two"], kind="package", order="oldest")
    assert [(r["Kind"], r["Change"], r["Initial value"], r["End value"], r["Note"]) for r in rows] == [
        ("package", f"Send for review, with its document package {name}", "Drafting", "In review", ""),
        ("package", f"Return to the owner, with its document package {name}", "In review", "Drafting", "Detail is missing a section"),
        ("package", f"Send for review, with its document package {name}", "Drafting", "In review", ""),
        ("package", f"Approve, with its document package {name}; signed “{SIGNED}”, which covers this controlled document", "In review", "Approved", ""),
        ("package", f"Release, with its document package {name}", "Approved", "Released", "")]
    assert [r["Actor"] for r in rows] == ["Sam Comeau", "Amara Okafor", "Sam Comeau", "Amara Okafor", "the Release a document package workflow"]
    assert [r["Change"] for r in sheet(h, "sam", p["two"], kind="package", actor="amara")] == [rows[3]["Change"], rows[1]["Change"]]


# ------------------------------------------------------------------ who may not open the package
def taken_out(h) -> tuple[dict, list[str]]:
    """A package in a space only Rana and Amara may see, returned with a note, approved and released, with the document in it; that one
    then moved to a space open to all. And every word that would tell Noor, who may read that document, of the package."""
    take_off_gate(h, "dms-package")                                    # so what was done to the document was done by the package
    board = h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": "Board papers", "private": True, "people": ["rana", "amara"]})
    pkg = ref(package(h, "Merger plans", board, "rana"))
    d = ref(doc(h, "rana", "Site plan", pkg, ("Site plan.pdf", pdf("plan"))))
    p = {"package": pkg, "one": d}
    sends_as_it_is(h, p, "rana")
    back(h, p, "The price is wrong")
    sends_as_it_is(h, p, "rana")
    approve(h, p)
    to_another_space(h, "rana", d, ref(space(h, "Open plans")))
    assert h.read_record(M(h, "noor"), d)["title"] == "Site plan" and h.kept_from(M(h, "noor"), pkg)
    return p, ["Merger", h.key_of(pkg), pkg, "package", "The price is wrong", "Return", SIGNED, "Amara", "amara", "Board papers"]


def test_who_may_not_open_the_package_reads_nothing_of_it_on_the_page(dms):
    h = dms
    p, words = taken_out(h)
    for query in ({}, {"hv": "stages"}):
        assert not [w for w in words if w in panel(h, "noor", p["one"], **query)], query
    for query in ({"kind": "package"}, {"actor": "amara"}, {"actor": "workflow:dms-package"}):   # nor by asking for it
        theirs = panel(h, "noor", p["one"], **query)
        assert "<tbody" not in theirs and "0 entries." in text(theirs), query
    assert all(w in panel(h, "rana", p["one"], hv="stages") for w in ("Merger plans", "The price is wrong", "Amara"))
    assert "Released" in text(panel(h, "noor", p["one"]))               # what happened to the document itself is still told


def test_who_may_not_open_the_package_finds_nothing_of_it_in_the_file(dms):
    h = dms
    p, words = taken_out(h)
    whole = export.history(h, M(h, "noor"), p["one"], {}).body.decode("utf-8-sig")
    assert not [w for w in words if w in whole]
    assert not sheet(h, "noor", p["one"], kind="package") and not sheet(h, "noor", p["one"], actor="amara")
    assert len(sheet(h, "rana", p["one"], kind="package")) == 5
    assert {r["Actor"] for r in sheet(h, "noor", p["one"], actor="automations")} == {"Nova"}   # its release, by no workflow and after no one


AWAY = "Kept in a place that is not open to you"


def test_what_was_written_in_a_private_place_is_said_to_be_kept_there_and_at_nobodys_request(dms):
    """A document taken out of a private space: to a reader outside, each version written there is kept in a place that is not open to
    them. No one asked for it to be withheld, and what is written after it left is told as any change is."""
    h = dms
    p, _ = taken_out(h)
    d = p["one"]

    def told(who: str, **query) -> list[tuple]:
        return [(r["Change"], r["Initial value"], r["End value"], r["Note"]) for r in sheet(h, who, d, **query)]
    old = [r for r in told("noor") if r[0] != "Moved"]
    assert old and set(old) == {(AWAY, "Hidden", "Hidden", "")}
    listed = text(panel(h, "noor", d))
    assert AWAY in listed and "request" not in listed
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "The gate moved"})
    h.update_record(M(h, "rana"), d, {"title": "Site plan, north gate"})
    h.update_record(M(h, "rana"), d, {"status": "review", "change_summary": "The north gate"})
    decide(h, d, "approve", workflow="dms-document")
    now = told("noor", order="oldest")
    assert [r for r in now if r[0] == AWAY] == old                                      # as many, and the same words
    assert not [r for r in now if "request" in r[0] or "rice is wrong" in r[3]]
    assert AWAY not in str(told("rana")) and len(told("rana")) > len(old)               # where it was kept is open to Rana


def test_a_version_written_in_a_private_place_tells_a_reader_outside_only_that_there_was_one(dms):
    """Its values, its note and the names of what it changed stay where they were written, in both views, the file, the activity and
    its versions, also once the document is written again where all may read it."""
    h = dms
    rana = M(h, "rana")
    board = h.create_record(rana, "Space", {**h.space_defaults("Space"), "name": "Board papers", "private": True, "people": ["rana", "amara"]})
    d = ref(doc(h, "rana", "Merger site", board, ("Site.pdf", pdf("plan"))))
    h.update_record(rana, d, {"title": "Site plan"}, comment="Renamed before anyone else reads it")
    h.update_record(rana, d, {"status": "review", "change_summary": "The price is out"})
    decide(h, d, "approve", workflow="dms-document")
    to_another_space(h, "rana", d, ref(space(h, "Open plans")))
    inside = ("Merger", "Renamed before", "The price is out")

    def seen(who: str) -> list[str]:
        return [panel(h, who, d), panel(h, who, d, hv="stages"), export.history(h, M(h, who), d, {}).body.decode("utf-8-sig"),
                json.dumps(h.record_activity(M(h, who), d), default=str), json.dumps(h.record_history(M(h, who), d), default=str)]
    assert not [(n, w) for n, x in enumerate(seen("noor")) for w in inside if w in x]
    h.move_record(rana, d, "draft", {"revision_reason": "The gate moved"})
    h.update_record(rana, d, {"title": "Site plan, north gate"}, comment="For everyone")
    h.update_record(rana, d, {"status": "review", "change_summary": "The north gate"})
    decide(h, d, "approve", workflow="dms-document")
    assert not [(n, w) for n, x in enumerate(seen("noor")) for w in inside if w in x]
    listed = sheet(h, "noor", d, order="oldest")
    assert {r["Change"] for r in listed[:3]} == {AWAY} and "The gate moved" in str(listed) and "Site plan, north gate" in str(listed)
    assert all(any(w in x for x in seen("rana")) for w in inside)


def packages_shut_to(h, monkeypatch, who: str) -> None:
    """``who`` may read documents and not packages, by their groups."""
    off_the_list(h, monkeypatch, ("DocumentPackage",), who)


def test_who_may_not_open_the_package_sees_no_count_change_when_it_moves(dms, monkeypatch, frozen_clock):
    """In its place in the package, for a reader whose groups may read documents and not packages: the History, what it counts and the
    mark that says it changed are the same to the letter before the package moves and after. (A package that moves its documents
    itself, ``own_workflows: []``, so its moves do nothing to them until it releases them.)"""
    h = dms
    packages_shut_to(h, monkeypatch, "noor")
    monkeypatch.setattr(h, "package_governs", lambda prt, state: h.package_hold(prt, state) != "let_go")
    take_off_gate(h, "dms-package")
    p = a_package(h)

    def seen(who: str) -> list:
        return [panel(h, who, p["one"]), panel(h, who, p["one"], hv="stages"), export.history(h, M(h, who), p["one"], {}).body,
                h.record_journey_token(M(h, who), p["one"]), h.record_journey_token(M(h, who), p["one"], thinking=False)]
    before, theirs = seen("noor"), seen("sam")
    sends_as_it_is(h, p)
    back(h, p, "Detail is missing a section")
    assert seen("noor") == before
    after = seen("sam")
    assert not [n for n, (a, b) in enumerate(zip(theirs, after)) if a == b]   # who may open it is told, and the page fetches it again
    assert "1 entry." in text(before[0]) and "3 entries." in text(after[0]) and "3 changes marked" in after[0]
    sends_as_it_is(h, p)
    approve(h, p)                                                      # what it then did to the document itself is told, as Nova's
    moved, = sheet(h, "noor", p["one"], kind="move")
    assert (moved["Actor"], moved["Initial value"], moved["End value"]) == ("Nova", "Draft", "Released")
    assert not [w for w in ("March", "Release a document package", "Amara", "ackage") for x in seen("noor")[:3] if w in str(x)]
    assert sheet(h, "sam", p["one"], kind="move")[0]["Actor"] == "the Release a document package workflow after Amara Okafor’s move"


@pytest.mark.parametrize("released", [False, True], ids=["a draft", "released by itself"])
def test_a_document_s_own_work_that_waits_for_its_package_says_why_only_to_who_may_open_that(dms, monkeypatch, released):
    """A package sent for review stops the own work of each document in it, and picks it up when it is returned. That the work stopped and
    began again is the document's; why, and whose move it was, is the package's."""
    h = dms
    p = a_package(h)
    d, key = p["one"], h.key_of(p["package"])
    if released:
        release_document(h, d, "rana")
    first = open_run(h, "dms-document", d)
    sends_as_it_is(h, p)
    back(h, p, "Detail is missing a section")
    again = open_run(h, "dms-document", d)
    assert first["id"] != again["id"]
    packages_shut_to(h, monkeypatch, "noor")

    def notes(who: str) -> list[tuple]:
        return [(ln["what"], (ln["by"] or {}).get("id"), ln["why"]) for st in h.record_journey(M(h, who), d)["stages"] for ln in st["lines"]
                if ln["kind"] == "note"]

    def track(who: str) -> list[dict]:
        return Viewer(h, M(h, who)).events(h.track.list(run_id=first["id"], limit=500))

    def seen(who: str) -> list[str]:
        return [panel(h, who, d), panel(h, who, d, hv="stages"), export.history(h, M(h, who), d, {}).body.decode("utf-8-sig"),
                json.dumps(h.record_activity(M(h, who), d), default=str), json.dumps(h.record_journey(M(h, who), d), default=str),
                json.dumps(track(who), default=str)]
    why = f"{key} is in review: the work on what it holds waits while it is"
    assert notes("sam")[-2:] == [("stopped", "sam", why), ("began", None, None)]
    assert notes("noor") == [*notes("sam")[:-2], ("stopped", None, None), ("began", None, None)]   # each is told, and no more
    assert not [w for w in (key, "Amara") if not any(w in x for x in seen("sam"))]
    words = (key, p["package"], "March", "what it holds", "Amara", "ackage")
    assert not [(n, w) for n, x in enumerate(seen("noor")) for w in words if w in x]
    assert [e["action"] for e in track("noor")] == [e["action"] for e in track("sam")]
    h.engine.stop(M(h, "rana"), again["id"], f"{key} was withdrawn: no longer needed", None)   # said by its words alone
    assert notes("noor")[-1] == ("stopped", None, None) and notes("sam")[-1] == ("stopped", "rana", f"{key} was withdrawn: no longer needed")
    sends_as_it_is(h, p)
    back(h, p, "Once more")
    at = h.db.events.max("seq", {"subject": p["package"]})
    h.engine.stop(M(h, "rana"), open_run(h, "dms-document", d)["id"], "it waits", at)          # known by what set it going alone
    assert notes("noor")[-1] == ("stopped", None, None) and notes("sam")[-1] == ("stopped", "rana", "it waits")
    assert not [(n, w) for n, x in enumerate(seen("noor")) for w in (*words, "it waits") if w in x]


def test_who_may_not_open_the_package_is_told_nothing_of_it_by_the_api_a_tool_or_the_record_s_page(dms):
    """Every other way to ask for the document, for a person and for an agent: its versions, itself, its page and the parts the page
    fetches, over MCP, and the package's moves themselves."""
    h = dms
    p, words = taken_out(h)
    d, app = p["one"], App(h, dev=False)
    h.set_roles(M(h, "rana"), "scribe-agent", [*h.roles_of("scribe-agent"), "document-author"])
    h.approve_roles(M(h, "amara"), "scribe-agent")
    work = [r["id"] for r in h.db.runs.find({"record": p["package"]})]
    names = [w for w in words if w not in ("package", "Return")] + work + ["dms-package", "Release a document package"]

    def asked(who: str) -> dict[str, str]:
        me, head = M(h, who), {"authorization": f"Bearer {token(h, who)}"}
        out = {path: app.handle("GET", path, head, b"") for path in (
            f"/api/records/{d}/history", f"/api/records/{d}", f"/api/records/{d}/signatures", f"/records/{d}", f"/records/{d}/activity",
            f"/records/{d}/changes", f"/records/{d}/journey")}
        assert {st for st, _, _ in out.values()} == {200}, who
        out = {path: body.decode() for path, (_, _, body) in out.items()}
        for sid, tool, args in (("dms", "read_document", {"id": d.split("/")[1]}), ("core", "read_comments", {"record": d})):
            out[tool] = json.dumps(mcp.call_tool(h, sid, me, tool, args), default=str)
        return {**out, "resource": json.dumps(mcp.read_resource(h, "dms", me, f"nova://dms/records/{d}"), default=str)}
    for who in ("noor", "scribe-agent"):
        assert h.may_read(M(h, who), "Document") and h.kept_from(M(h, who), p["package"]) and h.package_moves(M(h, who), d) == []
        assert {way: found for way, said in asked(who).items() if (found := [w for w in names if w in said])} == {}, who
    versions = json.loads(asked("noor")[f"/api/records/{d}/history"])
    assert {(v["actor"], v["run_id"]) for v in versions} == {("rana", None), ("hub", None)} and not [v for v in versions if "via" in v]
    whole = json.loads(asked("rana")[f"/api/records/{d}/history"])     # who may open it is told which work wrote each
    assert {v["run_id"] for v in whole} & set(work) and any(v["actor"].startswith("workflow:dms-package@") for v in whole)


def test_the_work_that_started_a_record_is_not_said_to_who_may_not_open_what_that_work_was_on(hub, monkeypatch):
    """A record's first stage names the record whose work made it, for who may open that one; for another it was only created."""
    from conftest import follow_up_run
    from tests.test_workshop_records import _flagged_review
    run, result = _flagged_review(hub, "call-customer", "please call")
    follow = follow_up_run(hub, run)
    made = follow["record"]
    hub.db.runs.set(follow["id"], {"started_by": "liam"})              # whoever set it going themselves is said with it, and only with it

    def first() -> tuple:
        got = hub.record_journey(M(hub, "amara"), made)["stages"][0]["entered"]
        how, = re.findall(r'<span class="jr-how[^>]*>(.*?)</span></summary>', panel(hub, "amara", made, hv="stages"), re.S)[:1]
        return got["how"], got["from"], got["label"], text(how), (got["by"] or {}).get("id")
    assert first()[:3] == ("started", result, "Call the customer") and "(“Call the customer”)" in first()[3] and first()[4] == "liam"
    off_the_list(hub, monkeypatch, (result.split("/")[0],), "amara")
    assert first()[:4] == ("created", None, None, "created") and first()[4] != "liam"


# ------------------------------------------------------------------ what made it, and who wrote it
def start_of(h, who: str, r: str) -> tuple[dict, str, str]:
    """How the record began, as ``who`` is told: the first stage's ``entered``, its words by stage, and its row in the list."""
    how, = re.findall(r'<span class="jr-how[^>]*>(.*?)</span></summary>', panel(h, who, r, hv="stages"), re.S)[:1]
    row = re.findall(r"<tr>.*?</tr>", panel(h, who, r, kind="created"), re.S)
    return h.record_journey(M(h, who), r)["stages"][0]["entered"], text(how), text(row[-1]) if row else ""


def test_a_document_made_from_a_template_says_first_which_one_and_its_revision(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    _, made = use(h, t["template"], "March pack")
    deep = next(r for r, d in h.records.read_many(h.owned_below(made["package"])).items() if d["title"] == "Annex A")
    began, how, row = start_of(h, "sam", deep)
    assert began["said"] == made["summary"] and h.key_of(t["template"]) in began["said"] and "revision 1" in began["said"]
    assert (began["by"]["id"], began["work"]) == ("sam", "Use this template")
    assert how == f"created by Sam Comeau with “Use this template”: {made['summary']}"
    assert made["summary"] in row and "Sam Comeau" in row
    by_hand = ref(doc(h, "sam", "By hand", space(h, "Plain")))         # no work made this one
    assert start_of(h, "sam", by_hand)[1] == "created by Sam Comeau"
    assert [[r["Change"] for r in sheet(h, "sam", d, kind="created")][-1] for d in (deep, by_hand)] == [f"Created: {made['summary']}", "Created"]


def test_who_may_not_open_the_package_is_not_told_what_made_the_document_with_it(dms):
    h = dms
    take_off_gate(h, "dms-package")
    t = proposal_template(h)
    release(h, t["template"])
    board = h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": "Board papers", "private": True, "people": ["rana", "amara"]})
    _, made = use(h, t["template"], "Merger plans", where=board, keeper="rana", who="rana")
    d = next(r for r, x in h.records.read_many(h.owned_below(made["package"])).items() if x["title"] == "Annex A")
    sends_as_it_is(h, made, "rana")
    approve(h, made)
    to_another_space(h, "rana", d, ref(space(h, "Open plans")))
    own = h.db.runs.find({"record": d}, sort=RUNS_OLDEST)[0]
    h.db.runs.set(own["id"], {"started_by": "rana"})                   # as when its own work was begun by whoever made the package
    assert start_of(h, "rana", d)[0]["said"] == made["summary"]
    assert h.may_know_of(M(h, "noor"), t["template"]) and not h.may_know_of(M(h, "noor"), made["package"])   # the template is no secret
    began, how, row = start_of(h, "noor", d)
    assert (began["said"], began["work"]) == (None, None) and how == "created"
    whole = "".join([panel(h, "noor", d), panel(h, "noor", d, hv="stages"), export.history(h, M(h, "noor"), d, {}).body.decode("utf-8-sig")])
    assert not [w for w in ("Merger", h.key_of(made["package"]), "Board papers", "Amara") if w in whole]


def test_a_template_being_revised_is_called_in_its_document_s_history_what_the_reader_s_own_page_of_it_says(dms):
    """Undo: ``redact`` in place of ``face_of`` in ``_moves_of_package``. A template is a package that is revised in place."""
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    was = {how: panel(h, "liam", t["annex"], hv=how) for how in ("stages", "list")}
    sheets = export.history(h, M(h, "liam"), t["annex"], {}).body
    name = f"{h.key_of(t['template'])} Proposal pack"
    assert all(name in x for x in was.values())
    h.move_record(M(h, "sam"), t["template"], "draft", comment="Another name")
    h.update_record(M(h, "sam"), t["template"], {"title": "Merger pack"})
    assert "Merger pack" in panel(h, "sam", t["annex"], hv="stages")          # who writes templates is shown the draft
    for how in was:
        now = panel(h, "liam", t["annex"], hv=how)
        assert name in now and "Merger" not in now, how
    assert export.history(h, M(h, "liam"), t["annex"], {}).body == sheets
    assert {ln["package"]["name"] for _, ln in told(h, "liam", t["annex"])} == {name}


def worked(h, monkeypatch) -> tuple[str, dict[str, str], dict[str, str]]:
    """A pack whose workflow writes what its agent answers into its documents, and may ask the agent again. The agent looked for the
    shoreline and answered the Technical volume's field, then was asked again, looked for the rates and answered the Cost volume's:
    ``(the pack, its documents by title, the two documents the agent found)``."""
    from test_dms_templates import docx, para, sdt
    monkeypatch.setattr(h, "web_roles", frozenset)   # an agent with no internet: its answer may be written before a person has read it
    wf = json.loads((Path(__file__).parent / "packs/station/workflows/station-pack.json").read_text())
    next(e for e in wf["edge"] if e["id"] == "filled")["do"] = [
        {"id": "write", "title": "Write it into the documents", "action": "dms.fill-package",
         "params": {"values": {"objective": "{{fill.objective}}", "rate": "{{fill.rate}}"}}}]
    next(w for st in wf["state"] for w in st["work"] if w["id"] == "fill")["fields"] += [
        {"name": "objective", "label": "Objective", "type": "text"}, {"name": "rate", "label": "Rate", "type": "text"}]
    wf["edge"].append({"id": "again", "label": "Ask the agent again", "from": "with-writer", "to": "filling"})
    sophie, scout, ethan = h.member("sophie"), h.member(station.AGENT), h.member("ethan")
    try:
        new = h.propose_workflow(h.member("priya"), json.dumps(wf), "the documents are written")["version"]
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    h.approve_workflow(sophie, "station-pack", new)
    found = {"shoreline": station.write_doc(h, "priya", "Harbour notes", "The shoreline is mapped with lidar at low tide."),
             "rates": station.write_doc(h, "priya", "Price list", "Our hourly rates for a surveyor and a boat.")}
    for r in found.values():
        station.release(h, r)
    pack = station.pack(h)
    doc(h, "priya", "Cost volume", pack, ("Cost volume.docx", docx(para("Rate: ", sdt(1, "rate", "Rate")))))
    run = station.run_of(h, pack, "station-pack")
    for query, answer in (("shoreline lidar", {"objective": "Map the shoreline"}), ("hourly rates", {"rate": "90 an hour"})):
        item = item_for(h, run, "fill")
        h.engine.claim(scout, item)
        assert not h.engine.sources(scout, item, "sources_search", {"query": query})["error"]
        h.engine.complete(scout, item, {"fields": [], **answer})
        if query == "shoreline lidar":
            finish = item_for(h, run, "finish")
            h.engine.claim(ethan, finish)
            h.engine.complete(ethan, finish, {"outcome": "again"})
    return pack, {d["title"]: r for r, d in h.records.read_many(h.owned_below(pack)).items()}, found


def edits(h, who: str, r: str) -> list[dict]:
    return [ln for st in h.record_journey(M(h, who), r)["stages"] for ln in st["lines"] if ln["kind"] == "edit"]


def test_what_an_agent_wrote_through_the_package_s_work_names_the_agent(firm, monkeypatch):
    h = firm
    _, docs, _ = worked(h, monkeypatch)
    wrote, = edits(h, "priya", docs["Technical volume"])
    assert (wrote["by"]["id"], wrote["by"]["kind"]) == (station.AGENT, "agent") and "Objective" in wrote["comment"]
    assert "GIS scout agent" in text(panel(h, "priya", docs["Technical volume"], hv="stages"))
    row, = [r for r in h.history_rows(M(h, "priya"), docs["Technical volume"]) if r["kind"] == "file" and r["before"] != "—"]
    assert row["actor"]["via"]["id"] == station.AGENT                   # the list: the work, after the agent's answer
    assert ["Rate" in ln["comment"] for ln in edits(h, "priya", docs["Cost volume"])] == [True]   # what it wrote there, and no more


def calls(h, who: str, r: str) -> list[tuple[str, list[str]]]:
    """Each line of the record that tells of its package or of a change, with what was looked up for it."""
    return [(ln["move"]["label"] if ln["kind"] == "package" else "edit", [c["query"] for c in ln["retrievals"]])
            for st in h.record_journey(M(h, who), r)["stages"] for ln in st["lines"] if ln["kind"] in ("package", "edit")]


def test_only_the_document_an_agent_s_answer_wrote_tells_what_it_looked_up_for_it(firm, monkeypatch):
    h = firm
    _, docs, found = worked(h, monkeypatch)
    assert calls(h, "priya", docs["Technical volume"]) == [
        ("Filled", ["shoreline lidar"]), ("edit", []), ("Ask the agent again", []), ("Filled", [])]
    assert calls(h, "priya", docs["Cost volume"]) == [
        ("Filled", []), ("Ask the agent again", []), ("Filled", ["hourly rates"]), ("edit", [])]
    ln = next(ln for _, ln in told(h, "priya", docs["Technical volume"]) if ln["retrievals"])
    assert ln["by"]["id"] == station.AGENT and [d["ref"] for d in ln["retrievals"][0]["documents"]] == [found["shoreline"]]
    for title, said, not_said in (("Technical volume", "Harbour notes", "Price list"), ("Cost volume", "Price list", "Harbour notes")):
        page = text(panel(h, "priya", docs[title], hv="stages"))
        assert page.count("Looked up (1)") == 1 and said in page and not_said not in page


def test_what_was_looked_up_for_the_package_is_not_told_to_who_may_not_open_it(firm, monkeypatch):
    h = firm
    pack, docs, _ = worked(h, monkeypatch)
    off_the_list(h, monkeypatch, ("SitePack",), "chloe")
    d = docs["Technical volume"]
    assert "Looked up (1)" in panel(h, "ethan", d, hv="stages") and h.may_know_of(h.member("chloe"), d)
    assert calls(h, "chloe", d) == [("edit", [])]                       # that it was changed is the document's own
    whole = "".join([panel(h, "chloe", d), panel(h, "chloe", d, hv="stages"), export.history(h, h.member("chloe"), d, {}).body.decode("utf-8-sig")])
    assert not [w for w in ("Looked up", "shoreline lidar", "GIS scout", "North shore", h.key_of(pack), "A writer is named") if w in whole]
