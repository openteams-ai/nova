"""Solicitation pages (#162, phase P3): ``SolicitationPage`` is a kind of dms's watched page for an agency's page for one
SBIR solicitation. A change in the page's text gives the SBIR lead the task "The solicitation's page changed: update the template"
(``sbir-page-changed``, in place of document control's ``dms-page-changed``), linked to the SBIR submission template; the watcher can only be an SBIR lead or manager;
the To draft RFP and To final RFP exits move the stage. The page is a local server on 127.0.0.1, reached only through the test hook;
the clock is the test's own; no real network is used."""
import json
from datetime import timedelta

import pytest

from conftest import item_for
from nova import mcp_client
from nova.hub import Invalid
from test_dms_page_watch import PAGE, T0, Site, read, tick  # noqa: F401
from test_module_workflows import runs
from test_sbir import ensure_template, firm, ref_of, run_of, space_page  # noqa: F401

WF = "sbir-page-changed"


@pytest.fixture
def site(monkeypatch):
    from nova import internet
    s = Site()
    real = internet.fetch
    monkeypatch.setattr(internet, "IDLE", 600.0)   # a local answer must never miss a wall-clock bound on a busy machine
    monkeypatch.setattr(internet, "fetch", lambda url, cfg, **kw: real(url, cfg, **{**kw, "timeout": 600}))
    with mcp_client._allow_for_tests(s.netloc):
        yield s
    s.srv.shutdown()
    s.srv.server_close()


def template(h):
    ensure_template(h)
    (t,) = [t for t in h.records.search("Template", limit=None) if t["title"] == "SBIR submission template"]
    return f"Template/{t['id']}"


def page(h, site, who="priya", watcher="priya", **more):
    data = {"title": "Topic X solicitation", "address": site.url, "watcher": watcher, "about": {"reference": template(h)}, "stage": "rfi", **more}
    return ref_of("SolicitationPage", h.create_record(h.member(who), "SolicitationPage", data))


def changed(h, w, site):
    """A baseline, then the page moves to its draft RFP and the next day's read finds it."""
    tick(h, T0)
    site.stage, site.date = "Draft RFP", "2026-03-15"
    tick(h, T0 + timedelta(days=1))
    return item_for(h, run_of(h, w, WF, status="running"), "look")


def test_the_module_names_a_solicitation_page_a_kind_of_watched_page_with_its_stage_and_template_only(firm, site):
    h = firm
    w = page(h, site, agency={"reference": ref_of("Agency", h.create_record(h.member("priya"), "Agency", {"name": "Example Agency"}))})
    got = read(h, w)
    assert got["resourceType"] == "SolicitationPage" and got["stage"] == "rfi" and got["agency"]["reference"].startswith("Agency/")
    assert w.startswith("SolicitationPage/")
    tick(h, T0)
    assert read(h, w)["fingerprint"] and site.hits == ["/solicitation"]   # the dms clock reads a kind of WatchedPage
    doc = h.records.search("Document", limit=None)
    assert doc, "the firm keeps documents"
    with pytest.raises(Invalid):   # about is narrowed to a template: a document is refused
        h.create_record(h.member("priya"), "SolicitationPage", {"title": "No", "address": site.url, "watcher": "priya", "stage": "rfi",
                                                                  "about": {"reference": f"Document/{doc[0]['id']}"}})


def test_a_change_gives_the_lead_the_task_to_update_the_template(firm, site):
    h = firm
    w = page(h, site)
    iid = changed(h, w, site)
    item = h.db.items.get(iid)
    assert item["title"] == "The solicitation's page changed: update the template" and item["assignee"] == "priya"
    assert read(h, w)["about"]["reference"] == template(h)   # the template opens from the task
    assert len(runs(h, WF, w)) == 1 and "+Topic X: Draft RFP" in read(h, w)["diff"]


def test_the_workflow_is_the_modules_own_and_runs_in_place_of_the_dms_one_for_a_solicitation_page_alone(firm, site):
    """Document control's own is in force, untouched: a watched page of another kind starts it, and a solicitation's page starts
    the module's in its place, once."""
    h = firm
    assert h._owner_of("workflow", WF) == "sbir" and h._owner_of("workflow", "dms-page-changed") == "dms" and h.overlay_overrides() == []
    w = page(h, site)
    plain = ref_of("WatchedPage", h.create_record(h.member("priya"), "WatchedPage", {"title": "Topic Y page", "address": site.url, "watcher": "priya",
                                                                                     "about": {"reference": template(h)}}))
    changed(h, w, site)
    assert len(runs(h, WF, w)) == 1 and runs(h, "dms-page-changed", w) == []
    assert len(runs(h, "dms-page-changed", plain)) == 1 and runs(h, WF, plain) == []


def test_the_watcher_picker_offers_only_the_sbir_lead_and_managers(firm, site):
    h = firm
    for who in ("ethan", "jacob"):   # an SME, and a person who holds nothing of it
        with pytest.raises(Invalid):
            page(h, site, watcher=who)
    for who in ("priya", "daniel"):
        assert read(h, page(h, site, watcher=who))["watcher"] == who


def test_to_draft_rfp_moves_the_stage_signs_and_clears_awaiting(firm, site):
    h = firm
    w = page(h, site)
    iid = changed(h, w, site)
    assert read(h, w)["awaiting"] is True
    h.engine.claim(h.member("priya"), iid)
    h.engine.decide(h.member("priya"), iid, "stage-draft-rfp", "")
    got = read(h, w)
    assert got["stage"] == "draft-rfp" and got["awaiting"] is False
    gate = list(h.db.events.find({"action": "gate.decided", "subject": f"item:{iid}"}))
    assert gate and gate[0].get("signature")


def test_to_final_rfp_moves_the_stage(firm, site):
    h = firm
    w = page(h, site, stage="draft-rfp")
    iid = changed(h, w, site)
    h.engine.claim(h.member("priya"), iid)
    h.engine.decide(h.member("priya"), iid, "stage-final-rfp", "")
    assert read(h, w)["stage"] == "final-rfp"


def test_no_change_needed_leaves_the_stage_and_asks_for_the_reason_unsigned(firm, site):
    h = firm
    w = page(h, site)
    iid = changed(h, w, site)
    h.engine.claim(h.member("priya"), iid)
    with pytest.raises(Invalid):
        h.engine.decide(h.member("priya"), iid, "no-change", "")
    h.engine.decide(h.member("priya"), iid, "no-change", "Only a date; the template has none")
    got = read(h, w)
    assert got["stage"] == "rfi" and got["awaiting"] is False
    gate = list(h.db.events.find({"action": "gate.decided", "subject": f"item:{iid}"}))
    assert gate and not gate[0].get("signature")


def test_the_leads_may_start_check_now_and_an_sme_may_not(firm, site):
    h = firm
    w = page(h, site)
    h.engine.start(h.member("daniel"), "dms-check-page-now", record=w)
    assert read(h, w)["check_asked"] is True
    w2 = page(h, site)
    with pytest.raises(Exception):
        h.engine.start(h.member("ethan"), "dms-check-page-now", record=w2)


def test_the_definitions_are_web_editable_json():
    from pathlib import Path
    root = Path(__file__).parent.parent / "modules" / "sbir"
    for f in (root / "types" / "SolicitationPage.json", root / "workflows" / "sbir-page-changed.json", root / "module.json"):
        json.loads(f.read_text())


def test_the_new_form_lists_a_released_template_to_keep_in_step(firm, site):
    """The picker was empty once: a reference whose only target is a kind of folder was taken for a place."""
    from nova.web.server import App
    import re
    h = firm
    t = template(h)
    cookie = {"cookie": "nova_as=priya", "sec-fetch-site": "same-origin"}
    code, _, body = App(h, dev=True).handle("GET", "/records/SolicitationPage/new", cookie, b"")
    assert code == 200
    sel = body.decode().split('<select name="about"', 1)[1].split("</select>", 1)[0]
    assert t in re.findall(r'<option value="([^"]+)"', sel) and "SBIR submission template" in sel
    rid = page(h, site)
    code, _, body = App(h, dev=True).handle("GET", f"/records/{rid}?edit=1", cookie, b"")
    sel = body.decode().split('<select name="about"', 1)[1].split("</select>", 1)[0]
    assert t in re.findall(r'<option value="([^"]+)"', sel)
