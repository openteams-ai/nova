"""The drag code of a list, a board and a board with lanes, run in headless Chrome: a row dropped between two others and
into another section, a card dropped on another column of a board with lanes, and the manual-order script working
inside lanes. The page is drawn by the server and the script is the real one; the browser's POST is caught (nothing
answers it) and sent to the real endpoint, so what the drop asks for is what the hub writes.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import re
import urllib.parse

import pytest

from chrome_helper import NO_FRAMES_JS, after_load, app_css, chrome_json
from conftest import UNTIL_JS, M
from nova import views as viewmod
from nova.web import assets
from nova.web.server import App
from test_manual_order import (_order, _parcels, _reader, _types, _versions, _view, _writes)  # noqa: F401
from test_web import call, server, token  # noqa: F401 - server is a fixture

JOB = '''id = "Job"
key = "JOB"
scheme = "workshop-service"
[[field]]
name = "title"
[[field]]
name = "owner"
type = "choice"
choices = ["ada", "bo"]
labels = { ada = "Ada Lovelace", bo = "Bo Peep" }
[[field]]
name = "place"
rank = true
show = false
[[field]]
name = "status"
type = "choice"
choices = ["todo", "doing", "done"]
[lifecycle]
terminal = ["done"]
field = "status"
initial = "todo"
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

# what the page records of a drag: the posts it makes, never answered
CATCH = UNTIL_JS + """
const out = {}, posted = [];
window.fetch = (url, opts) => { posted.push({ url: String(url), body: String(opts.body) }); return new Promise(() => {}); };
const rect = (n) => n.getBoundingClientRect();
const say = () => { out.posted = posted; document.getElementById("out").textContent = JSON.stringify(out); };
const drag = (card, target, y, then) => {   // dragstart on the card, then drop on the target at height y
  const dt = new DataTransfer();
  card.dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer: dt }));
  // the script marks the card as dragged a moment later (a frame): wait for that, not for a time
  until(() => card.classList.contains("dragging"), "the dragged card to be marked").then(() => {
    target.dispatchEvent(new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: dt, clientY: y }));
    target.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt, clientY: y }));
    card.dispatchEvent(new DragEvent("dragend", { bubbles: true, dataTransfer: dt }));
    then();
  }).catch((e) => { out.error = e.message; say(); });
};
"""


def _in_chrome(fragment: str, script: str) -> dict:
    """The page ``fragment`` with the real script, then ``script`` (which says ``out`` into the page); what it said."""
    doc = ("<!doctype html><meta charset=utf-8><style>" + app_css() + "</style><body><main>" + fragment
           + "<pre id=out></pre></main><script>" + NO_FRAMES_JS + "</script><script>" + assets.JS.replace("</script", "<\\/script")
           + "</script><script>" + after_load(CATCH + script) + "</script></body>")
    return chrome_json(doc=doc, window=(1200, 1600), budget=4000, timeout=60)


def _form(post: dict) -> dict:
    return dict(urllib.parse.parse_qsl(post["body"]))


def _fragment(hub, member, widget: dict) -> str:
    one, wrong = viewmod.widget(widget, 0)
    assert not wrong, wrong
    w = viewmod.compute(hub, member, viewmod.View(id="t", title="T", widgets=[one]))[0]
    return App(hub, dev=False).view_widget({"me": member, "query": {}, "path": "/views/t"}, member, w, "T")


# ------------------------------------------------------------------------------------------------ a list
def _crated(hub):
    """Two crates and parcels a, b (north) and c, d (south), e in none, each in the order written."""
    _types(hub)
    amara = M(hub, "amara")
    north = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    south = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'south'})['id']}"
    a, b, c, d, e = _parcels(hub, "a", "b", "c", "d", "e")
    for ref, crate in ((a, north), (b, north), (c, south), (d, south)):
        hub.update_record(amara, ref, {"crate": {"reference": crate}})
    prev = None
    for ref in (a, b, c, d, e):  # a place each, in this order
        hub.place_record(amara, ref, after=prev)
        prev = ref
    return north, south, (a, b, c, d, e)


LIST = {"kind": "list", "type": "Parcel", "columns": ["name"], "order": "rank", "sections": "crate", "limit": 50}


@pytest.mark.integration   # a browser
def test_a_row_dropped_between_two_others_is_placed_between_them_in_one_version(hub, server):
    north, south, (a, b, c, d, e) = _crated(hub)
    amara = M(hub, "amara")
    page = _fragment(hub, amara, LIST)
    got = _in_chrome(page, f"""
    const row = (ref) => document.querySelector('[data-place="' + ref + '"]');
    const a = row("{a}"), b = row("{b}"), d = row("{d}");
    // d is in south: dropped on b, in the upper half of it (between a and b)
    drag(d, b, rect(b).top + 2, say);
    """)
    assert len(got["posted"]) == 1
    post = got["posted"][0]
    assert post["url"].endswith(f"/records/{d}/place")
    asked = _form(post)
    assert (asked["after"], asked["before"], asked["rank"], asked["sections"], asked["section"]) == \
        (a, b, "place", "crate", north)
    seen, seq = {r: _versions(hub, r) for r in (a, b, c, d, e)}, hub.db.events.max("seq") or 0
    code, _ = call(server, "POST", urllib.parse.urlparse(post["url"]).path, token(hub, "amara"),
                   form={**asked, "_back": "/views/parcels"})
    assert code == 303
    assert _order(hub) == ["a", "d", "b", "c", "e"]
    assert hub.records.read(*d.split("/"))["crate"] == {"reference": north}
    assert _versions(hub, d) == seen[d] + 1 and all(_versions(hub, r) == seen[r] for r in (a, b, c, e))
    assert [(x["action"], x["subject"]) for x in _writes(hub, seq)] == [("record.updated", d)]


@pytest.mark.integration   # a browser
def test_a_row_dropped_in_another_section_sets_its_field_with_its_place_in_one_version(hub, server):
    north, south, (a, b, c, d, e) = _crated(hub)
    amara = M(hub, "amara")
    page = _fragment(hub, amara, LIST)
    got = _in_chrome(page, f"""
    const row = (ref) => document.querySelector('[data-place="' + ref + '"]');
    const sec = document.querySelector('[data-section="{south}"]'), a = row("{a}");
    // a is in north: dropped on the south section below its last row
    drag(a, sec, rect(sec).bottom - 1, () => {{
      const bare = document.querySelector('[data-section=""]');   // and e, in none, dropped on an empty place of north
      const e = row("{e}"), north = document.querySelector('[data-section="{north}"]');
      out.first = posted.length;
      drag(e, north, rect(north).top + 1, say);
    }});
    """)
    assert len(got["posted"]) == 2 and got["first"] == 1
    mine = _form(got["posted"][0])
    assert (mine["after"], mine.get("before"), mine["sections"], mine["section"]) == (d, None, "crate", south)
    seen, seq = {r: _versions(hub, r) for r in (a, b, c, d, e)}, hub.db.events.max("seq") or 0
    code, _ = call(server, "POST", urllib.parse.urlparse(got["posted"][0]["url"]).path, token(hub, "amara"),
                   form={**mine, "_back": "/x"})
    assert code == 303
    assert hub.records.read(*a.split("/"))["crate"] == {"reference": south}
    assert _versions(hub, a) == seen[a] + 1 and all(_versions(hub, r) == seen[r] for r in (b, c, d, e))
    assert [(x["action"], x["subject"]) for x in _writes(hub, seq)] == [("record.updated", a)]
    order = [r["name"] for r in sorted(hub.records.search("Parcel", limit=None), key=lambda r: r["place"])]
    assert order.index("d") < order.index("a")  # below d, the last of south


def test_a_row_the_reader_may_not_place_has_nothing_to_drag(hub):
    _crated(hub)
    page = _fragment(hub, _reader(hub), LIST)
    assert "data-place" not in page and "draggable" not in page


# ------------------------------------------------------------------------------------------------ lanes
@pytest.fixture
def jobs(hub):
    hub.approve(M(hub, "amara"), "type", "Job", hub.propose("type", M(hub, "rana"), JOB)["version"])
    amara = M(hub, "amara")
    made, prev = {}, None
    for title, owner, status in (("one", "bo", "todo"), ("two", "ada", "doing"), ("three", "bo", "doing"),
                                 ("four", None, "todo"), ("five", "ada", "todo"), ("six", "bo", "todo"),
                                 ("seven", "bo", "todo")):
        rec = hub.create_record(amara, "Job", {"title": title, **({"owner": owner} if owner else {})})
        ref = f"Job/{rec['id']}"
        if status != "todo":
            hub.move_record(amara, ref, status)
        hub.place_record(amara, ref, after=prev)
        prev = made[title] = ref
    return hub, made


BOARD = {"kind": "board", "type": "Job", "group_by": "status", "columns": ["title"], "lanes": "owner", "limit": 50}
COLUMNS = [{"label": "To do", "states": ["todo"], "wip": 3}, {"label": "Under way", "states": ["doing", "done"]}]


@pytest.mark.integration   # a browser
def test_a_card_dragged_to_another_column_of_its_row_moves_and_to_another_row_does_not(jobs):
    hub, made = jobs
    amara = M(hub, "amara")
    page = _fragment(hub, amara, {**BOARD, "column": COLUMNS})
    got = _in_chrome(page, f"""
    const card = (ref) => document.querySelector('[data-card="' + ref + '"]');
    const lane = (name) => [...document.querySelectorAll(".lane")].find((l) => l.getAttribute("aria-label") === name);
    const col = (l, k) => l.querySelector('.col[data-col="' + k + '"]');
    const head = () => document.querySelector('.lane-head .col[data-col="todo"] header .n');
    const ada = lane("Ada Lovelace"), bo = lane("Bo Peep");
    out.start = [head().textContent, col(ada, "todo").querySelector("header .n").textContent];
    // two is in Ada's Under way: dropped on Bo's To do it goes nowhere (another row); on Ada's own To do it moves
    const two = card("{made['two']}");
    drag(two, col(bo, "todo"), 10, () => {{
      out.cross = posted.length;
      drag(two, col(ada, "todo"), 10, () => {{
        out.after = [head().textContent, head().classList.contains("over"), col(ada, "todo").querySelector("header .n").textContent,
                     col(ada, "todo").contains(two), document.querySelectorAll(".lane-head [data-wip]").length];
        say();
      }});
    }});
    """)
    assert got["start"] == ["5 of 3", "1"]  # five to do over the rows, one of them in Ada's: over the limit of three
    assert got["cross"] == 0  # a drop in another row's column is nobody's
    assert len(got["posted"]) == 1
    post = got["posted"][0]
    assert post["url"].endswith(f"/records/{made['two']}/move") and _form(post)["to"] == "todo"
    head, over, lane_count, there, heads = got["after"]
    # the limit is said once, over the rows, and kept in step as the card goes in: a sixth of three
    assert heads == 1 and over is True and lane_count == "2" and there is True
    assert head == "6 of 3"
    # what the form asks the server for is a move the hub makes
    hub.move_record(amara, made["two"], _form(post)["to"])
    assert hub.records.read(*made["two"].split("/"))["status"] == "todo"


@pytest.mark.integration   # a browser
def test_the_manual_order_script_places_a_card_within_its_column_of_its_row(jobs):
    hub, made = jobs
    amara = M(hub, "amara")
    page = _fragment(hub, amara, {**BOARD, "order": "rank"})
    assert page.count("data-ranked='") == 3  # a board a row, each ranked
    got = _in_chrome(page, f"""
    const card = (ref) => document.querySelector('[data-place="' + ref + '"]');
    const lane = (name) => [...document.querySelectorAll(".lane")].find((l) => l.getAttribute("aria-label") === name);
    const bo = lane("Bo Peep"), ada = lane("Ada Lovelace");
    const todo = (l) => l.querySelector('.col[data-col="todo"]');
    out.before = [...todo(bo).querySelectorAll("[data-place]")].map((x) => x.dataset.place);
    // seven (last of Bo's To do) dropped on the top half of one (the first of it): placed before it
    const seven = card("{made['seven']}"), one = card("{made['one']}");
    drag(seven, one, rect(one).top + 2, () => {{
      out.first = posted.length;
      // and the same card dropped on a column of another row, or on another column of its own: not a place
      drag(seven, todo(ada), 10, () => {{
        out.other_row = posted.length;
        say();
      }});
    }});
    """)
    mine = [made[t] for t in ("one", "six", "seven")]
    assert got["before"] == mine
    assert got["first"] == 1 and got["other_row"] == 1  # the drop in another row asked for nothing more
    post = got["posted"][0]
    assert post["url"].endswith(f"/records/{made['seven']}/place")
    asked = _form(post)
    assert (asked.get("after"), asked["before"], asked["rank"]) == (None, made["one"], "place")
    assert "sections" not in asked  # a board has no sections
    seen = {r: _versions(hub, r) for r in made.values()}
    seq = hub.db.events.max("seq") or 0
    code, _ = call_place(hub, post, asked)
    assert code == 303
    page = _fragment(hub, amara, {**BOARD, "order": "rank"})
    bo = page.split("aria-label='Bo Peep'")[1].split("</section></div>")[0] if "aria-label='Bo Peep'" in page else page
    assert re.findall(r'data-place="(Job/[^"]+)"', bo.split('data-col="todo"')[1].split("</section>")[0]) == \
        [made["seven"], made["one"], made["six"]]
    assert all(_versions(hub, r) == seen[r] for r in made.values())                         # its order is no part of what a record says
    assert [(x["action"], x["subject"]) for x in _writes(hub, seq)] == [("record.placed", made["seven"])]


def call_place(hub, post: dict, asked: dict):
    """The drop's own request, on a real server."""
    import threading
    from http.server import ThreadingHTTPServer
    from nova.web.server import make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        return call(f"http://127.0.0.1:{httpd.server_port}", "POST", urllib.parse.urlparse(post["url"]).path,
                    token(hub, "amara"),
                    form={**asked, "_back": "/views/t"})
    finally:
        httpd.shutdown()
        httpd.server_close()
