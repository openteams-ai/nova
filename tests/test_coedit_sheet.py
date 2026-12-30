"""An agent edits a workbook live in Collabora (``connectors/collabora/lib/coedit.py``, issue #193 phase P5).

Calc has no change tracking over the socket (``docs/plans/coedit-workbooks.md``), so a cell the agent sets carries a comment
that says what it held, what it holds now and why. These run against the test Collabora (``scripts/test-collabora.sh``) and
real Mongo, like ``test_coedit.py``, and read the saved .xlsx back. Every step is read back from the socket's replies."""

import io
import re
import time
import types
import xml.etree.ElementTree as ET
import zipfile

import pytest

from conftest import M, make_doc, dms_org
from dmslib import coedit as ce, collabora as cool, opened
from nova import office_write
from nova.hub import Invalid, member_ref
from nova.live import Live

import coedit_host as H
from test_coedit import AGENT, DOCX, PERSON, asked, events, versions
from test_coedit_mention import plan, run, thread_of

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def workbook() -> bytes:
    """An invented budget: ``Budget`` (a header, two items and a total that is a formula) and ``Q2 plan`` (a second sheet,
    its name with a space in it)."""
    zin = zipfile.ZipFile(io.BytesIO(office_write.xlsx("Budget", ["Item", "Amount", "Note"],
                                                       [["Paper", 12, "boxes"], ["Ink", 30, "cartridges"]])))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for n in zin.namelist():
            d = zin.read(n)
            if n == "xl/workbook.xml":
                d = d.replace(b"</sheets>", f'<sheet name="Q2 plan" sheetId="2" r:id="rId9"/></sheets>'.encode())
            elif n == "xl/_rels/workbook.xml.rels":
                d = d.replace(b"</Relationships>", f'<Relationship Id="rId9" Type="{REL}/worksheet" Target="worksheets/sheet2.xml"/></Relationships>'.encode())
            elif n == "[Content_Types].xml":
                d = d.replace(b"</Types>", b'<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/'
                                           b'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
            elif n == "xl/worksheets/sheet1.xml":
                d = d.replace(b"</sheetData>", b'<row r="4"><c r="A4" t="inlineStr"><is><t>Total</t></is></c><c r="B4"><f>B2+B3</f>'
                                               b'<v>42</v></c></row></sheetData>')
            zo.writestr(n, d)
        zo.writestr("xl/worksheets/sheet2.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Quarter</t></is></c><c r="B1" t="inlineStr"><is><t>Goal</t></is></c></row>'
                    '<row r="2"><c r="A2" t="inlineStr"><is><t>Q2</t></is></c><c r="B2"><v>5</v></c></row></sheetData></worksheet>')
    return out.getvalue()


@pytest.fixture
def stage_book(hub):
    """A draft workbook kept by rana; her comment mentions the agent (the stage of ``test_coedit``, with Excel in place of Word)."""
    H.require_collabora()
    dms_org(hub)
    rana = M(hub, PERSON)
    att = hub.add_file(rana, "Document", workbook(), "Budget.xlsx", XLSX)
    rec = make_doc(hub, rana, {"title": "Budget", "number": "SOP-022", "status": "draft", "file": att})
    ref = f"Document/{rec['id']}"
    hub.authz.write([("group:document-author", "member", member_ref(AGENT))])
    hub._live = Live(hub)
    w = opened(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
    host = H.WopiHost(w, ref)
    try:
        yield hub, w, host, ref, asked(hub, ref, text=f"@{AGENT} please update the budget")
    finally:
        host.stop()


def word_doc(hub):
    """A draft Word document beside the workbook, and the agent's mention on it: ``(ref, mention)``."""
    att = hub.add_file(M(hub, PERSON), "Document", office_write.docx("Visitors", [("p", "Visitors sign in at the front desk.")]),
                       "Visitors.docx", DOCX)
    ref = f"Document/{make_doc(hub, M(hub, PERSON), {'title': 'Visitors', 'number': 'SOP-024', 'status': 'draft', 'file': att})['id']}"
    return ref, asked(hub, ref)


def saved(hub, ref) -> zipfile.ZipFile:
    rec = hub.read_record(M(hub, PERSON), ref)
    data, _ = hub.read_file(M(hub, PERSON), ref, rec["file"]["blob"])
    return zipfile.ZipFile(io.BytesIO(data))


def cells(hub, ref) -> dict[tuple[str, str], str]:
    """The saved workbook's cells: ``{(sheet name, "B2"): text}``."""
    z = saved(hub, ref)
    strings = ["".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])) for si in
               ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS)] if "xl/sharedStrings.xml" in z.namelist() else []
    book = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for sh in book.find("m:sheets", NS):
        sheet = ET.fromstring(z.read("xl/" + rels[sh.get("{%s}id" % REL)]))
        for c in sheet.iter("{%s}c" % NS["m"]):
            v, inline = c.find("m:v", NS), c.find("m:is", NS)
            if inline is not None:
                out[(sh.get("name"), c.get("r"))] = "".join(t.text or "" for t in inline.iter("{%s}t" % NS["m"]))
            elif v is not None:
                out[(sh.get("name"), c.get("r"))] = strings[int(v.text)] if c.get("t") == "s" else v.text
    return out


def notes(hub, ref) -> list[tuple[str, str, str]]:
    """The saved workbook's comments: ``[(cell, author, text)]``."""
    z = saved(hub, ref)
    out = []
    for n in z.namelist():
        if re.fullmatch(r"xl/comments\d*\.xml", n):
            root = ET.fromstring(z.read(n))
            authors = [a.text for a in root.find("m:authors", NS)]
            for c in root.find("m:commentList", NS):
                out.append((c.get("ref"), authors[int(c.get("authorId"))], "".join(t.text or "" for t in c.iter("{%s}t" % NS["m"]))))
    return sorted(out)


def sets(*steps):
    return {"steps": [{"op": "set", **s} for s in steps]}


def view(w, hub, ref):
    """A person's own view of the session, joined now, to read the cells as the session holds them."""
    rec = hub.read_record(M(hub, PERSON), ref)
    sess = w.open(M(hub, PERSON), ref, "file", rec["file"]["blob"])
    token, ttl = w.issue(M(hub, PERSON), sess["_id"], write=True, origin=w.cool.origin)
    sock = ce.CoolSocket(w.cool.discovery_url.rsplit("/hosting/discovery", 1)[0], w.cool.origin, deadline=time.monotonic() + 90)
    sock.join(f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={token}&access_token_ttl={ttl}")
    return sock


def shown(sock, sheet, cell):
    """The cell as the session shows it (the cursor goes there and the editor says what is selected)."""
    names, _ = ce.Coedit._sheets(sock)
    ce.Coedit(types.SimpleNamespace(hub=None))._reach(sock, names, sheet, cell)
    at = sock.send("gettextselection mimetype=text/plain;charset=utf-8")
    return sock.wait(lambda m: m.startswith("textselectioncontent:"), 10, "the cell", since=at)[len("textselectioncontent: "):]


def has_comment(sock, sheet, cell) -> bool:
    """Whether the cell already has a comment: the editor takes no second one on it (and the probe it did take is not kept)."""
    names, _ = ce.Coedit._sheets(sock)
    ce.Coedit(types.SimpleNamespace(hub=None))._reach(sock, names, sheet, cell)
    at = sock.send_uno(".uno:InsertAnnotation", {"Text": ce._s("probe")})
    took = sock.wait(lambda m: ce._added_comment(m, "probe"), 4, "the probe", since=at, required=False) is not None
    if took:
        sock.send_uno(".uno:Undo")
        sock.settle(0.5)
    return not took


# ------------------------------------------------------------------------------------------------ the plan (no Collabora)
def test_a_set_step_is_checked_and_a_model_cannot_slip_in_a_formula_or_a_command():
    ok = ce.check_plan({"steps": [{"op": "set", "cell": " b2 ", "value": 99, "sheet": "Q2 plan", "why": "new quote"},
                                  {"op": "set", "cell": "C10", "value": "12.50"}, {"op": "set", "cell": "A1", "value": -3.5},
                                  {"op": "set", "cell": "A1", "value": "'=1+1"}, {"op": "set", "cell": "A1", "value": "-"[:0] + "+7"}]})
    assert ok[0] == {"op": "set", "cell": "B2", "value": "99", "sheet": "Q2 plan", "why": "new quote"}
    assert [s["value"] for s in ok] == ["99", "12.50", "-3.5", "'=1+1", "+7"] and "sheet" not in ok[1]
    row = {"op": "set", "cell": "B2", "value": "x"}
    for bad in ({**row, "value": "=B3+B4"}, {**row, "value": "=cmd|' /C calc'!A0"}, {**row, "value": "+B3"}, {**row, "value": "-A1+2"},
                {**row, "value": ""}, {**row, "value": "  "}, {**row, "value": "two\nlines"}, {**row, "value": True}, {**row, "value": None},
                {**row, "value": ["a"]}, {**row, "value": float("nan")}, {**row, "value": "x" * (ce.MAX_TEXT + 1)},
                {**row, "cell": "B"}, {**row, "cell": "B0"}, {**row, "cell": "B2:C3"}, {**row, "cell": "$B$2"},
                {**row, "cell": "ABCD1"}, {**row, "cell": "B12345678"}, {**row, "cell": 2}, {"op": "set", "value": "x"},
                {**row, "sheet": "two\nlines"}, {**row, "sheet": " "}, {**row, "why": ""}, {**row, "why": "a\nb"},
                {**row, "why": "x" * (ce.MAX_TEXT + 1)}, {**row, "uno": ".uno:Quit"}, {**row, "find": "x"}):
        with pytest.raises(Invalid):
            ce.check_plan({"steps": [bad]})


def test_a_report_says_what_a_set_step_asked_and_that_a_cell_carries_its_comment():
    steps = ce.check_plan([{"op": "set", "cell": "B2", "value": "99", "sheet": "Q2 plan"}, {"op": "set", "cell": "C3", "value": "x"}])
    said = ce.report_words(steps, {"steps": [{"n": 1, "applied": True, "why": ""}, {"n": 2, "applied": False, "why": "no cell"}],
                                   "applied": 1, "saved": True, "version": 4, "stopped": ""})
    assert said.startswith("I made 1 of 2 steps as changes, each with a comment on its cell, and saved them as version 4.")
    assert "Step 1, set B2 of \u201cQ2 plan\u201d to \u201c99\u201d: applied." in said and "Step 2, set C3 to \u201cx\u201d: not applied: no cell" in said
    assert "tracked" not in said


# ------------------------------------------------------------------------------------------------ the edit
@pytest.mark.integration   # a real Collabora
def test_an_agent_sets_cells_and_each_carries_a_comment_in_its_name_and_the_version_is_its_own(stage_book):
    hub, w, host, ref, row = stage_book
    res = ce.Coedit(w).edit(row["id"], sets({"cell": "B2", "value": 99, "sheet": "Budget", "why": "The new quote."},
                                            {"cell": "C3", "value": "sheets", "sheet": "Budget"},
                                            {"cell": "B2", "value": "8", "sheet": "Q2 plan", "why": "Goal raised."},
                                            {"cell": "D3", "value": "31.50", "sheet": "Budget"}))      # the number Calc keeps as 31.5
    assert res["stopped"] == "" and res["applied"] == 4 and res["saved"], res
    got = cells(hub, ref)
    assert (got[("Budget", "B2")], got[("Budget", "C3")], got[("Q2 plan", "B2")]) == ("99", "sheets", "8") and got[("Budget", "D3")] == "31.5"
    assert got[("Budget", "B3")] == "30" and got[("Budget", "A2")] == "Paper" and got[("Q2 plan", "A2")] == "Q2"   # the rest is as it was
    name = hub.member(AGENT)["name"]
    assert notes(hub, ref) == [("B2", name, "Was \u201c12\u201d, now \u201c99\u201d. The new quote."),
                               ("B2", name, "Was \u201c5\u201d, now \u201c8\u201d. Goal raised."),
                               ("C3", name, "Was \u201ccartridges\u201d, now \u201csheets\u201d."),
                               ("D3", name, "Was empty, now \u201c31.50\u201d.")]
    # the version is the agent's, made in the mention's run, and the track names the mention on each step and on the save
    last = versions(hub, ref)[-1]
    assert (last["actor"], last["run_id"], last["version"]) == (AGENT, row["run"], res["version"] == 2 and 2)
    assert [(e["data"]["mention"], e["data"]["op"], e["data"]["applied"]) for e in events(hub, "coedit.step")] == [(row["id"], "set", True)] * 4
    assert [(e["data"]["mention"], e["data"]["version"]) for e in events(hub, "coedit.saved")] == [(row["id"], 2)]


@pytest.mark.integration   # a real Collabora
def test_a_cell_that_was_empty_is_set(stage_book):
    hub, w, host, ref, row = stage_book
    res = ce.Coedit(w).edit(row["id"], sets({"cell": "D2", "value": "late", "sheet": "Budget"}))
    assert res["applied"] == 1 and cells(hub, ref)[("Budget", "D2")] == "late"
    assert notes(hub, ref)[0][2] == "Was empty, now \u201clate\u201d."


@pytest.mark.integration   # a real Collabora
def test_steps_that_cannot_be_made_are_reported_with_the_cell_as_it_was_and_the_rest_are_kept(stage_book):
    hub, w, host, ref, row = stage_book
    res = ce.Coedit(w).edit(row["id"], sets(
        {"cell": "B3", "value": "31", "sheet": "Budget"},                    # applied
        {"cell": "B2", "value": "7"},                                        # two sheets: which?
        {"cell": "B2", "value": "7", "sheet": "Nope"},                       # no such sheet
        {"cell": "B4", "value": "50", "sheet": "Budget"},                    # a formula: not overwritten
        {"cell": "B2", "value": "12.0", "sheet": "Budget"},                  # it holds 12 already
        {"cell": "C2", "value": "007", "sheet": "Budget"},                   # the editor takes it for the number 7
        {"cell": "B2", "value": "1/2", "sheet": "Budget"},                   # ... and this for a date
        {"cell": "A2", "value": "Card", "sheet": "Budget", "why": "x"},      # applied
        {"cell": "ZZZ1048576", "value": "1", "sheet": "Budget"}))            # not on the sheet
    why = [s["why"] for s in res["steps"]]
    assert [s["applied"] for s in res["steps"]] == [True, False, False, False, False, False, False, True, False], why
    assert "several sheets" in why[1] and "no sheet 'Nope'" in why[2] and "holds a formula" in why[3] and "already holds" in why[4]
    assert "took '007' as '7'" in why[5] and "apostrophe" in why[5] and "took '1/2' as" in why[6] and "did not go to the cell" in why[8]
    got = cells(hub, ref)
    assert (got[("Budget", "B3")], got[("Budget", "A2")], got[("Budget", "C2")], got[("Budget", "B2")]) == ("31", "Card", "boxes", "12")
    assert got[("Budget", "B4")] == "43" and ("Budget", "ZZZ1048576") not in got
    assert [n[0] for n in notes(hub, ref)] == ["A2", "B3"]                   # a comment only where a cell was changed
    assert [e["data"]["applied"] for e in events(hub, "coedit.step")] == [s["applied"] for s in res["steps"]]


@pytest.mark.integration   # a real Collabora
def test_a_plan_that_sets_nothing_saves_nothing(stage_book):
    hub, w, host, ref, row = stage_book
    res = ce.Coedit(w).edit(row["id"], sets({"cell": "B2", "value": "12", "sheet": "Budget"}, {"cell": "B4", "value": "1", "sheet": "Budget"}))
    assert res["applied"] == 0 and not res["saved"] and res["stopped"] == "" and len(versions(hub, ref)) == 1
    assert not events(hub, "coedit.saved")


@pytest.mark.integration   # a real Collabora
def test_a_cell_that_has_a_comment_already_is_not_changed(stage_book, monkeypatch):
    """The editor takes no second comment on a cell, so a second step on the cell (here) is reported, and nothing it would have
    changed is changed."""
    hub, w, host, ref, row = stage_book
    monkeypatch.setattr(ce, "STEP_SECONDS", 4.0)
    res = ce.Coedit(w).edit(row["id"], sets({"cell": "B2", "value": "13", "sheet": "Budget"}, {"cell": "B2", "value": "14", "sheet": "Budget"}))
    assert [s["applied"] for s in res["steps"]] == [True, False] and "may have one already" in res["steps"][1]["why"]
    assert cells(hub, ref)[("Budget", "B2")] == "13" and len(notes(hub, ref)) == 1


@pytest.mark.integration   # a real Collabora
def test_a_workbook_does_not_wait_for_track_changes_which_calc_never_tells(stage_book, monkeypatch):
    hub, w, host, ref, row = stage_book
    waited = []
    real = ce.CoolSocket.wait
    monkeypatch.setattr(ce.CoolSocket, "wait", lambda self, want, seconds, what, **k: (waited.append(what), real(self, want, seconds, what, **k))[1])
    ce.Coedit(w).edit(row["id"], sets({"cell": "B3", "value": "31", "sheet": "Budget"}))
    assert "the state of track changes" not in waited
    waited.clear()
    ce.Coedit(w).edit(word_doc(hub)[1]["id"], {"steps": [{"op": "replace", "find": "Visitors sign", "with": "Visitors must sign"}]})
    assert "the state of track changes" in waited


@pytest.mark.integration   # a real Collabora
def test_a_text_step_is_not_made_in_a_workbook_nor_a_set_step_in_a_document(stage_book):
    hub, w, host, ref, row = stage_book
    res = ce.Coedit(w).edit(row["id"], {"steps": [{"op": "replace", "find": "Paper", "with": "Card"}, {"op": "add_row", "after": "Ink", "cells": ["x"]}]})
    assert [s["applied"] for s in res["steps"]] == [False, False] and "takes set steps" in res["steps"][0]["why"]
    assert not res["saved"] and cells(hub, ref)[("Budget", "A2")] == "Paper"
    res = ce.Coedit(w).edit(word_doc(hub)[1]["id"], sets({"cell": "B2", "value": "1"}))
    assert [s["applied"] for s in res["steps"]] == [False] and "for a workbook" in res["steps"][0]["why"]


class Switch(ce.Coedit):
    """The agent is switched off by its sponsor as its first step has been made."""
    def _apply(self, sock, who, st):
        got = super()._apply(sock, who, st)
        agent = self.hub.member(AGENT)
        self.hub.set_status(self.hub.member(agent["sponsor"]), AGENT, "disabled", "test")
        return got


@pytest.mark.integration   # a real Collabora
def test_a_switched_off_agent_stops_and_its_cell_and_comment_are_taken_back(stage_book):
    hub, w, host, ref, row = stage_book
    person = view(w, hub, ref)                                               # a person's session is open
    try:
        res = Switch(w).edit(row["id"], sets({"cell": "B2", "value": "99", "sheet": "Budget"}, {"cell": "B3", "value": "31", "sheet": "Budget"}))
        assert "switched off" in res["stopped"] and not res["saved"] and [s["applied"] for s in res["steps"]] == [True]
        assert len(versions(hub, ref)) == 1 and not events(hub, "coedit.saved")
        assert [e["data"]["kind"] for e in events(hub, "coedit.stopped")] == ["switched off"]
        assert shown(person, "Budget", "B2") == "12"                          # the person's session holds the cell as it was
        assert not has_comment(person, "Budget", "B2")                        # and the comment is gone from it
    finally:
        person.leave()


@pytest.mark.integration   # a real Collabora
def test_a_person_with_the_workbook_open_is_told_of_the_agents_comment(stage_book):
    hub, w, host, ref, row = stage_book
    person = view(w, hub, ref)
    try:
        res = ce.Coedit(w).edit(row["id"], sets({"cell": "B3", "value": "31", "sheet": "Budget", "why": "New quote."}))
        assert res["saved"]
        told = person.wait(lambda m: ce._added_cell_comment(m, "Was \u201c30\u201d, now \u201c31\u201d. New quote.", 0, "B3"), 20,
                           "the agent's comment", required=False)
        assert told and hub.member(AGENT)["name"] in told
    finally:
        person.leave()


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("n", [1, 2])
def test_the_edit_that_runs_out_of_time_stops_the_same_way(stage_book, n):
    """The time runs out after the first step; with a second step it is found at the next reply, with one it is found before the save."""
    hub, w, host, ref, row = stage_book
    class Slow(ce.Coedit):
        def _apply(self, sock, who, st):
            got = super()._apply(sock, who, st)
            sock.deadline = time.monotonic()
            return got
    more = [{"cell": "B3", "value": "31", "sheet": "Budget"}][:n - 1]
    res = Slow(w).edit(row["id"], sets({"cell": "B2", "value": "99", "sheet": "Budget"}, *more))
    assert "time" in res["stopped"] and not res["saved"] and len(versions(hub, ref)) == 1
    assert [e["data"]["kind"] for e in events(hub, "coedit.stopped")] == ["time"]
    assert len(events(hub, "coedit.step")) == 1          # a reply that never came is the end of the edit, not a step not applied


# ------------------------------------------------------------------------------------------------ who may, and the mention
@pytest.mark.integration   # a real Collabora
def test_a_workbook_is_offered_for_an_edit_like_a_document_and_another_kind_of_file_is_not(stage_book):
    hub, w, host, ref, row = stage_book
    assert ce.Coedit(w).offer(row["id"]) == ""
    att = hub.add_file(M(hub, PERSON), "Document", b"not really a deck", "Deck.pptx",
                       "application/vnd.openxmlformats-officedocument.presentationml.presentation")
    deck = f"Document/{make_doc(hub, M(hub, PERSON), {'title': 'Deck', 'number': 'SOP-023', 'status': 'draft', 'file': att})['id']}"
    assert "not a text document or a workbook" in ce.Coedit(w).offer(asked(hub, deck)["id"])


@pytest.mark.integration   # a real Collabora
def test_a_mention_on_a_workbook_is_answered_with_set_steps_through_edit_file(stage_book):
    hub, w, host, ref, row = stage_book
    hub.editor = w
    hub.db.mentions.set(row["id"], {"file": "Budget.xlsx", "field": "file"})
    seen = []
    run(hub, [plan({"op": "set", "cell": "B2", "value": "99", "sheet": "Budget", "why": "The quote came in higher."})], seen)
    assert seen[0]["tools"] == ["mention_search", "mention_read", "edit_file"]
    assert cells(hub, ref)[("Budget", "B2")] == "99" and versions(hub, ref)[-1]["actor"] == AGENT
    [said] = thread_of(hub, row)
    assert said.startswith("I made 1 of 1 step as changes, each with a comment on its cell, and saved them as version 2")
    assert "Step 1, set B2 of \u201cBudget\u201d to \u201c99\u201d: applied." in said
    from nova.sources import EDIT_SCHEMA
    item = EDIT_SCHEMA["properties"]["steps"]["items"]
    assert "set" in item["properties"]["op"]["enum"] and {"cell", "value", "sheet", "why"} <= set(item["properties"])
    del hub.editor
