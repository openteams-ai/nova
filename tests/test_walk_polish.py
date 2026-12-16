"""Small things the second groups walk found: a refusal starts with a capital letter, ..."""
import pytest

from conftest import snapshot_onto
from dmstree import build_dms
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_dms_training import dms  # noqa: F401  (document control with its demo)
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def tree(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def test_a_refusal_starts_with_a_capital_letter_where_it_is_shown(tree):
    h = tree
    app = App(h, dev=False)
    req = {"method": "GET", "path": "/x", "headers": {}, "query": {}, "me": h.member("sam")}
    app._local.me = req["me"]
    page = app.error_page(req, Denied("it needs the Document controller group"), ["whoever wrote it may not approve it"])
    assert "<p>It needs the Document controller group</p>" in page and "<li>Whoever wrote it may not approve it</li>" in page
    from nova.web.records_pages import RecordPages
    assert RecordPages.refusal_html(Invalid("it is assigned to someone else"), "") == "<p>It is assigned to someone else</p>"
    assert RecordPages.refusal_html(Invalid("it is wrong"), "Not signed: ") == "<p>Not signed: it is wrong</p>"


# ------------------------------------------------------------------------------ a "yours to do" notice ends with the work
def _told(hub, who):
    return [n for n in hub.db.items.find({"kind": "notice", "assignee": who, "hands": True}, sort="n")]


def test_the_notice_that_gave_work_is_done_when_the_work_is_taken_off_them(yard):  # noqa: F811
    hub, ids = yard
    eng = hub.engine
    una = hub.member("una")
    iid = eng.item(ids["items"][0])["id"]
    eng.take_over(una, iid, "Bo knows the pump", to="bo")
    assert [n["status"] for n in _told(hub, "bo")] == ["open"]
    eng.take_over(una, iid, "Bo is away", to="queue")                    # back in the queue: no longer Bo's
    assert [n["status"] for n in _told(hub, "bo")] == ["done"]
    closed = hub.db.events.find_one({"action": "notice.closed", "subject": f"item:{_told(hub, 'bo')[0]['_id']}"})
    assert closed and "no longer theirs" in closed["data"]["why"]


def test_the_notice_that_gave_work_is_done_when_a_move_of_the_record_does_the_work(dms):
    from conftest import M, make_doc
    from test_module_workflows import open_run
    from test_work_handoff import _file, post
    hub = dms
    rana = M(hub, "rana")
    d = make_doc(hub, rana, {"title": "Mooring procedure", "words": "Tie up fore and aft.", "keeper": "rana", "file": _file(hub)})
    run = open_run(hub, "dms-document", f"Document/{d['id']}")
    step = hub.workflow("dms-document")[0].step("revise")
    hub.engine.told_of_work(run, step, "rana", "Revise is yours to do.")
    assert set(n["status"] for n in _told(hub, "rana")) == {"open"}
    app = App(hub, dev=True)
    code, _, page = post(app, f"/records/Document/{d['id']}/move", "rana", to="review", _screen="1",
                         **{"assign:dms-document/approve": "amara"})
    assert code == 303, page
    assert hub.records.read("Document", d["id"])["status"] == "review"
    assert set(n["status"] for n in _told(hub, "rana")) == {"done"}


# ------------------------------------------------------------------------------ hosted models off: the model never ran
def test_work_passed_up_because_hosted_models_are_off_says_so_and_not_that_the_model_failed(hub):
    from conftest import M, item_for, quiet
    from nova.agents.runner import AgentRunner, LocalClient
    from nova.models import ModelError, ModelGateway, NotAllowed

    class Off(ModelGateway):
        def __init__(self, hub, error):
            super().__init__(hub, standins={})
            self.error = error

        def answer(self, *a, **k):
            raise self.error

    people = iter(hub.records.search("Customer"))

    def passed_up(error, allow_external):
        pat = next(people)
        run = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=f"Customer/{pat['id']}",
                               inputs={"reason": "annual check-up", "urgency": "routine"})
        gw = Off(hub, error)
        gw.allow_external = allow_external
        AgentRunner(LocalClient(hub, "scheduling-agent"), gw, quiet).work_once()
        ev = hub.db.events.find_one({"action": "item.escalated", "subject": f"item:{item_for(hub, run, 'propose')}"})
        return ev["data"]["note"]

    said = passed_up(NotAllowed("anthropic/x sends organization data off the premises"), False)
    assert said == "hosted models are off for this organization, so the model was not called and the work goes to people"
    listed = passed_up(NotAllowed("anthropic/x is not listed for this agent"), True)
    assert listed.startswith("the model was not called: anthropic/x is not listed") and "failed" not in listed
    assert passed_up(ModelError("the server did not answer"), True) == "model failed: the server did not answer"


# ------------------------------------------------------------------------------ a released package takes nothing new
def test_a_released_package_is_not_offered_as_a_location_and_a_new_document_in_it_is_refused(tree, server):
    import re

    from dmstree import decide, doc, folder, link, package, ref, space
    from test_dms_packages import a_package, send
    from conftest import M
    h = tree
    drafting = a_package(h)
    send(h, drafting)
    decide(h, drafting["package"], "approve", workflow="dms-package")
    open_ = package(h, "Still drafting", space(h, "Monthly"))
    page = call(server, "GET", "/records/Document/new", token(h, "sam"))[1]
    sel = page.split('<select name="owned_by"', 1)[1].split("</select>", 1)[0]
    got = {v for v, _ in re.findall(r'<option value="([^"]+)"[^>]*>([^<]*)</option>', sel)}
    assert ref(open_) in got                                           # a package still being drafted takes a document
    assert drafting["package"] not in got and drafting["folder"] not in got   # a released one, and its folders, do not
    with pytest.raises(Invalid, match="takes nothing new"):             # and the write agrees
        h.create_record(M(h, "sam"), "Document", {"title": "Late addition", "owned_by": link(drafting["package"]),
                                                  "parent": link(drafting["package"])})
    made = h.create_record(M(h, "sam"), "Document", {"title": "On time", "owned_by": link(ref(open_)),
                                                     "parent": link(ref(open_))})
    assert made["id"]


# ------------------------------------------------------------------------------ a discarded draft's strip stops where it was
def test_the_strip_of_a_discarded_draft_stops_where_it_was_put_aside(tree, server):
    from dmstree import doc, ref, space
    from conftest import M
    h = tree
    app = App(h, dev=False)
    rt = h.record_type("Document")
    shown = lambda st: [x["id"] for x in app.workflow_stages(rt, st)[0]]  # noqa: E731
    assert shown("draft")[:3] == ["draft", "review", "released"]                      # a draft has the whole way before it
    assert shown("released")[:3] == ["draft", "review", "released"]
    assert shown("discarded") == ["draft", "discarded"]                               # put aside from a draft: nothing after it was passed
    d = doc(h, "sam", "Walk scratch", space(h, "Monthly"))
    h.move_record(M(h, "sam"), ref(d), "discarded", {"discarded_because": "Not wanted"})
    page = call(server, "GET", f"/records/{ref(d)}", token(h, "sam"))[1]
    strip = page.split('<ol class="wfs"', 1)[1].split("</ol>", 1)[0]
    assert "Discarded" in strip and "Draft" in strip and "In review" not in strip and "Released" not in strip


# ------------------------------------------------------------------------------ "an SBIR", not "a SBIR"
def test_a_name_that_starts_with_an_acronym_gets_the_article_it_is_said_with():
    from nova import schema
    assert schema.with_article("SBIR proposal") == "an SBIR proposal" and schema.with_article("RFQ") == "an RFQ"
    assert schema.with_article("UI element") == "a UI element" and schema.with_article("internal audit") == "an internal audit"
    assert schema.with_article("design project") == "a design project" and schema.with_article("user") == "a user"
