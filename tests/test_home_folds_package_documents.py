"""Home's "Records you lead or follow": what is part of a record the member leads is said on that record's line ("and 15 controlled
documents in it") and not listed on its own, so the package a person leads is not lost among its documents. A part of
something they do not lead, and anything they lead that is part of nothing, is listed as before."""
import re

from conftest import M, a_document_space
from nova.following import following_of
from nova.web.server import App
from test_work_handoff import as_
from test_dms_training import dms  # noqa: F401  (document control with its test data)


def _home(app, who):
    code, _, body = app.handle("GET", "/", as_(who), b"")
    page = body.decode()
    return page.split('id="home-led"', 1)[1].split("</table>", 1)[0] if 'id="home-led"' in page else ""


def _lines(section):
    return re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td><td>.*?</td><td class=\"muted\">(.*?)</td></tr>", section, re.S)


def _new_lines(hub, who, before):
    """The member's home lines, less those the shared test dataset already gave them (``before``)."""
    return [l for l in _lines(_home(App(hub, dev=True), who)) if l not in before]


def _before(hub, who):
    return set(_lines(_home(App(hub, dev=True), who)))


def _package(hub, keeper, title, n_docs, doc_keeper=None):
    """A document package kept by ``keeper``, holding ``n_docs`` documents kept by ``doc_keeper`` (the keeper)."""
    space = a_document_space(hub)
    pkg = hub.create_record(M(hub, keeper), "DocumentPackage", {"title": title, "owned_by": {"reference": space},
                                                                "keeper": keeper}, start_workflow=False)
    for n in range(n_docs):
        hub.create_record(M(hub, keeper), "Document", {"title": f"{title} part {n + 1}", "keeper": doc_keeper or keeper,
                                                       "owned_by": {"reference": f"DocumentPackage/{pkg['id']}"},
                                                       }, start_workflow=False)
    return pkg


def test_the_documents_of_a_package_the_member_leads_are_folded_into_the_package_line(dms):
    hub = dms
    before = _before(hub, "rana")
    _package(hub, "rana", "Quarterly pack", 15)
    lines = _new_lines(hub, "rana", before)
    assert len(lines) == 1, lines                                           # not 12 rows of documents, a cut-off list
    link, kind, how = lines[0]
    assert "Quarterly pack" in link and how == "You lead it, and 15 controlled documents in it"


def test_a_document_the_member_leads_outside_any_package_still_shows_on_its_own(dms):
    hub = dms
    before = _before(hub, "rana")
    _package(hub, "rana", "Quarterly pack", 2)
    hub.create_record(M(hub, "rana"), "Document", {"title": "Loose procedure", "keeper": "rana",
                                                   "owned_by": {"reference": a_document_space(hub)}}, start_workflow=False)
    lines = _new_lines(hub, "rana", before)
    assert sorted((("Quarterly pack" in l[0]), l[2]) for l in lines) == [
        (False, "You lead it"), (True, "You lead it, and 2 controlled documents in it")]


def test_a_document_led_in_a_package_someone_else_leads_is_listed_on_its_own(dms):
    hub = dms
    before = _before(hub, "rana")
    pkg = _package(hub, "amara", "Their pack", 3, doc_keeper="rana")       # rana leads the documents, amara the package
    assert len(_new_lines(hub, "rana", before)) == 3
    following_of(hub).follow(M(hub, "rana"), f"DocumentPackage/{pkg['id']}")             # following the package leads nothing in it
    lines = _new_lines(hub, "rana", before)
    assert len(lines) == 4 and sorted(l[2] for l in lines) == ["You follow it"] + ["You lead it"] * 3
