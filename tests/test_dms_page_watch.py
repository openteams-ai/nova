"""dms 56, watched pages (#162, phase P2): a WatchedPage is read by the clock's dms.watch-pages through Hub.read_page; a change
in the page's readable text gives its named watcher one task with the difference (dms-page-changed), a page that cannot be read
gives them another after three failures (dms-page-unreadable), and Check now (dms-check-page-now) reads at the next pass. The
page is a local server on 127.0.0.1 whose text a test switches, reached only through ``mcp_client._allow_for_tests``; the clock
is the test's own (``engine.tick(now)``); no real network is used."""
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import M, give_workflow_to, item_for, tree_org, snapshot_onto
from dmstree import doc, ref, space
from nova import internet, mcp_client, remarks
from nova.hub import Invalid
from test_module_workflows import open_run, runs

T0 = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)
PAGE = "<html><head><title>Topic X</title></head><body><h1>Topic X: %(stage)s</h1><p>Closing date: %(date)s.</p></body></html>"


class Site:
    """A page whose stage and date a test switches, and what it answers (``status``; ``goes_to``: a redirect to there)."""

    def __init__(self):
        self.stage, self.date, self.status, self.hits = "RFI", "2026-01-31", 200, []
        self.extra, self.goes_to = "", ""
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                site.hits.append(self.path)
                body = (PAGE % {"stage": site.stage, "date": site.date}).replace("</body>", site.extra + "</body>").encode()
                self.send_response(302 if site.goes_to else site.status)
                if site.goes_to:
                    self.send_header("Location", site.goes_to)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.netloc = f"127.0.0.1:{self.srv.server_address[1]}"
        self.url = f"http://{self.netloc}/solicitation"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def site(monkeypatch):
    s = Site()
    # a read is bounded by wall-clock deadlines (20 s whole, 10 s idle); on a machine under heavy load a local answer can
    # miss them and turn a change into a failed read, so these tests give the reader a generous bound
    real = internet.fetch
    monkeypatch.setattr(internet, "IDLE", 600.0)
    monkeypatch.setattr(internet, "fetch", lambda url, cfg, **kw: real(url, cfg, **{**kw, "timeout": 600}))
    with mcp_client._allow_for_tests(s.netloc):
        yield s
    s.srv.shutdown()
    s.srv.server_close()


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "page-watch", _watching, modules=["dms"])
    assert hub.start_groups("dms-check-page-now") == ["document-author"]   # it came with the module: the overlay says nothing of this workflow
    return hub


def _watching(hub):
    tree_org(hub)
    for wid in ("dms-page-changed", "dms-page-unreadable"):
        give_workflow_to(hub, wid, "document-author")


def watch(h, site, who="sam", **more):
    d = ref(doc(h, "sam", "Template of the follower", space(h)))
    return ref(h.create_record(M(h, who), "WatchedPage", {
        "title": "Topic X page", "address": site.url, "watcher": "sam", "about": {"reference": d}, **more}))


def tick(h, at):
    return h.engine.tick(at)


def read(h, w):
    return h.records.read(*w.split("/", 1))


def reads(h):
    return list(h.db.events.find({"action": "outside.called", "subject": "outside:page"}, sort="seq"))


def task(h, w, wid="dms-page-changed"):
    return h.db.items.get(item_for(h, open_run(h, wid, w), "look" if wid == "dms-page-changed" else "mend"))


def baseline(h, w, at=T0):
    tick(h, at)
    assert read(h, w)["fingerprint"]


# ------------------------------------------------------------------------------------------------------ the baseline
def test_the_first_read_is_a_baseline_with_no_task(dms, site):
    w = watch(dms, site)
    tick(dms, T0)
    got = read(dms, w)
    assert got["fingerprint"] and got["changes"] == 0 and got["checked_at"].startswith("2026-12-08T17:00")
    assert got["read_address"] == site.url and got["diff"] == "" and got["snapshot"]["blob"]
    assert runs(dms, "dms-page-changed", w) == [] and runs(dms, "dms-page-unreadable", w) == []
    assert dms.db.get_file(got["snapshot"]["blob"])[0].decode().count("Topic X: RFI") == 1


def test_an_unchanged_read_a_day_later_writes_only_when_it_was_read(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    before = read(dms, w)
    tick(dms, T0 + timedelta(hours=23))
    assert site.hits == ["/solicitation"]   # not read before the day is up
    tick(dms, T0 + timedelta(hours=24))
    assert len(site.hits) == 2
    after = read(dms, w)
    assert after["checked_at"].startswith("2026-12-09T17:00")
    same = {k: v for k, v in before.items() if k not in ("checked_at", "read_at", "meta", "version")}
    assert {k: v for k, v in after.items() if k not in ("checked_at", "read_at", "meta", "version")} == same
    assert runs(dms, "dms-page-changed", w) == []


def test_whoever_follows_a_watch_is_told_of_a_change_and_not_of_every_read(dms, site):
    w = watch(dms, site)
    dms.following.follow(M(dms, "amara"), w)

    def told():
        return len(list(dms.db.events.find({"action": "follow.told", "subject": w, "actor": "tick:dms.watch-pages"})))
    baseline(dms, w)
    tick(dms, T0 + timedelta(days=1))
    tick(dms, T0 + timedelta(days=2))
    assert len(site.hits) == 3 and told() == 0
    site.stage = "Draft RFP"
    tick(dms, T0 + timedelta(days=3))
    assert told() == 1
    site.status = 500
    for hours, n in ((0, 1), (1, 1), (7, 2), (31, 2)):   # the third failure in a row, once
        tick(dms, T0 + timedelta(days=4, hours=hours))
        assert told() == n
    assert read(dms, w)["failures"] == 4
    site.status = 200
    tick(dms, T0 + timedelta(days=7))
    assert told() == 3   # it can be read again


def test_the_same_words_with_other_spacing_and_a_new_script_raise_nothing(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.extra = "<script>var t = 'new';</script>\n\n   <!-- more -->"
    site.stage = "RFI"
    tick(dms, T0 + timedelta(days=1))
    assert read(dms, w)["changes"] == 0 and runs(dms, "dms-page-changed", w) == []


# ------------------------------------------------------------------------------------------------------ a change
def test_a_change_raises_one_task_for_the_named_watcher_with_the_difference(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.stage, site.date = "Draft RFP", "2026-03-15"
    tick(dms, T0 + timedelta(days=1))
    got = read(dms, w)
    assert got["changes"] == 1 and got["changed_at"].startswith("2026-12-09T17:00") and got["awaiting"] is True
    assert "-Topic X: RFI" in got["diff"] and "+Topic X: Draft RFP" in got["diff"] and "+Closing date: 2026-03-15." in got["diff"]
    [run] = runs(dms, "dms-page-changed", w)
    item = task(dms, w)
    assert item["assignee"] == "sam" and item["title"] == "A watched page changed"
    assert "Draft RFP" in dms.db.get_file(got["snapshot"]["blob"])[0].decode()
    from nova.web.server import App
    html = str(App(dms, dev=False).page_record({"me": M(dms, "sam"), "query": {}, "path": f"/records/{w}"}, *w.split("/", 1)))
    assert "Topic X: Draft RFP" in html and "A change is waiting" in html and "Last read: Wed 9 Dec 2026, 13:00" in html and " UTC" not in html.split("Watched page", 1)[1].split("</section>", 1)[0]   # the organization's time, as Details gives it


def test_a_second_change_while_the_task_is_open_starts_no_second_run_and_hides_no_change(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.date = "2026-03-15"
    tick(dms, T0 + timedelta(days=1))
    site.stage = "Final RFP"
    tick(dms, T0 + timedelta(days=2))
    got = read(dms, w)
    assert got["changes"] == 2 and len(runs(dms, "dms-page-changed", w)) == 1
    # the watcher has dealt with neither: the difference shows both, from the page as it was before the first
    assert "-Topic X: RFI" in got["diff"] and "+Topic X: Final RFP" in got["diff"]
    assert "-Closing date: 2026-01-31." in got["diff"] and "+Closing date: 2026-03-15." in got["diff"]
    item = task(dms, w)
    dms.engine.claim(M(dms, "sam"), item["id"])
    dms.engine.decide(M(dms, "sam"), item["id"], "updated", "")
    site.stage = "Closed"   # dealt with: the next difference starts from the page as it was then
    tick(dms, T0 + timedelta(days=3))
    got = read(dms, w)
    assert "-Topic X: Final RFP" in got["diff"] and "+Topic X: Closed" in got["diff"]
    assert "RFI" not in got["diff"] and "-Closing" not in got["diff"] and len(runs(dms, "dms-page-changed", w)) == 2


def test_a_page_put_back_as_it_was_while_the_task_is_open_says_so(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.stage = "Draft RFP"
    tick(dms, T0 + timedelta(days=1))
    site.stage = "RFI"
    tick(dms, T0 + timedelta(days=2))
    got = read(dms, w)
    assert got["changes"] == 2 and got["diff"] == "The page changed again: its text is as it was before the change."
    assert got["awaiting"] is True and len(runs(dms, "dms-page-changed", w)) == 1
    assert got["diff"] in card(dms, w) and "sp-copy" not in card(dms, w)   # nothing to copy


def test_no_change_needed_asks_for_a_comment_is_unsigned_and_clears_awaiting(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.date = "2026-02-01"
    tick(dms, T0 + timedelta(days=1))
    item = task(dms, w)
    dms.engine.claim(M(dms, "sam"), item["id"])
    with pytest.raises(Invalid):
        dms.engine.decide(M(dms, "sam"), item["id"], "no-change", "")
    dms.engine.decide(M(dms, "sam"), item["id"], "no-change", "A closing date only; the template has none")
    assert read(dms, w)["awaiting"] is False
    gate = list(dms.db.events.find({"action": "gate.decided", "subject": f"item:{item['id']}"}))
    assert gate and not gate[0].get("signature")   # declining is not signed
    done = runs(dms, "dms-page-changed", w)
    assert [r["status"] for r in done] == ["completed"]
    site.date = "2026-02-02"   # the next change starts a new task
    tick(dms, T0 + timedelta(days=2))
    assert len(runs(dms, "dms-page-changed", w)) == 2 and read(dms, w)["awaiting"] is True


def test_updated_is_signed_and_clears_awaiting(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.stage = "Draft RFP"
    tick(dms, T0 + timedelta(days=1))
    item = task(dms, w)
    dms.engine.claim(M(dms, "sam"), item["id"])
    dms.engine.decide(M(dms, "sam"), item["id"], "updated", "")
    run = runs(dms, "dms-page-changed", w)[0]
    assert read(dms, w)["awaiting"] is False and runs(dms, "dms-page-changed", w, "running") == []
    gate = list(dms.db.events.find({"run_id": run["id"], "action": "gate.decided"}))
    assert gate and gate[0].get("signature")   # Updated is signed


# ------------------------------------------------------------------------------------------------------ check now, paused, address
def test_check_now_reads_at_the_next_pass_not_tomorrow(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.stage = "Draft RFP"
    tick(dms, T0 + timedelta(hours=1))
    assert len(site.hits) == 1   # not due yet
    dms.engine.start(M(dms, "sam"), "dms-check-page-now", record=w)
    assert read(dms, w)["check_asked"] is True
    tick(dms, T0 + timedelta(hours=2))
    got = read(dms, w)
    assert len(site.hits) == 2 and got["check_asked"] is False and got["changes"] == 1
    assert len(runs(dms, "dms-page-changed", w)) == 1


def test_a_paused_watch_is_not_read_and_check_now_is_refused(dms, site):
    w = watch(dms, site, paused=True)
    tick(dms, T0)
    assert site.hits == [] and not read(dms, w).get("checked_at")
    with pytest.raises(Exception, match="paused"):
        dms.engine.start(M(dms, "sam"), "dms-check-page-now", record=w)


def test_a_watch_paused_while_its_page_is_read_is_left_as_it_is(dms, site, monkeypatch):
    w = watch(dms, site)
    baseline(dms, w)
    real = dms.read_page

    def pause_midway(address, **kw):
        got = real(address, **kw)
        dms.update_record(M(dms, "sam"), w, {**read(dms, w), "paused": True})
        return got
    monkeypatch.setattr(dms, "read_page", pause_midway)
    site.stage = "Draft RFP"
    tick(dms, T0 + timedelta(days=1))
    got = read(dms, w)
    assert len(site.hits) == 2 and got["paused"] is True and got["changes"] == 0 and got["checked_at"].startswith("2026-12-08")
    assert runs(dms, "dms-page-changed", w) == []


def test_a_watch_that_was_put_aside_is_not_read(dms, site):
    """An organization may give the type a lifecycle that only puts a record aside (``gone``): such a watch is locked."""
    h = dms
    doc_ = json.loads((Path(__file__).parent.parent / "modules" / "dms" / "types" / "WatchedPage.json").read_text())
    doc_["field"].append({"name": "kept", "label": "Kept", "type": "choice", "choices": ["watched", "set-aside"]})
    doc_["lifecycle"] = {"field": "kept", "initial": "watched", "gone": ["set-aside"], "terminal": ["set-aside"],
                         "transition": [{"from": ["watched"], "to": "set-aside", "label": "Put aside"}]}
    h.approve(M(h, "amara"), "type", "WatchedPage", h.propose("type", M(h, "rana"), json.dumps(doc_), "may be put aside")["version"])
    w, other = watch(h, site), watch(h, site, title="Another page")
    baseline(h, w)
    h.update_record({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, w, {**read(h, w), "kept": "set-aside"})
    assert h.is_gone(read(h, w))
    before, hits = read(h, w), len(site.hits)
    site.stage = "Draft RFP"
    tick(h, T0 + timedelta(days=1))
    assert read(h, w) == before and len(site.hits) == hits + 1 and read(h, other)["changes"] == 1
    assert list(h.db.events.find({"action": "tick.failed"})) == []


def test_a_new_address_sets_a_new_baseline_and_raises_no_task(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.stage = "Final RFP"
    dms.update_record(M(dms, "sam"), w, {**read(dms, w), "address": site.url + "?topic=2"})
    tick(dms, T0 + timedelta(days=1))
    got = read(dms, w)
    assert got["changes"] == 0 and got["read_address"] == site.url + "?topic=2" and "Final RFP" in dms.db.get_file(got["snapshot"]["blob"])[0].decode()
    assert runs(dms, "dms-page-changed", w) == []


def test_an_address_edited_while_the_first_page_is_read_gives_the_new_address_its_own_baseline(dms, site, monkeypatch):
    w = watch(dms, site)
    new = site.url + "?topic=2"
    real = dms.read_page

    def edit_midway(address, **kw):
        got = real(address, **kw)
        dms.read_page = real   # only this one read is edited midway
        dms.update_record(M(dms, "sam"), w, {**read(dms, w), "address": new})
        return got
    monkeypatch.setattr(dms, "read_page", edit_midway)
    tick(dms, T0)
    got = read(dms, w)
    assert got["address"] == new and got["read_address"] == site.url   # the text kept belongs to the address that was read
    site.stage = "Final RFP"   # the new address's own page: a baseline, not a change from the old address's text
    tick(dms, T0 + timedelta(days=1))
    got = read(dms, w)
    assert got["changes"] == 0 and got["read_address"] == new and runs(dms, "dms-page-changed", w) == []
    assert "Final RFP" in dms.db.get_file(got["snapshot"]["blob"])[0].decode()


PAGE_KIND = json.dumps({"id": "PageKind", "extends": "WatchedPage", "label": "Page kind", "plural": "Page kinds"})


def test_a_kind_that_extends_a_watched_page_is_read_by_the_tick(dms, site):
    h = dms
    h.approve(M(h, "amara"), "type", "PageKind", h.propose("type", M(h, "rana"), PAGE_KIND, "a kind of watched page")["version"])
    d = ref(doc(h, "sam", "Template of the follower", space(h)))
    w = ref(h.create_record(M(h, "sam"), "PageKind", {"title": "Kind page", "address": site.url, "watcher": "sam",
                                                       "about": {"reference": d}}))
    assert w.startswith("PageKind/")
    tick(h, T0)
    got = read(h, w)
    assert site.hits == ["/solicitation"] and got["checked_at"].startswith("2026-12-08T17:00") and got["fingerprint"]
    assert got["resourceType"] == "PageKind" and got["snapshot"]["blob"]
    site.stage = "Draft RFP"
    tick(h, T0 + timedelta(days=1))
    assert read(h, w)["changes"] == 1 and len(runs(h, "dms-page-changed", w)) == 1


def test_a_kind_with_a_workflow_of_its_own_for_a_changed_page_gives_its_watcher_that_task_alone(dms, site):
    """A kind says that its own workflow runs in place of ``dms-page-changed`` (``instead_of``): one task, in its own words, that
    clears the same mark; a plain watched page keeps the module's."""
    module = next(m for m in dms.pack.modules if m.id == "dms")
    own = remarks.raw(module.workflow_sources["dms-page-changed"])
    own.update({"id": "notice-page-changed", "title": "A regulator's notice changed", "record": "NoticePage",
                "trigger": {**own["trigger"], "event": "record.updated:NoticePage"}})
    got = dms.propose_together(M(dms, "rana"), [
        {"kind": "type", "id": "NoticePage", "source": json.dumps({
            "id": "NoticePage", "extends": "WatchedPage", "label": "Regulator's notice", "plural": "Regulator's notices", "key": "RNOT",
            "instead_of": {"dms-page-changed": "notice-page-changed"}})},
        {"kind": "workflow", "id": "notice-page-changed", "source": json.dumps(own)}], "the notices we follow")
    dms.approve_together(M(dms, "amara"), got["together"])
    plain = watch(dms, site)
    notice = ref(dms.create_record(M(dms, "sam"), "NoticePage", {**{k: read(dms, plain)[k] for k in ("title", "address", "watcher", "about")}}))
    baseline(dms, notice)
    site.stage = "Draft RFP"
    tick(dms, T0 + timedelta(days=1))
    both = ("dms-page-changed", "notice-page-changed")
    assert [len(runs(dms, wid, notice)) for wid in both] == [0, 1] and read(dms, notice)["awaiting"] is True
    assert [len(runs(dms, wid, plain)) for wid in both] == [1, 0]


def test_the_address_check_refuses_http_and_what_is_not_a_web_address(dms, site):
    d = ref(doc(dms, "sam", "A document", space(dms)))
    for bad in ("http://example.org/page", "example.org/page", "ftp://example.org/x", "https://", "https://u:p@example.org/x",
                "https://example.org/a b", "javascript:alert(1)"):
        with pytest.raises(Invalid) as why:
            dms.create_record(M(dms, "sam"), "WatchedPage", {"title": "x", "address": bad, "watcher": "sam", "about": {"reference": d}})
        assert any("https" in p for p in why.value.problems), bad
    ok = dms.create_record(M(dms, "sam"), "WatchedPage", {"title": "x", "address": "https://example.org/page?x=1", "watcher": "sam"})
    assert ok["address"] == "https://example.org/page?x=1"
    dms.create_record(M(dms, "sam"), "WatchedPage", {"title": "local", "address": site.url, "watcher": "sam"})   # the test's own server


def test_a_watcher_is_required(dms, site):
    with pytest.raises(Invalid):
        dms.create_record(M(dms, "sam"), "WatchedPage", {"title": "x", "address": site.url})


# ------------------------------------------------------------------------------------------------------ failures
def test_a_failed_read_waits_an_hour_then_six_hours_then_a_day_before_it_is_tried_again(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.status = 500
    d1 = T0 + timedelta(days=1)
    tick(dms, d1)
    assert read(dms, w)["failures"] == 1 and len(site.hits) == 2
    tick(dms, d1 + timedelta(minutes=45))
    assert len(site.hits) == 2
    tick(dms, d1 + timedelta(hours=1))
    assert read(dms, w)["failures"] == 2 and len(site.hits) == 3
    tick(dms, d1 + timedelta(hours=6, minutes=59))
    assert len(site.hits) == 3
    tick(dms, d1 + timedelta(hours=7, minutes=15))   # the clock's own pass is every 15 minutes
    assert read(dms, w)["failures"] == 3 and len(site.hits) == 4
    tick(dms, d1 + timedelta(hours=31))
    assert len(site.hits) == 4
    tick(dms, d1 + timedelta(hours=32))
    assert len(site.hits) == 5


def test_the_third_failure_in_a_row_gives_the_watcher_one_task(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.status = 404
    at = T0 + timedelta(days=1)
    for hours in (0, 1, 7):
        tick(dms, at + timedelta(hours=hours))
    assert read(dms, w)["failures"] == 3
    [run] = runs(dms, "dms-page-unreadable", w)
    item = task(dms, w, "dms-page-unreadable")
    assert item["assignee"] == "sam" and item["title"] == "A watched page cannot be read"
    tick(dms, at + timedelta(days=2))
    assert read(dms, w)["failures"] == 4 and len(runs(dms, "dms-page-unreadable", w)) == 1   # one task, not one a failure
    site.status = 200
    tick(dms, at + timedelta(days=3))
    got = read(dms, w)
    assert got["failures"] == 0 and got["check_error"] == "" and got["changes"] == 0


def test_a_refused_address_is_a_failed_read_too_and_stop_watching_pauses_it(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    dms.update_record(M(dms, "sam"), w, {**read(dms, w), "address": "https://127.0.0.1:9/x"})
    at = T0 + timedelta(days=1)
    for hours in (0, 1, 7):
        tick(dms, at + timedelta(hours=hours))
    got = read(dms, w)
    assert got["failures"] == 3 and got["check_error"]
    item = task(dms, w, "dms-page-unreadable")
    dms.engine.claim(M(dms, "sam"), item["id"])
    with pytest.raises(Invalid):
        dms.engine.decide(M(dms, "sam"), item["id"], "stop", "")
    dms.engine.decide(M(dms, "sam"), item["id"], "stop", "The agency moved the page for good")
    assert read(dms, w)["paused"] is True
    hits = len(reads(dms))
    tick(dms, at + timedelta(days=5))
    assert len(reads(dms)) == hits


def failing(h, w, site, at=T0 + timedelta(days=1)):
    """Three failed reads in a row: the watcher has the task."""
    site.status = 500
    for hours in (0, 1, 7):
        tick(h, at + timedelta(hours=hours))
    assert read(h, w)["failures"] == 3
    return task(h, w, "dms-page-unreadable")


def test_a_stopped_watch_taken_up_again_that_still_cannot_be_read_gives_a_new_task(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    item = failing(dms, w, site)
    dms.engine.claim(M(dms, "sam"), item["id"])
    dms.engine.decide(M(dms, "sam"), item["id"], "stop", "The page is gone for now")
    got = card(dms, w)
    assert "Paused: Nova does not read this page." in got and "Could not be read: the page answered with status 500" in got
    dms.update_record(M(dms, "sam"), w, {**read(dms, w), "paused": False})
    at = T0 + timedelta(days=10)
    for hours in (0, 1, 7):
        assert len(runs(dms, "dms-page-unreadable", w)) == 1
        tick(dms, at + timedelta(hours=hours))
    assert read(dms, w)["failures"] == 3 and len(runs(dms, "dms-page-unreadable", w)) == 2
    assert task(dms, w, "dms-page-unreadable")["assignee"] == "sam"


def test_a_page_read_again_well_takes_back_the_task_nobody_has_begun(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    item = failing(dms, w, site)
    site.status = 200
    tick(dms, T0 + timedelta(days=3))
    assert read(dms, w)["failures"] == 0 and runs(dms, "dms-page-unreadable", w, "running") == []
    assert dms.db.items.get(item["id"])["status"] == "cancelled"
    failing(dms, w, site, T0 + timedelta(days=4))   # a later bout of failures has a task of its own, and only one
    assert len(runs(dms, "dms-page-unreadable", w, "running")) == 1


def test_a_task_its_watcher_has_begun_is_left_to_them_when_the_page_is_read_again(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    item = failing(dms, w, site)
    dms.engine.claim(M(dms, "sam"), item["id"])
    site.status = 200
    tick(dms, T0 + timedelta(days=3))
    assert read(dms, w)["failures"] == 0 and dms.db.items.get(item["id"])["status"] == "claimed"


@pytest.mark.parametrize("target,word", [("https://10.0.0.5/", "private"), ("https://169.254.169.254/", "metadata"),
                                         ("http://93.184.216.34/", "only https"), ("https://93.184.216.34:8443/", "port")])
def test_a_page_that_starts_to_redirect_to_a_refused_place_is_a_failed_read_that_says_why(dms, site, target, word):
    w = watch(dms, site)
    baseline(dms, w)
    before = read(dms, w)
    site.goes_to = target
    tick(dms, T0 + timedelta(days=1))
    got = read(dms, w)
    assert got["failures"] == 1 and word in got["check_error"] and word in card(dms, w)
    assert got["fingerprint"] == before["fingerprint"] and got["changes"] == 0 and runs(dms, "dms-page-changed", w) == []
    assert len(site.hits) == 2 and [e["data"].get("error") for e in reads(dms)] == [None, "Blocked"]


def test_a_read_that_breaks_in_a_way_nobody_foresaw_is_counted_waits_its_turn_and_is_told(dms, site, monkeypatch):
    odd, well = watch(dms, site, address=site.url + "?odd=1"), watch(dms, site, title="Another page")
    real, asked = internet.fetch, []

    def breaks(url, cfg, **kw):
        asked.append(url)
        if "odd" in url:
            raise RecursionError("deep in the page")
        return real(url, cfg, **kw)
    monkeypatch.setattr(internet, "fetch", breaks)
    tick(dms, T0)
    got = read(dms, odd)
    assert got["failures"] == 1 and got["check_error"] == "the page could not be read (RecursionError)"
    assert read(dms, well)["fingerprint"]   # the others are read
    assert [e["data"]["error"] for e in dms.db.events.find({"action": "tick.failed"})] == ["RecursionError: deep in the page"]
    tick(dms, T0 + timedelta(minutes=15))
    assert asked.count(site.url + "?odd=1") == 1   # not at every pass: after an hour, as any failed read
    for hours in (1, 7):
        tick(dms, T0 + timedelta(hours=hours, minutes=30))
    assert task(dms, odd, "dms-page-unreadable")["assignee"] == "sam"


def test_a_page_longer_than_is_read_says_so_on_its_record(dms, site, monkeypatch):
    monkeypatch.setattr(internet, "MAX_TEXT", 60)
    site.extra = "<p>" + "word " * 40 + "the old end</p>"
    w = watch(dms, site)
    baseline(dms, w)
    said = "The page is longer than Nova reads: a change past the part it reads is not noticed."
    assert read(dms, w)["cut"] is True and said in card(dms, w)
    site.extra = "<p>" + "word " * 40 + "the new end</p>"
    tick(dms, T0 + timedelta(days=1))
    assert read(dms, w)["changes"] == 0   # what the card says
    site.extra = ""
    tick(dms, T0 + timedelta(days=2))
    assert read(dms, w)["cut"] is False and said not in card(dms, w)


def test_fixed_reads_again_at_once_and_a_page_still_failing_gives_a_new_task(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.status = 500
    at = T0 + timedelta(days=1)
    for hours in (0, 1, 7):
        tick(dms, at + timedelta(hours=hours))
    item = task(dms, w, "dms-page-unreadable")
    dms.engine.claim(M(dms, "sam"), item["id"])
    dms.engine.decide(M(dms, "sam"), item["id"], "fixed", "")
    assert read(dms, w)["failures"] == 2 and read(dms, w)["check_asked"] is True
    tick(dms, at + timedelta(hours=7, minutes=20))   # read at once, though its backoff has not passed
    assert read(dms, w)["failures"] == 3 and len(runs(dms, "dms-page-unreadable", w)) == 2


# ------------------------------------------------------------------------------------------------------ the pass
def test_at_most_five_pages_are_read_in_one_pass_the_oldest_first(dms, site):
    ws = [watch(dms, site, title=f"Page {i}") for i in range(7)]
    tick(dms, T0)
    done = [w for w in ws if read(dms, w).get("checked_at")]
    assert len(done) == 5 and len(site.hits) == 5
    tick(dms, T0 + timedelta(minutes=15))
    assert all(read(dms, w).get("checked_at") for w in ws) and len(site.hits) == 7
    assert {w for w in ws if read(dms, w)["checked_at"].startswith("2026-12-08T17:15")} == set(ws) - set(done)


def test_every_read_is_on_the_track_without_its_query_or_text(dms, site):
    w = watch(dms, site)
    dms.update_record(M(dms, "sam"), w, {**read(dms, w), "address": site.url + "?token=abc"})
    tick(dms, T0)
    site.status = 500
    tick(dms, T0 + timedelta(days=1))
    got = reads(dms)
    assert [e["data"]["status"] for e in got] == [200, 500]
    assert all(e["data"]["path"] == f"{site.netloc}/solicitation" and e["data"]["actor"] == "tick:dms.watch-pages" for e in got)
    assert "abc" not in str([e["data"] for e in got]) and "Topic X" not in str([e["data"] for e in got])


def test_a_page_that_starts_answering_503_is_a_failed_read_never_a_change(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    before = read(dms, w)
    site.status = 503
    tick(dms, T0 + timedelta(days=1))
    got = read(dms, w)
    assert got["failures"] == 1 and "503" in got["check_error"]
    assert got["changes"] == 0 and got["fingerprint"] == before["fingerprint"] and got["diff"] == ""
    assert runs(dms, "dms-page-changed", w) == [] and not got.get("awaiting")


# ------------------------------------------------------------------------------------------------------ the card (#162)
def card(h, w) -> str:
    from nova.web.server import App
    html = str(App(h, dev=False).page_record({"me": M(h, "sam"), "query": {}, "path": f"/records/{w}"}, *w.split("/", 1)))
    return html.split("Watched page", 1)[1].split("</section>", 1)[0]


def test_the_card_keeps_the_last_good_read_apart_from_a_failed_attempt(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.status = 500
    tick(dms, T0 + timedelta(days=1, hours=2))
    got = card(dms, w)
    assert "Last read: Tue 8 Dec 2026, 13:00" in got            # the good read of the day before, not the failed one
    assert "Last attempt: Wed 9 Dec 2026, 15:00, failed" in got   # the try that failed, in the organization's time
    assert "Could not be read (1 in a row)" in got and " UTC" not in got


def test_a_page_never_read_well_says_so_and_does_not_claim_a_read(dms, site):
    site.status = 500
    w = watch(dms, site)
    tick(dms, T0)
    got = card(dms, w)
    assert "Last read:" not in got and "Not read yet: every attempt so far has failed." in got
    assert "Last attempt: Tue 8 Dec 2026, 13:00, failed" in got


def test_the_change_is_drawn_with_its_line_breaks_kept(dms, site):
    w = watch(dms, site)
    baseline(dms, w)
    site.stage, site.date = "Draft RFP", "2026-03-15"
    tick(dms, T0 + timedelta(days=1))
    got = card(dms, w)
    assert '<p class="sp-copy">' in got and "+Topic X: Draft RFP\n" in got   # the lines are separated by real new lines
    assert got.split("<code>", 1)[1].startswith("-Topic X: RFI\n-Closing date: ")   # no headings of a diff file
    assert got.count("Topic X: Draft RFP") == 2 and "What changed (- as it was, + as it is now):" in got   # drawn once, and in the button
    from nova.web import assets
    assert "white-space:pre-wrap" in assets.PANEL_CSS.split(".sp-copy code", 1)[1].split("}", 1)[0]
