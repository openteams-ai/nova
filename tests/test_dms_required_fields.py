"""Every field required (dms 27): a document package that says so (``every_field_required``) is not sent for review, approved or
released while a fill-in field of a Word document or a workbook in it is empty, still shows the template's guidance, or holds
``{REQUIRES INPUT}``; the refusal names each document by its key and title and each field by its title. Values known when the
package is made fill their fields then; ``dms.fill-package`` fills the rest and, with ``mark``, writes ``{REQUIRES INPUT}`` in
red into what is left. Every file is a few invented bytes built in code."""
import io
import re
import zipfile

import pytest

from conftest import M, item_for, tree_org
from dmstree import decide, doc, read, ref, release, release_contents, space, status, take_off_gate, template, cards
from nova.hub import Invalid
from test_dms_templates import document_xml, docx, dotx, fake, para, sdt  # noqa: F401 - fake: a Collabora that reads and fills
from test_dms_xlsx_fill import S1, book, cell, part
from test_module_workflows import open_run
from test_web import call, server, token  # noqa: F401 - server is a fixture

MARK = "{REQUIRES INPUT}"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DEF_HEAD = ["Tag", "Title", "What goes in it", "Example", "Kind", "Limit", "Choices", "Required", "Answered by", "Source"]
NAMES = [("fill_client", "Inputs!$B$2"), ("fill_rate", "Inputs!$B$3"), ("fill_start", "Inputs!$B$4")]


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def dlib(h):
    return next(m for m in h.pack.modules if m.id == "dms").module.lib


def bid_template(h, definitions=None, workbooks=("Costs",)) -> str:
    """A released template "Bid pack": a Word template with three fields (Client, Theme, Lead), a workbook template with three
    (Client, Rate, Start) and a page of words with none. ``definitions``: rows of a definitions workbook (under
    :data:`DEF_HEAD`) kept on the template before it is released. ``workbooks``: the titles of its workbook templates, all alike."""
    t = template(h, "sam", "Bid pack", space(h, "Templates"))
    if definitions:
        sam = M(h, "sam")
        book_ = dlib(h).xlsx_write.workbook([{"header": c} for c in DEF_HEAD], definitions)
        h.update_record(sam, ref(t), {"field_definitions": h.add_file(sam, "Template", book_, "definitions.xlsx", XLSX_TYPE)})
    doc(h, "sam", "Cover letter", t, ("Cover.dotx", dotx(para("Client: ", sdt(1, "client", "Client")), para("Theme: ", sdt(2, "theme", "Theme")),
                                                       para("Lead: ", sdt(3, "lead", "Lead")))))
    for title in workbooks:
        doc(h, "sam", title, t, (f"{title}.xltx", book(NAMES, template=True)))
    doc(h, "sam", "Notes", t)
    release(h, ref(t))
    return ref(t)


def made(h, required: bool = True, values=None, definitions=None, workbooks=("Costs",)) -> str:
    """The package "Acme bid (invented)" made from the bid template in the space Work, held by Sam: its ref. ``definitions`` and
    ``workbooks``: as :func:`bid_template` has them."""
    tpl = bid_template(h, definitions, workbooks)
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
    for c in ("B3", "B4"):   # a number and a date: left empty so the total still works, the mark in the note, red while empty
        assert "</c>" not in cell(data, S1, c) and f"<formula>LEN({c})=0</formula>" in part(data, S1), c
        assert f'<comment ref="{c}"' in part(data, "xl/comments1.xml") and part(data, "xl/comments1.xml").count(MARK) == 2
    assert not red_cell(data, "B2")
    words = refusal(h, pkg)
    assert f"Lead (marked {MARK})" in words and f"Rate (marked {MARK})" in words and "Theme" not in words
    # a person writes the rest: the marks and their red go, and the package is sent for review
    fill(h, pkg, {"lead": "Sam", "rate": 120, "start": "2027-01-04"})
    lead = word_field(document_xml(file_of(h, cover)), "lead")
    assert "Sam" in lead and MARK not in lead and "FF0000" not in lead
    data = file_of(h, costs)
    assert not red_cell(data, "B3") and not red_cell(data, "B4") and MARK not in cell(data, S1, "B3") + part(data, "xl/comments1.xml")
    release_contents(h, pkg)
    send(h, pkg)
    assert status(h, pkg) == "review"
    decide(h, pkg, "approve", workflow="dms-package")
    assert status(h, pkg) == "released"


def test_a_package_that_does_not_say_so_goes_with_fields_unfilled_and_its_approval_is_refused_before_it_is_signed(dms):
    h = dms
    take_off_gate(h, "dms-package")   # its documents are released with it: nothing but the fields holds the approval back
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
    for e in h.workflow("dms-package")[0].shape["edges"]:   # each way on asks it
        if e["id"] in ("send", "approve", "release"):
            assert "dms-package-filled" in [x["gate"] for x in e["gates"]], e["id"]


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
    """S6: a Word file with an empty field attached to a document nobody made from a template is read
    for what it holds, as the package checklist reads it, so the page does not say there is nothing to fill."""
    h = dms
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")   # set up: the guard asks, it never calls
    d = ref(doc(h, "sam", "Brief", space(h, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    mod = next(m for m in h.pack.modules if m.id == "dms").module
    assert mod.lib.package_fields.has_unfilled(h, read(h, d))
    asked = {"run": {"record": d}, "by": {"id": "sam"}}
    assert mod.lib.templates.fill_start_guard({}, asked, hub=h) == []               # Fill in its fields is offered
    (line, *_) = mod.provide_still_to_fill(h.engine, {"record": d}, None, M(h, "amara"))
    assert "still has fields to fill" in line                                         # and the approval warns of it
    plain = ref(doc(h, "sam", "Notes", space(h, "Work"), ("Notes.docx", docx(para("Only words, no fields.")))))
    assert "no fields still to fill" in mod.lib.templates.fill_start_guard({}, {**asked, "run": {"record": plain}}, hub=h)[0]


def test_a_drafts_page_offers_fill_in_its_fields_and_names_the_fields_when_the_file_attached_has_an_empty_one(dms, server, monkeypatch):
    """S6: the page once read the file for the warning but its button waited on a flag set only for a copy made from a
    template, so after an attach the person was told to use a button that was not there. The page offers it
    (``trigger.offer_by_guard``) whenever the draft's own file has a field left, and a card names the field."""
    h = dms
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:1")   # set up: the guard asks, it never calls
    one = ref(doc(h, "sam", "Brief", space(h, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    none = ref(doc(h, "sam", "Notes", space(h, "Work"), ("Notes.docx", docx(para("Only words, no fields.")))))
    tok = token(h, "sam")
    code, page = call(server, "GET", f"/records/{one}", tok)
    assert code == 200 and 'name="_workflow" value="dms-document-fill"' in page and f'name="_record" value="{one}"' in page
    assert "Fields still to fill" in page and "data-later hidden" in page   # the card is there once it has something to say
    code, card = call(server, "GET", f"/listed/screen/dms-document-beside/dms.fields-to-fill?of={one}&part=first", tok)
    assert code == 200 and "Client (still shows the template" in card and "Fill them in with Fill in its fields" in card
    # one that is no longer where its workflow starts has no card, whatever its file holds (the state is written as Nova would move it)
    h.db.records.update({"_id": one}, {"$set": {"data.status": "review"}})
    code, card = call(server, "GET", f"/listed/screen/dms-document-beside/dms.fields-to-fill?of={one}&part=first", tok)
    assert code == 404
    code, page = call(server, "GET", f"/records/{one}", tok)
    assert code == 200 and "dms.fields-to-fill" not in page
    code, page = call(server, "GET", f"/records/{none}", tok)
    assert code == 200 and 'name="_workflow" value="dms-document-fill"' not in page
    code, card = call(server, "GET", f"/listed/screen/dms-document-beside/dms.fields-to-fill?of={none}&part=first", tok)
    assert code == 200 and "data-hide" in card and "Client" not in card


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
    words = dlib(h).package_fields.refusal(h, pkg, left, listed=2, member=M(h, "sam"))
    assert f"and {n - 2} more fields" in words and f"{n} fields in" in words and "…" not in words and words.count(":") == 1
    assert dlib(h).package_fields.refusal(h, pkg, left, listed=n - 1, member=M(h, "sam")).count(" and 1 more field. ") == 1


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


# ======================================================================================== whom the words are for
def closed_to_sam(h, monkeypatch, *refs: str) -> None:
    """From now on Sam may not open these records; Sam reads and writes all others of their types as before."""
    kept = type(h).kept_from
    monkeypatch.setattr(type(h), "kept_from", lambda self, member, r, *a, **k:
                        (r in refs and (member or {}).get("id") == "sam") or kept(self, member, r, *a, **k))


def words_about(h, pkg: str, who: str = "sam") -> dict[str, str]:
    """All that the member is told of what holds the package back: the refusal, the warning of who sends it on, and the
    warning of who approves it."""
    m = M(h, who)
    return {"refused": " ".join(str(x) for x in dlib(h).package_fields.check_package_filled({**read(h, pkg), "resourceType": "DocumentPackage"}, h, member=m)),
            **{p: "\n".join(h.pack.providers[p](h.engine, {"record": pkg}, None, m)) for p in ("dms-package-left", "dms-still-to-fill")}}


def a_held_package(h, monkeypatch, required: bool) -> tuple[str, str, str, str]:
    """A package with fields to fill in its Cover letter and its Costs, and a Safety form left blank: ``(package, cover letter, costs,
    form)``. One that requires every field has a limit too, that every Word document is over."""
    pkg = made(h, required=required)
    got = docs_of(h, pkg)
    form = ref(doc(h, "sam", "Safety form", pkg, ("Safety.docx", docx(para("Theme: ", sdt(1, "theme", "Theme"))))))
    h.records.update("Document", form.split("/")[1], {**read(h, form), "left_blank": "(intentionally left blank)", "blank_because": "No lab work",
                                                      "blank_by": "member:sam"})
    if required:
        h.records.update("DocumentPackage", pkg.split("/")[1], {**read(h, pkg), "limits": {"format": {"font": "Garamond"}}})
        monkeypatch.setattr(dlib(h).package_fields, "_format_of", lambda data, fmt, name: [f"{name} is set in the wrong font"])
    return pkg, got["Cover letter"][0], got["Costs"][0], form


NOT_HERE = "documents it holds that are not named here, as they may not be open to you"


def test_what_holds_a_package_back_names_no_document_the_reader_may_not_open_and_says_there_is_one(dms, monkeypatch):
    """What is unfilled, over a limit or left blank in a document kept from them is said without its key, its title, its fields or its
    reason; whoever may open it reads all of it, in the same place."""
    h = dms
    pkg, cover, costs, form = a_held_package(h, monkeypatch, required=True)
    of_cover = (h.key_of(cover), "Cover letter", "Client", "wrong font")
    of_costs, of_form = (h.key_of(costs), "Costs", "Rate", "Start"), (h.key_of(form), "Safety form", "No lab work")
    now = words_about(h, pkg)
    said = " ".join(now.values())
    assert not [w for w in (*of_cover, *of_costs, *of_form) if w not in said] and NOT_HERE not in said
    assert "in 2 documents are not filled in" in now["refused"] and "in 2 documents: " in now["dms-package-left"]

    closed_to_sam(h, monkeypatch, costs, form)
    now = words_about(h, pkg)
    said = " ".join(now.values())
    assert not [w for w in (*of_costs, *of_form) if w in said] and not [w for w in (*of_cover, h.key_of(pkg)) if w not in said], said
    assert "in 1 document are not filled in" in now["refused"] and f"Others are not either, in {NOT_HERE}." in now["refused"]
    assert f"Some are left to fill in {NOT_HERE}." in now["dms-package-left"] and "in 1 document: " in now["dms-package-left"]
    for provider in ("dms-package-left", "dms-still-to-fill"):
        assert f"Some are intentionally left blank and not part of what is sent among {NOT_HERE}." in now[provider]
    theirs = " ".join(words_about(h, pkg, "amara").values())           # who may open them all is told as before
    assert not [w for w in (*of_cover, *of_costs, *of_form) if w not in theirs] and NOT_HERE not in theirs

    closed_to_sam(h, monkeypatch, costs, form, cover, pkg)             # nothing it may name, the package included
    now = words_about(h, pkg)
    said = " ".join(now.values())
    assert not [w for w in (*of_cover, *of_costs, *of_form, h.key_of(pkg), "Acme bid") if w in said], said
    assert now["refused"].startswith(f"Every field of every document in this package must be filled before it goes on, and some are not, in {NOT_HERE}.")
    assert f"This package is over its limits and does not go on: 1 thing to put right. Something is over a limit in {NOT_HERE}." in now["refused"]
    assert "This package has fields left to fill: it is not sent on while any is." in now["dms-package-left"]


def test_the_warning_of_who_approves_a_package_names_only_the_documents_they_may_open(dms, monkeypatch):
    h = dms
    pkg, cover, costs, form = a_held_package(h, monkeypatch, required=False)
    said = words_about(h, pkg)["dms-still-to-fill"]
    assert said.startswith(f"2 of the 3 documents in {h.key_of(pkg)} still have fields to fill") and f"{h.key_of(costs)} Costs" in said
    closed_to_sam(h, monkeypatch, costs, form)
    said = words_about(h, pkg)["dms-still-to-fill"]
    assert said.startswith(f"1 of the 2 documents in {h.key_of(pkg)} still has fields to fill") and f"{h.key_of(cover)} Cover letter" in said
    assert f"Some still have fields to fill among {NOT_HERE}." in said
    assert not [w for w in (h.key_of(costs), "Costs", h.key_of(form), "Safety form", "No lab work") if w in said]
    assert f'href="/records/{form}"' in cards(h, "amara", pkg)   # (what the card leaves out for a limit: test_limits_packages)
    closed_to_sam(h, monkeypatch, costs, form, cover)
    said = words_about(h, pkg)["dms-still-to-fill"]
    assert said.startswith(f"Some still have fields to fill among {NOT_HERE}.") and h.key_of(cover) not in said
    alone = h.pack.providers["dms-still-to-fill"](h.engine, {"record": cover}, None, M(h, "sam"))[0]
    assert alone.startswith("This document still has fields to fill")


def test_a_move_that_is_refused_says_it_to_who_makes_it_and_names_nothing_to_nobody_in_particular(dms, monkeypatch):
    h = dms
    pkg = made(h)
    got = docs_of(h, pkg)
    costs, cover = (h.key_of(got[t][0]) for t in ("Costs", "Cover letter"))
    assert costs in refusal(h, pkg) and cover in refusal(h, pkg)
    closed_to_sam(h, monkeypatch, got["Costs"][0])
    said = refusal(h, pkg)
    assert cover in said and costs not in said and "Rate" not in said and "Others are not either" in said
    nobody = " ".join(str(x) for x in dlib(h).package_fields.check_package_filled({**read(h, pkg), "resourceType": "DocumentPackage"}, h))
    assert "this package must be filled" in nobody and not [w for w in (costs, cover, h.key_of(pkg)) if w in nobody]


# ======================================================================================== the documents each field came from
AGENT = "Harbour Agent (invented)"


def filled_by_a_member(h, pkg: str, sources: dict, values: dict | None = None):
    """The package's cover letter filled as a member would (a dict of sources by tag, the member's own name): (ref, record now)."""
    ref_, record = docs_of(h, pkg)["Cover letter"]
    run = {"id": "run-by-field", "workflow_id": "an-edge", "record": pkg, "started_by": "sam"}
    got = dlib(h).package_fields.fill_document(h, M(h, "sam"), ref_, record,
                                               values or {"client": "Acme (invented)", "theme": "Moving the depot"},
                                               run_id=run["id"], source=sources, by=AGENT)
    assert got is not None
    return ref_, read(h, ref_)


def edit_file(h, ref_: str, old: bytes, new: bytes) -> None:
    """A person edits the document's file themselves (as a save from the office editor does): a new version, no write of Nova's."""
    data = file_of(h, ref_)
    with zipfile.ZipFile(io.BytesIO(data)) as zin, io.BytesIO() as out:
        with zipfile.ZipFile(out, "w") as zout:
            for n in zin.namelist():
                body = zin.read(n)
                zout.writestr(n, body.replace(old, new) if n == "word/document.xml" else body)
        edited = out.getvalue()
    assert edited != data
    sam = M(h, "sam")
    h.update_record(sam, ref_, {"file": h.add_file(sam, "Document", edited, "Cover.docx",
                                                   "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})


def sources(h, ref_: str) -> dict:
    """Where the words Nova filled and nobody has changed came from, by key."""
    return dlib(h).package_fields.still_filled(h, ref_, read(h, ref_))


def form_of(h, ref_: str) -> dict:
    """What the fill-in form says of each field of the draft, by label (``dms.document-fields``, the action behind it)."""
    run = {"id": "run-form", "workflow_id": "an-edge", "record": ref_, "started_by": "sam"}
    got = dlib(h).templates.act_document_fields(h.engine, run, None, {"document": ref_}, M(h, "sam"))
    return {f["label"]: f for f in got["form"] if not f.get("hidden")}


def test_two_sources_are_shown_on_the_fill_in_form_and_in_the_documents_history_and_a_field_with_none_says_so(dms, fake):
    """A member's fill names the documents each field was written from: the form says "Filled by <who> from DOC-12 and DOC-31", the
    history says so too, and a field with no document named says "Written by <who>, no document named". Undo: leave the
    source out of the line fill_document keeps (or out of the form's help) and this fails."""
    fake()
    h = dms
    pkg = made(h)
    ref_, rec = filled_by_a_member(h, pkg, {"client": ["DOC-12", "DOC-31"], "theme": []})
    form = form_of(h, ref_)
    assert form["Client"]["help"].startswith(f"Filled by {AGENT} from DOC-12 and DOC-31: change it here if it is not right.")
    assert form["Theme"]["help"].startswith(f"Written by {AGENT}, no document named: change it here if it is not right.")
    assert form["Client"]["default"] == "Acme (invented)" and form["Theme"]["default"] == "Moving the depot"
    assert "Filled" not in form["Lead"]["help"] and "Written" not in form["Lead"]["help"]          # a field nobody filled says neither
    said = " ".join(str(e.get("data")) for e in h.db.events.find({"subject": ref_}))
    assert f"Filled by {AGENT} from DOC-12 and DOC-31: Client." in said
    assert f"Written by {AGENT}, no document named: Theme." in said
    assert sources(h, ref_) == {"client": {"from": "DOC-12 and DOC-31", "by": AGENT}, "theme": {"from": "", "by": AGENT}}
    assert "prefilled" not in rec and "to_fill" not in rec


def test_fields_written_from_the_same_documents_are_said_together_and_three_documents_read_as_a_list(dms):
    h = dms
    pkg = made(h)
    ref_, _ = filled_by_a_member(h, pkg, {"client": ["DOC-1", "DOC-2", "DOC-3", "DOC-1"], "theme": ["DOC-1", "DOC-2", "DOC-3"]})
    said = " ".join(str(e.get("data")) for e in h.db.events.find({"subject": ref_}))
    assert f"Filled by {AGENT} from DOC-1, DOC-2 and DOC-3: Client, Theme." in said and said.count("from DOC-1, DOC-2 and DOC-3") == 1


def test_a_field_stops_saying_where_it_came_from_when_a_person_changes_its_words_and_the_others_keep_saying(dms, fake):
    """A person's words in a field are theirs: after an edit of the file (no write of Nova's) its source and name are no longer
    said; the field nobody touched still says where it came from. Undo: say the history's sources whatever the file holds."""
    fake()
    h = dms
    pkg = made(h)
    ref_, _ = filled_by_a_member(h, pkg, {"client": ["DOC-12"], "theme": []})
    assert set(sources(h, ref_)) == {"client", "theme"}
    edit_file(h, ref_, b"Acme (invented)", b"Edited by hand")
    assert set(sources(h, ref_)) == {"theme"}
    form = form_of(h, ref_)
    assert "Filled" not in form["Client"]["help"] and "Written" not in form["Client"]["help"]   # no longer said to be Nova's
    assert form["Theme"]["help"].startswith(f"Written by {AGENT}, no document named")


def test_one_source_for_every_field_and_no_name_is_said_as_filled_from(dms, fake):
    """A package's one source for every field reads "Filled from ...", with no name. Undo: say "Filled by" for a field with no name."""
    fake()
    h = dms
    pf = dlib(h).package_fields
    pkg = made(h)
    ref_, record = docs_of(h, pkg)["Cover letter"]
    pf.fill_document(h, M(h, "sam"), ref_, record, {"client": "Acme (invented)"}, source="DOC-12", said="Filled from DOC-12", run_id="run-old")
    assert sources(h, ref_) == {"client": {"from": "DOC-12", "by": ""}}
    assert form_of(h, ref_)["Client"]["help"].startswith("Filled from DOC-12: change it here if it is not right.")


# ======================================================================================== the template's field definitions (dms 66)
# Invented definitions of the bid pack's fields: Client is a short text of at most 20 characters, Theme a narrative of 8 words, Lead
# is a person's, Rate is a number from 0 to 500 that is not required (its row says its workbook name, fill_ and all, in other
# letters: a tag is found by its words, not by case or a leading fill_), and Start has no row at all.
BID_DEFINITIONS = [
    ["client", "Client", "The name of the client.", "Acme (invented)", "short text", "20 characters", None, "yes", "agent", "the brief"],
    ["theme", "Theme", "What the bid is about, in a sentence.", "Moving the depot", "narrative", "8 words", None, "yes", "agent", None],
    ["lead", "Lead", "The person who leads the bid.", "Sam", "short text", None, None, "yes", "person", None],
    ["Fill_Rate", "Rate", "The hourly rate in dollars.", "120", "number", "0 to 500", None, "no", "agent", None],
]


def test_a_field_defined_as_not_required_does_not_hold_a_package_back(dms):
    """Rate is defined as not required: a package whose every field is required is not held back for it, nor warned of it, while
    Client, Theme, Lead and Start (which has no row) still hold it. Undo: count a not-required field as unfilled in
    ``still_to_fill`` (or leave ``required_only`` off the check) and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    words = refusal(h, pkg)
    assert "Rate" not in words and "Client (empty)" in words and "Start (empty)" in words        # Client is the workbook's, Rate is not asked
    lines = h.pack.providers["dms-package-left"](h.engine, {"record": pkg}, None, M(h, "sam"))
    assert not any("Rate" in line for line in lines) and any("Costs: Client, Start" in line for line in lines)
    fill(h, pkg, {"client": "Acme (invented)", "theme": "Moving the depot", "lead": "Sam", "start": "2027-01-04"})
    send(h, pkg)                                               # Rate is still empty, and the package goes on
    assert status(h, pkg) == "review"
    assert [f["key"] for f in dlib(h).package_fields.document_fields(h, docs_of(h, pkg)["Costs"][1]) if f["state"] != "filled"] == ["rate"]


def test_an_undefined_field_still_holds_a_package_back_when_every_field_is_required(dms):
    """Start has no row in the definitions: it counts as required, as every field does with no definitions, and a defined field
    that says Required: yes holds the package as well. Undo: leave an undefined field out of the check and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    fill(h, pkg, {"client": "Acme (invented)", "theme": "Moving the depot", "lead": "Sam"})
    words = refusal(h, pkg)
    assert "Start (empty) in" in words and "Rate" not in words and "and 1 field in 1 document is not filled in" in words
    fill(h, pkg, {"start": "2027-01-04"})
    send(h, pkg)
    assert status(h, pkg) == "review"
    other = made(h, definitions=[["rate", "Rate", None, None, None, None, None, "yes"]])          # a row that says yes, and the rest undefined
    assert "Rate (empty)" in refusal(h, other) and "Start (empty)" in refusal(h, other)


def person_forms(h, pkg: str) -> tuple[dict, dict]:
    """The fill-in forms of the package's cover letter and of its costs, each by label (:func:`form_of`)."""
    docs = docs_of(h, pkg)
    return form_of(h, docs["Cover letter"][0]), form_of(h, docs["Costs"][0])


def test_a_fill_forms_help_is_the_definition_and_a_required_field_is_marked(dms, fake):
    """A defined field's help is what goes in it, then "For example: ...", its limit and its source, in place of the template's
    guidance; its label says (required) unless the row says no; a field with no row keeps the guidance. Undo: use the guidance
    before the definition in ``_form`` (or leave out the label's mark) and this fails."""
    h = dms
    pkg, plain = made(h, definitions=BID_DEFINITIONS), made(h)
    fake()
    cover, costs = person_forms(h, pkg)
    client = cover["Client (required)"]
    assert client["help"].startswith("The name of the client. For example: Acme (invented). Limit: 20 characters. Source: the brief.")
    assert "The template shows" not in client["help"]
    assert cover["Theme (required)"]["help"].startswith("What the bid is about, in a sentence. For example: Moving the depot. Limit: 8 words.")
    assert "Lead (required)" in cover and "Lead" not in cover
    rate = costs["Rate"]                                                          # not required: no mark
    assert rate["help"].startswith("The cell beside it says: Rate. The hourly rate in dollars. For example: 120. Limit: 0 to 500.")
    assert "Rate (required)" not in costs and "Client (required)" in costs
    assert costs["Start"]["help"] == "The cell beside it says: Start. It is Inputs!B4 and takes a date (like 2026-12-31)."   # no row: as before
    before_cover, before_costs = person_forms(h, plain)                           # a template with no workbook: nothing changes
    assert not any(label.endswith("(required)") for label in [*before_cover, *before_costs])
    assert before_cover["Theme"]["help"].startswith("The template shows: Click to enter.")


def test_a_value_against_its_kind_or_limit_is_refused_naming_the_tag(dms, fake):
    """The answers a person gives are held to the definition: too many words, too many characters, not a number, a number out of
    its range are each refused in words that name the tag; a good answer and a field with no row are taken. Undo: leave
    ``value_problems`` out of ``guard_values`` and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    fake()
    templates = dlib(h).templates
    docs = docs_of(h, pkg)

    def said(doc: str, answer: dict) -> list[str]:
        ref_ = docs[doc][0]
        run = {"id": "run-guard", "workflow_id": "an-edge", "record": ref_, "started_by": "sam"}
        shown = templates.act_document_fields(h.engine, run, None, {"document": ref_}, M(h, "sam"))
        return templates.guard_values(answer, {"context": {"fields": shown}})

    nine = " ".join(["word"] * 9)
    assert said("Cover letter", {"theme": nine}) == ["theme takes at most 8 words, and this is 9."]
    assert said("Cover letter", {"client": "A very long name of a client (invented)"}) == ["client takes at most 20 characters, and this is 39."]
    assert said("Cover letter", {"client": "Acme (invented)", "theme": "Moving the depot", "lead": "Sam"}) == []
    assert said("Costs", {"rate": "plenty"}) == ["rate takes a number, not 'plenty'."]
    assert said("Costs", {"rate": "900"}) == ["rate takes a number of at most 500, not 900."]
    assert said("Costs", {"rate": "120", "start": "2027-01-04"}) == []
    assert said("Costs", {"start": "soon, I hope"}) == ["Start takes a date (like 2026-12-31), not soon, I hope."]   # no row: its cell's own kind, as before
