"""One idea, one name (UI plan 6.2): the glossary's "Not" words are not on the pages people read.

The main pages of the test-only neutral organization (a boatyard) and of the test-only field station (tests/packs/station:
document control, a briefing and two packs) are drawn as each of a few members, and what a page says (its markup without scripts, styles, stored data shown as written
and the builders' fold) is read for the words the glossary says not to use. The glossary is in docs/customizing.md.

The end walk (2026-12-11) found more words of the glossary's "Not" column, and engine ids and syntax, on the pages
(``WALK_WORDS``): the last tests below draw the pages it visited and refuse them.

Words checked, because each means only the thing the glossary names it for: the person who answers for a record is its
owner (not keeper, responsible member, who holds it, sponsor); a controlled issue is released on (not effective from,
in use from); a status is not retiring or retirement (it is proposed for withdrawal); an assignee is not who "holds" a task;
a move is not a transition; a read-only template is locked, not frozen; a count of records is not a count of items.

Words not checked, and why: state, step, stop, run and work are said in ordinary sentences and by the navigation ("Your
work", "Start work") as well as for what the glossary replaces; kind, page, item and package are ordinary words, and
package is also the glossary's own word for what a template makes; version is the number of a workflow or a type as well
as of a record; lead is a group's name (the HSE lead); parent, kept in and owned by occur on no page (they are in the
definitions' remarks, which no page shows);
 withdraw, supersede, discard and retire are the glossary's own statuses and verbs. One place keeps a checked word: a briefing's
and a pack's page of its workflow, whose table of statuses lists "Retiring", a status of the document lifecycle they inherit
and never take, which a type under another cannot reword (see NEVER_TAKEN); and the sentence on a package's document that says who holds the package (see PACKAGE_HOLDER)."""

import html
import re

import pytest

from conftest import M
from nova.groups import SPONSORS_ARE
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
import station
from station import firm  # noqa: F401  (the field station, on document control)


def submitted(h):
    """The station with its records made: a template and the handbook released, a folder, a site, a briefing (its draft waiting for the scout) and
    two packs made from it, one written by Ethan and one by Chloe. The briefing's ref."""
    from dmstree import folder
    station.released_template(h)
    station.release(h, f"Document/{ordinary_doc(h)['id']}")   # one ordinary document in force, with a revision and signatures
    folder(h, "priya", "Procedures", station.space(h))
    h.create_record(h.member("priya"), "Site", {"name": "North shore station", "identifier": "NSS", "responsible": "priya"})
    ref = station.briefing(h)
    station.pack(h, writer="ethan", title="North shore pack", briefing_ref=ref)
    station.pack(h, writer="chloe", title="South shore pack", briefing_ref=ref)
    return ref


def ordinary_doc(h):
    """The firm's one ordinary controlled document (the others are the documents of a template and of the packs)."""
    return next(d for d in h.records.search("Document", limit=None) if d["title"] == station.HANDBOOK)


def ethans(h):
    """The pack whose writer is Ethan."""
    return next(p for p in h.records.search("SitePack", limit=None) if p["writer"] == "ethan")


NOT = [r"keepers?", r"responsible members?", r"who holds it", r"held by", r"effective from", r"in use from", r"frozen",
       r"retiring", r"retirement", r"transitions?", r"sponsors?", r"sponsored", r"\d+ items?", r"change kind"]
NOT_RX = re.compile(r"\b(" + "|".join(NOT) + r")\b", re.I)


# A document of a package says where its package is and who holds it ("Part of GISP-1, with the writer (editable), held by Ethan
# Bouchard", nova/hub.py ``package_words``, which tests/test_package_folder.py pins as it is): the one place a checked word stays.
PACKAGE_HOLDER = re.compile(r"(Part of [^,]+, [^,]+ \((?:editable|locked)\)), held by [A-Z][\w'-]+(?: [A-Z][\w'-]+)*")


def visible(body: bytes) -> str:
    """What a page says: the markup without scripts, styles and the builders' fold (a policy owner's raw text of a
    condition), entities resolved; a page's own words in its attributes (titles, labels, placeholders) are said too. Not the name of
    the group Nova makes itself, Agent sponsors (#773), as the menu of whoever is in it has it."""
    text = body.decode("utf-8", "replace")
    text = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", text)
    text = re.sub(r'(?s)<details class="builders">.*?</details>', " ", text)
    text = re.sub(r"(?s)<pre\b.*?</pre>", " ", text)   # a record's stored data, as written (the History tab): its field names are keys
    said = " ".join(re.findall(r'(?:title|placeholder|aria-label|alt)="([^"]*)"', text))
    return PACKAGE_HOLDER.sub(r"\1", html.unescape(re.sub(r"<[^>]+>", " ", text) + " " + said)).replace(SPONSORS_ARE["name"], "")


# A briefing's and a pack's page of its workflow lists the statuses of the document lifecycle they inherit and never take, and
# a type under another cannot word an inherited status (its lifecycle is Document's), so "Retiring" stays there.
NEVER_TAKEN = re.compile(r"/records/(Briefing|SitePack)/[^/?]+/workflow")


def leaks(app, members, urls) -> dict:
    """{word: the places it was said (up to three)}, for every page of ``urls`` drawn as each of ``members``."""
    found, bad = {}, []
    for who in members:
        for url in urls:
            code, _headers, body = app.handle("GET", url, {"cookie": f"nova_as={who}"}, b"")
            if code >= 500:
                bad.append(f"{code} {url} as {who}")
            for m in NOT_RX.finditer(visible(body)):
                if m.group(1).lower() == "retiring" and NEVER_TAKEN.match(url):
                    continue
                places = found.setdefault(m.group(1).lower(), [])
                if len(places) < 3 and f"{url} as {who}" not in places:
                    places.append(f"{url} as {who}")
    assert bad == []
    return found


MAIN = ["/", "/board", "/runs", "/start", "/workflows", "/records", "/team", "/settings", "/modules", "/define/types",
        "/define/views", "/define/skills", "/create", "/me/settings"]


def test_the_main_pages_of_the_boatyard_say_none_of_the_glossary_s_not_words(yard):  # noqa: F811
    from nova.web.server import App
    hub, ids = yard
    app = App(hub, dev=True)
    urls = list(MAIN) + ["/workflows/yard-job", "/views/yard-board"]
    for rtype in ("Holder", "Job", "Haulout", "Vessel", "Survey"):
        urls += [f"/records/{rtype}", f"/records/{rtype}/{ids[rtype]}", f"/records/{rtype}/{ids[rtype]}/workflow",
                 f"/records/{rtype}/{ids[rtype]}/journey", f"/records/{rtype}/{ids[rtype]}?tab=signatures"]
    urls += [f"/items/{i}" for i in ids["items"]] + [f"/runs/{ids['run']}"]
    members = [m["id"] for m in hub.pack.members if m.get("kind", "person") == "person"]
    assert leaks(app, members, urls) == {}


def test_the_main_pages_of_the_field_station_say_none_of_the_glossary_s_not_words(firm):  # noqa: F811
    from nova.web.server import App
    ref = submitted(firm)
    app = App(firm, dev=True)
    urls = list(MAIN) + ["/views/station-briefings", "/views/station-packs"]
    for w in firm.workflows():
        urls.append(f"/workflows/{w['row']['workflow_id']}")
    for rtype in ("Document", "DocumentFolder", "Space", "Briefing", "SitePack", "Site"):
        urls.append(f"/records/{rtype}")
        for rec in firm.records.search(rtype, limit=3):
            base = f"/records/{rtype}/{rec['id']}"
            urls += [base, f"{base}/workflow", f"{base}/journey", f"{base}?tab=signatures", f"{base}?tab=history"]
    assert ref and len(urls) > 60
    assert leaks(app, ["priya", "ethan", "daniel", "jacob"], urls) == {}


# ------------------------------------------------------------------------------------------------ UI plan 6.1
def page(app, who, url):
    code, _headers, body = app.handle("GET", url, {"cookie": f"nova_as={who}"}, b"")
    assert code == 200, (code, url)
    return body.decode()


def test_a_workflow_page_says_a_condition_in_words_and_only_a_policy_owner_may_open_its_text_under_for_builders(firm):  # noqa: F811
    from nova.web.server import App
    app = App(firm, dev=True)
    assert firm.is_policy_owner(firm.member("sophie")) and not firm.is_policy_owner(firm.member("ethan"))
    for url in ("/workflows/dms-document", "/records/Document/" + firm.records.search("Document", limit=1)[0]["id"] + "/workflow"):
        everyone = page(app, "ethan", url)
        said = visible(everyone.encode())   # what is read: the page also carries the graph's data, as scripts do
        assert "record.status" not in said and "run.start_state" not in said and "For builders" not in said, url
        assert re.search(r"only when the controlled document is Proposed for withdrawal", re.sub(r"\s+", " ", said)), url   # in words, by the status's name
        owner = page(app, "sophie", url)
        folded = [html.unescape(f) for f in re.findall(r'(?s)<details class="builders">(.*?)</details>', owner)]
        assert folded and any("record.status == 'retiring'" in f for f in folded), url
        assert "For builders" in owner
        assert "record.status ==" not in visible(owner.encode()), url   # outside the fold, even a policy owner reads words


def test_a_signature_is_said_as_who_signs_what_and_when_in_words(firm):  # noqa: F811
    from nova.web.server import App
    app = App(firm, dev=True)
    doc = firm.record_type("Document")
    assert [app._signs_in_words(doc, g) for g in doc.signatures] == [
        "Anyone signs “I have read and understood this document” while it is released"]
    both = app._signs_in_words(doc, {"roles": ["station-lead", "document-controller"], "meaning": "I agree", "states": ["review", "released"]})
    assert both == "An HSE lead or a document controller signs “I agree” while it is in review or released"
    # a briefing is closed by its own signature (the lead's decision at its close), never read and understood by anyone
    briefing = firm.record_type("Briefing")
    assert not any("read and understood" in app._signs_in_words(briefing, g) for g in briefing.signatures)
    wf = firm.workflow("station-brief")[0]
    assert {s.meaning for s in wf.steps if s.kind == "gate"} >= {"I close this briefing"}


def test_a_record_shows_one_number_for_its_issue_a_revision_where_its_type_has_them(firm):  # noqa: F811
    from nova.web.server import App
    submitted(firm)
    app = App(firm, dev=True)
    doc = ordinary_doc(firm)
    shown = page(app, "priya", f"/records/Document/{doc['id']}")
    assert "<th>Revision</th>" in shown and "<th>Version</th>" not in shown
    signed = page(app, "priya", f"/records/Document/{doc['id']}?tab=signatures")
    assert "<th>Revision</th>" in signed and "<th>Version</th>" not in signed and not re.search(r"<td>v\d+</td>", signed)
    briefing = firm.records.search("Briefing", limit=1)[0]
    assert "<th>Revision</th>" not in page(app, "priya", f"/records/Briefing/{briefing['id']}")   # a briefing is not numbered by revision


def test_a_wait_for_the_scout_reads_waiting_for_the_gis_scout_agent(firm):  # noqa: F811
    from nova.web.server import App
    ref = station.briefing(firm)
    app = App(firm, dev=True)
    shown = page(app, "priya", f"/records/{ref}")
    waits = html.unescape(re.sub(r"<[^>]+>", "", shown.split('class="wfs-waits">', 1)[1].split("</p>", 1)[0]))
    assert "Waiting for the GIS scout agent" in waits, waits


# ------------------------------------------------------------------------------------------ the end walk's findings (2026-12-11)
# Words the walk found on screen that the glossary (docs/plans/ui-review-fixes.md 6.1, 6.2) keeps off it: the glossary's
# "Not" column as the pages said it, and engine ids and syntax where a sentence belongs.
WALK_WORDS = [r"Kept with", r"[Dd]ata class(es)?", r"holds '", r"Waiting:\s*Now", r"given, not yet taken", r"Its package left review",
              r"To keep or drop", r"One workflow, by step", r"Kind of\b", r"A kind of\b", r"Only its kinds", r"[Pp]ropose[d]? retiring",
              r"record\.update", r"dms\.notify", r"dms\.ask-trainees", r"type:Document", r"@in_use", r"T1-12", r"HFM-12",
              r"comes from its pack", r"\bkey = ", r"leave_out", r"state it began in", r"by id, e\.g", r"Not recorded",
              r"on the base organization"]
WALK_RX = re.compile("(" + "|".join(WALK_WORDS) + ")")   # as written: "a kind of file" is an ordinary sentence


def said_on(app, who, url):
    code, _headers, body = app.handle("GET", url, {"cookie": f"nova_as={who}"}, b"")
    assert code == 200, (code, url, who)
    return visible(body), body.decode("utf-8", "replace")


def test_the_pages_the_walk_visited_say_none_of_the_words_it_found(firm):  # noqa: F811
    from nova.web.server import App
    submitted(firm)
    app = App(firm, dev=True)
    doc = ordinary_doc(firm)
    prop = ethans(firm)
    urls = [(who, url) for who in ("priya", "ethan") for url in (
        f"/records/Document/{doc['id']}", f"/records/Document/{doc['id']}?tab=history", f"/records/Document/{doc['id']}/workflow",
        f"/records/SitePack/{prop['id']}", f"/records/SitePack/{prop['id']}?tab=links",
        "/records/Document/new", "/records", "/runs", "/board", "/views/station-packs", "/search", "/start")]
    urls += [("sophie", url) for url in (
        "/workflows/dms-document", "/define/types/Site", "/define/types/Site/edit",
        "/define/types/Document/edit", "/settings", "/settings/organization", "/settings/access", "/settings/access?by=group", "/team",
        "/team/scout")]   # the Roles and Access classes pages are gone: the one page of who may do what is walked
    found = {}
    for who, url in urls:
        said, _raw = said_on(app, who, url)
        for m in WALK_RX.finditer(said):
            found.setdefault(m.group(1).lower(), []).append(f"{url} as {who}")
    assert found == {}


def test_no_record_page_numbers_an_issue_twice_and_the_runs_list_shows_who_started_work_by_name(firm):  # noqa: F811
    from nova.web.server import App
    submitted(firm)
    app = App(firm, dev=True)
    doc = ordinary_doc(firm)
    prop = ethans(firm)
    for url in (f"/records/Document/{doc['id']}", f"/records/SitePack/{prop['id']}"):
        _said, raw = said_on(app, "priya", url)
        assert "<th>Version</th>" not in raw and "<th>Kept with</th>" not in raw, url
    _said, runs = said_on(app, "priya", "/runs")
    assert not re.search(r'<span class="muted">v\d+</span>', runs)   # no version after a workflow's name
    assert "<th>Started by</th>" in runs


def test_the_workflow_page_says_a_condition_by_its_status_name_and_an_automation_in_words(firm):  # noqa: F811
    from nova.web.assets import JS as js
    from nova.web.server import App
    app = App(firm, dev=True)
    _said, raw = said_on(app, "sophie", "/workflows/dms-document")
    assert "status is retiring" not in raw and "Proposed for withdrawal" in raw   # the graph's words come from the page, by the status's name
    assert '"record.update": "Changes the record"' in js and "actionName(a.action)" in js   # an automation's box says what it does, not its action's id


def test_a_key_that_is_not_a_key_is_told_in_json_not_in_the_older_toml():
    from nova import schema
    with pytest.raises(Exception) as err:
        schema.parse('id = "X"\nscheme = "x"\nkey = "bad key!"\n')
    said = " ".join(getattr(err.value, "problems", None) or [str(err.value)])
    assert '{"from": "project.code"}' in said and "key = {" not in said, said


def test_typing_a_key_in_the_search_box_suggests_that_record_first(firm):  # noqa: F811
    from nova.web.server import App
    submitted(firm)
    app = App(firm, dev=True)
    prop = ethans(firm)
    key = firm.db.records.find_one({"_id": f"SitePack/{prop['id']}"}, fields=["key"])["key"]   # GISP-1
    code, _h, body = app.handle("GET", f"/search/suggest?q={key}", {"cookie": "nova_as=ethan"}, b"")
    first = body.decode().split("</a>", 1)[0]
    assert code == 200 and f"/records/SitePack/{prop['id']}" in first, (key, first)


def test_typing_a_key_in_the_search_box_suggests_nothing_to_a_member_who_may_not_read_that_record(firm):  # noqa: F811
    from nova.web.server import App
    submitted(firm)
    app = App(firm, dev=True)
    prop = ethans(firm)
    key = firm.db.records.find_one({"_id": f"SitePack/{prop['id']}"}, fields=["key"])["key"]
    jacob = firm.member("jacob")   # holds nothing of the station's work
    assert not firm.allowed(jacob, "view", ("scheme", "station")) and firm.find_key(jacob, key) is None
    code, _h, body = app.handle("GET", f"/search/suggest?q={key}", {"cookie": "nova_as=jacob"}, b"")
    assert code == 200 and f"SitePack/{prop['id']}" not in body.decode() and key not in body.decode()
    code, _h, body = app.handle("GET", f"/search/suggest?q={key}", {"cookie": "nova_as=ethan"}, b"")
    assert f"/records/SitePack/{prop['id']}" in body.decode()   # the member it is for still gets it


def test_a_missing_record_is_a_404_in_words_with_no_address(firm):  # noqa: F811
    from nova.web.server import App
    app = App(firm, dev=True)
    code, _h, body = app.handle("GET", "/records/NoSuchType/abc", {"cookie": "nova_as=priya"}, b"")
    assert code == 404 and "This record is not there." in body.decode()
    code, _h, body = app.handle("GET", "/records/SitePack/doesnotexist", {"cookie": "nova_as=priya"}, b"")
    text = html.unescape(body.decode())
    assert code == 404 and "That GIS pack is not there." in text and "SitePack/doesnotexist is" not in text and "there is no SitePack" not in text


def test_an_agent_s_page_tells_each_action_in_words_with_no_json(firm):  # noqa: F811
    from nova.web.server import App
    submitted(firm)
    app = App(firm, dev=True)
    _said, raw = said_on(app, "sophie", "/team/scout")   # a member's actions list only for them and those who administer members or policy: the managing director
    assert "Recent actions" in raw and "<pre>" not in raw and "<summary class=\"meta\">Details</summary>" not in raw


def _actions_of_ethan(firm, batch, data):
    """The Recent actions of Ethan's page as sophie (the managing director) reads them, after an event of his with ``data`` that
    answers an earlier one of his: (the table's html, the earlier event's number)."""
    from nova.web.server import App
    ethan = firm.member("ethan")
    first = firm.track.append(ethan, "record.updated", batch, data={})
    firm.track.append(ethan, "agent.sources", batch, cause=first, data=data)
    code, _h, body = App(firm, dev=True).handle("GET", "/team/ethan", {"cookie": "nova_as=sophie"}, b"")
    page = body.decode()
    assert code == 200 and "<h2>Recent actions</h2>" in page
    return page.split("<h2>Recent actions</h2>", 1)[1], first


def test_an_agent_s_searched_documents_are_each_a_record_by_its_title_and_the_part_not_a_key_with_its_id_stripped(firm):  # noqa: F811
    batch = submitted(firm)
    title = firm.title(firm.records.read(*batch.split("/", 1)))
    table, _first = _actions_of_ethan(firm, batch, {"tool": "sources_search", "query": "x",
                                                    "passages": [f"{batch}#file:0123456789abcdef", f"{batch}#topics"]})
    line = re.search(r"<li><span class=\"muted\">Passages:</span>(.*?)</li>", table, re.S).group(1)
    assert f'<a href="/records/{batch}">{html.escape(title)}</a>' in line      # the record, linked by its title
    assert "(a file)" in line or ".xlsx" in line or ".docx" in line            # and which part of it
    assert "#" not in line and "Briefing/" not in line.replace(f"/records/{batch}", "")   # never "Briefing/#file:"


def test_an_agent_s_output_on_its_page_is_said_without_markdown_marks(firm):  # noqa: F811
    batch = submitted(firm)
    table, _first = _actions_of_ethan(firm, batch, {"tool": "sources_search",
                                                    "output": {"body": "## Technical objectives\n- first **bold** point\n- second"}})
    line = re.search(r"<li><span class=\"muted\">Output:</span>(.*?)</ul></li>", table, re.S).group(1)
    assert re.search(r"<h\d[^>]*>Technical objectives</h\d>", line)   # a heading, a list: formatted, not marks
    assert "<li>first <strong>bold</strong> point</li>" in line and "<li>second</li>" in line
    assert "##" not in line and "**" not in line and "- first" not in line


def test_the_because_column_says_what_the_event_answered_in_words_and_links_it(firm):  # noqa: F811
    batch = submitted(firm)
    table, first = _actions_of_ethan(firm, batch, {"tool": "sources_search", "query": "x"})
    cell = re.search(r'<td class="muted"><a href="/track/%d">(.*?)</td>' % first, table, re.S)
    assert cell and cell.group(1).startswith("Record updated</a>"), table
    assert f'<td class="muted">#{first}</td>' not in table                       # not the bare number
    assert f'/records/{batch}' in cell.group(1)                                  # and what it was about, linked


def test_a_pack_names_its_briefing_in_its_header_and_not_again_under_linked_here(firm):  # noqa: F811
    from nova.web.server import App
    batch = submitted(firm)
    prop = ethans(firm)
    app = App(firm, dev=True)
    url = f"/records/SitePack/{prop['id']}"
    _said, page = said_on(app, "ethan", url)
    assert f'<span class="rs-item rs-back">' in page and f'href="/records/{batch}"' in page   # the header names it
    assert 'id="link-Briefing"' not in page and f"/records/Briefing?linked=" not in page
    _said, linked = said_on(app, "ethan", url + "?tab=links")
    assert f'href="/records/{batch}"' in linked.split('id="tab-links"', 1)[1]        # the Linked tab still lists it
