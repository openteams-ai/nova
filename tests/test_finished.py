"""What waits for a record to be finished, closes with it or counts it asks one thing: whether its state is marked terminal
(``RecordType.is_terminal``, ``Hub.finished``, issue #602). A colour is only a colour: each of these is run with colours that say the
opposite. Everything is invented."""
import json
import re

import pytest

from conftest import M
from dmstree import decide, doc, ref, space, status
from nova import schema, sources, state_moves
from nova.web import outline
from nova.web.server import App
from test_advance import _chore, _go, _run, chores  # noqa: F401
from test_dms_control import dms, page_of, real_pdf  # noqa: F401
from test_engine_chores import TIDY, _install, _pat
from test_module_workflows import open_run
from test_where_a_record_is import open_item, to_the_check, yard  # noqa: F401


def _colours(hub, wid, tones: dict) -> None:
    """The workflow in force, changed in nothing but the colours of these states."""
    doc = json.loads(hub.db.workflow_versions.find_one({"workflow_id": wid, "status": "active"})["source"])
    was = {s["id"]: s.get("tone") for s in doc["state"]}
    for s in doc["state"]:
        if s["id"] in tones:
            assert was[s["id"]] != tones[s["id"]]
            s["tone"] = tones[s["id"]]
    version = hub.propose_workflow(M(hub, "rana"), json.dumps(doc), "other colours")["version"]
    state_moves.say_for_version(hub, M(hub, "rana"), wid, version, False, {})   # (the records stay as they are)
    hub.approve_workflow(M(hub, "amara"), wid, version)


def _open(hub, iid) -> bool:
    return hub.db.items.get(iid)["status"] == "open"


# ------------------------------------------------------------------------------------------------- the notices about a record
def test_a_notice_closes_where_the_work_is_finished_and_not_where_the_colour_says_done(chores):  # noqa: F811
    hub = chores
    _colours(hub, "chore-flow", {"working": "done", "finished": "waiting"})
    going, over = _chore(hub, "Rake", reason="r"), _chore(hub, "Sweep", reason="r")
    told = {r: hub.engine.alert(_run(hub, r), hub.workflow("chore-flow")[0].step("take"), "Something to see to", assignee="amara", about=r)[0]
            for r in (going, over)}
    _go(hub, going, "working")
    _go(hub, over, "finished")
    assert _open(hub, told[going]) and not _open(hub, told[over])


@pytest.fixture(params=["as it ships", "other colours"])
def coloured(request, dms):  # noqa: F811
    """Document control as it ships, and with colours that say the opposite: green while it is reviewed, grey once released."""
    if request.param == "other colours":
        _colours(dms, "dms-document", {"review": "done", "released": "waiting"})
    return dms


def test_releasing_a_document_closes_the_notices_about_it_whatever_colour_the_state_has(coloured):
    h = coloured
    d = ref(doc(h, "sam", "Mooring lines", space(h, "Procedures"), ("Lines.pdf", real_pdf()), keeper="sam"))
    [told] = h.engine.alert(open_run(h, "dms-document", d), None, "Read the part on chafe", assignee="noor", about=d)
    h.update_record(M(h, "sam"), d, {"status": "review"})
    assert _open(h, told)                                                          # under review: the work goes on
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert status(h, d) == "released" and not _open(h, told)
    assert h.finished([h.records.read(*d.split("/"))]) == {d}
    assert "Waiting:" not in page_of(h, "sam", d)                                   # what stands there until its next review holds nothing back
    # it is revised by the same workflow: open again, and finished again only once the revision is released
    h.move_record(M(h, "sam"), d, "draft", {"revision_reason": "A new kind of rope"})
    assert status(h, d) == "draft" and h.finished([h.records.read(*d.split("/"))]) == set()


# ---------------------------------------------------------------------------------------------- waiting for records, counting them
CRATE = '''id = "Crate"
scheme = "workshop-service"
title = "{title}"
parent = "inside"
[[field]]
name = "title"
required = true
[[field]]
name = "inside"
type = "reference"
target = ["Crate"]
rel = "inside"
[[field]]
name = "plan"
type = "reference"
target = ["Crate"]
rel = "plan"
back = "Packed from here"
[[field]]
name = "status"
type = "choice"
choices = ["open", "packed", "shut", "scrapped"]
[lifecycle]
field = "status"
initial = "open"
terminal = ["shut", "scrapped"]
gone = ["scrapped"]
tones = { packed = "done", shut = "waiting" }
[[lifecycle.transition]]
from = ["open", "packed"]
to = "scrapped"
[[lifecycle.transition]]
from = ["open", "shut"]
to = "packed"
[[lifecycle.transition]]
from = ["packed"]
to = "shut"
'''


@pytest.fixture
def crates(hub):
    hub.approve(M(hub, "amara"), "type", "Crate", hub.propose("type", M(hub, "rana"), CRATE, "crates")["version"])
    return hub


def _crate(hub, title, *moves, **more):
    r = f"Crate/{hub.create_record(M(hub, 'amara'), 'Crate', {'title': title, **{k: {'reference': v} for k, v in more.items()}})['id']}"
    for to in moves:
        hub.move_record(M(hub, "amara"), r, to, comment="Its boards are rotten" if to == "scrapped" else None)
    return r


def test_a_wait_for_records_to_be_finished_is_over_though_one_of_them_could_be_opened_again(crates):
    """A shut crate can be packed again: a move leaves the state, and the work on it is finished all the same."""
    hub = crates
    a, b = _crate(hub, "A", "packed", "shut"), _crate(hub, "B", "packed")
    run = hub.engine.start(M(hub, "jo"), _install(hub, TIDY), record=_pat(hub), inputs={"crates": [a, b]})
    assert hub.engine.run(run["id"])["steps"]["all"]["state"] == "waiting"           # packed is green, and not the end of it
    hub.move_record(M(hub, "amara"), b, "shut")
    assert hub.engine.run(run["id"])["steps"]["all"]["state"] == "done"


def test_a_section_of_what_names_a_record_counts_the_finished_ones_and_not_those_put_aside(crates):
    hub = crates
    plan = _crate(hub, "Plan")
    top = _crate(hub, "Top", plan=plan)
    for title, moves in (("One", ["packed", "shut"]), ("Two", ["packed"]), ("Three", []), ("Four", ["scrapped"]),
                         ("Five", ["packed", "shut"])):
        _crate(hub, title, *moves, inside=top)
    page = page_of(hub, "amara", plan)
    assert "Packed from here" in page and re.search(r"</progress> 2 of 4 done<", page), re.findall(r"</progress>[^<]*<", page)


def test_the_tree_s_dot_is_on_what_is_not_finished(crates):
    hub, app = crates, App(crates, dev=False)
    rt = hub.record_type("Crate")
    dot = {st: bool(outline._dot(app, {"status": st}, rt)) for st in rt.states()}
    assert dot == {"open": True, "packed": True, "shut": False, "scrapped": False}


def test_the_strip_goes_on_where_the_work_does_and_not_to_where_a_record_is_put_aside(crates):
    """Scrapped is written first and has no colour: it is where its type puts a crate aside, so the main course is the other way, and
    the move that does it is in the page's "…" menu."""
    page = page_of(crates, "amara", _crate(crates, "A"))
    strip = page.split('class="wf-strip"', 1)[1].split("</ol>", 1)[0]
    assert re.findall(r'<span class="loz[^"]*">([^<]*)</span>', strip) == ["Open", "Packed"], strip
    assert "/move?to=scrapped" in page.split("class=menu-end", 1)[1].split("</details>", 1)[0]


def test_a_finished_record_is_no_source_and_a_green_one_that_is_not_finished_is(crates):
    rt = crates.record_type("Crate")
    assert [st for st in rt.states() if sources._retired(rt, {"status": st})] == ["shut", "scrapped"]


def test_a_record_whose_work_ended_at_an_outcome_is_finished_by_what_the_outcome_says(yard):  # noqa: F811
    """The job's status stays Working at the check and after it: its work is finished at Passed the check, a stop only its workflow has."""
    hub, job = yard
    rec = lambda: hub.records.read(*job.split("/"))  # noqa: E731
    assert hub.finished([rec()]) == set()
    to_the_check(hub, job)
    assert rec()["stage"] == "working" and hub.finished([rec()]) == set()
    hub.engine.decide(M(hub, "bo"), open_item(hub, job)["id"], "passed", "")
    assert rec()["stage"] == "working" and hub.finished([rec()]) == {job}


# ------------------------------------------------------------------------------------------------- the home page's groups
@pytest.mark.parametrize("tones", [{}, {"asked": "active", "making": "waiting", "checking": "attention", "made": "active"}],
                         ids=["no colours", "colours that say the opposite"])
def test_work_given_to_someone_is_in_progress_with_them_once_begun_and_until_it_is_finished(tones):
    order = schema.parse(json.dumps({
        "id": "Order", "scheme": "orders", "field": [{"name": "stage", "type": "choice", "choices": ["asked", "making", "checking", "made"]}],
        "lifecycle": {"field": "stage", "initial": "asked", "terminal": ["made"], "tones": tones, "transition": [
            {"from": ["asked"], "to": "making"}, {"from": ["making"], "to": "checking"}, {"from": ["checking"], "to": "made"}]}}))

    class Page:
        def _about_state(self, me, item, reach=None):
            return (order, item["at"]) if item.get("at") else None
    item = lambda at, **more: {"kind": "task", "status": "open", "assignee": "bo", "at": at, **more}  # noqa: E731
    mine = lambda i: App._under_way_with(Page(), {"id": "bo"}, i)  # noqa: E731
    assert {at: mine(item(at)) for at in order.states()} == {"asked": False, "making": True, "checking": True, "made": False}
    assert mine(item("asked", claimed_by="bo")) and not mine(item("making", assignee="una")) and not mine(item(None))
