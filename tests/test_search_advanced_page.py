"""The advanced search page (``/search/advanced``): the address is the query, what is wrong with one is said at its place,
the total and the pages, the columns chosen, the export, and the way there from the plain search and from a list. Each is
asked again by a second person who may read less: they see fewer, count fewer, and are told of nothing they may not read."""
import csv
import html
import io
import re
import urllib.parse

import pytest

from conftest import M
from nova import listing, query, schema
from nova.web import search_pages
from nova.web.server import App
from test_listing import _customers, _lockbox, chores  # noqa: F401 - a fixture
from test_web import token


@pytest.fixture
def app(chores):
    app = App(chores, dev=False)
    keys: dict[str, str] = {}

    def get(who: str, path: str, **q):
        keys[who] = keys.get(who) or token(chores, who)
        code, headers, body = app.respond("GET", path + ("?" + urllib.parse.urlencode(q) if q else ""),
                                          {"authorization": f"Bearer {keys[who]}"}, b"")
        app.headers = dict(headers)
        return code, body.decode()
    app.get = get
    return app


def names(page: str) -> list[str]:
    """The records of the results, in order."""
    table = re.search(r'<div class="tablewrap"><table><tr><th>Key.*?</table>', page, re.S)
    return re.findall(r'<td><a href="/records/[^"]+">([^<]+)</a></td>', table.group(0)) if table else []


def heads(page: str) -> list[str]:
    table = re.search(r'<div class="tablewrap"><table>(<tr><th>Key.*?</tr>)', page, re.S)
    return re.findall(r"<th>([^<]*)</th>", table.group(1)) if table else []


def total(page: str) -> str:
    found = re.search(r'<p class="q-count"[^>]*>(.*?)</p>', page, re.S)
    return re.sub(r"<[^>]+>", "", found.group(1)) if found else ""


def wrong(page: str) -> tuple[str, str] | None:
    """What is said to be wrong with the query, and the text that is marked."""
    found = re.search(r'id="q-error" role="alert"><p>(.*?)</p>.*?<mark>(.*?)</mark>', page, re.S)
    return (html.unescape(re.sub(r"<[^>]+>", "", found.group(1))), html.unescape(re.sub(r"<[^>]+>", "", found.group(2)))) if found else None


def test_the_address_is_the_query_and_the_page_lists_what_it_finds_with_the_total_and_the_columns(app, chores):
    asked = "type = Chore AND status = open ORDER BY title"
    code, page = app.get("amara", "/search/advanced", q=asked)
    assert code == 200 and names(page) == ["A", "D", "F"] and total(page) == "3 records."
    assert f'>{html.escape(asked, quote=False)}</textarea>' in page            # the box has the query
    own = [f["label"] for f in schema.list_columns(chores.record_type("Chore"))]
    assert len(own) >= 3 and heads(page) == ["Key", "Chore", *own]              # the columns the type's own list has
    chosen = app.get("amara", "/search/advanced", q=asked, cols="points,due,updated")[1]
    assert heads(chosen) == ["Key", "Chore", "Points", "Due", "Updated"] and "2026-01-10" in chosen
    assert heads(app.get("amara", "/search/advanced", q="updated >= 2020-01-01")[1])[:3] == ["Key", "Record", "Type"]
    odd = app.get("amara", "/search/advanced", q=asked, cols="points,colour")[1]
    assert heads(odd) == ["Key", "Chore", "Points"] and "No field <code>colour</code> on Chore: that column is left out" in odd
    # the columns form is an address like any other, in the order they were in
    app.get("amara", "/search/advanced", **{"q": asked, "cols": "points", "pick": "1", "col.due": "1", "col.points": "1"})
    assert urllib.parse.unquote_plus(app.headers["Location"]) == f"/search/advanced?q={asked}&cols=points,due"
    # nothing asked: the box and how to write a query, whose examples can be run as they are
    code, page = app.get("jo", "/search/advanced")
    assert code == 200 and names(page) == [] and total(page) == "" and "state_changed" not in page and "Dossier" not in page
    runs = [html.unescape(x) for x in re.findall(r'<td><a href="(/search/advanced\?q=[^"]+)"><code>', page)]
    assert len(runs) >= 3 and all(wrong(app.get("jo", href)[1]) is None for href in runs)


def test_one_more_column_leaves_the_others_where_they_were(app):
    page = app.get("amara", "/search/advanced", q="type = Chore")[1]
    form = re.search(r'<details class="q-cols">.*?</details>', page, re.S).group(0)
    sent = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form)}
    ticked = re.findall(r'name="(col\.[^"]+)" value="1" checked', form)
    assert len(ticked) >= 3 and "col.points" not in ticked and 'name="col.points"' in form
    app.get("amara", "/search/advanced", **sent, **dict.fromkeys([*ticked, "col.points"], "1"))   # as the browser sends it
    assert heads(app.get("amara", app.headers["Location"])[1]) == [*heads(page), "Points"]


def test_a_query_that_cannot_be_read_is_said_in_words_at_its_place_and_lists_nothing(app):
    for asked, said, marked in (
            ("type = Chore AND state in (", "The list is not closed: a ) is missing.", "here"),
            ("type = Chore AND colour = red", "No field colour on Chore.", "colour"),
            ("type = Chore AND\r\npoints = <b>x</b>", "Unexpected '<' in the query.", "<"),
            ("type = Chore AND due <= soon", "Due: 'soon' is not a date (write it 2026-01-31).", "soon"),
            ("type = Chore AND state_changed > today", "Unexpected", "x"),
            ('title = "open', "A quote is not closed.", '"')):
        code, page = app.get("amara", "/search/advanced", q=asked)
        assert code == 200 and names(page) == [] and total(page) == ""
        if "state_changed" in asked:  # not in the language yet, and never offered: only said of one who writes it
            assert wrong(page)[1] == "state_changed"
            continue
        assert wrong(page) == (said, marked), asked
        assert 'aria-invalid="true"' in page and 'aria-describedby="q-error q-hint"' in page
        assert "<b>x</b>" not in page and "/search/advanced/export" not in page
    code, page = app.get("amara", "/search/advanced", q="type = Chore", page="x")
    assert code == 200 and len(names(page)) == 6


def test_pages_follow_on_with_no_record_twice_or_left_out(app, monkeypatch):
    monkeypatch.setattr(search_pages, "PAGE", 2)
    asked = "type = Chore ORDER BY status"        # three share a state: the order must still be one order
    seen, href = [], "/search/advanced?" + urllib.parse.urlencode({"q": asked, "cols": "points"})
    for n in (1, 2, 3):
        page = app.get("amara", href)[1]
        seen += names(page)
        assert total(page) == f"6 records, {2 * n - 1} to {2 * n} on this page." and f"Page {n} of 3" in page
        assert heads(page)[-1] == "Points" and ('rel="prev"' in page) == (n > 1)
        nxt = re.search(r'rel="next" href="([^"]+)"', page)
        assert bool(nxt) == (n < 3)
        href = html.unescape(nxt.group(1)) if nxt else ""
    assert sorted(seen) == ["A", "B", "C", "D", "E", "F"] and seen[-1] == "C"
    beyond = app.get("amara", "/search/advanced", q=asked, page="9")[1]
    assert names(beyond) == [] and "Nothing is on page 9" in beyond and 'rel="next"' not in beyond


def test_the_export_has_the_records_and_the_columns_of_the_page(app, chores, monkeypatch):
    asked = "type = Chore AND points >= 1 ORDER BY points DESC"
    page = app.get("amara", "/search/advanced", q=asked, cols="points,due")[1]
    href = html.unescape(re.search(r'href="(/search/advanced/export\?[^"]+)"', page).group(1))
    dialog = app.get("amara", href)[1]
    assert "Export the 4 records this search finds" in dialog
    file = html.unescape(re.search(r'href="(/search/advanced/export\?[^"]*format=csv[^"]*)"', dialog).group(1))
    code, body = app.get("amara", file)
    got = list(csv.reader(io.StringIO(body.lstrip("\ufeff"))))
    assert code == 200 and [r[0] for r in got[1:]] == names(page) == ["B", "C", "A", "D"]
    assert got[0][:3] == ["Chore", "Points", "Due"] and got[1][1:3] == ["8", "2026-02-01"]
    for i in range(search_pages.PAGE):             # more than a page of results: the file has the pages after it too
        chores.create_record(M(chores, "amara"), "Chore", {"title": f"More {i}", "points": 1})
    assert len(names(app.get("amara", "/search/advanced", q=asked)[1])) == search_pages.PAGE
    assert len(list(csv.reader(io.StringIO(app.get("amara", file)[1])))) == 1 + 4 + search_pages.PAGE
    monkeypatch.setattr(query, "MAX_LIMIT", 3)     # no more than a page of the language at a time: all of a type is a bulk export
    assert "Export the first 3 records" in app.get("amara", href)[1]
    assert len(list(csv.reader(io.StringIO(app.get("amara", file)[1])))) == 4
    assert wrong(app.get("amara", "/search/advanced/export", q="type = Chore AND colour = red", format="csv")[1])


def test_who_may_read_less_sees_fewer_counts_fewer_and_is_told_of_nothing_more(app, chores):
    amara = M(chores, "amara")
    p1, p2 = _customers(chores)
    for n, p in (("One", p1), ("Two", p1), ("Three", p2)):
        chores.create_record(amara, "Chore", {"title": n, "memo": "flywheel", "cost": "77.00", "customer": {"reference": p}})
    chores.create_record(amara, "Dossier", {"title": "Flywheel dossier"})
    _lockbox(chores, p1, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    asked = {"q": 'text ~ "flywheel"', "cols": "updated"}
    full, less = app.get("amara", "/search/advanced", **asked)[1], app.get("jo", "/search/advanced", **asked)[1]
    kept = "Chore, restricted at the customer&#x27;s request"    # to who may read it too: a list names it so to everyone
    assert sorted(names(full)) == [kept, kept, "Dossier", "Three"] and total(full) == "4 records."
    assert names(less) == ["Three"] and total(less) == "1 record."                          # the same address
    assert "Dossier" not in less and "restricted at" not in less    # nor that anything was kept from them
    file = app.get("jo", "/search/advanced/export", **asked, format="csv")[1]
    assert "Three" in file and "dossier" not in file.lower() and len(file.strip().splitlines()) == 2
    assert "Export the 1 record this" in app.get("jo", "/search/advanced/export", **asked)[1]

    def same(hidden: str, invented: str, a: str, b: str, path="/search/advanced", **more):
        """What jo is told of ``a``, which is there and not theirs, and of ``b``, which nothing is called, but for the name."""
        one, two = (app.get("jo", path, q=x, **{k: v.replace("@", n) for k, v in more.items()})[1] for x, n in ((hidden, a), (invented, b)))
        strip = re.compile(r'<nav class="side.*?</nav>|csrf[^>]*|nonce="[^"]*"', re.S)
        assert strip.sub("", one).replace(a, b) == strip.sub("", two), a
        return one
    said = same("type = Dossier", "type = Dossiex", "Dossier", "Dossiex")
    assert wrong(said) == ("No type 'Dossier'.", "Dossier")
    said = same("type = Chore AND cost > 5", "type = Chore AND cosx > 5", "cost", "cosx")
    assert wrong(said) == ("No field cost on Chore.", "cost")
    said = same("type = Chore ORDER BY cost", "type = Chore ORDER BY cosx", "cost", "cosx")
    assert wrong(said)[1] == "cost"
    said = same("type = Chore", "type = Chore", "cost", "cosx", cols="points,@")
    assert "No field <code>cost</code> on Chore" in said and "77.00" not in said and 'name="col.cost"' not in said
    same("type = Chore AND cost", "type = Chore AND cosx", "cost", "cosx", path="/search/advanced/suggest")
    same("type = Chore AND cost > 5", "type = Chore AND cosx > 5", "cost", "cosx", path="/search/advanced/build", draw="1")
    assert "Cost" in heads(app.get("amara", "/search/advanced", q="type = Chore", cols="cost")[1])


def test_a_search_stopped_for_its_time_says_so_and_how_to_narrow_it(app, monkeypatch):
    from nova.records import TooCostly

    def slow(*a, **k):
        raise TooCostly(2000)
    monkeypatch.setattr(query, "run", slow)
    code, page = app.get("amara", "/search/advanced", q="type = Chore")
    assert code == 200 and "This search took longer than 2 seconds, so it was stopped and nothing is listed" in page and names(page) == []
    assert "nothing was exported" in app.get("amara", "/search/advanced/export", q="type = Chore", format="csv")[1]


def test_the_plain_search_is_as_it_was_with_one_quiet_line_more(app, chores):
    code, page = app.get("amara", "/search", q="later")
    ref = chores.search_records(M(chores, "amara"), "Chore", text="later")[0]["id"]
    block = f'<h2>Records</h2><ul><li><a href="/records/Chore/{ref}">E</a> <span class="muted">Chore</span></li></ul>'
    line = ('<p class="muted small"><a href="/search/advanced?q=text+~+%22later%22">Advanced search</a>: ask by type, field, '
            'state and date</p>')
    assert code == 200 and block + line in page and "q-form" not in page
    page = app.get("amara", "/search", q="zzzzqq")[1]
    assert "Nothing matches &ldquo;zzzzqq&rdquo;. Check the spelling, or search by a key, a name or another word of the title." in page
    page = app.get("amara", "/search")[1]
    assert "Type a name, a title or a key (like ENG-12) in the box above to find people, records and work.</p>" in page
    assert names(app.get("amara", "/search/advanced", q='text ~ "later"')[1]) == ["E"]


def test_a_list_opens_as_the_query_that_finds_the_same_records(app, chores):
    for asked in ({"f.status": "open"}, {"f.status": "!open,review", "sort": "-due"}, {"f.due": "2026-01-11..2026-02-01", "sort": "title"},
                  {"f.due": "!2026-01-11..2026-02-01", "sort": "title"}, {"f.assignee": "none", "sort": "title"},
                  {"f.labels": "!none"}, {"f.seen": "2026-02-01"}, {"f.assignee": "me"}, {"f.points": "3,8", "sort": "-points"},
                  {"q": "later"}):
        page = app.get("amara", "/records/Chore", **{**asked, "as": "list"})[1]
        href = html.unescape(re.search(r'<a href="([^"]+)">Open as a query</a>', page).group(1))
        opened = app.get("amara", href)[1]
        assert wrong(opened) is None, (asked, href)
        lst = listing.parse(chores, M(chores, "amara"), chores.record_type("Chore"), asked)
        recs = chores.search_records(M(chores, "amara"), "Chore", limit=None, match=lst.match, order=lst.order, text=asked.get("q"))
        assert names(opened) == [r["title"] for r in recs], (asked, href)


def test_the_form_writes_the_query_and_draws_the_controls_that_fit(app):
    draw = app.get("amara", "/search/advanced/build", draw="1", type="Chore", f0="status", o0="=", v0="review", f1="due", o1="<=", v1="today - 7d",
                   s0="due", d0="desc")[1]
    assert 'data-q="type = Chore AND status = review AND due &lt;= today - 7d ORDER BY due DESC"' in draw
    assert '<option value="review" selected>' in draw and '<option value="open">' in draw     # a list to pick the value from
    assert 'name="f2"' in draw and "2026-01-31 or today - 7d" in draw                       # one more to fill in, and a hint
    app.get("amara", "/search/advanced/build", type="Chore", f0="points", o0=">", v0="3", f1="memo", o1="is empty", join="any", cols="due")
    assert urllib.parse.unquote_plus(app.headers["Location"]) == \
        "/search/advanced?q=type = Chore AND (points > 3 OR memo is empty)&cols=due&build=1"
    said = app.get("amara", "/search/advanced/build", type="Chore", f0="title", o0="=", v0="a \"b\" it's")[1]
    assert "A value cannot hold both kinds of quote." in said and "a &quot;b&quot; it&#x27;s" in said
    page = app.get("amara", "/search/advanced", q="type = Chore AND NOT points = 3")[1]
    assert "This query says more than the form can show" in page
    less = app.get("jo", "/search/advanced/build", draw="1", type="Chore")[1]
    assert 'value="cost"' not in less and 'value="cost"' in app.get("amara", "/search/advanced/build", draw="1", type="Chore")[1]
    assert "Dossier" not in less


def test_the_longest_a_search_may_take_is_set_on_the_organization_s_settings_page(app, chores):
    def field(page):
        return re.search(r'name="search_seconds" min="1" max="30" value="([^"]*)"', page).group(1)
    key = {"authorization": f"Bearer {token(chores, 'rana')}", "content-type": "application/x-www-form-urlencoded"}

    def save(seconds):
        code, _, body = app.respond("POST", "/settings/organization", key, urllib.parse.urlencode(
            {**{k: chores.organization.get(k) or "" for k in ("name", "timezone", "escalation_role")}, "search_seconds": seconds}).encode())
        return code, body.decode()
    assert field(app.get("rana", "/settings/organization")[1]) == "2"
    code, page = save("9")
    assert code == 200 and field(page) == "9" and chores.search_ms() == 9000
    code, page = save("90")
    assert code == 422 and "search_seconds: a whole number from 1 to 30" in page and chores.search_ms() == 9000
    assert save("")[0] == 200 and chores.search_ms() == 2000                      # emptied: as it was to begin with
