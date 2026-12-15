"""The History tab of a record (``HistoryPages``): a table of Date, Actor, Change, Initial value and End value, newest first,
a body for each write, filtered and paged by the server (so it works without script), with the record nested by stage as its
second view. Walked on the boatyard copy of tests/test_history_rows.py (an ``Entry`` type with a field of its own scheme)."""

import html
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from conftest import M
from nova.web.server import App, make_handler
from test_history_rows import ann, made, yard  # noqa: F401 - the fixture
from test_web import call, token


@pytest.fixture
def web(yard):  # noqa: F811
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(yard, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def history(web, hub, who, ref, query=""):
    return call(web, "GET", f"/records/{ref}?tab=history{query}", token(hub, who))[1]


def table(page: str) -> str:
    got = re.search(r"<table class=.history-table.>.*?</table>", page, re.S)
    return got.group(0) if got else ""


def cells(page: str) -> list[list[str]]:
    """Each row of the table as its cells' words (a line break is a newline), in the order the page gives them."""
    out = []
    for tr in re.findall(r"<tr>(.*?)</tr>", table(page), re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if tds:
            out.append(["\n".join(" ".join(line.split()) for line in html.unescape(re.sub(r"<[^>]+>", " ", c.replace("<br>", "\n"))).split("\n"))
                        for c in tds])
    return out


def changes(page: str) -> list[tuple[str, str]]:
    return [(c[2], c[4]) for c in cells(page)]


def test_the_history_is_a_table_of_five_columns_with_no_merged_cell_so_a_narrow_screen_stacks_it(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair", "mate": "member:bo"})
    hub.move_record(ann(hub), ref, "review", comment="Over to you")
    page = history(web, hub, "ann", ref)
    t = table(page)
    assert re.findall(r"<th\b[^>]*>(.*?)</th>", t) == ["Date", "Actor", "Change", "Initial value", "End value"]
    assert "colspan" not in t and "rowspan" not in t
    rows = re.findall(r"<tr>(.*?)</tr>", t, re.S)
    assert all(len(re.findall(r"<t[dh]\b", r)) == 5 for r in rows) and len(rows) == 1 + 4   # the head, then a row for each thing
    assert "Each version, in detail" not in page and "<summary>Raw</summary>" not in page and 'id="journey"' not in page
    assert 'href="/records/' + ref + '?tab=history&amp;hv=stages"' in page   # By stage; List is the page we are on
    first = cells(page)[0]   # the move is the newest, and says the date and the actor in full on every row
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", first[0]) and first[1].endswith("Ann Lowe") and "Move" in first[2]
    assert first[3:] == ["Open", "In review"] and "Over to you" in first[2]
    assert all(c[0] == first[0] and c[1].endswith("Ann Lowe") for c in cells(page))   # also the rows of one write: Date and Actor on each


def test_the_newest_change_is_first_and_order_oldest_reverses_it(yard, web):
    hub = yard
    ref = made(hub)
    for note in ("one", "two", "three"):
        hub.update_record(ann(hub), ref, {"note": note})
    newest = changes(history(web, hub, "ann", ref))
    assert [c[1] for c in newest] == ["three", "two", "one", "Open"]
    oldest = changes(history(web, hub, "ann", ref, "&order=oldest"))
    assert oldest == list(reversed(newest))
    assert [c[0].split()[-1] for c in newest[:3]] == ["Note"] * 3   # the kind is an icon and a word, then the field


def test_each_filter_narrows_the_rows_on_the_server(yard, web):
    hub = yard
    hub.authz.write([("group:can-all", "member", "member:yard-agent")])
    from nova.live import live_of
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"note": "A", "weather": "fair"})
    hub.move_record(ann(hub), ref, "review", comment="Ready")
    hub.update_record(M(hub, "eli"), ref, {"mate": "member:bo"})
    live_of(hub).comment(M(hub, "yard-agent"), ref, "Tide tables checked.")
    hub.db.record_versions.update({"_id": f"{ref}@2"}, {"$set": {"at": "2026-12-01T15:00:00Z"}})   # the second version, a week back
    everything = changes(history(web, hub, "ann", ref))
    assert len(everything) == 6   # created, two fields saved together, the move, a field by eli, the comment

    def only(query):
        return [c[2].split(" ", 1)[1] for c in cells(history(web, hub, "ann", ref, query))]
    assert len(only("&actor=eli")) == 1 and only("&actor=eli")[0].startswith("Field")     # a person
    assert len(only("&actor=agents")) == 1 and "Comment" in only("&actor=agents")[0]       # a kind of actor
    assert len(only("&actor=people")) == 5 and len(only("&actor=automations")) == 0
    assert [x.split()[0] for x in only("&kind=move,comment")] == ["Comment", "Move"]       # several kinds, newest first
    assert len(only("&kind=field")) == 3 and len(only("&kind=created")) == 1
    assert len(only("&to=2026-12-02")) == 2                                                # the week-old save, both its fields
    assert len(only("&from=2026-12-02")) == 4 and len(only("&from=2026-12-08&to=2026-12-08")) == 4
    assert len(only("&from=2026-12-09")) == 0
    assert "matches those filters" in history(web, hub, "ann", ref, "&from=2026-12-09")


def test_a_hundred_and_twenty_versions_are_three_pages_of_fifty_groups_and_older_goes_on_exactly(yard, web):
    hub = yard
    ref = made(hub)
    for n in range(1, 120):
        hub.update_record(ann(hub), ref, {"note": f"n{n}"})
    one = history(web, hub, "ann", ref)
    assert one.count('<tbody class="hist-group">') == 50
    assert [c[1] for c in changes(one)][:2] == ["n119", "n118"] and changes(one)[-1][1] == "n70"
    assert re.search(r'<a href="[^"]*hp=2[^"]*">Older</a>', one) and ">Newer<" not in one
    two = history(web, hub, "ann", ref, "&hp=2")
    assert two.count('<tbody class="hist-group">') == 50
    assert changes(two)[0][1] == "n69" and changes(two)[-1][1] == "n20" and ">Newer<" in two
    three = history(web, hub, "ann", ref, "&hp=3")
    assert three.count('<tbody class="hist-group">') == 20 and changes(three)[0][1] == "n19"
    assert changes(three)[-1][1] == "Open" and ">Older<" not in three and "hp=2" in three   # Newer goes back one page
    oldest = history(web, hub, "ann", ref, "&order=oldest&hp=3")   # the last page of the oldest first: the newest
    assert changes(oldest)[-1][1] == "n119" and changes(oldest)[0][1] == "n100" and ">Newer<" not in oldest


def test_a_field_the_reader_may_not_read_says_hidden_and_names_no_label_or_value(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"code": "4417", "weather": "fair"})
    other = history(web, hub, "vic", ref)
    assert "Hidden" in other and "Gate code" not in other and "4417" not in other
    row = next(c for c in cells(other) if "Hidden" in c[3])
    assert row[2].endswith("A field you may not read changed") and row[3:] == ["Hidden", "Hidden"]
    mine = history(web, hub, "eli", ref)
    assert "Gate code" in mine and "4417" in mine and "Hidden" not in table(mine)


def test_by_stage_is_the_record_nested_by_stage_and_the_list_is_the_default(yard, web):
    hub = yard
    ref = made(hub)
    hub.move_record(ann(hub), ref, "review", comment="Ready")
    stages = history(web, hub, "ann", ref, "&hv=stages")
    assert 'id="journey"' in stages and "history-table" not in stages
    assert f'href="/records/{ref}?tab=history"' in stages   # List
    assert 'id="journey"' not in history(web, hub, "ann", ref)
    assert f'?tab=history&amp;hv=stages#journey' not in history(web, hub, "ann", ref)   # a refresh stays in the view it is in
