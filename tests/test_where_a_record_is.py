"""Where a record is, said the same way by its page's strip, its boards and lists, and Home.

A status can hold stops: states of the record's workflow its status field has no value for (a check on the work, inside
the status the work is in). The record's page, a board's card and column, Home's rows and every list say the stop the
record is at, after its status. When the run ends at an outcome that is no status, entered from a stop (a check passed),
the record stays in the status the stop is inside, and says the outcome, not that status alone. The status is not said
twice when the stop's words already begin with it.

The boatyard (tests/packs/neutral), with a job workflow of its own here: the job is estimated, then worked on (the
status ``working``), then checked (a stop inside ``working``: the job's stage has no value for it), and the check is passed
or failed (two ends, neither a stage of the job).
"""
import json
import re
import shutil

import pytest

from conftest import M
from nova import pack as packmod
from nova import schema
from nova import views as viewmod
from nova.hub import Hub
from nova.states import resting_stops, status_inside
from nova.web.server import App
from test_core_is_neutral import NEUTRAL

FLOW = {
    "id": "yard-job",
    "title": "Yard job",
    "record": "Job",
    "start": {"to": "estimating"},
    "state": [
        {"id": "estimating", "label": "Estimating", "tone": "active",
         "work": [{"id": "estimate", "title": "Estimate the job", "kind": "task", "persons_only": True,
                   "fields": [{"name": "notes", "type": "text"}]}]},
        {"id": "working", "label": "Working", "tone": "active",
         "work": [{"id": "work", "title": "Do the work", "kind": "task", "persons_only": True,
                   "fields": [{"name": "hours", "type": "number"}]}]},
        {"id": "checking", "label": "Being checked", "tone": "attention",
         "work": [{"id": "check", "title": "Check the work", "kind": "gate", "meaning": "I checked the work"}]},
        {"id": "passed", "label": "Passed the check", "tone": "done", "terminal": True},
        {"id": "failed-check", "label": "Failed the check", "tone": "ended", "terminal": True},
    ],
    "edge": [
        {"id": "estimated", "from": "estimating", "to": "working"},
        {"id": "finished", "from": "working", "to": "checking"},
        {"id": "passed", "from": "checking", "to": "passed"},
        {"id": "failed", "from": "checking", "to": "failed-check"},
    ],
}


@pytest.fixture
def yard(tmp_path, monkeypatch):
    """The boatyard with the job workflow above, and a job at its first stop."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "no-modules")
    path = tmp_path / "yard"
    shutil.copytree(NEUTRAL, path)
    (path / "workflows" / "yard-job.json").write_text(json.dumps(FLOW, indent=1))
    job = json.loads((path / "types" / "Job.json").read_text())
    job["lifecycle"]["abandoned"] = {x: x for x in ("estimating", "agreeing", "working")}   # work stopped short leaves it as it is
    (path / "types" / "Job.json").write_text(json.dumps(job, indent=1))
    doc = json.loads((path / "pack.json").read_text())
    doc["access"]["workflows"]["yard-job"] = {
        "start": ["dock-office"], "exits": {x: ["shipwright", "yard-lead"] for x in ("estimated", "finished", "passed", "failed")}}
    doc.pop("portal", None)   # the portal asks for the yard's own job workflow; this one has no input to ask
    (path / "pack.json").write_text(json.dumps(doc, indent=1))
    hub = Hub(None, pack=str(path))
    hub.install(str(path))
    mel = M(hub, "mel")
    holder = hub.create_record(mel, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    job = hub.create_record(mel, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull",
                                         "asked": "2026-11-02", "stage": "estimating"})
    return hub, f"Job/{job['id']}"


def open_item(hub, ref):
    return hub.db.items.find_one({"record": ref, "status": {"$in": ["open", "claimed"]}}) or \
        hub.db.items.find_one({"run_id": hub.db.runs.find_one({"record": ref})["id"],
                               "status": {"$in": ["open", "claimed"]}})


def to_the_check(hub, ref):
    bo = M(hub, "bo")
    hub.engine.complete(bo, open_item(hub, ref)["id"], {"notes": "Two coats"})
    hub.engine.complete(bo, open_item(hub, ref)["id"], {"hours": 6})


def passes_the_check(hub, ref):
    to_the_check(hub, ref)
    hub.engine.decide(M(hub, "bo"), open_item(hub, ref)["id"], "passed", "")


def page(hub, path, who="una"):
    app, head = App(hub, dev=True), {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}
    code, headers, body = app.handle("GET", path, head, b"")
    if code == 303:   # a part's own address goes to its address under its owner, as a browser follows it
        code, headers, body = app.handle("GET", dict(headers)["Location"].split("#", 1)[0], head, b"")
    assert code == 200, path
    return body.decode()


def strip_now(html: str) -> str:
    now = html.split('class="wf-strip"', 1)[1].split('class="wfs-now"', 1)[1].split("</li>", 1)[0]
    return re.search(r'<span class="wfs-ring">.*?<span class="loz[^"]*">([^<]*)</span>', now, re.S).group(1)


def recent_of_home(hub, who="una") -> str:
    """The text of Home's Recent table, after the member has opened the job (``page``)."""
    html = page(hub, "/", who)
    return re.sub(r"<[^>]+>", " ", html.split('id="home-recent"', 1)[1])


def board(hub, who="una"):
    one, wrong = viewmod.widget({"kind": "board", "type": "Job", "group_by": "stage", "columns": ["stage", "what"]}, 0)
    assert not wrong, wrong
    got = viewmod.compute(hub, M(hub, who), viewmod.View(id="t", title="T", widgets=[one]))[0]
    return got


# ------------------------------------------------------------------------------------------ the rule, on a shape
SHAPE = {"states": [{"id": "a"}, {"id": "b", "work": [{}]}, {"id": "stop", "work": [{}]}, {"id": "c", "work": [{}]},
                    {"id": "end"}, {"id": "other-end"}, {"id": "mixed"}],
         "edges": [{"id": "ab", "from": "a", "to": "b"}, {"id": "bs", "from": "b", "to": "stop"},
                   {"id": "sc", "from": "stop", "to": "c"},
                   {"id": "se", "from": "stop", "to": "end"}, {"id": "ae", "from": "b", "to": "other-end"},
                   {"id": "sm", "from": "stop", "to": "mixed"}, {"id": "cm", "from": "c", "to": "mixed"}]}


def test_an_end_entered_from_a_stop_inside_a_status_rests_in_that_status():
    """``end`` is entered from ``stop``, a stop with no status of its own, which is inside ``b``; ``other-end`` is entered
    from the status ``b`` itself: both rest in ``b``."""
    assert status_inside(SHAPE, "stop", {"a", "b", "c"}, None) == "b"
    assert resting_stops(SHAPE, {"a", "b", "c"}) == {"end": "b", "other-end": "b"}


def test_an_end_entered_from_stops_of_two_statuses_rests_in_neither():
    """``mixed`` is entered from a stop inside ``b`` and from the status ``c``: where it rests is not one status."""
    assert "mixed" not in resting_stops(SHAPE, {"a", "b", "c"})


def test_an_end_entered_from_a_stop_before_any_status_rests_nowhere():
    shape = {"states": [{"id": "s", "work": [{}]}, {"id": "end"}], "edges": [{"id": "x", "from": "s", "to": "end"}]}
    assert resting_stops(shape, {"a"}) == {}


def test_the_status_is_not_said_twice():
    assert schema.stage_words("Released", "Released, to submit") == "Released, to submit"
    assert schema.stage_words("Released", "Released") == "Released"
    assert schema.stage_words("Draft", "Deciding on the draft") == "Draft · Deciding on the draft"
    assert schema.stage_words("Draft", "Drafting") == "Draft · Drafting"   # a word that only starts the same way
    assert schema.stage_words(None, "Being checked") == "Being checked"


# ------------------------------------------------------------------------------------------ a stop in a status (S2)
def test_a_record_at_a_stop_is_said_at_the_stop_by_the_page_the_board_and_home(yard):
    """At the check (a stop inside ``working``), the strip rings it, the board's card says it, and Home names it: not the
    status's own words."""
    hub, ref = yard
    to_the_check(hub, ref)
    page(hub, f"/records/{ref}")   # opened, so it is in Home's Recent
    rec = hub.records.read(*ref.split("/"))
    assert rec["stage"] == "working"
    assert hub.stage_of(M(hub, "una"), [rec]) == {ref: "Working · Being checked"}
    assert strip_now(page(hub, f"/records/{ref}")) == "Working · Being checked"
    got = board(hub)
    assert got["counts"] == {"checking": 1}                                      # its column is the stop
    assert got["value"](got["groups"]["checking"][0], "stage") == "Working · Being checked"   # and its card says so
    assert "Working · Being checked" in recent_of_home(hub)


def test_a_record_the_run_ended_at_an_outcome_is_said_at_the_outcome_everywhere(yard):
    """The check passed: the job is still ``working``, and its page, the board, the lists and Home say it passed, not that it
    is being worked on."""
    hub, ref = yard
    passes_the_check(hub, ref)
    page(hub, f"/records/{ref}")   # opened, so it is in Home's Recent
    rec = hub.records.read(*ref.split("/"))
    assert rec["stage"] == "working"
    run = hub.db.runs.find_one({"record": ref})
    assert run["status"] == "completed" and run["at"] == "passed"
    assert hub.stage_of(M(hub, "una"), [rec]) == {ref: "Working · Passed the check"}
    assert strip_now(page(hub, f"/records/{ref}")) == "Working · Passed the check"
    got = board(hub)
    assert got["counts"] == {"passed": 1}                                        # its column is the outcome
    assert got["value"](got["groups"]["passed"][0], "stage") == "Working · Passed the check"
    assert "Working · Passed the check" in recent_of_home(hub)


def test_the_board_has_a_column_for_each_end_after_the_status_it_rests_in(yard):
    hub, ref = yard
    columns = viewmod.card_states(hub, hub.record_type("Job"), [], outcomes=True)
    assert columns.index("working") + 1 == columns.index("passed") and "failed-check" in columns


def test_a_record_the_check_failed_is_said_failed(yard):
    hub, ref = yard
    to_the_check(hub, ref)
    hub.engine.decide(M(hub, "bo"), open_item(hub, ref)["id"], "failed", "")
    assert strip_now(page(hub, f"/records/{ref}")) == "Working · Failed the check"
    assert board(hub)["counts"] == {"failed-check": 1}


def test_the_stop_a_record_is_at_is_not_the_status_while_it_works_there(yard):
    """Before the check (at the status's own state), the page and the card say the status alone."""
    hub, ref = yard
    hub.engine.complete(M(hub, "bo"), open_item(hub, ref)["id"], {"notes": "Two coats"})
    assert strip_now(page(hub, f"/records/{ref}")) == "Working"
    got = board(hub)
    assert got["value"](got["groups"]["working"][0], "stage") == "Working"


def test_a_strip_does_not_say_the_status_twice(yard, monkeypatch):
    """The workflow's words for a status begin with the status's own (Working, on the slip: Working): the strip rings those
    alone, not ``Working · Working, on the slip``."""
    hub, ref = yard
    hub.engine.complete(M(hub, "bo"), open_item(hub, ref)["id"], {"notes": "Two coats"})
    state_label, status_label = schema.RecordType.state_label, schema.RecordType.status_label
    monkeypatch.setattr(schema.RecordType, "state_label",
                        lambda self, st: "Working, on the slip" if st == "working" else state_label(self, st))
    monkeypatch.setattr(schema.RecordType, "status_label",
                        lambda self, st: "Working" if st == "working" else status_label(self, st))
    assert strip_now(page(hub, f"/records/{ref}")) == "Working, on the slip"
