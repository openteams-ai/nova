"""The access report (``/access``: who opened a record) is asked for by what people see: a record's key, its title, or its address
(nova/web/access_pages.py ``_reported``); and a record's own menu leads to it, for those who may read it. The boatyard is the
organization (una and finn own policy; bo and mel do not)."""

import html
import re

from conftest import dms_org, M, private, scheme_delete
from dmstree import doc, folder, ref
from test_access_tabs import _app, _get
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_rules import _file_of_ellen, _lockbox


def _ask(hub, mid, typed, app=None):
    import urllib.parse
    code, _, page = _get(app or _app(hub), mid, "/access?subject=" + urllib.parse.quote(typed))
    return code, html.unescape(page.decode())


def _reported(hub) -> list[str]:
    """The records whose report was run, as the track has them."""
    return [ev["subject"] for ev in hub.db.events.find({"action": "access.reported"}, sort="seq")]


def test_the_report_takes_a_key_in_any_case_an_address_and_a_title_only_one_record_has(yard):  # noqa: F811
    hub, ids = yard
    job, app = f"Job/{ids['Job']}", _app(hub)
    for typed in (ids["key"], ids["key"].lower(), job, "Replace the bilge pump", "replace the BILGE pump"):
        code, page = _ask(hub, "una", typed, app)
        assert code == 200 and "Download CSV" in page and "<h2>Replace the bilge pump</h2>" in page, typed
    assert _reported(hub) == [job] * 5
    code, page = _ask(hub, "una", job, app)       # come by a link, the box says what people see, and takes that again
    said = re.search(r'name="subject" value="([^"]*)"', page)[1]
    assert said == f"Replace the bilge pump · {ids['key']}"
    assert "<h2>Replace the bilge pump</h2>" in _ask(hub, "una", said, app)[1] and _reported(hub) == [job] * 7


def test_a_title_several_records_have_asks_which_one_and_reports_on_none_of_them(yard):  # noqa: F811
    hub, ids = yard
    mel, app = M(hub, "mel"), _app(hub)
    holder = {"reference": f"Holder/{ids['Holder']}"}
    twin = hub.create_record(mel, "Job", {"holder": holder, "what": "Replace the bilge pump", "asked": "2026-11-03", "stage": "estimating"})
    code, page = _ask(hub, "una", "Replace the bilge pump", app)
    assert code == 200 and "Which record do you mean?" in page and "Download CSV" not in page and not _reported(hub)
    for rid, key in ((ids["Job"], ids["key"]), (twin["id"], twin["meta"]["key"])):
        assert f'<a href="/access?subject=Job/{rid}">Replace the bilge pump · {key}</a>' in page
    assert "<h2>Replace the bilge pump</h2>" in _ask(hub, "una", twin["meta"]["key"], app)[1]
    assert _reported(hub) == [f"Job/{twin['id']}"]


def test_words_no_record_is_called_find_none_and_a_search_cut_short_takes_no_record_for_the_one(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    code, page = _ask(hub, "una", "Polish the binnacle", app)
    assert code == 200 and "No record is called 'Polish the binnacle'" in page and "Type/id" in page and "Download CSV" not in page
    code, page = _ask(hub, "una", "902 555 0142", app)      # words a record holds, and is not called by: offered, not taken
    assert "Which record do you mean?" in page and "Ida Rafuse" in page and not _reported(hub)
    monkeypatch.setattr(type(app), "REPORTED_MOST", 1)      # there may be another of the same title past what was looked through
    assert "Which record do you mean?" in _ask(hub, "una", "Replace the bilge pump", app)[1] and not _reported(hub)


def _none(page: str, typed: str) -> str:
    """The page of a lookup that found nothing, without the words that were typed: the same for every one."""
    assert f"No record is called {typed!r}" in page and "Download CSV" not in page
    return re.sub(r'nonce="[^"]*"', "", page.replace(typed, "..."))


def test_a_type_a_policy_owner_may_not_view_is_looked_up_as_what_is_not_there(yard):  # noqa: F811
    hub, ids = yard
    app = _app(hub)
    scheme_delete(hub, [t for t in hub.authz.read(obj="scheme:yardwork") if "yard-lead" in t[2]])
    una = M(hub, "una")
    assert not hub.allowed(una, "view", ("type", "Job")) and hub.is_policy_owner(una)
    nothing = _none(_ask(hub, "una", "Polish the binnacle", app)[1], "Polish the binnacle")
    for typed in (ids["key"], "Replace the bilge pump"):
        assert _none(_ask(hub, "una", typed, app)[1], typed) == nothing
    assert not _reported(hub)
    code, page = _ask(hub, "una", f"Job/{ids['Job']}", app)     # by its address the report runs, as it did; it names nothing
    assert code == 200 and "Download CSV" in page and "bilge pump" not in page and ids["key"] not in page
    assert "Ida Rafuse" in _ask(hub, "una", "", app)[1]         # whom the box suggests: a holder they may open
    scheme_delete(hub, [t for t in hub.authz.read(obj="scheme:berths") if "yard-lead" in t[2]])
    assert "Ida Rafuse" not in _ask(hub, "una", "", app)[1]


def test_what_is_kept_in_a_private_space_the_policy_owner_is_not_in_is_looked_up_as_what_is_not_there(hub):
    """The space, a folder and a document in it, by title and by key: the same words as for one that does not exist."""
    dms_org(hub)
    app = _app(hub)
    space = private(hub, hub.create_record(M(hub, "amara"), "Space", {**hub.space_defaults("Space"), "name": "Quarry survey"}), ["amara"])
    inside = [space, folder(hub, "amara", "Quarry soundings", space), doc(hub, "amara", "Quarry ledger", space)]
    assert hub.is_policy_owner(M(hub, "rana")) and all(hub.reach(M(hub, "rana")).keeps_from(ref(r)) for r in inside)
    nothing = _none(_ask(hub, "rana", "Quarry minutes", app)[1], "Quarry minutes")
    for rec in inside:
        key = hub.key_of(ref(rec))
        for typed in [t for t in (hub.title(hub.records.read(*ref(rec).split("/"))), key, key and key.lower()) if t]:
            assert _none(_ask(hub, "rana", typed, app)[1], typed) == nothing, typed
            assert _ask(hub, "amara", typed, app)[1].count("Download CSV") == 1, typed      # who is in it is given the report
    assert not hub.db.events.find({"action": "access.reported", "actor": "rana"})
    page = _ask(hub, "rana", ref(inside[2]), app)[1]             # by its address the report runs, as it did; it names nothing
    assert "Download CSV" in page and "Quarry" not in page


def test_a_record_a_directive_withholds_whole_is_not_found_by_its_key_nor_named(hub):
    app, whose = _app(hub), _file_of_ellen(hub)
    visit = ref(hub.records.search("Visit", subject=whose, limit=1)[0])
    key, title = hub.key_of(visit), hub.title(hub.records.read(*visit.split("/")))
    assert key and title and hub.is_policy_owner(M(hub, "amara")) and "Download CSV" in _ask(hub, "amara", key, app)[1]
    _lockbox(hub, whose, withhold_records=[{"reference": visit}])
    hub.restrictions.reset()
    assert _none(_ask(hub, "amara", key, app)[1], key) == _none(_ask(hub, "amara", "VIS-98765", app)[1], "VIS-98765")
    assert f'subject={visit}"' not in _ask(hub, "amara", title, app)[1]
    page = _ask(hub, "amara", visit, app)[1]                    # by its address the report runs, as it did; it names nothing
    assert "Download CSV" in page and f"<h2>{title}" not in page and f'value="{title}' not in page
    assert "Download CSV" in _ask(hub, "amara", whose, app)[1]  # the file it is in is reported on, as ever


def test_the_report_and_the_way_to_it_are_for_policy_owners_only(yard):  # noqa: F811
    hub, ids = yard
    app, job = _app(hub), f"Job/{ids['Job']}"
    link = f'<a href="/access?subject={job}">Who opened this</a>'
    at = app.record_href(job)
    assert link in _get(app, "una", at)[2].decode()
    for mid in ("bo", "mel"):
        code, _, page = _get(app, mid, at)
        assert code == 200 and "Who opened this" not in page.decode()
        for typed in (job, ids["key"], "Replace the bilge pump", "Polish the binnacle"):
            code, page = _ask(hub, mid, typed, app)
            assert code == 403 and "Replace the bilge pump" not in page and "No record is called" not in page
    assert not _reported(hub)
    assert hub.db.events.find_one({"action": "access.denied", "actor": "bo", "data.what": "report who accessed a file"})
