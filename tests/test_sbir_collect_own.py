"""The month's collection as an organization's own action (``modules/sbir/own/collect``, #770), held to the module's tick on the same
feed: it stands as work of the state the batch waits in, and SBIR.gov is the tests' stand-in. The firm is invented."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from builders import sbir as ob
from builders import sbir_own
from nova import asks, internet, outside
from test_sbir import (NOON, FakeSbir, FakeSite, attach, batches, export_of, firm, ref_of, sbir_gov, settings_with,  # noqa: F401
                       run_of, standin_solicitations, stop)
from test_sbir_setup_own import ALONE, own_action

BATCH = "sbir-batch"


def workflow():
    wf = json.loads((sbir_own.MODULE / "workflows" / f"{BATCH}.json").read_text(encoding="utf-8"))
    pending = next(s for s in wf["state"] if s["id"] == "pending")
    pending["work"].append({"id": "asking", "title": "Collect the month's topics", "kind": "automation", "action": "own.collect",
                            "reads": ["Agency", "SbirBatch"]})
    next(e for e in wf["edge"] if e["id"] == "unread")["do"][0]["action"] = "sbir.stop-collecting"
    return wf


@pytest.fixture
def own(firm, monkeypatch):  # noqa: F811
    from conftest import say_access
    monkeypatch.setattr(asks.Asks, "_submit", asks.Asks._submit)   # the stand-in is put in their place: undone afterwards
    monkeypatch.setattr(internet, "fetch", internet.fetch)
    monkeypatch.setattr(firm._lib.collect, "collect", firm._lib.collect.collect)
    say_access(firm, "sbir", {"view": ["everyone"]}, by="priya", approver=sbir_own.APPROVER)
    for code, name in (("DOE", "Department of Energy"), ("NSF", "National Science Foundation"), ("NASA", "National Aeronautics and Space Administration")):
        firm.create_record(firm.member("priya"), "Agency", {"name": name, "identifier": code, "responsible": "priya"})
    ob._own_standins(firm)
    monkeypatch.delitem(firm.pack.ticks, "sbir.collect")
    sbir_own.agencies_field(firm, monkeypatch)
    own_action(firm, "collect")
    sbir_own._places(firm)
    got = firm.propose_workflow(firm.member(sbir_own.APPROVER), json.dumps(workflow()))
    firm.approve_workflow(firm.member(sbir_own.APPROVER), BATCH, got["version"], alone=ALONE)
    return firm


def start(h):
    h.engine._now = NOON
    h.engine.start(h.member("priya"), BATCH)
    return batches(h)[-1]


def go(h, minutes):
    h.engine._now = NOON + timedelta(minutes=minutes)
    h.engine.tick(h.engine._now)
    return batches(h)[-1]


def feed(h):
    return standin_solicitations(h)


def test_nothing_is_asked_in_the_click_that_opens_the_month_and_the_topics_come_a_minute_later(own, monkeypatch):
    fake = sbir_gov(own, monkeypatch, site=FakeSite(csv=json.dumps(feed(own)).encode()))
    b = start(own)
    assert not fake.site.calls and not b.get("topics")
    b = go(own, 2)
    assert [page for page, _, _ in fake.site.calls] == ["/topics"] and not fake.calls
    assert b["topic_count"] == len(b["topics"]) > 0 and b["snapshot"]["name"].endswith("-topics.json")
    assert stop(own, ref_of("SbirBatch", b)) == "drafting"
    cfg = own._lib.config.settings(own)
    built = own._lib.collect.build(own, cfg, b, own._lib.source.narrow(cfg, feed(own), by_agency=True))
    assert [r["topic_number"] for r in b["topics"]] == [r["topic_number"] for r in built["rows"]]
    assert (b["left_out"], b["narrowed_to"]) == (built["left_out"], built["narrowed"])


def test_a_file_with_the_website_s_own_column_names_is_read(own, monkeypatch):
    csv = ('"Topic Number","Topic Title","Topic Description","Program","Agency","Close Date"\r\n'
           '"DEMO-1","Python, and ""tools""","Open-source software\nfor scientific data.","SBIR","Department of Energy","2027-03-01"\r\n')
    sbir_gov(own, monkeypatch, site=FakeSite(csv=csv.encode()))
    start(own)
    (row,) = go(own, 2)["topics"]
    assert (row["topic_number"], row["title"], row["close_date"]) == ("DEMO-1", 'Python, and "tools"', "2027-03-01")


def test_without_the_file_the_api_is_asked_a_page_at_a_time(own, monkeypatch):
    fake = sbir_gov(own, monkeypatch, FakeSbir({"DOE": feed(own)}))
    start(own)
    b = go(own, 2)
    assert fake.site.calls and [(p["agency"], p["start"]) for _, p in fake.calls] == [("DOE", 0), ("NASA", 0), ("NSF", 0)] and b["topic_count"] > 0


def test_three_goes_that_read_nothing_end_the_wait_in_words(own, monkeypatch):
    fake = sbir_gov(own, monkeypatch)
    fake.fail = outside.Failed("down")
    b = start(own)
    assert [go(own, m).get("fetch_failures") for m in (2, 4, 8)] == [1, 1, 2]   # the second go waits five minutes
    b = go(own, 40)
    assert b["fetch_failures"] == 3 and "has stopped asking" in b["fetch_error"] and "public API could not be read" in b["fetch_error"]
    assert stop(own, ref_of("SbirBatch", b)) == "to-load"


@pytest.mark.parametrize("listed, asked, said", [(["NSF"], {"NSF"}, "Agencies: NSF ·"), ([], {None}, "Agencies: all ·")])
def test_with_no_agency_record_the_setting_s_agencies_are_asked_and_every_one_where_it_names_none(own, monkeypatch, listed, asked, said):
    for r in own.records.search("Agency", limit=None):
        own.delete_record(own.member("priya"), f"Agency/{r['id']}", "not followed (invented)")
    fake = sbir_gov(own, monkeypatch, agencies=listed)
    start(own)
    b = go(own, 2)
    assert {p.get("agency") for _, p in fake.calls} == asked and b["narrowed_to"].startswith(said)


def test_a_service_that_says_to_wait_is_not_asked_before_then_and_it_is_no_failure(own, monkeypatch):
    fake = sbir_gov(own, monkeypatch)
    fake.fail = outside.RateLimited(datetime.now(timezone.utc) + timedelta(hours=8))   # an action reads the real time (``input["now"]``)
    start(own)
    b = go(own, 2)
    print("STEPS", [c[1] for c in fake.calls], run_of(own, ref_of("SbirBatch", b), BATCH)["steps"]["asking"])
    assert len(fake.calls) == 1 and not b.get("fetch_failures")
    go(own, 60)
    assert len(fake.calls) == 1


def test_an_export_attached_meanwhile_stops_the_collection(own, monkeypatch):
    fake = sbir_gov(own, monkeypatch)
    ref = ref_of("SbirBatch", start(own))
    attach(own, ref, export_of([("DEMO-X-1", "python tools")]))
    b = go(own, 2)
    assert not fake.site.calls and "choose Load the export" in b["fetch_error"] and stop(own, ref) == "to-load"


def test_the_start_is_refused_in_words_when_the_most_topics_cannot_work(own):
    own_action(own, "start-check")
    settings_with(own, max_topics=0)
    wf = workflow()
    wf["trigger"] = {**wf["trigger"], "start_check": "start-check"}
    del wf["trigger"]["start_guard"], wf["trigger"]["start_note"]
    got = own.propose_workflow(own.member(sbir_own.APPROVER), json.dumps(wf))
    own.approve_workflow(own.member(sbir_own.APPROVER), BATCH, got["version"], alone=ALONE)
    why = own.start_refusal(own.workflow(BATCH)[0], own.member("priya"), None, None, {})
    assert why == "The SBIR settings: the most topics is a whole number from 1 to 200"
