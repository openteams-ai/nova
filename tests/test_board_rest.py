"""A board's column that draws only some of its records (the widget's ``limit``) says how many of how many under its last
card, with a link to the list of exactly those records (``nova/board_rest.py``), and to no list where none is the same
set. What a link opens is asked of the list itself, never read off the address.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import html
import re
import urllib.parse

import pytest

from conftest import M, limit_field
from measure_page import _measure
from nova import listing
from nova import views as viewmod
from nova.web.server import App
from test_drag_in_browser import _form, _in_chrome
from test_one_access_answer import CLOSED, quays, shown  # noqa: F401 - quays is a fixture
from test_one_access_answer import html as drawn
from test_reach_core import _world
from test_web import call, server, token  # noqa: F401 - server is a fixture
from test_where_a_record_is import to_the_check, yard  # noqa: F401 - yard is a fixture

CLIENT = '''id = "Client"
key = "CLN"
scheme = "workshop-visits"
[[field]]
name = "name"
'''
JOB = '''id = "Job"
key = "JOB"
scheme = "workshop-visits"
[[field]]
name = "title"
[[field]]
name = "size"
type = "choice"
choices = ["small", "large", "huge"]
labels = { small = "Small", large = "Large", huge = "Huge" }
[[field]]
name = "area"
[[field]]
name = "owner"
type = "member"
[[field]]
name = "client"
type = "reference"
target = ["Client"]
[[field]]
name = "due"
type = "date"
[[field]]
name = "points"
type = "number"
[[field]]
name = "urgent"
type = "boolean"
[[field]]
name = "tags"
type = "string"
list = true
[[field]]
name = "cost"
type = "decimal"
scale = 2
[[field]]
name = "place"
rank = true
show = false
[[field]]
name = "status"
type = "choice"
choices = ["todo", "doing", "done"]
[lifecycle]
field = "status"
initial = "todo"
terminal = ["done"]
[[lifecycle.transition]]
from = ["todo"]
to = "doing"
[[lifecycle.transition]]
from = ["doing"]
to = "done"
[[lifecycle.transition]]
from = ["todo", "doing"]
to = "todo"
'''


@pytest.fixture
def jobs(hub):
    """Twelve jobs: six to do, four under way, two done; their other fields spread over them."""
    for src, tid in ((CLIENT, "Client"), (JOB, "Job")):
        hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])
    limit_field(hub, "Job", "cost", "workshop-service")
    amara, made = M(hub, "amara"), {}
    clients = [f"Client/{hub.create_record(amara, 'Client', {'name': n})['id']}" for n in ("Acme", "Bolt")]
    for i in range(12):
        status = "todo" if i < 6 else "doing" if i < 10 else "done"
        rec = {"title": f"job {i}", "area": "north" if i % 2 else "south, by the pier", "points": i, "cost": f"{i}.50",
               "due": f"2026-01-{i + 1:02d}", "client": {"reference": clients[i % 2]}, "tags": ["red"] if i % 3 else ["blue"]}
        if i % 3:
            rec["size"] = "small" if i % 3 == 1 else "large"
        if i % 4:
            rec["owner"] = "amara" if i % 4 == 1 else "jo"
        if i % 2:
            rec["urgent"] = i % 4 == 1
        ref = f"Job/{hub.create_record(amara, 'Job', rec)['id']}"
        for step in {"todo": [], "doing": ["doing"], "done": ["doing", "done"]}[status]:
            hub.move_record(amara, ref, step)
        made[f"job {i}"] = ref
    return hub, made, clients


def _page(hub, who="amara", ctx=None, live=True, **kw):
    one, wrong = viewmod.widget({"kind": "board", "type": "Job", "group_by": "status", "columns": ["title"], "limit": 1, **kw}, 0)
    assert not wrong, wrong
    v = viewmod.View(id="t", title="T", widgets=[one])
    assert not hub.check_view(v)
    me = M(hub, who)
    w = viewmod.compute(hub, me, v, ctx)[0]
    return App(hub, dev=False).view_widget({"me": me, "query": {}, "path": "/views/t"}, me, w, "T", live=live)


def _rest(page):
    """What each column says under its cards, by the column's name (a lane's columns one after another): ``(words, href)``."""
    out = []
    for col in page.split("<section class=\"col")[1:]:
        col = col.split("</section>")[0]
        name = html.unescape(re.search(r'aria-label="([^"]*)"', col).group(1))
        p = re.search(r'<p class="col-rest">(.*?)</p>$', col, re.S)
        href = re.search(r'href="([^"]*)"', p.group(1)) if p else None
        out.append((name, re.sub(r"<[^>]+>", "", p.group(1)) if p else None, html.unescape(href.group(1)) if href else None))
    return out


def _listed(hub, href, who="amara"):
    """The titles the list at ``href`` holds for its reader."""
    at = urllib.parse.urlsplit(href)
    me, rtype = M(hub, who), at.path.rsplit("/", 1)[1]
    lst = listing.parse(hub, me, hub.record_type(rtype), dict(urllib.parse.parse_qsl(at.query)))
    assert not lst.problems and lst.chips
    return {r["title"] for r in hub.search_records(me, rtype, limit=None, match=lst.match)}


def _held(hub, fn):
    return {r["title"] for r in hub.records.search("Job", limit=None) if fn(r)}


# ------------------------------------------------------------------------------------------------ what it says
def test_a_cut_column_says_how_many_of_how_many_and_opens_the_list_of_them_all(jobs, server):
    hub, _, _ = jobs
    page = _page(hub, limit=4)
    todo, doing, done = _rest(page)
    assert todo[:2] == ("Todo", "4 of 6 shown. Open as a list: Todo")
    assert doing == ("Doing", None, None) and done == ("Done", None, None)  # at the limit, and under it: nothing to say
    assert todo[2] == "/records/Job?f.status=todo"
    assert _listed(hub, todo[2]) == _held(hub, lambda r: r["status"] == "todo")
    code, listed = call(server, "GET", todo[2], token(hub, "amara"))
    assert code == 200 and set(re.findall(r"\bjob \d+\b", listed)) == {f"job {i}" for i in range(6)}


@pytest.mark.parametrize("where, holds", [
    ("record.owner == me", lambda r: r.get("owner") == "amara"),
    ("record.owner != 'jo'", lambda r: r.get("owner") != "jo"),
    ("record.size in ['small', 'huge']", lambda r: r.get("size") in ("small", "huge")),
    ("not record.size in ['small']", lambda r: r.get("size") != "small"),
    ("record.size == null", lambda r: not r.get("size")),
    ("record.size", lambda r: r.get("size")),
    ("record.urgent", lambda r: r.get("urgent") is True),
    ("not record.urgent", lambda r: r.get("urgent") is not True),
    ("'red' in record.tags", lambda r: "red" in r["tags"]),
    ("record.due < '2026-01-09'", lambda r: r["due"] < "2026-01-09"),
    ("record.due > '2026-01-02' and record.due <= '2026-01-09'", lambda r: "2026-01-02" < r["due"] <= "2026-01-09"),
    ("(record.points >= 1 and record.owner) and record.status != 'done'",
     lambda r: r["points"] >= 1 and r.get("owner") and r["status"] != "done"),
    ("record.status == 'todo' or record.status == 'doing'", lambda r: r["status"] in ("todo", "doing")),
    ("record.client == 'CLN-1'", lambda r: int(r["title"].split()[1]) % 2 == 0),
])
def test_the_list_holds_the_widget_s_condition_too(jobs, where, holds):
    hub, _, _ = jobs
    cut = [x for x in _rest(_page(hub, where=where)) if x[1]]
    assert cut
    for name, words, href in cut:
        mine = _held(hub, lambda r: r["status"] == name.lower() and holds(r))
        assert words.startswith(f"1 of {len(mine)} shown.") and href, (name, words, href)
        assert _listed(hub, href) == mine


@pytest.mark.parametrize("where", [
    "record.owner == 'jo' or record.size == 'small'",  # either of two fields
    "record.points > 0",                               # past a number, which a range's end takes in
    "record.points + 1 > 1",
    "record.points",                                   # nought is as good as none
    "'nor' in record.area or 'sou' in record.area",    # words in a text
    "record.area == 'south, by the pier'",             # a comma, which a filter reads as two values
    "record.size != 'small' and record.size != 'large'",
])
def test_a_condition_a_list_cannot_say_is_counted_in_words_and_links_nowhere(jobs, where):
    hub, _, _ = jobs
    cut = [x for x in _rest(_page(hub, where=where)) if x[1]]
    assert cut
    for name, words, href in cut:
        assert href is None and re.fullmatch(r"1 of \d+ shown\.", words), (name, words, href)


def test_a_list_that_would_hold_another_number_of_records_is_not_linked(jobs):
    """Nothing written and an empty text are one thing to a list's filter and two to the condition."""
    hub, made, _ = jobs
    for i, area in ((0, None), (1, None), (2, "")):
        hub.db.records.update({"_id": made[f"job {i}"]}, {"$set": {"data.area": area}})
    assert _rest(_page(hub, where="record.area == null"))[0] == ("Todo", "1 of 2 shown.", None)
    hub.db.records.update({"_id": made["job 2"]}, {"$set": {"data.area": "north"}})
    assert _listed(hub, _rest(_page(hub, where="record.area == null"))[0][2]) == {"job 0", "job 1"}


# ------------------------------------------------------------------------------------------------ the column
def test_a_column_of_each_kind_of_value_and_of_none(jobs):
    hub, _, _ = jobs
    for path in ("size", "owner", "urgent"):
        seen = set()
        for name, words, href in _rest(_page(hub, group_by=path)):
            assert words and href, (path, name)
            got = _listed(hub, href)
            assert got and not (got & seen) and words.startswith(f"1 of {len(got)} shown.")
            values = {next((r.get(path) for r in hub.records.search("Job", limit=None) if r["title"] == t), None) for t in got}
            assert len({v or None for v in values}) == 1, (path, name, values)
            seen |= got
        assert len(seen) == 12  # every record is in one list, the ones Not set included
    for path in ("client", "client.reference"):
        by_client = _rest(_page(hub, group_by=path))
        assert [w.split(" shown")[0] for _, w, _ in by_client] == ["1 of 6"] * 2
        assert sorted(sorted(_listed(hub, h)) for _, _, h in by_client) == \
            sorted(sorted(f"job {i}" for i in range(k, 12, 2)) for k in (0, 1))
    area = {n: h for n, _, h in _rest(_page(hub, group_by="area"))}
    assert _listed(hub, area["North"]) == _held(hub, lambda r: r["area"] == "north")
    assert area["south, by the pier"] is None  # a comma: no list says that one value


def test_a_column_of_several_states_and_other(jobs):
    hub, _, _ = jobs
    named = [{"label": "Not finished", "states": ["todo", "doing"], "wip": 3}]
    first, other = _rest(_page(hub, column=named))
    assert first[1].startswith("2 of 10 shown.") and _listed(hub, first[2]) == _held(hub, lambda r: r["status"] != "done")
    assert other[0] == "Other" and _listed(hub, other[2]) == _held(hub, lambda r: r["status"] == "done")
    # the condition keeps one of the states out: the list does not bring it in
    only = _rest(_page(hub, column=named, where="record.status != 'doing'"))[0]
    assert only[1].startswith("1 of 6 shown.") and _listed(hub, only[2]) == _held(hub, lambda r: r["status"] == "todo")
    # Other with some of a value and some of none: the records that are none of the named ones
    small, rest = _rest(_page(hub, group_by="size", column=[{"label": "Small", "states": ["small"]}]))
    assert _listed(hub, small[2]) == _held(hub, lambda r: r.get("size") == "small")
    assert rest[0] == "Other" and _listed(hub, rest[2]) == _held(hub, lambda r: r.get("size") != "small")


def test_a_lane_s_column_counts_and_lists_its_own_records(jobs):
    hub, _, _ = jobs
    page = _page(hub, lanes="size", column=[{"label": "To do", "states": ["todo"], "wip": 3},
                                            {"label": "Rest", "states": ["doing", "done"]}])
    head, *lanes = page.split("<section class='lane'")
    assert "col-rest" not in head and "6 of 3" in head  # the head over the lanes has no cards of its own
    names = []
    for lane in lanes:
        name = re.search(r"aria-label='([^']*)'", lane).group(1)
        value = {"Small": "small", "Large": "large", "Not set": None}[name]
        names.append(name)
        todo = _rest(lane)[0]
        assert re.search(r'<span class="n">(\d+)</span>', lane).group(1) == "2"  # all it holds, not the one it draws
        assert todo[1] == f"1 of 2 shown. Open as a list: To do, {name}"
        assert _listed(hub, todo[2]) == _held(hub, lambda r: r["status"] == "todo" and r.get("size") == value)
    assert names == ["Large", "Small", "Not set"]


def test_a_view_of_one_record_lists_that_record_s(jobs):
    hub, _, clients = jobs
    v = viewmod.View(id="t", title="T", of="Client", widgets=[])
    ctx = viewmod.context(hub, M(hub, "amara"), v, clients[1])
    todo = _rest(_page(hub, ctx=ctx, via="client"))[0]
    assert todo[1].startswith("1 of 3 shown.")
    assert _listed(hub, todo[2]) == {"job 1", "job 3", "job 5"}


def test_a_stage_that_is_no_state_of_the_record_links_to_no_list(yard):  # noqa: F811
    """Two jobs being checked are still Working by their field: their own column is no list's, and neither is Working's
    (its list would bring the two in)."""
    hub, first = yard
    mel, bo = M(hub, "mel"), M(hub, "bo")
    holder = hub.records.read(*first.split("/"))["holder"]
    refs = [first] + [f"Job/{hub.create_record(mel, 'Job', {'holder': holder, 'what': f'Job {i}', 'asked': '2026-11-02', 'stage': 'estimating'})['id']}"
                      for i in range(3)]
    from test_where_a_record_is import open_item
    for ref in refs[:2]:
        to_the_check(hub, ref)
    for ref in refs[2:]:
        hub.engine.complete(bo, open_item(hub, ref)["id"], {"notes": "Two coats"})
    got = {n: (w, h) for n, w, h in _rest(_page(hub, "mel", group_by="stage", columns=["what"])) if w}
    assert got == {"Working": ("1 of 2 shown.", None), "Being checked": ("1 of 2 shown.", None)}


# ------------------------------------------------------------------------------------------------ who reads it
def test_the_words_and_the_list_are_of_what_the_reader_may_read(hub):
    refs = _world(hub)
    for who, client in (("amara", "acme"), ("amara", "cove"), ("liam", "bolt")):
        hub.create_record(M(hub, who), "Audit", {"title": f"Second of {client}", "client": {"reference": refs[client]}})
    for who, theirs in (("amara", {"Audit of acme", "Second of acme", "Audit of cove", "Second of cove"}),
                        ("liam", {"Audit of bolt", "Second of bolt", "Audit of cove", "Second of cove"})):
        (name, words, href), = _rest(_page(hub, who, type="Audit", group_by="reviewer"))
        assert name == "Not set" and words.startswith("1 of 4 shown.") and _listed(hub, href, who) == theirs


def test_a_condition_on_a_field_the_reader_may_not_read_draws_no_column_to_link_from(jobs):
    hub, _, _ = jobs
    where = "record.cost != null"
    todo = _rest(_page(hub, where=where))[0]
    assert todo[1].startswith("1 of 6 shown.") and _listed(hub, todo[2]) == {f"job {i}" for i in range(6)}
    page = _page(hub, "jo", where=where)  # cost is kept from Jo: the board is not worked out for them, and says what it needs
    assert _rest(page) == [] and "Not shown: needs access to a field that not everyone may read" in page and "href" not in page


@pytest.mark.usefixtures("field_lists_of_old")   # the quays give a field a list of its own, as a type from before #782 could
@pytest.mark.parametrize("where_it_is", ["a column", "a lane", "Other", "the condition"])
@pytest.mark.parametrize("field", ["crew", "sponsor"])
def test_a_column_of_records_the_reader_may_not_open_says_how_many_and_gives_no_address(quays, field, where_it_is):  # noqa: F811
    """Three dock tasks point at a record Kit can't open (one limited to a crew Kit isn't in, a sponsor of a kind Kit doesn't read), two of
    them at the same one; two more at a crew Kit may open, or at no sponsor. Una opens them all and is given the list of each
    column. Kit is told how many there are, with no address, and the page names none of those records: of the sponsors as "Not shown", and of
    the crews as tasks that have none."""
    hub, ids = quays
    una, first = M(hub, "una"), CLOSED[field][0]
    mine = {"crew": ids["ours"], "sponsor": None}[field]
    for what, ref in (("Oil the winch", ids[first]), ("Coil the rope", mine)):
        hub.create_record(una, "DockTask", {"what": what, "status": "open", **({field: ref} if ref else {})})
    its_own, pointed = {"Sweep the slip", "Coil the rope"}, {"Fix the ladder", "Oil the winch"}

    def cut(who, **w):
        """The page and what each cut column says under its cards."""
        page = drawn(hub, who, shown(hub, who, **{"kind": "board", "type": "DockTask", "limit": 1, "columns": ["what"],
                                                  "where": "record.what != 'Settle the claim'", **w}))
        assert who == "una" or not names(page, *CLOSED[field])
        assert who == "kit" and field == "sponsor" or "Not shown" not in page
        return page, [x for x in _rest(page) if x[1]]

    def names(page, *which):
        """Which of these records the page names, in its words or in an address (where a slash is %2F)."""
        return [x for x in which if ids[x].partition("/")[2] in page]

    def titles(who, href):
        at = urllib.parse.urlsplit(href)
        lst = listing.parse(hub, M(hub, who), hub.record_type("DockTask"), dict(urllib.parse.parse_qsl(at.query)))
        assert not lst.problems and lst.chips
        return {r["what"] for r in hub.search_records(M(hub, who), "DockTask", limit=None, match=lst.match)}

    if where_it_is == "a column":
        got = {n: (words, href) for n, words, href in cut("kit", group_by=field)[1]}
        assert got.pop("Not shown" if field == "sponsor" else "Not set") == ("1 of 3 shown.", None)
        (words, href), = got.values()
        assert words.startswith("1 of 2 shown.") and titles("kit", href) == its_own
        assert [titles("una", h) for _, _, h in cut("una", group_by=field)[1] if names(h, first)] == [pointed]
    elif where_it_is == "a lane":
        page, _ = cut("kit", group_by="status", lanes=field)
        lanes = {re.search(r"aria-label='([^']*)'", x).group(1): [y[1:] for y in _rest(x) if y[1]]
                 for x in page.split("<section class='lane'")[1:]}
        if field == "crew":
            (words, href), = lanes.pop(hub.labelled(hub.records.read(*mine.split("/")), short=True))
            assert words.startswith("1 of 2 shown.") and titles("kit", href) == its_own
            assert list(lanes.values()) == [[("1 of 2 shown.", None)]]   # the one lane of those that have none
        else:
            assert lanes["Not shown"] == [("1 of 2 shown.", None)]
        assert [titles("una", h) for _, _, h in cut("una", group_by="status", lanes=field)[1] if names(h, first)] == [pointed]
    elif where_it_is == "Other":  # beside a column of the reader's own
        theirs = [{"label": "Theirs", "states": [ids["ours"]]}]
        got = {n: (words, href) for n, words, href in cut("kit", group_by=field, column=theirs)[1]}
        assert got["Other"] == ("1 of 3 shown." if field == "crew" else "2 of 5 shown.", None)  # one card for each value it holds
    else:  # a column of states, on a board of the tasks that point at that one record
        only = {"group_by": "status", "where": f"record.{field} == '{ids[first]}'"}
        assert [x[1:] for x in cut("kit", **only)[1]] == ([("1 of 2 shown.", None)] if field == "sponsor" else [])   # (a crew that isn't there)
        assert [titles("una", h) for _, _, h in cut("una", **only)[1]] == [pointed]


@pytest.mark.usefixtures("field_lists_of_old")   # the quays give a field a list of its own, as a type from before #782 could
@pytest.mark.parametrize("field, closed", [("crew", "gang"), ("sponsor", "acme")])
def test_an_address_of_a_record_the_reader_may_not_open_is_refused_whatever_the_list_takes(quays, monkeypatch, field, closed):  # noqa: F811
    """The list refuses a reference its reader can't open, so no such address would open anything. The column does not count on
    that: with a list that took it, there is still none, for a column, a lane, Other or the condition."""
    hub, ids = quays
    hub.create_record(M(hub, "una"), "DockTask", {"what": "Oil the winch", "status": "open", field: ids[closed]})
    monkeypatch.setattr(listing._Reader, "_exists", lambda *a, **k: True)
    board = {"kind": "board", "type": "DockTask", "limit": 1, "columns": ["what"], "where": "record.what != 'Settle the claim'"}
    other = {"group_by": "crew", "column": [{"label": "Theirs", "states": [ids["ours"]]}]}
    for w in ({"group_by": field}, {"group_by": "status", "lanes": field}, *([other] if field == "crew" else []),
              {"group_by": "status", "where": f"record.{field} == '{ids[closed]}'"}):
        for who in ("kit", "una"):
            cut = [x for x in _rest(drawn(hub, who, shown(hub, who, **{**board, **w}))) if x[1]]
            if who == "kit" and field == "crew" and "where" in w:
                assert cut == []   # as for a crew that isn't there
                continue
            assert cut and all((h is None) == (who == "kit") for _, _, h in cut), (w, who, cut)


# ------------------------------------------------------------------------------------------------ in the browser

@pytest.mark.integration   # a browser
@pytest.mark.parametrize("more", [{}, {"order": "rank"}])
def test_a_card_dropped_in_a_cut_column_goes_above_the_words_and_both_columns_keep_count(jobs, more):
    hub, made, _ = jobs
    page = _page(hub, limit=2, **more)
    todo, doing = _rest(page)[:2]
    assert (todo[1][:6], doing[1][:6]) == ("2 of 6", "2 of 4")
    got = _in_chrome(page, """
    const col = (k) => document.querySelector('.col[data-col="' + k + '"]');
    const read = (k) => ({ n: col(k).querySelector("header .n").textContent, rest: col(k).querySelector(".col-rest").textContent,
                           last: col(k).lastElementChild.className, cards: col(k).querySelectorAll("[data-card]").length });
    const card = col("todo").querySelector("[data-card]");
    out.ref = card.dataset.card;
    drag(card, col("doing"), 10, () => {
      out.todo = read("todo"); out.doing = read("doing"); out.above = card.nextElementSibling.className;
      say();
    });
    """)
    assert got["todo"] == {"n": "5", "rest": "1 of 5 shown. Open as a list: Todo", "last": "col-rest", "cards": 1}
    assert got["doing"] == {"n": "5", "rest": "3 of 5 shown. Open as a list: Doing", "last": "col-rest", "cards": 3}
    if not more:  # (in manual order the card is also given a place in the column, by the script that keeps the order)
        assert got["above"] == "col-rest" and len(got["posted"]) == 1
    hub.move_record(M(hub, "amara"), got["ref"], _form(got["posted"][0])["to"])
    again = _rest(_page(hub, limit=2, **more))[:2]  # and as the server draws it once the move is made
    assert [x[1][:6] for x in again] == ["2 of 5", "2 of 5"]
    assert _listed(hub, again[1][2]) == _held(hub, lambda r: r["status"] == "doing")


@pytest.mark.integration   # a browser
def test_in_manual_order_a_card_placed_last_of_those_drawn_stays_above_the_words(jobs):
    hub, _, _ = jobs
    got = _in_chrome(_page(hub, limit=2, order="rank"), """
    const col = document.querySelector('.col[data-col="todo"]'), [first, second] = col.querySelectorAll("[data-place]");
    drag(first, col, rect(col).bottom - 1, () => {
      out.order = [...col.querySelectorAll("[data-place]")].map((x) => x === first ? "first" : "second");
      out.last = col.lastElementChild.className; out.rest = col.querySelector(".col-rest-n").textContent;
      out.after = second.dataset.place; say();
    });
    """)
    assert got["order"] == ["second", "first"] and got["last"] == "col-rest" and got["rest"] == "2 of 6"
    assert _form(got["posted"][0])["after"] == got["after"]


@pytest.mark.integration   # a browser
def test_move_to_from_the_keyboard_and_a_refusal_put_the_words_back(jobs):
    hub, _, _ = jobs
    page = _page(hub, limit=2)
    got = _in_chrome(page, """
    const col = (k) => document.querySelector('.col[data-col="' + k + '"]');
    const read = () => ["todo", "doing"].map((k) => col(k).querySelector(".col-rest-n").textContent);
    let answer = null;
    window.fetch = (url, opts) => new Promise((go) => { answer = answer || go; });
    const card = col("todo").querySelector("[data-card]"), form = card.querySelector("form.move-to");
    form.elements.to.value = "doing";
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    out.moving = read();
    answer({ ok: false, text: () => Promise.resolve("<main><p>Not now.</p></main>") });
    until(() => !card.classList.contains("pending"), "the card to be put back").then(() => {
      out.back = read(); out.home = col("todo").contains(card); out.last = col("todo").lastElementChild.className; say();
    }).catch((e) => { out.error = e.message; say(); });
    """)
    assert got["moving"] == ["1 of 5", "3 of 5"]
    assert got["back"] == ["2 of 6", "2 of 4"] and got["home"] is True and got["last"] == "col-rest"


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [390, 1280])
def test_the_words_are_read_at_any_width_and_the_link_says_which_column(jobs, width):
    hub, _, _ = jobs
    page = f'<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>{_page(hub)}</main></body>'
    got = _measure(page, width, """
    const p = document.querySelector(".col-rest"), a = p.querySelector("a"), col = p.closest(".col").getBoundingClientRect();
    const box = (n) => { const r = n.getBoundingClientRect(); return [r.left, r.right, r.width, r.height]; };
    return { page: document.documentElement.scrollWidth, col: [col.left, col.right], p: box(p), a: box(a), name: a.textContent,
             shown: getComputedStyle(p).visibility + " " + getComputedStyle(p).display, hidden: !!p.closest("[aria-hidden]"),
             size: parseFloat(getComputedStyle(p).fontSize) };
    """)
    assert got["page"] <= width and got["shown"] == "visible block" and got["hidden"] is False and got["size"] >= 12
    assert got["name"] == "Open as a list: Todo"  # what a screen reader is told of the link by itself
    for box in (got["p"], got["a"]):
        assert box[0] >= got["col"][0] and box[1] <= got["col"][1] and box[1] <= width and box[2] > 40, got
    assert got["a"][3] >= 24  # a finger's width
