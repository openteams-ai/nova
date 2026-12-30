"""UI 7.2-7.4 and phase 8: narrow screens, accessibility and the visual system. There is no browser here, so these read the
style sheet, the script and the HTML the server draws: the tokens pass 4.5:1, nothing is faded by opacity, the page holds its
breakpoints and its seven sizes, the filters are labelled, a refusal is tied to its field, and a type's page opens on its
preview and who decides."""

import pytest
import json
import re
from html import escape
from html.parser import HTMLParser

from notes import notes  # noqa: F401 - a fixture: dms and its test data, with a few notes
from test_web import call, server, token  # noqa: F401 - server is a fixture the notes use
from chrome_helper import chrome_say, find_chrome as _chrome
from panel_yard import marked
from test_page_editor import _run_in_chrome
from test_page_tree import pages  # noqa: F401 - a fixture: two kinds of page in one tree
from nova.web import assets
from nova.web.server import App

CSS = assets.CSS


def _tokens(block: str) -> dict:
    return dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-fA-F]{6})\b", block))


LIGHT = _tokens(CSS[:CSS.index("@media (prefers-color-scheme:dark)")])
DARK = _tokens(assets._DARK)


def _lum(hexcolour: str) -> float:
    r, g, b = (int(hexcolour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4
    return .2126 * f(r) + .7152 * f(g) + .0722 * f(b)


def _ratio(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def _rules(css: str):
    for m in re.finditer(r"([^{}]*)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        yield m.group(1).strip(), m.group(2)


TEXT_PAIRS = (
    [(f"{k}-fg", f"{k}-bg") for k in ("loz-default", "loz-inprogress", "loz-success", "loz-removed", "loz-moved", "loz-new",
                                      "lozb-default", "lozb-inprogress", "lozb-success", "lozb-removed", "lozb-moved", "lozb-new")]
    + [("fg", "bg"), ("subtle", "bg"), ("subtlest", "bg"), ("subtle", "sunken"), ("subtlest", "sunken"), ("subtle", "neutral"),
       ("subtlest", "input-bg"), ("subtlest", "input-hover"), ("link", "bg"), ("link", "sunken"), ("selected-fg", "selected-bg"),
       ("danger-fg", "danger-bg"), ("success-fg", "success-bg"), ("warning-fg", "warning-bg"), ("info-fg", "info-bg"),
       ("discovery-fg", "discovery-bg"), ("brand-fg", "brand"), ("danger-on", "danger"), ("ki-fg", "ki-task"),
       ("ki-fg", "ki-gate"), ("ki-fg", "ki-notice"), ("ki-fg", "ki-hold"), ("ki-fg", "ki-automation"), ("fg", "raised")])
GRAPHIC_PAIRS = [("border-bold", "bg"), ("border-bold", "sunken"), ("border-bold", "raised"), ("brand", "bg"), ("link", "bg"), ("link", "sunken")]


def test_the_colour_tokens_reach_the_contrast_the_page_needs_in_both_themes():
    """Stage pills, diagram labels and placeholders read at 4.5:1 (text) and the lines and shapes of a diagram at 3:1."""
    for name, t in (("light", LIGHT), ("dark", DARK)):
        for fg, bg in TEXT_PAIRS:
            assert _ratio(t[fg], t[bg]) >= 4.5, f"{name}: {fg} on {bg} is {_ratio(t[fg], t[bg]):.2f}"
        for fg, bg in GRAPHIC_PAIRS:
            assert _ratio(t[fg], t[bg]) >= 3.0, f"{name}: {fg} on {bg} is {_ratio(t[fg], t[bg]):.2f}"
    # a placeholder is the secondary text's own colour, at full strength, never the browser's lighter grey
    assert re.search(r"::placeholder\{color:var\(--subtlest\);opacity:1\}", CSS)


def test_no_pill_or_diagram_label_is_faded_with_opacity():
    """A faded copy of a pill was 2.6-3.5:1; the quiet state is the quiet surface and text, so it keeps its contrast."""
    faded = [sel for sel, body in _rules(CSS)
             if re.search(r"(?<![-\w])opacity:\s*(?!1\b)\.?\d", body)
             and re.search(r"\.loz\b|\.ng-node|\.ng-edge|\.ng-label|\.ng-num|\.lc-key|\.wfs-came|\.wf-state|\.subtasks|\.thread\.resolved", sel)]
    # a state being dragged or waiting for the server is not a state of the work; the others must hold their contrast
    assert not [s for s in faded if "dragging" not in s and "pending" not in s], faded
    assert "fill:var(--link)" in CSS and ".ng .ng-node.current{border:3px solid var(--link)" in CSS   # a ring the dark theme can see
    assert ".ng .ng-node.dim{background:var(--sunken)" in CSS


def test_a_focused_thing_is_never_under_the_sticky_bar():
    assert re.search(r"html\{scroll-padding-top:72px\}", CSS)           # the 56 px bar and a gap
    # the settings have no bar of their own under it on a phone: tests/test_settings_column.py focuses a field there


def test_the_waiting_mark_shows_on_any_surface_and_differs_in_shape():
    rule = next(body for sel, body in _rules(CSS) if sel == ".ki.wait")
    assert "box-shadow:inset 0 0 0 2px var(--fg)" in rule and "background:transparent" in rule


def test_every_size_corner_and_breakpoint_comes_from_the_tokens():
    sizes = set(re.findall(r"font-size:var\(--fs-(\d)\)", CSS))
    assert sizes <= {"1", "2", "3", "4", "5", "6", "7"}
    literal = [(sel, n) for sel, body in _rules(CSS) for n in re.findall(r"font-size:(\d+)px", body)]
    assert all(assets._is_svg_text(sel) for sel, _ in literal), [x for x in literal if not assets._is_svg_text(x[0])]
    assert not re.search(r"border-radius:\d+px", CSS), "a corner is a radius token, not pixels"
    assert not re.search(r"rgba?\(0,\s*0,\s*0,\s*\.0\d\)", CSS), "a shadow is a shadow token"
    widths = {int(w) for w in re.findall(r"(?:max|min)-width:(\d+)px\)", " ".join(re.findall(r"@media[^{]*", CSS)))}
    allowed = set(assets.BREAKPOINTS) | {b + 1 for b in assets.BREAKPOINTS}
    assert widths <= allowed, widths - allowed
    # and a size or width written by hand lands on a token
    out = assets.on_tokens(".a{font-size:13px;border-radius:8px}.lc-node text{font-size:11px}"
                           "@media (max-width:700px){.b{font:600 9px/14px x;border-radius:2px}}@media (min-width:700px){.c{}}")
    assert "font-size:var(--fs-2);border-radius:var(--radius-md)" in out and ".lc-node text{font-size:11px}" in out
    assert "@media (max-width:640px){.b{font:600 var(--fs-1)/14px x;border-radius:var(--radius-xs)}}" in out
    assert "@media (min-width:901px)" in out


@pytest.mark.integration   # a browser
def test_the_sidebar_is_icons_in_the_middle_and_the_navigator_starts_folded_below_1366():
    boot = assets.COLS_BOOT
    assert f"w<=(HAS_NAV?{assets.RAIL_MAX}:{assets.RAIL_ALONE})" in boot.replace(" ", "") and f"w<{assets.TREE_MIN}" in boot and "@RAIL@" not in boot and "@ALONE@" not in boot
    assert "html.side-icons .side a.nav" in CSS and "font-size:0" in CSS
    assert "html.side-icons .col-resizer" not in CSS, "the rail keeps its resizer: dragging it wider gives the full sidebar"
    # what a person chose, kept, wins over the default; a default is not kept at all
    assert 'if(v==="1")return true;if(v==="0")return false' in boot and "if(v===dflt(c))localStorage.removeItem" in boot
    if _chrome():
        out = _run_in_chrome("""
          var boot = %s, rows = [];
          [[1000, null], [1000, "0"], [1300, null], [1301, null], [1500, null], [1500, "1"], [800, null]].forEach(function (c) {
            localStorage.clear();
            if (c[1] !== null) localStorage.setItem("nova.cols./.nav.hidden", c[1]);
            Object.defineProperty(document.documentElement, "clientWidth", { value: c[0], configurable: true });
            document.documentElement.className = "";
            (new Function(boot.replace("HAS_NAV=false", "HAS_NAV=true")))();
            var r = document.documentElement;
            rows.push([r.classList.contains("side-icons"), r.classList.contains("nav-hidden"), r.style.getPropertyValue("--side-w")]);
          });
          document.getElementById("out").textContent = JSON.stringify(rows);
        """ % json.dumps(re.sub(r"HAS_NAV=@HASNAV@", "HAS_NAV=true", boot)))
        assert json.loads(out) == [[True, True, "56px"], [True, False, "56px"], [True, True, "56px"], [False, True, "280px"], [False, False, "280px"],
                                   [False, True, "280px"], [False, True, "280px"]]


_SIDE_PAGE = """<!doctype html><meta charset=utf-8><style>body{margin:0}</style><body><script>var W = 1000;
Object.defineProperty(document.documentElement, "clientWidth", { get: function () { return W; }, configurable: true });
%s</script>
<div class="shell"><aside class="side" id="side"></aside><div class="col-resizer" data-col="side" tabindex="0"></div>
<div class="pane-tab" data-col="side"><button type="button" class="pane-toggle" data-col="side"></button></div></div><pre id=out></pre>
<script>%s</script><script>%s</script></body>"""

_SIDE_HEAD = """
var rows = [], R = document.documentElement, B = document.querySelector(".pane-toggle"), H = document.querySelector(".col-resizer");
H.setPointerCapture = function () {}; H.hasPointerCapture = function () { return true; }; H.releasePointerCapture = function () {};
function look(tag) { rows.push([tag, R.classList.contains("side-icons"), R.style.getPropertyValue("--side-w"), B.getAttribute("aria-label"),
  B.getAttribute("aria-expanded"), H.getAttribute("aria-valuenow"), localStorage.getItem("nova.cols./.side.hidden"),
  localStorage.getItem("nova.cols./.side")]); }
function key(k) { H.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true })); }
function resize(w) { W = w; window.dispatchEvent(new Event("resize")); }
function drag(xs) {
  var f = function (t, x) { H.dispatchEvent(new PointerEvent(t, { pointerId: 1, button: 0, clientX: x, bubbles: true })); };
  f("pointerdown", 280); xs.forEach(function (x) { f("pointermove", x); look("drag " + x); }); f("pointerup", xs[xs.length - 1]);
}
"""


def _side_in_chrome(script: str) -> dict:
    """Run the page's own boot and column scripts on a bare shell (a sidebar, its resizer and its button). The script has
    ``look(tag)`` (records the rail, the width, the button's name and state, the resizer's value and what is kept), ``key``,
    ``drag`` and ``resize``; it returns by pushing to ``rows``. The window's width is ``W``."""
    boot = assets.COLS_BOOT.replace("@HASNAV@", "false")
    doc = _SIDE_PAGE % (boot, assets.JS.replace("</script", "<\\/script"),
                        "(function () {" + _SIDE_HEAD + script + "\ndocument.getElementById('out').textContent = JSON.stringify(rows); })();")
    return {r[0]: r[1:] for r in json.loads(chrome_say(doc=doc, window=(1300, 900), budget=3000))}


@pytest.mark.integration   # a browser
def test_the_sidebar_is_a_rail_or_full_by_its_own_state_and_width_not_the_window_s():
    boot, js, css = assets.COLS_BOOT, assets.COLS_JS, assets.CSS
    # the look is the sidebar's: collapsed is the rail (side-icons), the window only moves the default; no empty strip is left
    assert 'toggle("side-icons",hid.side&&wide()>' in boot and "if(sv.side===null)hid.side=dflt(" in boot
    assert "side-hidden" not in boot and "side-hidden" not in css and "side-hidden" not in assets.NARROW_CSS
    assert "html.side-icons .pane-tab[data-col=side] svg" in css           # the button points the other way on the rail
    # the resizer is the rail's way to widen it: under SNAP it folds, past it it widens, the full width is kept
    assert "const SNAP = 120" in js and 'C.hide("side", true, !!keep)' in js and 'C.hide("side", false, !!keep)' in js
    assert 'verb = c === "side" ? (hidden ? "Widen the " : "Collapse the ")' in js
    if not _chrome():
        return
    # the first paint: a kept choice wins over the window's default; the old ".hidden" key ("1") still means the narrow form
    out = _run_in_chrome("""
      var boot = %s, rows = [];
      [[1000, null, null], [1023, null, null], [1024, null, null], [1000, "0", null], [1000, "0", 300], [1500, null, null], [1500, null, 300], [1500, "1", null],
       [1500, "1", 300], [1500, "0", null], [800, "1", null]].forEach(function (c) {
        localStorage.clear();
        if (c[1] !== null) localStorage.setItem("nova.cols./.side.hidden", c[1]);
        if (c[2] !== null) localStorage.setItem("nova.cols./.side", String(c[2]));
        Object.defineProperty(document.documentElement, "clientWidth", { value: c[0], configurable: true });
        document.documentElement.className = "";
        (new Function(boot))();
        var r = document.documentElement;
        rows.push([r.classList.contains("side-icons"), r.style.getPropertyValue("--side-w")]);
      });
      document.getElementById("out").textContent = JSON.stringify(rows);
    """ % json.dumps(assets.COLS_BOOT.replace("@HASNAV@", "false")))
    # (with no second column beside it, the panel of the spaces has its words from a small laptop's width on: 1024)
    assert json.loads(out) == [[True, "56px"], [True, "56px"], [False, "280px"], [False, "280px"], [False, "300px"], [False, "280px"], [False, "300px"], [True, "56px"],
                               [True, "56px"], [False, "280px"], [False, "56px"]]    # (800: the menu drawer, never the rail; its width is unused)
    # the button: the rail by default at 1000, full by the button, the rail again; the choice and the width are kept
    got = _side_in_chrome("""
      look("start"); B.click(); look("widened"); B.click(); look("collapsed"); key("ArrowRight"); look("key widens");
      for (var i = 0; i < 6; i++) key("ArrowLeft"); look("steps"); key("ArrowLeft"); look("under the least");
      key("ArrowRight"); look("back at the kept width"); key("Enter"); look("default");
      resize(1500); look("1500"); B.click(); look("1500 collapsed"); resize(1000); look("1000 kept"); key("Enter"); look("1000 default");
      resize(1500); B.click(); B.click(); look("1500 default again");
      drag([100, 300, 60]); look("dragged narrow"); drag([119]); look("119"); drag([120]); look("120"); key("Home"); look("home");
      key("Enter"); drag([300]); look("full at 300"); drag([200, 130, 100, 60]); look("down to the rail"); B.click(); look("button widens");
      drag([130, 60]); look("rail again"); key("ArrowRight"); look("key widens to the kept");
      drag([200, 150, 119]); look("rail by a different drag"); key("End"); look("end");
    """)
    rail, full = "Widen the sidebar", "Collapse the sidebar"
    assert got["start"] == [True, "56px", rail, "false", "56", None, None]              # the window's default at 1000
    assert got["widened"] == [False, "280px", full, "true", "280", "0", None]           # the button gives the full look
    assert got["collapsed"] == [True, "56px", rail, "false", "56", None, None]          # and the rail again (the default: not kept)
    assert got["key widens"] == [False, "280px", full, "true", "280", "0", None]        # a key on the rail's resizer widens it
    assert got["steps"][:2] == [False, "184px"] and got["steps"][4:] == ["184", "0", "184"]   # steps narrow the full sidebar...
    assert got["under the least"][:2] == [True, "56px"]                                 # ...under its least width it is the rail
    assert got["back at the kept width"][:2] == [False, "184px"]                        # and widening gives the last full width
    assert got["default"][:2] == [True, "56px"] and got["default"][5:] == [None, None]  # Enter: the default, nothing kept
    assert got["1500"][:2] == [False, "280px"] and got["1500 collapsed"] == [True, "56px", rail, "false", "56", "1", None]
    assert got["1000 kept"][:2] == [True, "56px"]                                       # a kept choice wins over the window
    assert got["1000 default"][:2] == [True, "56px"] and got["1000 default"][5] is None
    assert got["1500 default again"][:2] == [False, "280px"]
    # a drag: under the snap point (120) it is the rail while dragging and when it ends, past it the full look at that width
    assert got["drag 100"][:2] == [True, "56px"] and got["drag 300"][:2] == [False, "300px"] and got["drag 60"][:2] == [True, "56px"]
    assert got["dragged narrow"][5:] == ["1", None]                                     # kept: the rail; the width before the drag (the default) stays
    assert got["119"][:2] == [True, "56px"] and got["120"][:2] == [False, "180px"]
    assert got["home"][:2] == [True, "56px"]
    # a drag down to the rail passes through the least width (180): the way back is the width from before the drag, kept as well
    assert got["full at 300"][:2] == [False, "300px"] and got["full at 300"][6] == "300"
    assert got["down to the rail"][:2] == [True, "56px"] and got["down to the rail"][5:] == ["1", "300"]
    assert got["button widens"][:2] == [False, "300px"] and got["button widens"][5:] == [None, "300"]
    assert got["rail again"][:2] == [True, "56px"] and got["rail again"][6] == "300"
    assert got["key widens to the kept"][:2] == [False, "300px"] and got["rail by a different drag"][6] == "300"


def test_a_phone_gets_search_stacked_rows_and_boards_that_scroll_by_column():
    narrow = assets.NARROW_CSS
    assert "@media (max-width:900px){\n  .top form.search{display:block" in narrow       # search is there at 900 and below
    assert "main table.stacked:not(.kv)" in narrow and "content:attr(data-label)" in narrow and "tr.stack-head{display:none}" in narrow
    assert "scroll-snap-type:x proximity" in narrow and ".board>.col{scroll-snap-align:start}" in narrow
    assert ".filters select{width:100%!important}" in narrow and "details.menu-pop>ul{max-width:calc(100vw - 32px)}" in narrow
    # the script gives each cell its column's name, to tables with one header row and no spanning cells
    js = assets.NARROW_JS
    assert 'c.setAttribute("data-label", names[j])' in js and 'head.classList.add("stack-head")' in js and "colSpan > 1" in js


def test_the_page_draws_a_search_icon_and_the_rail_names(notes):  # noqa: F811
    hub, srv = notes
    sam = token(hub, "sam")
    page = call(srv, "GET", "/", sam)[1]
    assert 'class="search-icon"' in page and 'aria-label="Search people, records and work, or open a key"' in page
    links = re.findall(r'<a class="nav(?: on)?" href="[^"]*"[^>]*>', page)   # (a line of the spaces keeps its name too: below)
    assert links and page.count('<span class="nav-t">') >= len(links)   # the rail has no words on screen: each link keeps its name in a span


def test_the_navigators_button_says_what_it_is_beside_a_tree_that_no_space_holds_and_only_there(notes, pages):  # noqa: F811
    """What spaces hold is in the left panel: a second column that repeats it isn't drawn, nor its button."""
    button = r'<button type="button" class="pane-toggle" data-col="nav"[^>]*>.*?<span class="pane-name" aria-hidden="true">Navigator</span></button>'
    h, ids = pages
    code, _, tree = App(h, dev=True).handle("GET", f"/records/{ids['home']}", {"cookie": "nova_as=bo", "sec-fetch-site": "same-origin"}, b"")
    assert code == 200 and re.search(button, tree.decode(), re.S) and '<nav class="subnav"' in tree.decode()
    hub, srv = notes
    doc = hub.records.search("Document", limit=None)[0]
    kept = call(srv, "GET", f"/records/Document/{doc['id']}", token(hub, "sam"))[1]
    assert 'data-col="side"' in kept and 'data-col="nav"' not in kept and '<nav class="subnav"' not in kept
    assert marked(kept) == [f"/records/Document/{doc['id']}"]


def test_the_all_work_filters_have_labels(notes):  # noqa: F811
    hub, srv = notes
    page = call(srv, "GET", "/runs", token(hub, "rana"))[1]
    form = re.search(r'<form class="filters".*?</form>', page, re.S).group(0)
    for ident in ("runs-q", "runs-workflow", "runs-status"):
        assert f'<label class="visually-hidden" for="{ident}">' in form and f'id="{ident}"' in form
    assert 'role="search"' in form


def test_the_person_picked_for_work_is_named_by_its_label_and_the_note_is_read_with_it(notes):  # noqa: F811
    hub, srv = notes
    app = App(hub, dev=False)
    people = [{"id": "priya", "name": "Priya"}, {"id": "daniel", "name": "Daniel"}]
    html = app._assign_selects([{"key": "wf/sign", "title": "Sign it", "workflow": "A workflow", "role": "document-controller",
                                 "people": people, "barred": [{"name": "Noah", "why": "he wrote it"}]}], {}, here="wf")
    label = re.search(r"<label>.*?</label>", html, re.S).group(0)
    assert "<small" not in label and "goes to this person" not in label and "Sign it" in label
    ident = re.search(r'aria-describedby="([^"]+)"', label).group(1)
    note = re.search(rf'<small class="help" id="{ident}">(.*?)</small>', html, re.S).group(1)
    assert "It goes to this person" in note and "Not Noah: he wrote it." in note


def test_a_reason_that_starts_with_a_fields_label_is_tied_to_that_field():
    js = assets.NARROW_JS
    for word in ('querySelectorAll("ul.problems li, .flash.error ul li")', 'c.setAttribute("aria-invalid", "true")',
                 'c.setAttribute("aria-describedby", by.join(" "))', "li.id = li.id ||"):
        assert word in js, word


def test_the_mention_box_stays_a_text_box_that_says_whether_its_list_is_open():
    js = assets.JS
    box = js[js.index("function atPicker("):js.index("function atPickerCE(")]
    assert '"role", "combobox"' not in box and "role=combobox" not in box        # a textarea is not a combobox
    for word in ('area.setAttribute("aria-autocomplete", "list")', 'area.setAttribute("aria-controls", id)',
                 'area.setAttribute("aria-expanded", "true")', 'area.setAttribute("aria-expanded", "false")',
                 'area.setAttribute("aria-activedescendant"'):
        assert word in box, word
    assert 'removeAttribute("aria-controls")' not in box          # the box controls its list when the list is shut too


def test_one_icon_means_one_thing():
    from collections import Counter
    assert [k for k, n in Counter(assets.ICONS.values()).items() if n > 1] == []


def test_each_setting_and_each_page_of_the_audit_has_its_own_icon(notes):  # noqa: F811
    hub, srv = notes
    app = App(hub, dev=False)
    rana = hub.member("rana")
    icons = [ic for *_, ic in app.settings_links(rana)] + [p["icon"] for p in app.setup_pages(rana).values()]
    assert len(icons) > 6 and len(icons) == len(set(icons)), icons


def test_a_types_page_opens_on_its_preview_and_who_decides_with_its_table_and_json_folded(notes):  # noqa: F811
    hub, srv = notes
    page = call(srv, "GET", "/define/types/Document", token(hub, "rana"))[1]
    preview, keeps = page.index('<section class="type-preview">'), page.index("<summary>What it keeps</summary>")
    assert preview < keeps < page.index("<h3>Who decides</h3>")   # the preview first, the table folded under it
    assert '<fieldset class="card preview-form" disabled><legend>Preview: create ' in page
    assert re.search(r"<li><b>Document controller</b>: [^<]*Approve the document for use", page)
    assert page.count("<h3>Who decides</h3>") == 1          # in one place, not once for each workflow
    fold = re.search(r"<details class=\"section\"><summary>The text of v\d+ \(JSON\)</summary><pre class=\"code\">", page)
    assert fold and keeps < fold.start() and "<details class=\"section\" open" not in page
    # the type's own page proposes changes in the form
    assert 'href="/define/types/Document/edit">Propose a change' in page


def _rule(css: str, selector: str) -> str:
    return next(body for sel, body in _rules(css) if sel == selector)


def test_a_stacked_cell_keeps_everything_in_it_beside_its_label():
    """"Title <span>v3</span>" is one block with its label floating in the padding; a cell is not a grid whose children each
    become a row, and a heading cell in a body row is labelled the same way."""
    narrow = assets.NARROW_CSS
    cell = "main table.stacked:not(.kv) td,main table.stacked:not(.kv) th"
    body = _rule(narrow, cell)
    assert "display:flow-root" in body and "grid" not in body
    assert "grid-template-columns" not in narrow.split("table.stacked", 1)[1].split(".board{")[0]
    label = _rule(narrow, "main table.stacked:not(.kv) td::before,main table.stacked:not(.kv) th::before")
    assert "content:attr(data-label)" in label and "float:left" in label and "width:6rem" in label
    # the label takes no room of its own: it sits in the cell's left padding, so what follows it flows in one column
    assert "padding:4px 8px 4px calc(6rem + 16px)" in body and "margin:0 8px 0 calc(-6rem - 8px)" in label
    # a body row's heading cell gets its column name from the script, like the others
    assert 'c.tagName === "TH" ? "rowheader" : "cell"' in assets.NARROW_JS and "i && !c.hasAttribute" in assets.NARROW_JS
    # the header row stays hidden: its rule is as specific as the one that makes rows blocks
    assert "main table.stacked:not(.kv) tr.stack-head{display:none}" in narrow


def test_rail_links_that_share_an_icon_carry_different_monograms_and_every_link_has_a_flyout():
    mark = lambda icon, label: f"\x00{icon}\x00{label}\x00"
    html = "".join(mark("records", l) for l in ("Documents", "Decisions", "Deviations", "All records")) + \
        mark("view", "Open work") + mark("view", "Open &amp; late") + mark("inbox", "Your work")
    out = App._monograms(html)
    shown = re.findall(r'<span class="mono" aria-hidden="true">([^<]+)</span>', out)
    assert len(shown) == 6 and "\x00" not in out                      # the link that keeps its own icon gets none
    assert len(set(shown[:4])) == 4 and len(set(shown[4:])) == 2, shown
    assert all(1 <= len(m) <= 2 for m in shown) and "A" in shown       # one or two letters
    rail = assets.NARROW_CSS
    assert "html.side-icons .side a.nav .nav-t{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)" in rail  # read, not shown
    flyout = next(sel for sel, _ in _rules(rail) if ":hover .nav-t" in sel)
    assert ":focus-visible .nav-t" in flyout                              # keyboard focus shows it as hover does
    assert ".side .mono{display:none}" in rail and "html.side-icons .side .mono{display:block" in rail


def _tags(*groups) -> list[list[str]]:
    """The monograms ``_monograms`` gives, one list for each ``(icon, names)`` group, in the order of its names."""
    out = App._monograms("".join(f"\x00{icon}\x00{escape(n)}\x00\n" for icon, names in groups for n in names))
    assert "\x00" not in out
    each = iter([re.sub("<[^>]+>", "", part) for part in out.split("\n")])
    return [[next(each) for _ in names] for _, names in groups]


def test_a_monogram_leaves_out_the_words_its_group_shares():
    """Names that begin alike are told apart by what differs in them, not by the word they all begin with."""
    records, views = _tags(
        ("records", ["Harbour permits", "Harbour inspections", "Harbour vessel surveys", "Berths", "All records"]),
        ("view", ["Harbour map", "Quay map", "Late"]))
    assert records == ["P", "I", "V", "B", "A"]        # no H: three of the group say Harbour
    assert views == ["H", "Q", "L"]                    # a word is shared within a group: here it is map, not Harbour
    # a name with no word of its own keeps its words, and the others still lose the shared one
    assert _tags(("records", ["Harbour", "Harbour permits", "Harbour fees"])) == [["H", "P", "F"]]


def test_no_two_links_of_the_sidebar_have_the_same_monogram():
    """Two groups with the same names in them, one name twice in a group, more links of a name than it has letters, and
    names in other alphabets: every link that has a monogram has its own."""
    records, views, kept, alone = _tags(
        ("records", ["Berths", "Boats", "All records"]), ("view", ["Berths", "Boats", "Boat sheds"]),
        ("filter", ["Berths", "Berths", "Ox", "Ox", "Ox", "Ox", "Łodzie", "Доки", "Дома", "!", "!"]), ("inbox", ["Your work"]))
    assert records == ["B", "BO", "A"] and views[0] == "BE"          # Berths the record type, Berths the view
    assert alone == [""]                                             # its icon is its own: none
    every = records + views + kept
    assert all(every) and len(set(every)) == len(every), every
    assert all(len(t) <= 2 for t in every), every
    assert kept[6] == "Ł" and kept[7] == "Д"                         # a letter of the name, whatever its alphabet


class _Said(HTMLParser):
    """The words of each sidebar link a screen reader says: its text without what is ``aria-hidden``, or the name an
    attribute puts in its place."""

    def __init__(self, markup: str):
        super().__init__()
        self.said: dict[str, str] = {}
        self.href, self.open = None, []
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a["href"] in self.said:   # (what a closed line holds "Open its page" in, for a browser without the script)
            self.href = None
        elif tag == "a":
            self.href, self.open = a["href"], []
            self.said[self.href] = a.get("aria-label") or ""
        elif self.href:
            self.open.append(a.get("aria-hidden") == "true")

    def handle_endtag(self, tag):
        if tag == "a":
            self.href = None
        elif self.href and self.open:
            self.open.pop()

    def handle_data(self, data):
        if self.href and not any(self.open):
            self.said[self.href] += data


def test_a_screen_reader_says_each_links_full_name_and_never_its_monogram(notes):  # noqa: F811
    hub, srv = notes
    app, rana = App(hub, dev=False), hub.member("rana")
    side = app._sidebar({"path": "/", "query": {}}, rana)
    said = _Said(side).said
    spaces = {n.id: hub.title(n.rec) for n in hub.panel(rana).spaces}
    names = {"/": "Your work", **{f"/records/{ref}": name for ref, name in spaces.items()}}
    assert {h: said[h] for h in names} == names and len(names) > 4 and "Setup" in names.values()
    tags = re.findall(r'<span class="mono" aria-hidden="true">([^<]+)</span>', side)
    assert len(tags) == len(spaces) - 1 == len(set(tags)), tags      # each space has a monogram, no two the same; Setup and Your work have icons of their own


def test_the_law_line_is_at_the_foot_of_the_page_when_the_sidebar_is_a_rail():
    narrow = assets.NARROW_CSS
    assert "html.side-icons .main-legal{display:block}" in narrow and "side-hidden" not in narrow
    assert re.search(r"\.main-legal\{display:none;", narrow)
    src = open(assets.__file__.replace("assets.py", "server.py"), encoding="utf-8").read()
    assert '<p class="legal main-legal">' in src and "{page}{foot}</main>" in src


def test_a_width_query_never_applies_more_widely_than_it_was_written():
    snap = assets.on_tokens
    assert snap("@media (max-width:700px){.a{}}") == "@media (max-width:640px){.a{}}"
    assert snap("@media (max-width:767px){.a{}}") == "@media (max-width:640px){.a{}}"
    assert snap("@media (max-width:760px){.a{}}") == "@media (max-width:640px){.a{}}"
    assert snap("@media (max-width:1000px){.a{}}") == "@media (max-width:900px){.a{}}"
    assert snap("@media (max-width:900px){.a{}}") == "@media (max-width:900px){.a{}}"       # on a breakpoint: kept
    assert snap("@media (min-width:700px){.a{}}") == "@media (min-width:901px){.a{}}"       # min goes up
    assert snap("@media (min-width:641px){.a{}}") == "@media (min-width:641px){.a{}}"
    assert snap("@media (max-width:300px){.a{}}") == "@media (max-width:300px){.a{}}"       # under the first: as written
    from dmslib import office_pages
    assert "@media (max-width:640px){body.embed" in office_pages.EDITOR_CSS and "760" not in office_pages.EDITOR_CSS


def test_the_live_editors_status_is_never_hidden():
    hidden = [sel for sel, body in _rules(CSS) if ".live-status" in sel and re.search(r"display:\s*none", body)]
    assert hidden == []
    assert 'class: "live-status", role: "status"' in assets.JS


def test_a_state_you_have_not_reached_and_a_quiet_route_do_not_look_like_the_ones_that_count():
    dim = _rule(CSS, ".ng .ng-edge.dim")
    assert "stroke-dasharray" in dim and "stroke:var(--subtle)" in dim
    unseen = _rule(CSS, ".lc-moves .wf-state:not(.visited)>.wf-state-head .loz")
    assert "border:1px dashed var(--border-bold)" in unseen and "background:transparent" in unseen and "color:var(--subtle)" in unseen
    for name, t in (("light", LIGHT), ("dark", DARK)):
        assert _ratio(t["subtle"], t["surface"]) >= 4.5, name
        assert _ratio(t["subtle"], t["bg"]) >= 3.0 and _ratio(t["border-bold"], t["surface"]) >= 3.0, name


def test_a_refusal_marks_a_field_of_its_own_form_and_the_mark_goes_when_the_field_changes():
    js = assets.NARROW_JS
    assert 'document.querySelectorAll("main form label, dialog form label")' not in js     # not every form on the page
    assert 'li.closest("form")' in js and "compareDocumentPosition" in js and "for (const form of candidates(li))" in js
    assert 'c.removeAttribute("aria-invalid")' in js and 'c.addEventListener("input", clear, { once: true })' in js
    assert 'c.addEventListener("change", clear, { once: true })' in js and "if (li.dataset.tied) return;" in js


def test_a_table_is_marked_stacked_only_when_it_is_and_rows_added_later_get_their_labels():
    js = assets.NARROW_JS
    body = js[js.index("function stack(t) {"):js.index("let forms")]
    assert body.index('t.dataset.stack = "1"') > body.index("if (rows.length < 2) return;")     # marked after the checks
    assert "if (t.dataset.stack) return;" not in js                   # a stacked table is read again each time the page changes
    assert "if (i && !c.hasAttribute(\"data-label\"))" in body       # a row added later gets its column's name
    assert 'new MutationObserver(later).observe(document.body, { childList: true, subtree: true })' in js


def test_each_move_dialog_names_its_note_apart_so_two_on_a_page_never_share_an_id(notes):  # noqa: F811
    hub, srv = notes
    app = App(hub, dev=False)
    need = [{"key": "wf/sign", "title": "Sign it", "workflow": "A workflow", "role": "document-controller",
             "people": [{"id": "priya", "name": "Priya"}], "barred": []}]
    one = app._assign_selects(need, {}, here="wf", uid="run-1-review-approve")
    two = app._assign_selects(need, {}, here="wf", uid="run-1-review-reject")
    ids = lambda h: re.findall(r'id="(assign-help-[^"]+)"', h)
    assert len(ids(one)) == len(ids(two)) == 1 and ids(one) != ids(two)
    assert re.search(r'aria-describedby="%s"' % ids(one)[0], one) and re.search(r'aria-describedby="%s"' % ids(two)[0], two)
    src = open(assets.__file__.replace("assets.py", "records_pages.py"), encoding="utf-8").read()
    assert "_assign_selects(m.get(\"assign\") or [], form or {}, uid=" in src      # a record's move dialog names its own


def test_the_prose_headings_keep_their_order_the_auth_mark_its_corners_and_the_mention_avatar_room_for_its_initials():
    assert re.search(r"\.prose h3\{font-size:var\(--fs-3\);font-weight:700\}", CSS)
    h4, h5 = _rule(CSS, ".prose h4"), _rule(CSS, ".prose h5")
    assert "font-size:var(--fs-2);font-weight:700" in h4 and "font-size:var(--fs-2);font-weight:500" in h5 and "color:var(--subtle)" in h5
    assert "border-radius:var(--radius-md)" in _rule(CSS, ".auth-mark") and "pill" not in _rule(CSS, ".auth-mark")
    av = _rule(CSS, ".at .av")
    assert "font-size:var(--fs-1)" in av and "width:24px" in av and "height:24px" in av        # 12 px initials in a 24 px avatar
