"""Each document in a template or a document package is reviewed, approved and signed by itself (dms 108, #76): while the template is a
draft its documents follow their own workflow, and the template is released only once every one of them is finished, which the gate
``under-finished`` asks on its approval. The template writes nothing into them. What a template holds is what new documents are made from,
so nobody is asked to read it, told of it or asked to review it each year, and it is no list's, source's or fact's document in use."""
import json
import re
from datetime import datetime, timedelta

import pytest

from conftest import M, item_for, notices_told, tree_org
from dmstree import (decide, doc, folder, office, package, pdf, read, ref, release, release_contents, release_document, space, status,
                     take_off_gate, target, template, tree_of, use)
from nova import sources
from nova.hub import Invalid
from test_dms_left_blank import blank
from test_dms_templates import docx, para, sdt
from test_module_workflows import open_run, runs, step_state
from test_web import call, passphrase, server, token  # noqa: F401 - server is a fixture

APPROVED = "I approve this document for use"


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def a_template(h, **more) -> dict:
    """A template with a document in it and another in its folder."""
    where = space(h)
    t = template(h, "sam", "Visit pack", where)
    part = folder(h, "sam", "Forms", t)
    return {"where": ref(where), "template": ref(t), "folder": ref(part),
            "letter": ref(doc(h, "sam", "Letter", t, ("Letter.dotx", office("dotx", "letter")), **more)),
            "form": ref(doc(h, "sam", "Form", part, ("Form.pdf", pdf("form")), **more))}


def refused(h, r: str, workflow: str, who: str = "amara") -> str:
    """What whoever approves it is told; the work stays open and nothing is signed."""
    signed = lambda: len(h._signatures_of(r, read(h, r)))   # noqa: E731
    before, had = h.record_version(r), signed()
    with pytest.raises(Invalid) as e:
        decide(h, r, "approve", who, workflow=workflow)
    assert h.record_version(r) == before and signed() == had and open_run(h, workflow, r)
    return " ".join([str(e.value), *getattr(e.value, "problems", [])])


def signers(h, r: str) -> list[tuple[str, str]]:
    return [(s["by"], s["meaning"]) for s in h._signatures_of(r, read(h, r))]


def test_a_template_is_released_only_once_every_document_in_it_is(dms, server):
    h, t = dms, a_template(dms)
    for r in (t["letter"], t["form"]):
        assert step_state(h, open_run(h, "dms-document", r), "revise") == "active"     # each is its owner's to finish, at any depth
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    assert "2 records under it are still open" in refused(h, t["template"], "dms-template")
    item, amara = item_for(h, open_run(h, "dms-template", t["template"]), "approve"), token(h, "amara")
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', call(server, "GET", f"/items/{item}/decide?outcome=approve", amara)[1])[1]
    tried = call(server, "POST", f"/items/{item}/decide", amara, form={"outcome": "approve", "seen": seen, "passphrase": passphrase(h, "amara")})
    assert tried[0] == 422 and "2 records under it are still open" in tried[1]
    for page in (call(server, "GET", f"/records/{t['template']}", amara)[1], tried[1]):   # beside the greyed button, and when it is tried all the same
        line, = re.findall(r'<p class="waits">(.*?)</p>', page)
        assert line.startswith("Waiting for ") and all(f'href="/records/{t[d]}"' in line for d in ("letter", "form"))
    decide(h, t["template"], "return", note="Its documents first")
    release_document(h, t["form"])
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    assert "1 record under it is still open" in refused(h, t["template"], "dms-template")
    decide(h, t["template"], "return", note="The letter too")
    release_document(h, t["letter"])
    release(h, t["template"], controller="rana")
    assert status(h, t["template"]) == "released"
    for r in (t["letter"], t["form"]):                                                 # each keeps its own approval, and only its own
        assert (status(h, r), read(h, r)["revision"], signers(h, r)) == ("released", 1, [("amara", APPROVED)])
        assert not h.db.events.find_one({"subject": r, "actor": "rana"})
    assert not h.db.record_versions.find_one({"id": t["form"].split("/")[1], "run_id": {"$in": [x["id"] for x in runs(h, "dms-template", t["template"])]}})
    made = tree_of(h, use(h, t["template"], "Spring visit")[1]["package"])
    assert {k[-1]: (r["status"], r.get("revision"), r.get("effective")) for k, r in made.items() if r["resourceType"] == "Document"} == \
        {"Letter": ("draft", None, None), "Form": ("draft", None, None)}


def test_the_whole_way_over_the_web(dms, server):  # noqa: F811
    """What a person does on a running Nova: a template with a folder and two documents, refused while they are drafts, each released
    by itself, then the template, and a set of documents made from it."""
    h, sam, amara = dms, token(dms, "sam"), token(dms, "amara")

    def api(method: str, path: str, who: str, body=None, ok: int = 200) -> dict:
        code, text = call(server, method, f"/api/{path}", who, body=body)
        assert code in ((200, 201) if ok == 200 else (ok,)), (path, code, text)
        return json.loads(text)

    def add(kind: str, title: str, under: str, **more) -> str:
        place = {"owned_by": {"reference": under}} | ({} if kind == "Template" else {"parent": {"reference": under}})
        return f"{kind}/" + api("POST", f"records/{kind}", sam, {"title": title, "keeper": "sam", **place, **more})["id"]

    def move(r: str, to: str, **more) -> None:
        version = api("GET", f"records/{r}", sam)["meta"]["versionId"]
        assert api("PATCH", f"records/{r}", sam, {"status": to, **more, "_version": version})["status"] == to

    def answer(r: str, workflow: str, outcome: str, comment: str = "", ok: int = 200) -> dict:
        item = item_for(h, open_run(h, workflow, r), "approve")
        if h.db.items.get(item)["status"] == "open":
            api("POST", f"items/{item}/claim", amara, {})
        seen = api("GET", f"items/{item}/context", amara)["seen"]
        return api("POST", f"items/{item}/decide", amara, {"outcome": outcome, "comment": comment, "seen": seen}, ok)
    pack = add("Template", "Visit pack", ref(space(h)))
    part = add("DocumentFolder", "Forms", pack)
    docs = [add("Document", title, under, file=h.add_file(M(h, "sam"), "Document", pdf(title), f"{title}.pdf", "application/pdf"))
            for title, under in (("Letter", pack), ("Form", part))]
    move(pack, "review", change_summary="First issue")
    assert "2 records under it are still open" in str(answer(pack, "dms-template", "approve", ok=422))
    assert status(h, pack) == "review"
    answer(pack, "dms-template", "return", "Its documents first")
    for r in docs:
        move(r, "review", change_summary="First issue")
        answer(r, "dms-document", "approve")
        page = call(server, "GET", f"/records/{r}?tab=signatures", sam)[1]
        assert APPROVED in page and M(h, "amara")["name"] in page                       # its own approval, on its own Signatures tab
    move(pack, "review", change_summary="Each document is released")
    answer(pack, "dms-template", "approve")
    assert [status(h, r) for r in (pack, *docs)] == ["released"] * 3
    api("POST", "runs", sam, {"workflow": "dms-use-template", "record": pack, "input": {
        "where": ref(space(h, "Visits")), "title": "Spring visit", "keeper": "sam"}})
    made = next(p for p in h.records.search("DocumentPackage", limit=None) if p["title"] == "Spring visit")
    got = [r for r in tree_of(h, ref(made)).values() if r["resourceType"] == "Document"]
    assert sorted((r["title"], r["status"]) for r in got) == [("Form", "draft"), ("Letter", "draft")]


def test_a_document_put_aside_or_superseded_no_longer_holds_the_template_back(dms):
    h, t = dms, a_template(dms)
    h.update_record(M(h, "sam"), t["form"], {"status": "discarded", "discarded_because": "Not needed"})
    release_document(h, t["letter"])
    h.update_record(M(h, "sam"), t["letter"], {"status": "retiring", "obsolete_reason": "Replaced"})
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    assert "1 record under it is still open" in refused(h, t["template"], "dms-template")   # whether to supersede it is not decided
    decide(h, t["template"], "return", note="Decide the letter first")
    decide(h, t["letter"], "supersede", workflow="dms-document", step="retire")
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    decide(h, t["template"], "approve")
    assert (status(h, t["template"]), status(h, t["letter"])) == ("released", "superseded")


def test_revising_or_withdrawing_a_template_leaves_its_documents_as_they_are(dms):
    h, t = dms, a_template(dms)
    release(h, t["template"])
    docs = (t["letter"], t["form"])
    at = {r: h.record_version(r) for r in docs}
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")                 # Revise
    assert {r: h.record_version(r) for r in docs} == at and {status(h, r) for r in docs} == {"released"}
    h.update_record(M(h, "sam"), t["form"], {"status": "draft", "revision_reason": "A box to add"})   # one is revised by itself
    decided = use(h, t["template"], "While it is revised")[1]["package"]
    assert len([r for r in tree_of(h, decided).values() if r["resourceType"] == "Document"]) == 2     # the released revision is in use
    release(h, t["template"])
    assert (read(h, t["template"])["revision"], read(h, t["form"])["revision"], read(h, t["letter"])["revision"]) == (2, 2, 1)
    at = {r: h.record_version(r) for r in docs}
    h.update_record(M(h, "sam"), t["template"], {"status": "retiring", "withdrawn_because": "Another is used"})
    decide(h, t["template"], "withdraw", step="retire")
    assert status(h, t["template"]) == "withdrawn"
    assert {r: h.record_version(r) for r in docs} == at and {status(h, r) for r in docs} == {"released"}


def test_nobody_is_asked_to_read_a_template_s_document_told_of_it_or_asked_to_review_it(dms):
    h, t = dms, a_template(dms, trainees=["liam"])
    plain = ref(doc(h, "sam", "Handbook", t["where"], ("Handbook.pdf", pdf("handbook")), trainees=["liam"]))
    for r in (t["letter"], t["form"], plain):
        release_document(h, r)
    read_of = lambda: {target(x["document"]) for x in h.records.search("TrainingRecord", limit=None)}   # noqa: E731
    assert read_of() == {plain}
    assert read(h, plain)["review_by"] and not read(h, t["letter"]).get("review_by") and read(h, t["letter"])["effective"]
    h.engine.tick(datetime.combine(h.engine.now().date() + timedelta(days=1), datetime.min.time()).replace(hour=6, minute=30))
    assert read_of() == {plain}                                                         # nor the next morning
    for r in (t["letter"], plain):
        h.update_record(M(h, "sam"), r, {"status": "retiring", "obsolete_reason": "Replaced"})
        decide(h, r, "supersede", workflow="dms-document", step="retire")
    told = [n["title"] for n in notices_told(h, {"kind": "notice", "assignee": "liam"}) if "do not follow it" in (n.get("title") or "")]
    assert len(told) == 1 and told[0].startswith("“Handbook” was superseded on ")        # it has no number, so none is said


def test_the_template_s_page_says_where_the_work_on_a_set_made_from_it_is_now(dms, server):
    """The work on a set's documents stops while the set is in review, and begins again when it is returned."""
    h, t = dms, a_template(dms)
    for r in (t["letter"], t["form"]):
        release_document(h, r)
    release(h, t["template"])
    pack = use(h, t["template"], "Spring visit")[1]["package"]
    rows = lambda: re.findall(r"<tr.*?</tr>", call(server, "GET", f"/records/{t['template']}/started-from", token(h, "sam"))[1], re.S)   # noqa: E731
    theirs = lambda: [x for x in rows() if ">Letter<" in x or ">Form<" in x]   # noqa: E731
    assert len(theirs()) == 2 and all("with " in x and "Stopped" not in x for x in theirs())
    h.update_record(M(h, "sam"), pack, {"status": "review"})
    assert all("Stopped" in x for x in theirs())
    decide(h, pack, "return", note="Fill them in", workflow="dms-package")
    assert len(theirs()) == 2 and all("with " in x and "Stopped" not in x for x in theirs())


def test_a_template_s_released_document_is_not_among_the_documents_in_use(dms):
    from nova.web.server import App
    h, t = dms, a_template(dms)
    plain = ref(doc(h, "sam", "Handbook", t["where"], ("Handbook.pdf", pdf("handbook"))))
    release_document(h, plain)
    release(h, t["template"])
    page = App(h, dev=False).handle("GET", "/records/Document?as=list", {"authorization": f"Bearer {token(h, 'sam')}"}, b"")[2].decode()
    listed = re.sub(r"<option.*?</option>", "", page.split("<main", 1)[1])              # the filter's own pickers name every record
    assert plain in listed and t["letter"] not in listed and t["form"] not in listed
    read_by_agents = sources._refs(h, {"kind": "type", "type": "Document"}, 100)
    assert plain in read_by_agents and not {t["letter"], t["form"]} & set(read_by_agents)


def test_a_template_s_fields_are_no_warning_when_its_document_is_approved(dms):
    h, t = dms, a_template(dms)
    form = docx(para("Client: ", sdt(1, "client", "Client")))
    inside = ref(doc(h, "sam", "Brief", t["template"], ("Brief.docx", form)))
    outside = ref(doc(h, "sam", "Brief", t["where"], ("Brief.docx", form)))
    warned = lambda r: h.pack.providers["dms-still-to-fill"](h.engine, {"record": r}, None, M(h, "amara"))   # noqa: E731
    assert "still has fields to fill" in warned(outside)[0] and warned(inside) == []


# --------------------------------------------------------------------------------------------- the document package
def a_package(h) -> dict:
    p = package(h, "March file", space(h, "Monthly"))
    part = folder(h, "sam", "Annexes", p)
    return {"package": ref(p), "one": ref(doc(h, "sam", "Summary", p, ("Summary.pdf", pdf("one")), trainees=["liam"])),
            "two": ref(doc(h, "sam", "Detail", part, ("Detail.pdf", pdf("two"))))}


def test_a_package_is_approved_only_once_every_document_in_it_is_released(dms):
    h, p = dms, a_package(dms)
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    assert "2 records under it are still open" in refused(h, p["package"], "dms-package")
    decide(h, p["package"], "return", note="Its documents first", workflow="dms-package")
    release_contents(h, p["package"])
    asked = [x for x in h.records.search("TrainingRecord", limit=None) if target(x["document"]) == p["one"]]
    assert len(asked) == 1 and read(h, p["one"])["review_by"]                          # a package's documents are in use: read and reviewed
    at = {r: h.record_version(r) for r in (p["one"], p["two"])}
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    decide(h, p["package"], "approve", "rana", workflow="dms-package")
    assert status(h, p["package"]) == "released"
    assert {r: h.record_version(r) for r in at} == at                                  # the release writes nothing into them again
    assert signers(h, p["one"]) == [("amara", APPROVED)]


def test_with_the_gate_taken_off_the_release_releases_what_is_left_and_nothing_twice(dms):
    h = dms
    take_off_gate(h, "dms-package")
    p = a_package(h)
    three = ref(doc(h, "sam", "Notes", p["package"], ("Notes.pdf", pdf("three"))))
    release_document(h, p["one"])
    release_document(h, p["two"])
    h.update_record(M(h, "sam"), p["two"], {"status": "retiring", "obsolete_reason": "Not used"})
    decide(h, p["two"], "supersede", workflow="dms-document", step="retire")
    at = h.record_version(p["one"])
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    decide(h, p["package"], "approve", "rana", workflow="dms-package")
    assert status(h, p["package"]) == "released"
    assert (status(h, p["one"]), status(h, p["two"]), status(h, three)) == ("released", "superseded", "released")
    assert h.record_version(p["one"]) == at and read(h, three)["revision"] == 1


def test_a_document_left_blank_that_is_approved_by_itself_has_no_yearly_review(dms):
    h, p = dms, a_package(dms)
    blank(h, p["one"])
    release_contents(h, p["package"])
    assert status(h, p["one"]) == "released" and not read(h, p["one"]).get("review_by") and read(h, p["two"])["review_by"]
    assert not h.records.search("TrainingRecord", limit=None)


def test_the_approval_of_a_document_waits_while_its_package_is_in_review_and_goes_on_when_it_is_back(dms):
    h, p = dms, a_package(dms)
    h.update_record(M(h, "sam"), p["one"], {"status": "review"})
    item = item_for(h, open_run(h, "dms-document", p["one"]), "approve")
    h.update_record(M(h, "sam"), p["package"], {"status": "review"})
    assert h.db.items.get(item)["status"] == "cancelled" and status(h, p["one"]) == "review"
    decide(h, p["package"], "return", note="The summary is still in review", workflow="dms-package")
    decide(h, p["one"], "approve", workflow="dms-document")
    assert status(h, p["one"]) == "released"
