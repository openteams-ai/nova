"""Putting the records under one parent in order in the tree (#556): a row dropped between two others, Alt with the up and
down arrows, and "Move up" and "Move down" in the "Move to…" dialog. Run in headless Chrome over the running app with the
browser's own drags and keys, at a computer's width and at a phone's; the order asked for is read back from the hub.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import json
import threading
import urllib.parse
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from chrome_helper import chrome_tab
from conftest import M
from dmstree import ERRAND, doc, errand, folder, in_force, link, proposal_template, ref, release, space
from nova.web.outline import Tree
from nova.web.server import App, make_handler
from test_move_drag import HELPERS, in_chrome, opened, row_of, tree_html
from test_move_place import STAGE, versions
from test_rank import dms, placed, rank, shelf, shown  # noqa: F401 - dms and shelf are fixtures
from test_web import server  # noqa: F401 - a fixture
from test_workflow_editor_in_browser import ALT, Driven

SIZES = [(1280, 900), (390, 844)]


class Hand(Driven):
    """A person at the outline of the spaces: rows by the title of their record."""

    def at(self, selector: str, dx: float = 0.5, dy: float = 0.5) -> tuple[float, float]:
        """The point, with the row in the middle of its column: clear of the bar that stays at the top of it."""
        self.run(f"(document.querySelector({json.dumps(selector)}) || document.body).scrollIntoView({{ block: 'center' }})")
        return super().at(selector, dx, dy)

    def row(self, title: str) -> str:
        self.run("(() => { for (const a of document.querySelectorAll('main .otree a.ot-name')) a.closest('.ot-row').dataset.t = "
                 "a.querySelector('.ot-title').textContent; })()")
        return f"main .otree .ot-row[data-t={json.dumps(title)}]"

    def drop(self, title: str, onto: str, part: float) -> str:
        """The row dragged onto another, at ``part`` of its height, and let go. Returns where the page drew its line just before."""
        x, y = self.at(self.row(title) + " .ot-title")
        self.call("Input.setInterceptDrags", enabled=True)
        self.mouse("mouseMoved", x, y)
        self.mouse("mousePressed", x, y)
        for i in range(1, 5):   # far enough for the browser to start a drag of its own
            self.mouse("mouseMoved", x + 4 * i, y + 3 * i, held=True)
        data = self.chrome.event("Input.dragIntercepted")["data"]
        x, y = self.at(self.row(onto), 0.5, part)
        for kind in ("dragEnter", "dragOver"):
            self.call("Input.dispatchDragEvent", type=kind, x=x, y=y, data=data)
        line = self.run("(() => { const n = document.querySelector('.ot-put-before, .ot-put-after'), o = document.querySelector('.ot-over'); return "
                        "n ? (n.matches('.ot-put-before') ? 'before ' : 'after ') + n.querySelector('.ot-title').textContent "
                        ": o ? 'into ' + o.querySelector('.ot-title').textContent : ''; })()")
        self.call("Input.dispatchDragEvent", type="drop", x=x, y=y, data=data)
        self.mouse("mouseReleased", x, y)
        self.call("Input.setInterceptDrags", enabled=False)
        self.settle()
        return line

    def titles(self, parent: str) -> list[str]:
        """The rows under ``parent``, as the page has them now."""
        return self.run("Array.from(document.querySelector('main .otree details[data-id=\"" + parent + "\"] > ul').children)"
                        ".map((li) => li.querySelector('.ot-title').textContent)")

    def said(self, words: str) -> None:
        self.until(f"(document.querySelector('.ot-note') || {{}}).textContent.includes({json.dumps(words)})")


@contextlib.contextmanager
def outline(h, window, who="rana", path="/records/Space"):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(h, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=window) as (chrome, tab, _):
            d = Hand(chrome, tab)
            d.until("document.querySelector('main .otree a.ot-name')")
            if d.run("document.documentElement.classList.contains('nav-hidden')"):   # a phone starts with the tree folded
                d.click(".pane-toggle[data-col=nav]")
            d.until("document.querySelector('main .otree a.ot-name').getBoundingClientRect().height")
            d.run("document.querySelectorAll('main .otree details[data-id]').forEach((x) => { x.open = true; })")
            yield d
    finally:
        httpd.shutdown()
        httpd.server_close()


def until(h, box: str, order: list[str], d) -> None:
    """The hub has the order, once the page's request is answered."""
    for _ in range(200):
        if shown(h, box) == order:
            return
        d.run("new Promise((go) => setTimeout(go, 25))")
    assert shown(h, box) == order


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("window", SIZES, ids=["computer", "phone"])
def test_a_row_dragged_between_two_others_goes_there_and_undo_puts_it_back(shelf, window):  # noqa: F811
    h, box, (a, b, dd, e) = shelf
    n = versions(h, e)
    with outline(h, window) as d:
        assert d.drop("Echo", "Bravo", 0.15) == "before Bravo"
        d.said("“Echo” is now 2 of 4.")
        assert d.titles(box) == ["Alpha", "Echo", "Bravo", "Delta"]
        until(h, box, ["Alpha", "Echo", "Bravo", "Delta"], d)
        assert d.drop("Alpha", "Delta", 0.85) == "after Delta"                  # the last place in the list
        until(h, box, ["Echo", "Bravo", "Delta", "Alpha"], d)
        d.click(".ot-note .ot-undo")
        until(h, box, ["Alpha", "Echo", "Bravo", "Delta"], d)
        assert d.titles(box) == ["Alpha", "Echo", "Bravo", "Delta"]
        d.run("location.reload()")
        d.chrome.event("Page.loadEventFired")
        assert d.titles(box) == ["Alpha", "Echo", "Bravo", "Delta"]             # as the server draws it
    assert versions(h, e) == n and [ev["actor"] for ev in placed(h)] == ["rana"] * 3


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("window", SIZES, ids=["computer", "phone"])
def test_alt_with_the_arrows_moves_a_row_up_and_down_and_the_focus_stays_on_it(shelf, window):  # noqa: F811
    h, box, _ = shelf
    with outline(h, window) as d:
        d.run(f"document.querySelector({json.dumps(d.row('Bravo'))} + ' a').focus()")
        assert d.run("document.activeElement.getAttribute('aria-keyshortcuts')") == "Alt+ArrowUp Alt+ArrowDown"
        focused = "document.activeElement.querySelector('.ot-title').textContent"
        for _ in range(3):                                                        # at once, one after the other: each is kept
            d.key("ArrowDown", ALT)
        d.said("“Bravo” is the last here.")
        assert d.run(focused) == "Bravo" and d.titles(box) == ["Alpha", "Delta", "Echo", "Bravo"]
        d.key("ArrowUp", ALT)
        d.said("“Bravo” is now 3 of 4.")
        until(h, box, ["Alpha", "Delta", "Bravo", "Echo"], d)
        d.key("ArrowUp")                                                           # without Alt it only goes to the row above
        assert d.run(focused) == "Delta" and d.titles(box) == ["Alpha", "Delta", "Bravo", "Echo"]
    assert len(placed(h)) == 3


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("window", SIZES, ids=["computer", "phone"])
def test_the_dialog_moves_a_row_up_and_down_for_those_who_cannot_drag(shelf, window):  # noqa: F811
    h, box, (a, *_) = shelf
    with outline(h, window) as d:
        d.run(f"document.querySelector('.ot-moveto[data-moveto=\"{a}\"]').click()")
        d.until("document.querySelector('dialog.ot-picker[open] .ot-down')")
        d.click("dialog.ot-picker .ot-down")
        d.click("dialog.ot-picker .ot-down")
        assert d.run("document.querySelector('dialog.ot-picker .ot-at').textContent") == "3 of 4"
        d.click("dialog.ot-picker .ot-up")
        d.click("dialog.ot-picker .ot-cancel")
        until(h, box, ["Bravo", "Alpha", "Delta", "Echo"], d)
        assert d.run("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("window", SIZES, ids=["computer", "phone"])
def test_a_row_dropped_between_two_of_another_folder_is_moved_there(shelf, window):  # noqa: F811
    h, box, (a, b, dd, e) = shelf
    top = h.owner_chain(h.records.read(*a.split("/", 1)))[-1]
    one = ref(doc(h, "rana", "One", top))
    with outline(h, window) as d:
        assert d.drop("One", "Box", 0.9) == "before Alpha"                         # under an open row: the first in it
        d.said("Moved “One” to")
        until(h, box, ["One", "Alpha", "Bravo", "Delta", "Echo"], d)
        assert d.drop("Echo", "Box", 0.1) == "before Box"                          # and out of it, above the folder
        d.said("Moved “Echo” to")
        until(h, top, ["Echo", "Box"], d)
        assert d.drop("Alpha", "Box", 0.5) == "into Box"                           # the middle of a place is still the place
    assert shown(h, box) == ["One", "Alpha", "Bravo", "Delta"] and rank(h, one)


@pytest.mark.integration   # a browser
def test_what_the_server_refuses_is_said_and_the_row_goes_back(shelf):  # noqa: F811
    h, box, (a, b, dd, e) = shelf
    top = h.owner_chain(h.records.read(*a.split("/", 1)))[-1]
    with outline(h, SIZES[0]) as d:
        for r in (a, b):                                                           # both are taken away meanwhile, on another page
            h.place(M(h, "rana"), r, top)
        d.drop("Echo", "Bravo", 0.15)
        d.said("no longer there")
        assert d.titles(box) == ["Delta", "Echo"] and shown(h, box) == ["Delta", "Echo"]
    assert not placed(h)


# ------------------------------------------------------------------------------------------------ which rows, and what is asked
def test_every_row_under_a_parent_is_put_in_order_but_what_a_package_locks_and_what_a_reader_sees(dms, server):  # noqa: F811
    h = dms
    in_force(h, ERRAND, STAGE)
    where = space(h, "Work")
    job = ref(errand(h, "Paint", where))
    stage = ref(h.create_record(M(h, "rana"), "Stage", {"title": "Stage", "owned_by": link(where)}))
    t = proposal_template(h)
    release(h, t["template"])
    page = tree_html(server, "rana", h)
    assert all(" data-order" in row_of(page, r) and 'class="ot-grip"' in row_of(page, r) for r in (job, stage, t["template"]))
    assert "data-move" not in row_of(page, stage) and f'data-moveto="{stage}"' in page and f'data-pick="{stage}"' not in page
    assert " data-order" not in row_of(page, ref(where)) and " data-order" not in row_of(page, t["cover"])
    assert "data-order" not in tree_html(server, "liam", h)
    # one drawn under its owner, but kept under another record, is not put in order among its owner's
    rec = h.create_record(M(h, "rana"), "Stage", {"title": "Below", "owned_by": link(where), "parent": link(stage)})
    below = {"rec": rec, "ref": ref(rec)}
    may, not_this = (SimpleNamespace(hub=h, edits=refs, read_types={}) for refs in ({ref(rec)}, {stage}))
    assert Tree.orderable(may, below, None, stage) and not Tree.orderable(may, below, None, ref(where)) and not Tree.orderable(may, below, None, None)
    assert not Tree.orderable(not_this, below, None, stage)   # nor by who may edit the one above it, and not this one


def bodies(got: dict) -> list[dict]:
    return [dict(urllib.parse.parse_qsl(p["body"])) for p in got["posted"]]


@pytest.mark.integration   # a browser
def test_several_rows_dropped_between_two_keep_the_order_they_had(shelf, server):  # noqa: F811
    h, box, (a, b, dd, e) = shelf
    tree = opened(tree_html(server, "rana", h))
    ok = lambda r: f'{{ ok: true, ref: "{r}", from: "{box}", to: "{box}", path: "Manual › Box", title: "x" }}'  # noqa: E731
    got = in_chrome(tree, HELPERS + f"""
    answers.push({ok(b)}, {ok(e)});
    [{e!r}, {b!r}].forEach((r) => tick(box(r)));                                  // ticked the last first
    drag(link("{b}"), link("{a}").closest(".ot-row"), 0.1);
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(say).catch((x) => {{ out.error = x.message; say(); }});
    """)
    assert [p["url"].split("/records/")[1].removesuffix("/place") for p in got["posted"]] == [b, e]
    assert bodies(got) == [{"to": box, "before": a}, {"to": box, "after": b, "before": a}]


@pytest.mark.integration   # a browser
def test_a_row_only_put_in_order_says_it_is_not_moved_elsewhere_and_one_dropped_where_it_is_asks_nothing(dms, server):  # noqa: F811
    h = dms
    in_force(h, ERRAND, STAGE)
    where = space(h, "Work")
    f, job = ref(folder(h, "rana", "Folder", where)), ref(errand(h, "Paint", where))
    stage = ref(h.create_record(M(h, "rana"), "Stage", {"title": "Stage", "owned_by": link(where)}))
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, f"""
    drag(link("{stage}"), row("{f}"));                                              // onto a folder
    out.no = document.querySelector(".ot-note").textContent;
    drag(link("{stage}"), link("{job}").closest(".ot-row"), 0.9);                  // under the row it is under already
    out.asked = posted.length;
    say();
    """)
    assert "put in order where it is" in got["no"] and got["asked"] == 0


@pytest.mark.integration   # a browser
def test_undo_of_a_move_out_of_a_list_by_title_does_not_put_that_list_in_order(shelf, server):  # noqa: F811
    h, box, (a, b, dd, e) = shelf
    top = h.owner_chain(h.records.read(*a.split("/", 1)))[-1]
    move = f"""
    answers.push({{ ok: true, ref: "{b}", from: "{box}", to: "{top}", path: "Manual", title: "Bravo" }},
                 {{ ok: true, ref: "{b}", from: "{top}", to: "{box}", path: "Manual › Box", title: "Bravo" }});
    drag(link("{b}"), row("{top}"));
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(() => {{
      document.querySelector(".ot-note .ot-undo").click();
      return until(() => document.querySelector(".ot-note").textContent.includes("back"), "the notice that it is back");
    }}).then(say).catch((x) => {{ out.error = x.message; say(); }});
    """
    assert bodies(in_chrome(opened(tree_html(server, "rana", h)), move)) == [{"to": top}, {"to": box}]
    h.place(M(h, "rana"), e, box, before=b)                                      # and one put in order by hand gets it back where it was
    assert bodies(in_chrome(opened(tree_html(server, "rana", h)), move)) == [{"to": top}, {"to": box, "after": e, "before": dd}]
