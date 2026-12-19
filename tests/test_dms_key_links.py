"""The documents a field was filled from, named beside it (``Filled by <who> from DOC-12 and DOC-31``), are links for a reader who may
open them: on the fill-in form and in the document's history. A key is a link only where Nova itself named it as a source (the
words' own ``help_links`` and the version's ``comment_links``, ``nova/keylinks.py``), and only for a reader who may open that record;
the template's own words, a model's words and a key a reader may not open are text. Invented records on the test organization."""

import re

import pytest

from conftest import M
from dmstree import doc, ref, release, space, template
from nova import keylinks
from nova.web.server import App
from test_dms_required_fields import AGENT, dlib, dms, docs_of, form_of  # noqa: F401 - dms: the fixture
from test_dms_templates import docx, dotx, fake, para, sdt  # noqa: F401 - fake: a Collabora that reads and fills
from test_work_handoff import as_


def sources(h):
    """Two documents a reader may open, and a record of a kind sam may not read at all (a hazard on the old workshop data), by key."""
    past = ref(doc(h, "sam", "Past performance (invented)", space(h, "Past work")))
    brief = ref(doc(h, "sam", "Capability statement (invented)", space(h, "Past work")))
    hazard = h.records.search("Hazard", limit=1)[0]
    assert not h.may_read(M(h, "sam"), "Hazard")
    return {"past": (past, h.key_of(past)), "brief": (brief, h.key_of(brief)), "hazard": (f"Hazard/{hazard['id']}", h.key_of(f"Hazard/{hazard['id']}"))}


def package(h, said_in_client: str = "", said_in_lead: str = "Click to enter", theme_title: str = "Theme") -> str:
    """The package "Acme bid (invented)": a cover letter with Client, Theme and Lead. ``said_in_client`` is what the template's
    definition of Client says (what goes in it); ``said_in_lead`` is the placeholder the template shows in Lead; ``theme_title`` is
    Theme's title in the Word file."""
    from test_dms_required_fields import DEF_HEAD, XLSX_TYPE
    sam = M(h, "sam")
    t = template(h, "sam", "Bid pack", space(h, "Templates"))
    rows = [["client", "Client", said_in_client, None, "short text", None, None, "no", "agent", None]] if said_in_client else None
    if rows:
        book_ = dlib(h).xlsx_write.workbook([{"header": c} for c in DEF_HEAD], rows)
        h.update_record(sam, ref(t), {"field_definitions": h.add_file(sam, "Template", book_, "definitions.xlsx", XLSX_TYPE)})
    doc(h, "sam", "Cover letter", t, ("Cover.dotx", dotx(para("Client: ", sdt(1, "client", "Client")),
                                                       para("Theme: ", sdt(2, "theme", theme_title)),
                                                       para("Lead: ", sdt(3, "lead", "Lead", shown=said_in_lead)))))
    release(h, ref(t))
    run = {"id": "run-made", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": ref(t), "started_by": "sam"}
    params = {"template": ref(t), "where": ref(space(h, "Work")), "keeper": "sam", "title": "Acme bid (invented)"}
    return dlib(h).folders.act_use_template(h.engine, run, None, params, h.engine.automation_actor(run))["package"]


def filled(h, pkg: str, named: dict) -> str:
    """The cover letter filled as the analyst agent would, naming ``named`` (a dict of sources by tag): its ref."""
    ref_, record = docs_of(h, pkg)["Cover letter"]
    got = dlib(h).package_fields.fill_document(h, M(h, "sam"), ref_, record, {"client": "Acme (invented)", "theme": "Moving the depot"},
                                               run_id="run-by-field", source=named, by=AGENT)
    assert got is not None
    return ref_


def form_page(h, ref_: str, who: str = "sam") -> str:
    """The fill-in form of the draft, as the person who starts it is shown it: its page's words."""
    run = h.engine.start(M(h, who), "dms-document-fill", record=ref_)
    (item,) = [i for i in h.db.items.find({"run_id": run["id"]}) if i["step_id"] == "supply" and i["kind"] == "task"]
    code, _, body = App(h, dev=True).handle("GET", f"/items/{item['id']}/answer", as_(who), b"")
    assert code == 200
    return body.decode()


def history_page(h, ref_: str, who: str = "sam") -> str:
    code, _, body = App(h, dev=True).handle("GET", f"/records/{ref_}?tab=history", as_(who), b"")
    assert code == 200
    return body.decode()


def anchors(page: str, text: str) -> list[str]:
    """Each link on the page whose words are ``text``: its address."""
    return re.findall(rf'<a href="([^"]*)">{re.escape(text)}</a>', page)


def helps(page: str) -> dict[str, str]:
    """The help under each field of the form, by the field's name."""
    return {m[0]: m[1] for m in re.findall(r'<small id="f-(\w+)-\d+-help" class="help">(.*?)</small>', page)}


def test_the_form_links_each_document_a_field_was_filled_from_when_the_reader_may_open_it(dms, fake):
    """Undo: leave ``help_links`` out of the field's spec in ``_form`` (or ``_labelled`` showing the help as escaped text) and this fails."""
    fake()
    h = dms
    s = sources(h)
    r = filled(h, package(h), {"client": [s["past"][1], s["brief"][1]], "theme": []})
    page = form_page(h, r)
    assert anchors(page, s["past"][1]) == [f"/records/{s['past'][0]}"] and anchors(page, s["brief"][1]) == [f"/records/{s['brief'][0]}"]
    assert (f'Filled by {AGENT} from <a href="/records/{s["past"][0]}">{s["past"][1]}</a> and '
            f'<a href="/records/{s["brief"][0]}">{s["brief"][1]}</a>: change it here if it is not right.') in helps(page)["client"]
    assert "<a" not in helps(page)["theme"] and "no document named" in helps(page)["theme"]   # a field with none has nothing to link


def test_a_document_the_reader_may_not_open_stays_plain_text_and_gives_nothing_away(dms, fake):
    """Sam may open the two documents and may not read a hazard record at all: its key is words, the same as before, and no link or
    title of it is on the page. Undo: link without ``_record_closed`` in ``linked_words`` and this fails."""
    fake()
    h = dms
    s = sources(h)
    named = {"client": [s["past"][1], s["hazard"][1]], "theme": []}
    r = filled(h, package(h), named)
    for page in (form_page(h, r), history_page(h, r)):
        assert anchors(page, s["past"][1]) == [f"/records/{s['past'][0]}"]
        assert anchors(page, s["hazard"][1]) == [] and f"/records/{s['hazard'][0]}" not in page and "/records/Hazard/" not in page
        assert f"and {s['hazard'][1]}:" in page                                    # still named, as it always was
        assert "you may not open" not in page


def test_words_of_the_template_or_a_model_are_never_linked_even_when_they_hold_a_key_or_brackets(dms, fake):
    """The template's definition of Client and its placeholder in Lead name a document and put it in [[ ]]; Theme's title is a key; a
    model's comment names one. None is a link: only the keys Nova itself named as the field's sources are. Undo: link every key in the
    words (not only the ones ``help_links`` marks) and this fails."""
    fake()
    h = dms
    s = sources(h)
    past, brief = s["past"][1], s["brief"][1]
    pkg = package(h, said_in_client=f"Use {past} as in [[{past}]].", said_in_lead=f"See {past} and [[{past}]] first", theme_title=f"Theme of {past}")
    r = filled(h, pkg, {"client": [brief], "theme": []})
    h.update_record(M(h, "sam"), r, {"title": "Cover letter (invented)"}, comment=f"A model said to read {past} and [[{brief}]].")
    page = form_page(h, r)
    say = helps(page)
    assert anchors(page, brief) == [f"/records/{s['brief'][0]}"] and anchors(page, past) == []   # only the source, none of the words
    assert f"Use {past} as in [[{past}]]." in say["client"] and f"See {past} and [[{past}]] first" in say["lead"]
    assert "<a" not in say["lead"]
    again = history_page(h, r)
    assert anchors(again, past) == [] and anchors(again, brief) == [f"/records/{s['brief'][0]}"]   # the one source, in the fill's line
    assert f"Theme of {past}" in again and f"A model said to read {past} and [[{brief}]]." in again


def test_the_history_line_links_the_same_documents_and_each_reader_is_asked_on_their_own(dms, fake):
    """The history of the fill names the documents beside the fields it filled, as links, as the form does. Undo: leave
    ``comment_links`` out of ``update_record`` in ``fill_document`` and this fails."""
    fake()
    h = dms
    s = sources(h)
    r = filled(h, package(h), {"client": [s["past"][1], s["brief"][1]], "theme": [s["brief"][1]]})
    for who in ("sam", "rana"):   # the keeper, and a controller who reads every document
        page = history_page(h, r, who)
        assert (f'Filled by {AGENT} from <a href="/records/{s["past"][0]}">{s["past"][1]}</a> and '
                f'<a href="/records/{s["brief"][0]}">{s["brief"][1]}</a>: Client.') in page, who
        assert f'Filled by {AGENT} from <a href="/records/{s["brief"][0]}">{s["brief"][1]}</a>: Theme.' in page, who


def test_a_link_that_does_not_match_the_words_it_belongs_to_is_dropped(dms):
    """A producer's list is kept only where the words hold that key, whole, at that place, never overlapping; a comment saved with a
    list that does not fit is kept as plain words. Undo: take out the text comparison, or the whole-key check, in ``keylinks.clean`` and this fails."""
    text = "Filled from DOC-12 and DOC-31: Client."
    ok = [{"at": 12, "key": "DOC-12"}, {"at": 23, "key": "DOC-31"}]
    assert keylinks.clean(text, ok) == ok
    assert keylinks.clean(text, [{"at": 13, "key": "DOC-12"}, {"at": 23, "key": "DOC-3"}, {"at": 23, "key": "DOC-31"}, {"at": 23, "key": "DOC-31"}]) == [ok[1]]
    assert keylinks.clean(text, [{"at": 12, "key": "DOC-99"}, {"at": 0, "key": "DOC-12"}]) == []   # another key, or the key somewhere else
    assert keylinks.clean(text, [{"at": 12, "key": "not a key"}, {"at": True, "key": "DOC-12"}, "DOC-12", None]) == []
    assert keylinks.clean(text, None) == [] and keylinks.clean(None, ok) == []
    h = dms
    ref_ = ref(doc(h, "sam", "Brief (invented)", space(h, "Work")))
    key = h.key_of(ref_)
    h.update_record(M(h, "sam"), ref_, {"title": "Brief (invented) 2"}, comment=f"See {key}.", comment_links=[{"at": 0, "key": key}])
    assert "comment_links" not in h.db.record_versions.find_one({"type": "Document", "id": ref_.split("/")[1]}, sort=[("version", -1)])
    h.update_record(M(h, "sam"), ref_, {"title": "Brief (invented) 3"}, comment=f"  See {key}.", comment_links=[{"at": 6, "key": key}])
    assert h.db.record_versions.find_one({"type": "Document", "id": ref_.split("/")[1]}, sort=[("version", -1)])["comment_links"] == [{"at": 4, "key": key}]
