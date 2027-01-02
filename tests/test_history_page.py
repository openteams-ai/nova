"""The History tab of a record (``HistoryPages``): a table of Date, Actor, Change, Initial value and End value, newest first,
a body for each write, filtered and paged by the server (so it works without script), with the record nested by stage as its
second view. Walked on the boatyard copy of tests/test_history_rows.py (an ``Entry`` type with a field of its own scheme)."""

import html
import re
import urllib.parse
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import app_css, chrome_json
from conftest import M
from nova.web.server import App, make_handler
from test_history_rows import ann, made, stateless_vessels, yard  # noqa: F401 - the fixture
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
    assert [c[0].split()[:3] for c in newest[:3]] == [["✎", "Field", "Note"]] * 3   # the kind is an icon and a word, then the field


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
    assert row[2].endswith("A field you may not read changed (Private logbooks)") and row[3:] == ["Hidden", "Hidden"]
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


# ------------------------------------------------------------------------------------------------ notes
def test_a_note_is_told_on_every_kind_of_row_that_has_one_and_once_for_a_save(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair", "mate": "member:bo"}, comment="EDITNOTE")
    hub.sign_record(ann(hub), ref, "Read and understood", "SIGNNOTE")
    hub.move_record(ann(hub), ref, "review", comment="MOVENOTE")
    page = history(web, hub, "ann", ref)
    for note in ("EDITNOTE", "SIGNNOTE", "MOVENOTE"):
        assert page.count(f"“{note}”") == 1, note   # two fields saved with a note carry it once


def test_a_save_with_no_change_and_a_note_says_the_note(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"note": "Rounds"})
    hub.update_record(ann(hub), ref, {"note": "Rounds"}, comment="SAMENOTE")   # the same words, said again with a note
    assert any(r["change"] == "Saved with a note" for r in hub.history_rows(ann(hub), ref))
    page = history(web, hub, "ann", ref)
    assert "Saved with a note" in page and page.count("“SAMENOTE”") == 1


# ------------------------------------------------------------------------------------------------ rendering a row
def row_(**more):
    return {"seq": 5, "group": 5, "at": "2026-12-08T17:00:00Z", "kind": "field", "field": "", "version": 2, "change": "Weather",
            "before": "—", "after": "Fair", "full_before": "", "full_after": "Fair", "hidden": False, "links": [], "note": "",
            "run": None, "actor": {"id": "ann", "name": "Ann Lowe", "kind": "person", "via": None, "authors": [],
                                     "members": {"ann": "Ann Lowe"}}, **more}


def render(hub, *rows):
    return App(hub, dev=False)._history_group(list(rows))


def test_html_in_a_value_a_note_a_name_and_a_filter_is_escaped(yard, web):
    hub = yard
    hub.db.members.update({"_id": "eli"}, {"$set": {"name": "<u>Eli</u>"}})
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"log": "<b>bold</b>\n<script>x()</script>"}, comment="<i>why</i>")
    hub.update_record(M(hub, "eli"), ref, {"note": "Rounds, again"})
    page = history(web, hub, "ann", ref, "&" + urllib.parse.urlencode({"from": '"><svg onload=x>', "actor": "<q>", "kind": '"><i onclick=x>'}))
    for raw in ("<b>bold</b>", "<script>x()</script>", "<i>why</i>", "<u>Eli</u>", "<svg onload=x>", "<q>", "<i onclick=x>"):
        assert raw not in page, raw
    clean = history(web, hub, "ann", ref)
    for safe in ("&lt;b&gt;bold&lt;/b&gt;", "&lt;i&gt;why&lt;/i&gt;", "&lt;u&gt;Eli&lt;/u&gt;"):
        assert safe in clean, safe


def test_the_actor_is_marked_by_what_it_is_and_who_it_came_after_and_who_wrote_it_with_them(yard):
    hub = yard
    robot = row_(actor={"id": "workflow:yard-job@v1", "name": "the Yard job workflow", "kind": "automation",
                        "via": {"seq": 4, "name": "Jo Tremblay"}, "authors": ["Eli Munro", "Bo Zwicker"]})
    out = render(hub, robot)
    assert 'class="badge automation">automation</span>' in out and "the Yard job workflow" in out
    assert "after Jo Tremblay’s move" in out and "with Eli Munro, Bo Zwicker" in out
    plain = render(hub, row_())
    assert "’s move" not in plain and "with " not in plain


def test_a_row_of_a_kind_the_page_does_not_list_is_told_with_a_plain_mark_not_a_500(yard):
    out = render(yard, row_(kind="retrieval", change="Read a page"))
    assert "Retrieval" in out and "Read a page" in out and "•" in out


def test_a_comment_is_linked_a_hidden_value_is_muted_and_a_long_value_is_cut(yard):
    hub = yard
    out = render(hub, row_(kind="comment", change="Comment added", links=[{"anchor": "c-9"}]))
    assert '<a href="#c-9">Open the comment</a>' in out
    hid = render(hub, row_(hidden=True, change="A field you may not read changed", before="Hidden", after="Hidden"))
    assert hid.count('<span class="muted">Hidden</span>') == 2
    long = render(hub, row_(after="x" * 400 + "\n" + "\n".join(f"line {n}" for n in range(30))))
    cell = long.split('class="hist-after">')[1].split("</td>")[0]
    assert cell.count("<br>") == 12 and cell.startswith("x" * 159 + "…") and "line 10" in cell and "line 11" not in cell
    assert cell.endswith("…")


def test_what_a_move_ran_is_told_under_it(yard):
    out = render(yard, row_(kind="move", change="State", before="Open", after="In review",
                            ran=[{"step": "tell", "title": "Tell the crew", "state": "done", "said": "Told Rana Haddad."},
                                 {"step": "x", "title": "Check the tide", "state": "done", "said": None}]))
    assert '<ul class="plain muted hist-ran"><li>Told Rana Haddad.</li><li>Check the tide</li></ul>' in out


def test_an_automatic_move_is_not_said_to_follow_a_move_of_a_person(yard, monkeypatch):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair"})
    def follows(seq):
        hub.db.record_versions.update({"_id": f"{ref}@2"}, {"$set": {"via": seq}})
        return next(r["actor"]["via"] for r in hub.history_rows(ann(hub), ref) if r["field"] == "weather")
    went = hub.track.append(M(hub, "max"), "gate.decided", ref, data={})
    assert follows(went) == {"seq": went, "id": "max", "name": "Max Pye"}   # a person's move
    assert follows(hub.db.events.find({"actor": "ann"})[0]["seq"]) is None   # her own write after her own move: hers
    first_auto = next(e for e in hub.db.events.find({}, sort=[("seq", 1)]) if not hub.db.members.get(e["actor"]))
    assert follows(first_auto["seq"]) is None   # nobody's move: Nova's own


# ------------------------------------------------------------------------------------------------ filters and paging
def test_the_header_cells_say_they_are_column_heads(yard, web):
    hub = yard
    ref = made(hub)
    assert table(history(web, hub, "ann", ref)).count("<th scope='col'>") == 5


def test_paging_links_keep_the_filters_and_a_bad_or_huge_page_is_the_nearest_one(yard, web, monkeypatch):
    from nova.web import history_pages
    monkeypatch.setattr(history_pages, "PAGE", 2)
    hub = yard
    ref = made(hub)
    for n in range(1, 6):
        hub.update_record(ann(hub), ref, {"note": f"n{n}"})
    one = history(web, hub, "ann", ref, "&actor=ann&order=oldest")
    older = re.search(r'<a href="([^"]*hp=2[^"]*)">', one).group(1)
    assert "actor=ann" in older and "order=oldest" in older and "&amp;" in older and "&" not in older.replace("&amp;", "")
    assert [c[1] for c in changes(one)] == ["Open", "n1"]
    assert [c[1] for c in changes(history(web, hub, "ann", ref, "&actor=ann&hp=abc"))] == ["n5", "n4"]    # not a number: the first page
    assert [c[1] for c in changes(history(web, hub, "ann", ref, "&actor=ann&hp=-4"))] == ["n5", "n4"]
    assert [c[1] for c in changes(history(web, hub, "ann", ref, "&actor=ann&hp=999"))] == ["n1", "Open"]   # past the end: the last page
    assert "entries" in one and "page 1 of 3" in one


def test_a_filter_that_came_by_a_link_stays_in_the_form_so_apply_keeps_it(yard, web):
    hub = yard
    ref = made(hub)
    page = history(web, hub, "ann", ref, "&kind=move,comment&actor=nobody")
    assert '<option value="move,comment" selected>Move or Comment</option>' in page
    assert '<option value="nobody" selected>nobody</option>' in page


def test_the_refresh_link_of_a_journey_still_going_on_stays_in_by_stage(yard, web, monkeypatch):
    hub = yard
    ref = made(hub)
    real = hub.record_journey
    monkeypatch.setattr(hub, "record_journey", lambda *a, **k: {**real(*a, **k), "live": True})   # some of it is still going on
    page = history(web, hub, "ann", ref, "&hv=stages")
    assert 'id="journey"' in page and f'href="/records/{ref}?tab=history&amp;hv=stages#journey">Refresh</a>' in page


def test_html_in_a_field_label_the_ran_text_and_an_unlisted_kind_is_escaped(yard):
    out = render(yard, row_(kind="<s>odd</s>", change="<b>Label</b>",
                            ran=[{"step": "t", "title": "<u>T</u>", "state": "done", "said": "<em>Told</em>"}]))
    for raw in ("<b>Label</b>", "<u>T</u>", "<em>Told</em>", "<s>odd</s>"):
        assert raw not in out, raw
    assert "&lt;b&gt;Label&lt;/b&gt;" in out and "&lt;em&gt;Told&lt;/em&gt;" in out


def test_a_moves_note_is_not_said_again_after_a_signatures_own_comment(yard):
    mv = row_(kind="move", change="State", note="MOVENOTE")
    sig = row_(kind="signature", change="Signed", note="SIGNNOTE")
    fld = row_(note="MOVENOTE")
    assert render(yard, mv, sig, fld).count("“MOVENOTE”") == 1


# ------------------------------------------------------------------------------------------------ long values (phase 3)
def after_cell(page: str, n: int = 0) -> str:
    """The raw End value cell of the n-th row of the table, as the page gives it."""
    return re.findall(r'<td class="hist-after">(.*?)</td>', table(page), re.S)[n]


def test_a_long_text_shows_eighty_characters_and_opens_to_the_whole_of_it_and_its_difference_struck_and_underlined(yard, web):
    hub = yard
    ref = made(hub)
    story = "The gate sticks in the cold and the latch needs oil. " * 8
    hub.update_record(ann(hub), ref, {"log": story})
    newer = story.replace("latch", "<b>hinge</b>")
    hub.update_record(ann(hub), ref, {"log": newer})
    page = history(web, hub, "ann", ref)
    cell = after_cell(page)   # the newest change is first
    shown = html.unescape(cell.split("<details")[0])
    assert shown == "The gate sticks in the cold and the <b>hinge</b> needs oil. The gate sticks…" and len(shown) <= 80
    assert re.search(r'<details class="diff hist-diff" data-key="diff-\d+-log"><summary>Show the whole value</summary>', cell)   # its own key: a refresh leaves it open
    assert "<del>latch</del>" in cell and "<ins>&lt;b&gt;hinge&lt;/b&gt;</ins>" in cell and "<b>hinge" not in page   # escaped
    assert "Taken out: <del>like this</del>. Put in: <ins>like this</ins>." in cell   # struck and underlined, with the key: not colour alone
    assert re.sub(r"<[^>]+>", "", cell.split('<div class="diff-text">')[1]).count("The gate sticks") == 8   # the whole text is there
    before = re.findall(r'<td class="hist-before">(.*?)</td>', table(page), re.S)[0]
    assert before.split("<details")[0] == "The gate sticks in the cold and the latch needs oil. The gate sticks in the…"
    assert "<del>" not in before and "Taken out" not in before   # the difference opens once, under the End value


def test_a_short_value_has_no_difference_to_open(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"log": "Gate sticks"})
    assert "<details" not in table(history(web, hub, "ann", ref))


def test_a_table_field_shows_each_row_a_line_with_the_rows_taken_out_and_put_in_marked(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"checks": [{"item": "Bilge", "result": "Dry"}, {"item": "Rudder", "result": "Stiff"}]})
    hub.update_record(ann(hub), ref, {"checks": [{"item": "Bilge", "result": "Dry"}, {"item": "Rudder", "result": "Free"}]})
    cell = after_cell(history(web, hub, "ann", ref))
    assert cell.startswith("Item Bilge · Result Dry…<details")
    assert re.findall(r'<div class="diff-line">(.*?)</div>', cell) == [
        "Item Bilge · Result Dry", "<del>Item Rudder · Result Stiff</del>", "<ins>Item Rudder · Result Free</ins>"]


def test_a_file_row_names_both_files_with_their_sizes_linked_and_both_download(yard, web):
    hub = yard
    one = hub.add_file(ann(hub), "Entry", b"first photo", "dock-one.jpg", "image/jpeg")
    two = hub.add_file(ann(hub), "Entry", b"second photo", "dock-two.jpg", "image/jpeg")
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"photo": one})
    hub.update_record(ann(hub), ref, {"photo": two})
    page = history(web, hub, "ann", ref)
    row = re.findall(r"<tr>(.*?)</tr>", table(page), re.S)[1]   # (the head is the first)
    for blob, name in ((one["blob"], "dock-one.jpg"), (two["blob"], "dock-two.jpg")):
        link = f'<a href="/records/{ref}/files/{blob}" download>{name}</a> <span class="muted">1 KB</span>'
        assert link in row
        status, body = call(web, "GET", f"/records/{ref}/files/{blob}", token(hub, "ann"))
        assert status == 200 and body in ("first photo", "second photo")
    assert row.index("dock-one.jpg") < row.index("dock-two.jpg")   # before, then after
    assert "Version 3" not in row                                  # the names tell them apart


def test_a_file_saved_again_under_its_name_says_which_version_it_is_on_the_page_and_in_the_csv(yard, web):
    """A save in Collabora keeps the file's name: both cells would read alike."""
    hub = yard
    one = hub.add_file(ann(hub), "Entry", b"first photo", "dock.jpg", "image/jpeg")
    two = hub.add_file(ann(hub), "Entry", b"second photo", "dock.jpg", "image/jpeg")
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"photo": one})
    hub.update_record(ann(hub), ref, {"photo": two})
    row = re.findall(r"<tr>(.*?)</tr>", table(history(web, hub, "ann", ref)), re.S)[1]
    before, after = (row.split(f'<td class="hist-{side}">', 1)[1].split("</td>", 1)[0] for side in ("before", "after"))
    assert f"/files/{one['blob']}" in before and "ersion" not in before
    assert f"/files/{two['blob']}" in after and after.endswith('<br><span class="muted">Version 3</span>')
    sheet = call(web, "GET", f"/records/{ref}/history.csv", token(hub, "ann"))[1]
    assert ",dock.jpg,dock.jpg (version 3)," in sheet


def test_a_file_the_viewer_may_not_open_is_named_and_not_linked(yard):
    out = render(yard, row_(kind="file", change="Photo", before="a.jpg", after="b.jpg",
                            before_files=[{"blob": "a" * 64, "name": "a.jpg", "size": 3000, "href": None}],
                            after_files=[{"blob": "b" * 64, "name": "<i>b</i>.jpg", "size": None, "href": f"/records/Entry/E-1/files/{'b' * 64}"}]))
    before = out.split('class="hist-before">')[1].split("</td>")[0]
    after = out.split('class="hist-after">')[1].split("</td>")[0]
    assert before == 'a.jpg <span class="muted">3 KB</span>' and "<a " not in before
    assert after == f'<a href="/records/Entry/E-1/files/{"b" * 64}" download>&lt;i&gt;b&lt;/i&gt;.jpg</a>'


def test_a_field_row_links_to_compare_and_the_page_it_links_to_tells_the_same_change(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"log": "Gate sticks"})
    hub.move_record(ann(hub), ref, "review", comment="Over")
    page = history(web, hub, "ann", ref)
    rows_ = re.findall(r"<tr>(.*?)</tr>", table(page), re.S)[1:]   # (without the head)
    links = [re.findall(r'<a href="([^"]+)">Compare versions</a>', r) for r in rows_]
    assert links == [[], [f"/records/{ref}/compare?a=1&amp;b=2"], []]   # the move and the creation have none
    status, body = call(web, "GET", f"/records/{ref}/compare?a=1&b=2", token(hub, "ann"))
    assert status == 200 and "<ins>Gate sticks</ins>" in body


def test_a_hidden_row_has_no_compare_link_and_no_difference(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"code": "1234\n" * 50})
    page = history(web, hub, "vic", ref)
    assert "Compare versions" not in table(page) and "<details" not in table(page) and "1234" not in page
    assert "Compare versions" in table(history(web, hub, "eli", ref)) and "<details" in table(history(web, hub, "eli", ref))


def test_the_compare_page_names_a_workflows_version_by_its_title_and_falls_back_to_its_id(yard, web):
    from nova.mentions import MENTION_WORKFLOW as wid   # (a workflow of the hub's own: always there)
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"log": "Gate sticks"})
    title = hub.workflow(wid, 0)[0].title
    assert title and title != wid
    hub.db.record_versions.update({"_id": f"{ref}@2"}, {"$set": {"actor": f"workflow:{wid}@v0"}})
    hub.db.record_versions.update({"_id": f"{ref}@1"}, {"$set": {"actor": "workflow:gone-away@v3"}})
    body = call(web, "GET", f"/records/{ref}/compare?a=1&b=2", token(hub, "ann"))[1]
    assert f"· the {html.escape(title)} workflow</option>" in body and f"workflow:{wid}@v0" not in body   # as the History tab says it
    assert "· the gone-away workflow · " in body or "· the gone-away workflow</option>" in body   # (a workflow since removed: its id)
    hub.db.record_versions.update({"_id": f"{ref}@1"}, {"$set": {"actor": "tick:yard.tides"}})
    assert "· Scheduled work (yard)</option>" in call(web, "GET", f"/records/{ref}/compare?a=1&b=2", token(hub, "ann"))[1]


def test_a_created_row_of_a_type_with_no_lifecycle_has_no_stage_in_either_cell(stateless_vessels, yard, web):
    hub = yard
    vessel = f"Vessel/{hub.create_record(M(hub, 'una'), 'Vessel', {'name': 'Wren', 'hull': 'H-7'})['id']}"
    assert hub.record_type("Vessel").lifecycle is None
    (row,) = [c for c in cells(history(web, hub, "una", vessel)) if "Created" in c[2]]
    assert (row[3], row[4]) == ("", "")
    staged = [c for c in cells(history(web, hub, "ann", made(hub))) if "Created" in c[2]]
    assert staged[0][4] == "Open"   # a type with a lifecycle still says its first stage


def test_a_change_called_what_its_kind_is_is_said_once(yard):
    out = render(yard, row_(kind="file", change="File"))
    assert "</span> File</span>" in out and "<b>File</b>" not in out
    assert "<b>Photo</b>" in render(yard, row_(kind="file", change="Photo"))


def test_the_who_filter_offers_everyone_a_row_names_and_finds_what_their_move_set_going(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair"}, authors=["ann", "eli"])
    went = hub.track.append(M(hub, "max"), "gate.decided", ref, data={})
    hub.update_record(ann(hub), ref, {"note": "Rounds, late"})
    hub.db.record_versions.update({"_id": f"{ref}@3"}, {"$set": {"actor": "workflow:yard-job@v1", "run_id": "run-1", "via": went}})
    page = history(web, hub, "ann", ref)
    who = re.search(r'<select name="actor">(.*?)</select>', page, re.S).group(1)
    assert {"ann", "eli", "max"} <= set(re.findall(r'<option value="([^"]*)"', who)) and "workflow:" not in who
    assert [c[2].split()[2] for c in cells(history(web, hub, "ann", ref, "&actor=max"))] == ["Note"]
    assert [c[2].split()[2] for c in cells(history(web, hub, "ann", ref, "&actor=eli"))] == ["Weather"]


# ------------------------------------------------------------------------------------------------ comparing two versions
def _sections(body: str) -> dict:
    """What the compare page says of each field: ``{label: the difference's HTML}``."""
    return {html.unescape(h): inner for h, inner in re.findall(r'<section class="diff"><h2>(.*?)</h2>(.*?)</section>', body, re.S)}


def test_the_compare_page_says_values_in_words_a_name_a_label_a_state_and_a_file_by_its_name(yard, web):
    hub = yard
    one = hub.add_file(ann(hub), "Entry", b"first photo", "dock.jpg", "image/jpeg")
    two = hub.add_file(ann(hub), "Entry", b"second photo", "dock.jpg", "image/jpeg")
    wren = f"Vessel/{hub.create_record(M(hub, 'una'), 'Vessel', {'name': 'Wren', 'hull': 'H-7'})['id']}"
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair", "mate": "member:bo", "photo": one, "log": "The gate sticks",
                                      "checks": [{"item": "Gate", "result": "Shut"}]})
    hub.update_record(ann(hub), ref, {"weather": "gale-warning", "mate": "member:mel", "photo": two, "boat": wren, "log": "The gate shuts",
                                      "checks": [{"item": "Gate", "result": "Shut"}, {"item": "Lamp", "result": "Out"}]})
    hub.move_record(ann(hub), ref, "review", comment="Over to you")

    def said(who, a, b):
        return _sections(call(web, "GET", f"/records/{ref}/compare?a={a}&b={b}", token(hub, who))[1])
    got = said("ann", 2, 3)
    assert "<del>Bo Zwicker</del>" in got["First mate"] and "<ins>Mel Tanner</ins>" in got["First mate"]   # whole, not word by word
    assert "<del>Fair skies</del>" in got["Weather"] and "<ins>Gale warning</ins>" in got["Weather"]
    assert "The gate <del>sticks</del><ins>shuts</ins>" in got["Log"]                                       # what a person writes: word by word
    assert re.findall(r'<div class="diff-line">(.*?)</div>', got["Checks"]) == ["Item Gate · Result Shut", "<ins>Item Lamp · Result Out</ins>"]
    assert "dock.jpg" in got["Photo"] and "Another file of the same name." in got["Photo"] and "<ins>" not in got["Photo"]
    assert "VES-1 Wren" in got["Boat"]
    everything = " ".join(got.values())
    assert not [x for x in ("member:", "gale-warning", "blob", one["blob"], two["blob"], "{") if x in everything]
    assert "<del>Open</del>" in said("ann", 3, 4)["State"] and "<ins>In review</ins>" in said("ann", 3, 4)["State"]
    blind = said("vic", 2, 3)["Boat"]   # vic may not read vessels
    assert "a record you may not read" in blind and "Vessel" not in blind and "Wren" not in blind


# ------------------------------------------------------------------------------------------------ as the browser lays it out
def _measured(page: str, script: str, window) -> dict:
    """What a script measures on the History table of a page, in the app's own style at a window's size."""
    doc = (f"<!doctype html><meta charset=utf-8><style>{app_css()}</style><body><main>{page}</main><pre id=out></pre><script>"
           f"window.addEventListener('load', () => {{ document.getElementById('out').textContent = JSON.stringify({script}); }});</script></body>")
    return chrome_json(doc=doc, window=window)


@pytest.mark.integration   # a browser
def test_a_date_is_on_one_line_beside_long_names_and_values_in_a_narrow_column(yard):
    """The width the table has at 1440 px beside the document tree: a date used to break at each of its dashes."""
    long = "The crane is inspected before each lift: the hook and its latch, the wire rope over its whole length, and the brake"
    robot = {"id": "workflow:x@v1", "name": "the Control a document workflow", "kind": "automation", "via": {"seq": 4, "id": "bo", "name": "Bo Zwicker"},
             "authors": [], "members": {"bo": "Bo Zwicker"}}
    files = [{"blob": "b", "name": "The north gate " + "i" * n + ".jpg", "size": 120_000, "href": None} for n in range(1, 41)]   # ends all along the line
    body = render(yard, row_(actor=robot, change="What changed since the last revision", before=long, after=long, compare="/x"),
                  row_(kind="file", change="Photo", before=long, after="x", after_files=files))
    page = f'<div style="width:800px"><div class="tablewrap"><table class="history-table">{body}</table></div></div>'
    got = _measured(page, """(() => {
      const lines = (n) => { const r = document.createRange(); r.selectNodeContents(n); return new Set([...r.getClientRects()].map(b => Math.round(b.top))).size; };
      const av = document.querySelector('.hist-actor .av').getBoundingClientRect(), name = document.querySelector('.hist-actor .who > span:last-child').getBoundingClientRect();
      return {date: lines(document.querySelector('.hist-date')), link: lines(document.querySelector('.hist-change > a')),
              beside: name.left >= av.right, top: Math.round(name.top - av.top),
              after: document.querySelector('.hist-actor .badge').getBoundingClientRect().top >= name.top + 20, size: Math.max(...[...document.querySelectorAll('.hist-after > .muted')].map(lines))}; })()""", (1440, 900))
    assert got["date"] == got["link"] == got["size"] == 1, got
    assert got["beside"] and abs(got["top"]) <= 4 and got["after"], got   # the avatar by the first line of a long name, the badge after its last word


@pytest.mark.integration   # a browser
def test_a_cell_with_nothing_to_say_takes_no_line_on_a_narrow_screen(yard):
    body = render(yard, row_(kind="created", change="Created", before="—", after="—"))
    page = f'<table class="history-table stacked">{body}</table>'
    script = "[...document.querySelectorAll('td')].map(c => getComputedStyle(c).display === 'none')"
    assert _measured(page, script, (390, 800)) == [False, False, False, True, True]
    assert _measured(page, script, (1440, 800)) == [False] * 5


@pytest.mark.integration   # a browser
def test_a_forms_button_stands_on_the_line_of_its_fields_and_each_part_apart_from_the_one_above(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair"})
    form = lambda body, of: re.search(rf'<form method="get" class="filters {of}".*?</form>|<form method="get" action="[^"]*" class="filters {of}".*?</form>',  # noqa: E731
                                      body, re.S).group(0)
    filters = form(history(web, hub, "ann", ref), "hist-filters")
    picks = form(call(web, "GET", f"/records/{ref}/compare?a=1&b=2", token(hub, "ann"))[1], "compare-picks")
    page = (f'{filters}{picks}<div class="rw-activity">The last move</div><div class="hist-views">List</div>'
            '<section class="diff"><h2>Log</h2></section><form class="card">Restore</form>')
    script = """(() => {
      const bottom = (n) => Math.round(n.getBoundingClientRect().bottom), box = (s) => document.querySelector(s).getBoundingClientRect();
      const off = [...document.querySelectorAll('form.filters')].map(f => bottom(f.querySelector('button')) - bottom(f.querySelector('select')));
      return {off, views: Math.round(box('.hist-views').top - box('.rw-activity').bottom), restore: getComputedStyle(document.querySelector('form.card')).marginTop}; })()"""
    assert _measured(page, script, (1440, 900)) == {"off": [0, 0], "views": 12, "restore": "16px"}
