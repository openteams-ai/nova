"""A person who has a package of 15 documents sees one line of it on their Home, which says "15 controlled documents in it", and none
of the documents: in Your work, where what they have is listed (``Given.of``), and in "Records you lead or follow" when a task stands
for the package in Your work. A document in a package someone else has, or in none, is listed itself."""
import re

import pytest

from conftest import M, a_document_space, item_for, notices_told, run_on
from nova.following import following_of
from nova.web.server import App
from test_work_handoff import as_
from test_assignee import in_force
from test_dms_training import dms  # noqa: F401  (document control with its test data)
from test_mcp_model import call as chat_call
from test_mcp_model import ok


def _page(hub, who):
    code, _, body = App(hub, dev=True).handle("GET", "/", as_(who), b"")
    assert code == 200
    return body.decode()


def _lines(page):
    """Home's records they lead or follow: ``(link, type, how)`` each."""
    section = page.split('id="home-led"', 1)[1].split("</table>", 1)[0] if 'id="home-led"' in page else ""
    return re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td><td>.*?</td><td class=\"muted\">(.*?)</td></tr>", section, re.S)


def _work(page):
    """The rows of Your work, in progress with them and ready for them, as words, without the notices under them."""
    section = page.split("<h2>In progress with you", 1)[1].split("<h2>Notices", 1)[0]
    return [" ".join(re.sub(r"<[^>]+>", " ", r).split()) for r in re.findall(r"<tr>(?!<th)(.*?)</tr>", section, re.S)]


def _before(hub, who):
    page = _page(hub, who)
    return set(_lines(page)), set(_work(page))


def _new(hub, who, before):
    """``(their work, what they lead or follow)``, less what the shared test dataset already gave them (``before``)."""
    page = _page(hub, who)
    return [r for r in _work(page) if r not in before[1]], [ln for ln in _lines(page) if ln not in before[0]]


def _package(hub, keeper, title, n_docs, doc_keeper=None, start_workflow=False):
    """A document package kept by ``keeper``, holding ``n_docs`` documents kept by ``doc_keeper`` (the keeper)."""
    space = a_document_space(hub)
    pkg = hub.create_record(M(hub, keeper), "DocumentPackage", {"title": title, "owned_by": {"reference": space},
                                                                "keeper": keeper}, start_workflow=start_workflow)
    for n in range(n_docs):
        hub.create_record(M(hub, keeper), "Document", {"title": f"{title} part {n + 1}", "keeper": doc_keeper or keeper,
                                                       "owned_by": {"reference": f"DocumentPackage/{pkg['id']}"},
                                                       }, start_workflow=False)
    return pkg


def test_the_documents_of_a_package_a_person_has_are_folded_into_the_package_line(dms):
    hub = dms
    before = _before(hub, "rana")
    _package(hub, "rana", "Quarterly pack", 15)
    work, led = _new(hub, "rana", before)
    assert len(work) == 1 and "Quarterly pack 15 controlled documents in it" in work[0], work     # not 16 rows
    assert led == []                                                         # listed above: not a second time
    assert "Quarterly pack part" not in _page(hub, "rana")


def test_with_a_task_on_the_package_its_documents_are_folded_into_the_line_of_what_they_lead(dms):
    """The task stands for the package in Your work, which so says nothing of the documents: the package's own line does."""
    hub = dms
    before = _before(hub, "rana")
    pkg = _package(hub, "rana", "Quarterly pack", 15, start_workflow=True)
    assert item_for(hub, run_on(hub, f"DocumentPackage/{pkg['id']}", "dms-package"), "prepare")
    work, led = _new(hub, "rana", before)
    assert len(work) == 1 and "Quarterly pack" in work[0] and "in it" not in work[0], work
    ((link, _kind, how),) = led
    assert "Quarterly pack" in link and how == "You lead it, and 15 controlled documents in it"
    assert "Quarterly pack part" not in _page(hub, "rana")


def test_a_document_a_person_has_outside_any_package_still_shows_on_its_own(dms):
    hub = dms
    before = _before(hub, "rana")
    _package(hub, "rana", "Quarterly pack", 2)
    hub.create_record(M(hub, "rana"), "Document", {"title": "Loose procedure", "keeper": "rana",
                                                   "owned_by": {"reference": a_document_space(hub)}}, start_workflow=False)
    work, _ = _new(hub, "rana", before)
    assert sorted(("Quarterly pack 2 controlled documents in it" in r, "Loose procedure" in r) for r in work) == [(False, True), (True, False)]


def test_a_document_in_a_package_someone_else_has_is_listed_on_its_own(dms):
    hub = dms
    before = _before(hub, "rana")
    pkg = _package(hub, "amara", "Their pack", 3, doc_keeper="rana")       # rana has the documents, amara the package
    work, led = _new(hub, "rana", before)
    assert len(work) == 3 and all("Their pack part" in r for r in work) and led == []
    following_of(hub).follow(M(hub, "rana"), f"DocumentPackage/{pkg['id']}")             # following the package is not having it
    work, led = _new(hub, "rana", before)
    assert len(work) == 3 and [ln[2] for ln in led] == ["You follow it"]


# ------------------------------------------------------------------------------------------------- who is told, and when it is due
@pytest.fixture
def office(dms):
    dms.set_roles(M(dms, "rana"), "sam", ["document-author", "agent-sponsor"])
    return dms


def _told(hub, who, *refs):
    """What the open notices tell a person of ``refs``: ``(words, summary)`` each."""
    return [(i["title"], i["output"]["summary"]) for i in notices_told(hub,
        {"kind": "notice", "status": "open", "assignee": who, "given": {"$in": list(refs)}}, sort="n")]


def _made(hub, rtype, title, keeper, owner, run=None, by="sam"):
    return f"{rtype}/" + hub.create_record(M(hub, by), rtype, {"title": title, "keeper": keeper, "owned_by": {"reference": owner}},
                                           run_id=run, start_workflow=False)["id"]


def test_a_package_made_for_a_person_is_told_once_and_what_is_given_to_them_or_to_others_in_it_is_told(office):
    hub = office
    sam, name = M(hub, "sam")["name"], hub.following.named
    pkg = _made(hub, "DocumentPackage", "Quarterly pack", "rana", a_document_space(hub), run="run-1")
    theirs = [_made(hub, "Document", f"Part {n}", "rana", pkg, run="run-1") for n in range(3)]
    other = _made(hub, "Document", "Part for Amara", "amara", pkg, run="run-1")        # the same run, someone else's
    assert [t for t, _ in _told(hub, "rana", pkg, *theirs, other)] == [f"{sam} gave you {name(pkg)}."]
    ((title, _),) = _told(hub, "amara", pkg, *theirs, other)
    assert title == f"{sam} gave you {name(other)}."
    later = _made(hub, "Document", "One more", "rana", pkg)                            # made in it by a separate act
    hub.assign(M(hub, "amara"), other, "rana")                                         # and given to them after the package was
    assert _told(hub, "rana", later, other) == [(f"{sam} gave you {name(later)}.", f"{name(later)} is in {name(pkg)}, which you have.")]
    # a document is worked on by itself while its package is made (#76): its own workflow gives them its step, and that is what they are told
    (run,) = [r for r in hub.engine.runs(record=other) if r["workflow_id"] == "dms-document"]
    assert [i["title"] for i in notices_told(hub, {"kind": "notice", "status": "open", "assignee": "rana", "run_id": run["id"]})] == [
        "“Write the revision and send it for review” is yours to do."]
    (row,) = [g for g in hub.given.of(M(hub, "rana"), hub.engine.inbox(M(hub, "rana"))) if g["ref"] == pkg]
    assert {ref for ref, _ in row["parts"]} == {*theirs, later}                        # its step is a line of its own
    (said,) = [r for r in ok(chat_call(hub, "rana", "list_inbox"))["records"] if r["record"] == pkg]
    assert said["holds"] == "4 controlled documents"


def test_what_a_person_has_in_a_package_made_with_it_by_another_run_or_in_someone_elses_is_told(office):
    hub = office
    pkg = _made(hub, "DocumentPackage", "Their pack", "amara", a_document_space(hub), run="run-1")
    doc = _made(hub, "Document", "Part 1", "rana", pkg, run="run-1")                   # with a package rana does not have
    assert len(_told(hub, "rana", doc)) == 1
    mine = _made(hub, "DocumentPackage", "My pack", "rana", a_document_space(hub), run="run-1")
    doc = _made(hub, "Document", "Part 2", "rana", mine, run="run-2")                  # another run, later
    assert len(_told(hub, "rana", doc)) == 1


def test_a_package_is_due_by_the_first_of_what_is_in_it_and_with_a_task_on_it_what_is_due_keeps_its_line(dms):
    hub = dms
    in_force(hub, {"id": "DatedDocument", "label": "Dated document", "extends": "Document", "due": "wanted",
                   "field": [{"name": "wanted", "label": "Wanted by", "type": "date"}]})
    rana = M(hub, "rana")

    def dated(pkg):
        return ["DatedDocument/" + hub.create_record(rana, "DatedDocument", {
            "title": f"By {day}", "keeper": "rana", "wanted": day, "owned_by": {"reference": pkg}}, start_workflow=False)["id"]
            for day in ("2031-03-09", "2031-03-02")]

    def row(ref):
        return next((g for g in hub.given.of(rana, hub.engine.inbox(rana)) if g["ref"] == ref), None)
    pkg = f"DocumentPackage/{_package(hub, 'rana', 'Quarterly pack', 1)['id']}"
    assert row(pkg)["due_at"] is None
    refs = dated(pkg)
    assert row(pkg)["due_at"].startswith("2031-03-03T") and len(row(pkg)["parts"]) == 3      # the end of the first day
    assert row(refs[0]) is None and row(refs[1]) is None
    pkg = f"DocumentPackage/{_package(hub, 'rana', 'Yearly pack', 1, start_workflow=True)['id']}"
    refs = dated(pkg)
    assert row(pkg) is None                                                             # its task is listed in its place
    assert all(row(r)["due_at"] for r in refs)
    assert not any("Yearly pack part" in g["rec"]["title"] for g in hub.given.of(rana, hub.engine.inbox(rana)))
