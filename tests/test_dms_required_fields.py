"""Every field required (dms 27): a document package that says so (``every_field_required``) is not sent for review, approved or
released while a fill-in field of a Word document or a workbook in it is empty, still shows the template's guidance, or holds
``{REQUIRES INPUT}``; the refusal names each document by its key and title and each field by its title. Values known when the
package is made fill their fields then; ``dms.fill-package`` fills the rest and, with ``mark``, writes ``{REQUIRES INPUT}`` in
red into what is left. Every file is a few invented bytes built in code."""
import re

import pytest

from conftest import M, item_for, snapshot_onto
from dmstree import build_dms, decide, doc, read, ref, release, space, status, template
from nova.hub import Invalid
from test_dms_templates import document_xml, docx, dotx, para, sdt
from test_dms_xlsx_fill import S1, book, cell, part
from test_module_workflows import open_run
from test_web import call, server, token  # noqa: F401 - server is a fixture

MARK = "{REQUIRES INPUT}"
NAMES = [("fill_client", "Inputs!$B$2"), ("fill_rate", "Inputs!$B$3"), ("fill_start", "Inputs!$B$4")]


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def dlib(h):
    return next(m for m in h.pack.modules if m.id == "dms").module.lib


def bid_template(h) -> str:
    """A released template "Bid pack": a Word template with three fields (Client, Theme, Lead), a workbook template with three
    (Client, Rate, Start) and a page of words with none."""
    t = template(h, "sam", "Bid pack", space(h, "Templates"))
    doc(h, "sam", "Cover letter", t, ("Cover.dotx", dotx(para("Client: ", sdt(1, "client", "Client")), para("Theme: ", sdt(2, "theme", "Theme")),
                                                       para("Lead: ", sdt(3, "lead", "Lead")))))
    doc(h, "sam", "Costs", t, ("Costs.xltx", book(NAMES, template=True)))
    doc(h, "sam", "Notes", t)
    release(h, ref(t))
    return ref(t)


def made(h, required: bool = True, values=None) -> str:
    """The package "Acme bid (invented)" made from the bid template in the space Work, held by Sam: its ref."""
    tpl = bid_template(h)
    where = ref(space(h, "Work"))
    run = {"id": "run-made", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": tpl, "started_by": "sam"}
    params = {"template": tpl, "where": where, "keeper": "sam", "title": "Acme bid (invented)",
              **({"every_field_required": True} if required else {}), **({"values": values} if values else {})}
    out = dlib(h).folders.act_use_template(h.engine, run, None, params, h.engine.automation_actor(run))
    return out["package"]


def docs_of(h, pkg: str) -> dict:
    """The package's documents by title: ``{title: (ref, record)}``."""
    return {d["title"]: (r, d) for r, d in dlib(h).package_fields.package_documents(h, pkg)}


def file_of(h, r: str) -> bytes:
    return h.db.get_file(read(h, r)["file"]["blob"])[0]


def word_field(xml: str, tag: str) -> str:
    """The content control tagged ``tag``, as XML."""
    m = re.search(rf'<w:sdt>(?:(?!</w:sdt>).)*?<w:tag w:val="{tag}"/>.*?</w:sdt>', xml, re.S)
    return m.group(0) if m else ""


def red_cell(data: bytes, ref_: str) -> bool:
    """Whether the cell's font is red."""
    s = re.search(r' s="(\d+)"', cell(data, S1, ref_))
    styles = part(data, "xl/styles.xml")
    xfs = re.findall(r"<xf [^>]*?/?>", styles[styles.find("<cellXfs"):])
    font = int(re.search(r'fontId="(\d+)"', xfs[int(s.group(1)) if s else 0]).group(1))
    fonts = re.findall(r"<font>.*?</font>|<font/>", styles[styles.find("<fonts"):styles.find("</fonts>")], re.S)
    return "FF0000" in fonts[font].upper()


def send(h, pkg: str, who: str = "sam"):
    return h.update_record(M(h, who), pkg, {"status": "review"})


def refusal(h, pkg: str, who: str = "sam") -> str:
    with pytest.raises(Invalid) as e:
        send(h, pkg, who)
    return " ".join([str(e.value), *getattr(e.value, "problems", [])])


def fill(h, pkg: str, values: dict, mark: bool = False, who: str = "sam"):
    run = {"id": "run-fill", "workflow_id": "an-edge", "record": pkg, "started_by": who}
    return h.pack.actions["dms.fill-package"](h.engine, run, None, {"package": pkg, "values": values, "mark": mark,
                                                                    "said": "Filled by a model"}, M(h, who))


def test_values_known_when_a_package_is_made_fill_those_fields_of_its_word_document_and_workbook(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)", "nobody": "no such field"})
    assert read(h, pkg)["every_field_required"] is True
    got = docs_of(h, pkg)
    cover, costs = got["Cover letter"][0], got["Costs"][0]
    xml = document_xml(file_of(h, cover))
    assert "Acme (invented)" in word_field(xml, "client") and "showingPlcHdr" not in word_field(xml, "client")
    assert "showingPlcHdr" in word_field(xml, "theme")                                   # the rest keep the template's guidance
    assert "Acme (invented)" in part(file_of(h, costs), "xl/sharedStrings.xml") + cell(file_of(h, costs), S1, "B2")
    fields = {f["key"]: f["state"] for f in dlib(h).package_fields.document_fields(h, read(h, costs))}
    assert fields == {"client": "filled", "rate": "empty", "start": "empty"}
    said = [e for e in h.db.events.find({"subject": cover}) if "Filled from what was known" in str(e.get("data"))]
    assert said, "the document's history says which fields were filled when it was made"


def test_a_package_whose_every_field_is_required_is_refused_naming_each_document_and_field_then_goes_once_all_are_filled(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)"})
    got = docs_of(h, pkg)
    cover, costs = got["Cover letter"][0], got["Costs"][0]
    words = refusal(h, pkg)
    assert "Every field of every document in" in words and words.split(" Write them")[0].count(":") == 1      # one sentence and a list, no nested leads
    assert f"Theme (still shows the template's guidance) and Lead (still shows" in words and f" in {h.key_of(cover)} Cover letter" in words
    assert f"Rate (empty) and Start (empty) in {h.key_of(costs)} Costs" in words and "Client" not in words and "Notes" not in words
    assert status(h, pkg) == "drafting"
    # a model fills what it can; every field left is marked {REQUIRES INPUT} in red, Word and Excel alike
    out = fill(h, pkg, {"theme": "Moving the depot", "rate": "not a number"}, mark=True)
    assert out["filled"] == 1 and out["marked"] == 3
    xml = document_xml(file_of(h, cover))
    assert "Moving the depot" in word_field(xml, "theme") and "FF0000" not in word_field(xml, "theme")
    lead = word_field(xml, "lead")
    assert MARK in lead and '<w:color w:val="FF0000"/>' in lead and "showingPlcHdr" not in lead
    data = file_of(h, costs)
    for c in ("B3", "B4"):
        assert MARK in cell(data, S1, c) or MARK in part(data, "xl/sharedStrings.xml")
        assert red_cell(data, c), c
    assert not red_cell(data, "B2")
    words = refusal(h, pkg)
    assert f"Lead (marked {MARK})" in words and f"Rate (marked {MARK})" in words and "Theme" not in words
    # a person writes the rest: the marks and their red go, and the package is sent for review
    fill(h, pkg, {"lead": "Sam", "rate": 120, "start": "2027-01-04"})
    lead = word_field(document_xml(file_of(h, cover)), "lead")
    assert "Sam" in lead and MARK not in lead and "FF0000" not in lead
    data = file_of(h, costs)
    assert not red_cell(data, "B3") and not red_cell(data, "B4") and MARK not in cell(data, S1, "B3")
    send(h, pkg)
    assert status(h, pkg) == "review"
    decide(h, pkg, "approve", workflow="dms-package")
    assert status(h, pkg) == "released"


def test_a_package_that_does_not_say_so_goes_with_fields_unfilled_and_its_approval_is_refused_before_it_is_signed(dms):
    h = dms
    pkg = made(h, required=False)
    assert not read(h, pkg).get("every_field_required")
    send(h, pkg)                                               # dms 22's warning only: it is not stopped
    assert status(h, pkg) == "review"
    rec = read(h, pkg)
    h.records.update("DocumentPackage", rec["id"], {**rec, "every_field_required": True})   # said once it was in review
    run = open_run(h, "dms-package", pkg)
    i = item_for(h, run, "approve")
    h.engine.claim(M(h, "amara"), i)
    wf, _ = h.workflow("dms-package")
    (warned,) = h.engine.warnings(M(h, "amara"), h.engine.run(run["id"]), wf.step("approve"))   # said in its dialog first
    assert warned.startswith(f"Approving it is refused. Every field of every document in {h.key_of(pkg)} must be filled")
    with pytest.raises(Invalid) as e:   # refused at the call, before anything is signed: no decision, no failed step
        h.engine.decide(M(h, "amara"), i, "approve", "ok")
    assert str(e.value).startswith(f"Every field of every document in {h.key_of(pkg)} must be filled")
    assert status(h, pkg) == "review" and h.db.items.get(i)["status"] == "claimed"
    assert not h.db.events.count({"run_id": run["id"], "action": {"$in": ["gate.decided", "step.failed"]}})
    h.engine.decide(M(h, "amara"), i, "return", "Fill in every field")   # back to its keeper, who fills them and sends it again
    assert status(h, pkg) == "drafting"
    fill(h, pkg, {"client": "Acme (invented)", "theme": "Moving the depot", "lead": "Sam", "rate": 120, "start": "2027-01-04"})
    send(h, pkg)
    run = open_run(h, "dms-package", pkg)
    assert h.engine.warnings(M(h, "amara"), h.engine.run(run["id"]), wf.step("approve")) == []
    decide(h, pkg, "approve", workflow="dms-package")
    assert status(h, pkg) == "released"
    rt = h.record_type("DocumentPackage")
    for old, new in (("drafting", "review"), ("review", "approved"), ("approved", "released")):   # each move on is checked
        assert "dms.package-filled" in [c.get("code") for c in rt.transition(old, new).get("check") or []], (old, new)


def test_the_fields_still_to_fill_are_listed_by_document_and_a_filled_field_is_never_written_over(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)"})
    run = {"id": "run-list", "workflow_id": "an-edge", "record": pkg, "started_by": "sam"}
    out = h.pack.actions["dms.package-fields"](h.engine, run, None, {}, M(h, "sam"))
    assert {d["title"]: [f["key"] for f in d["fields"]] for d in out["documents"]} == {"Cover letter": ["theme", "lead"],
                                                                                       "Costs": ["rate", "start"]}
    fill(h, pkg, {"client": "Someone else", "theme": "Kept"})
    xml = document_xml(file_of(h, docs_of(h, pkg)["Cover letter"][0]))
    assert "Acme (invented)" in word_field(xml, "client") and "Someone else" not in xml


def test_words_written_over_the_red_mark_through_the_fill_in_lose_the_red_and_the_field_counts_as_filled(dms):
    """Collabora's fill-in (Fill in its fields) keeps the look of the words it replaces: the fill takes the mark's red off what was
    written over it, so a person's words are never left red."""
    wc = dlib(dms).word_controls
    xml, filled, marked = wc.write_fields(para("Lead: ", sdt(1, "lead", "Lead")), {}, mark=True)
    assert (filled, marked) == ([], ["lead"]) and '<w:color w:val="FF0000"/>' in word_field(xml, "lead")
    typed = xml.replace(MARK, "Sam")                              # the words written in its place, in the mark's look
    (c,) = [c for c in wc.scan(typed) if c.tag == "lead"]
    assert wc.state(c) == "filled" and "FF0000" in word_field(typed, "lead")
    after = wc.unmark(typed, ["lead"])
    assert "Sam" in word_field(after, "lead") and "FF0000" not in word_field(after, "lead")
    assert wc.unmark(xml, ["lead"]) == xml                        # a field still holding the mark keeps its red


def test_a_file_attached_to_a_document_made_by_hand_is_read_for_its_own_fields_so_fill_in_is_offered_and_the_approval_warns(dms, monkeypatch):
    """S6: a document nobody made from a template has no ``to_fill`` flag; a Word file with an empty field attached to it is read
    for what it holds, as the package checklist reads it, so the page does not say there is nothing to fill."""
    h = dms
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")   # set up: the guard asks, it never calls
    d = ref(doc(h, "sam", "Brief", space(h, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    assert not read(h, d).get("to_fill")
    mod = next(m for m in h.pack.modules if m.id == "dms").module
    assert mod.lib.package_fields.has_unfilled(h, read(h, d))
    asked = {"run": {"record": d}, "by": {"id": "sam"}}
    assert mod.lib.templates.fill_start_guard({}, asked, hub=h) == []               # Fill in its fields is offered
    (line, *_) = mod.provide_still_to_fill(h.engine, {"record": d}, None, M(h, "amara"))
    assert "still has fields to fill" in line                                         # and the approval warns of it
    plain = ref(doc(h, "sam", "Notes", space(h, "Work"), ("Notes.docx", docx(para("Only words, no fields.")))))
    assert "no fields still to fill" in mod.lib.templates.fill_start_guard({}, {**asked, "run": {"record": plain}}, hub=h)[0]


def test_a_drafts_page_offers_fill_in_its_fields_and_names_the_fields_when_the_file_attached_has_an_empty_one(dms, server, monkeypatch):
    """S6: ``to_fill`` is set only for a copy made from a template; the page read the file for the warning but its button
    waited on the flag, so after an attach the person was told to use a button that was not there. The page offers it
    (``trigger.offer_by_guard``) whenever the draft's own file has a field left, and a card names the field."""
    h = dms
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")   # set up: the guard asks, it never calls
    one = ref(doc(h, "sam", "Brief", space(h, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    none = ref(doc(h, "sam", "Notes", space(h, "Work"), ("Notes.docx", docx(para("Only words, no fields.")))))
    assert not read(h, one).get("to_fill")
    tok = token(h, "sam")
    code, page = call(server, "GET", f"/records/{one}", tok)
    assert code == 200 and 'name="_workflow" value="dms-document-fill"' in page and f'name="_record" value="{one}"' in page
    assert "Fields still to fill" in page and "Client (still shows the template" in page
    code, page = call(server, "GET", f"/records/{none}", tok)
    assert code == 200 and 'name="_workflow" value="dms-document-fill"' not in page and "Fields still to fill" not in page


def test_the_fill_in_dialog_says_what_each_unfilled_field_is(dms):
    """Walk 3: the Fill in its fields dialog said an empty field "still shows the template's guidance", which is not what an
    empty field is. Its words (the workflow's summary, which the start dialog shows) name each case as it is: empty, still
    holding the template's guidance, or marked. Undo: put the old summary back in dms-document-fill.json."""
    summary = dms.workflow("dms-document-fill")[0].summary
    assert "may be empty, still hold the template's guidance, or be marked " + MARK in summary
    assert "still shows the template's guidance" not in summary
    assert "starts this on it" in summary   # the rest of what it says is kept


def test_a_long_list_of_fields_still_to_fill_ends_with_how_many_more_and_is_never_cut_mid_word(dms):
    h = dms
    pkg = made(h)
    left = dlib(h).package_fields.still_to_fill(h, pkg)
    n = sum(len(f) for _, _, f in left)
    assert n >= 4
    words = dlib(h).package_fields.refusal(h, pkg, left, listed=2)
    assert f"and {n - 2} more fields" in words and f"{n} fields in" in words and "…" not in words and words.count(":") == 1
    assert dlib(h).package_fields.refusal(h, pkg, left, listed=n - 1).count(" and 1 more field. ") == 1


def test_the_warning_for_sending_a_package_lists_what_is_left_and_says_nothing_when_nothing_is(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)"})
    left = h.pack.providers["dms-package-left"](h.engine, {"record": pkg}, None, M(h, "sam"))
    assert left[0].startswith(f"The package {h.key_of(pkg)} has ") and "left to fill in 2 documents" in left[0]
    assert any("Costs: Rate, Start" in line for line in left[1:])
    fill(h, pkg, {"theme": "Moving the depot", "lead": "Sam", "rate": 120, "start": "2027-01-04"})
    assert h.pack.providers["dms-package-left"](h.engine, {"record": pkg}, None, M(h, "sam")) == []
    plain = made(h, required=False)
    assert h.pack.providers["dms-package-left"](h.engine, {"record": plain}, None, M(h, "sam")) == []
