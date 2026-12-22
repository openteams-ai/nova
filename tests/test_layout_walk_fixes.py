"""The end walk's layout findings (2026-12-11): a record page never scrolls sideways (long values wrap), the workflow strip
reads in order at every width, a narrow Document spaces page has no blank gap, the workflow and block pages have no side
column (their details come below the content), the sidebar has a heading only where it has links, and a Location option
does not start with a lone "…"."""

import re

from conftest import M
from nova import schema
from nova.web.assets import CSS, JS
from nova.web.server import NO_SUBJECT, App
from test_web import call, server, token  # noqa: F401 - server is a fixture


def _rule(css: str, selector: str) -> str:
    """The declarations of the first rule that starts with ``selector{``."""
    return css.split(selector + "{", 1)[1].split("}", 1)[0]


def test_a_value_in_the_details_table_wraps_wherever_it_is_long_so_a_record_page_never_scrolls_sideways():
    rule = _rule(CSS, "table.kv td")
    assert "overflow-wrap:anywhere" in rule and "min-width:0" in rule


def test_a_long_workflow_strip_scrolls_inside_its_own_box_and_the_script_brings_the_current_stage_into_view():
    wide = re.search(r"@media \(min-width:\d+px\)\{\s*\.wf-strip>ol\.wfs\{([^}]*)\}", CSS).group(1)   # at whatever width it starts
    assert "flex-wrap:nowrap" in wide and "overflow-x:auto" in wide          # one row: no wrapped rows, no lone chevron
    assert "flex:none" in CSS.split(".wf-strip>ol.wfs>li{", 1)[1].split("}", 1)[0]   # a stage keeps its moves in its own column
    assert "wfs-now" in JS and ".wf-strip>ol.wfs" in JS and "scrollLeft" in JS.split("function fit(ol)", 1)[1]


def test_the_navigator_button_row_of_a_narrow_page_is_not_stretched_into_a_blank_gap():
    assert re.search(r"\.shell>\.subnav\{order:2\}\s*\.shell>main\{order:3\}\s*\.shell\{align-content:start\}", CSS)


def test_the_workflow_page_and_the_block_page_have_no_side_column_their_details_come_below(hub, server):
    rana = token(hub, "rana")
    pages = ["/workflows/workshop-customer-question", "/workflows/workshop-parts-reorder"]
    pages += [f"/blocks/{hub.blocks()[0]['block'].id}"]
    for path in pages:
        code, page = call(server, "GET", path, rana)
        assert code == 200, path
        assert 'class="issue' not in page and "issue-side" not in page and 'id="wf-slot"' not in page, path
        assert page.count('<aside class="details below">') == 1, path
        assert page.index('<aside class="details below">') > page.index("<h2>Versions</h2>") > 0, path   # below the content


def _sidebar(hub, monkeypatch, subjects, booking):
    app = App(hub, dev=False)
    app.subjects = subjects
    monkeypatch.setattr(hub, "of_base", lambda base: ["Booking"] if booking else [])
    return app._sidebar({"path": "/", "query": {}}, M(hub, "rana"))


def test_the_sidebar_has_an_organization_heading_only_when_there_are_links_under_it(hub, monkeypatch):
    bare = _sidebar(hub, monkeypatch, [], False)
    assert "Organization</div>" not in bare and '<div class="sec">Work</div>' in bare
    listed = _sidebar(hub, monkeypatch, [dict(NO_SUBJECT, type="Client", plural="Clients", path="clients")], False)
    under = listed.split('<div class="sec">Organization</div>', 1)[1].split('<div class="sec">', 1)[0]
    assert '<a class="nav' in under and 'href="/clients"' in under
    calendar = _sidebar(hub, monkeypatch, [], True)          # only the calendar: the heading is there for it
    assert re.search(r'<div class="sec">Organization</div>\s*<a class="nav[^>]*href="/schedule"', calendar)


def test_a_place_the_member_may_not_read_above_is_left_out_of_a_location_option_not_shown_as_a_lone_ellipsis():
    from nova.places import Places

    class Idx(Places):
        def __init__(self):
            pass

        def get(self, ref):
            return {"title": ref}

        def chain(self, ref):
            return ["Folder/b", "Space/a"]   # nearest owner first: the folder, then the space (not readable)

        def reaches(self, ref):
            return ref != "Space/a"

    idx = Idx()
    idx.hub = type("H", (), {"title": staticmethod(lambda r: r["title"]), "labelled": staticmethod(lambda r, key_last=False: r["title"] + " (DFOLD-4)")})()
    label = idx.label("Folder/c")
    assert not label.startswith("…") and label == "Folder/b › Folder/c (DFOLD-4)"


# ------------------------------------------------------------------------------------------ the re-walk's layout leftovers (2026-12-11)
def _media(css: str, query: str, holding: str) -> str:
    """The body of the first ``@media (query){ ... }`` block (braces matched) that holds ``holding``."""
    head = "@media (" + query + "){"
    at = css.index(head)
    while True:
        start, depth, i = at + len(head), 1, at + len(head)
        while depth:
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        if holding in css[start:i - 1]:
            return css[start:i - 1]
        at = css.index(head, i)


def test_on_a_narrow_screen_a_details_label_is_a_line_over_its_value_and_a_value_breaks_between_words():
    """F4: a long label (nowrap, 1% wide) took the width of the screen and the value was squeezed to a word column (or pushed off it).
    Under 641 px the table's rows are blocks: label over value, the value free to use the width and to break only between words."""
    narrow = _media(CSS, "max-width:640px", "table.kv>tbody").replace(" ", "").replace("\n", "")
    assert re.search(r"table\.kv,table\.kv>tbody,table\.kv>tbody>tr,table\.kv>tbody>tr>th,table\.kv>tbody>tr>td\{display:block", narrow)
    assert re.search(r"table\.kv>tbody>tr>th\{white-space:normal", narrow)                 # the label wraps, no longer nowrap
    assert re.search(r"table\.kv>tbody>tr>td\{[^}]*overflow-wrap:break-word", narrow)      # between words; not mid-word as "anywhere" does
    assert "overflow-wrap:anywhere" not in re.search(r"table\.kv>tbody>tr>td\{[^}]*\}", narrow).group(0)
    assert re.search(r"table\.kv th\{[^}]*white-space:nowrap", CSS)                         # wide screens keep the label on one line


def test_the_workflow_strip_scrolls_from_641_px_not_901_a_media_width_between_breakpoints_is_snapped_up():
    """F5: ``min-width:700px`` was served as 901px (on_tokens snaps a min-width up to the next breakpoint), so from 700 to 900 px the strip
    wrapped onto rows. The rule is written on the breakpoint (640 + 1), and nothing in the served CSS still says 700."""
    assert "min-width:700px" not in CSS and "min-width:901px){.wfs" not in CSS
    strip = _media(CSS, "min-width:641px", ".wf-strip>ol.wfs{")
    assert re.search(r"\.wf-strip>ol\.wfs\{[^}]*flex-wrap:nowrap[^}]*overflow-x:auto", strip)
    assert re.search(r"@media \(min-width:641px\)\{\.wfs>li\+li::before", CSS)           # the chevron between stages starts there too


def test_a_workflow_strip_that_scrolls_shows_it_and_is_scrolled_to_a_whole_stage():
    """F5: a shade at each edge that has more behind it (the box's own background, local and scroll), a thin scrollbar and stages that stop
    at the start of a stage; the script puts the box at a stage's start (no lone chevron), and does not move it when everything fits."""
    strip = _media(CSS, "min-width:641px", ".wf-strip>ol.wfs{")
    rule = re.search(r"\.wf-strip>ol\.wfs\{([^}]*)\}", strip).group(1).replace(" ", "").replace("\n", "")
    assert "no-repeatlocal" in rule and "no-repeatscroll" in rule and "scrollbar-width:thin" in rule
    assert re.search(r"\.wf-strip>ol\.wfs>li\{[^}]*scroll-snap-align:start", strip)
    bring = JS.split("function fit(ol)", 1)[1].split("var wide = new WeakMap()", 1)[0]
    assert re.search(r"scrollWidth\s*<=\s*ol\.clientWidth\)\s*return", bring)               # it fits: left alone, the first stage shows
    assert "ol.scrollLeft = left(start)" in bring and "kids[i]" in bring and "now.getBoundingClientRect().left" not in bring   # to a stage's start, not 24 px before the current


def test_the_moves_of_a_stage_in_a_scrolling_strip_are_never_wider_than_the_box_and_the_script_brings_them_whole_into_view():
    """Re-walk 3: at 1440 px with the navigator open the box is about 500 px wide, and the buttons of the stage after the current one
    ("Accept the b...", "Dr") were cut off at its edge. A stage is now at most the box's own width (a container query unit), the words of a
    move wrap inside its button, and the script scrolls so that the current stage and the next stage with moves are whole together or, where
    they do not fit together, the moves alone; it does it again when the box changes width (the navigator opened or folded)."""
    strip = _media(CSS, "min-width:641px", ".wf-strip>ol.wfs{")
    assert "container-type:inline-size" in re.search(r"\.wf-strip>ol\.wfs\{([^}]*)\}", strip).group(1)   # the box is what 100cqw measures
    assert "max-width:min(260px,100cqw)" in re.search(r"\.wf-strip>ol\.wfs>li\{([^}]*)\}", strip).group(1)   # not 260 px whatever the box
    moves = re.search(r"\.wfs>li>\.wfs-do \.btn\{([^}]*)\}", strip).group(1)
    assert "white-space:normal" in moves and "max-width:100%" in moves            # a long label wraps inside its button
    bring = JS.split("function fit(ol)", 1)[1].split("var wide = new WeakMap()", 1)[0]
    assert 'querySelector(".wfs-do")' in bring                                     # it looks for the stages that carry moves
    assert "ResizeObserver" in JS.split("function fit(ol)", 1)[1]                   # and does it again when the box changes width


def test_the_open_step_s_title_is_said_once_in_the_strip(hub, server):
    """F5: the title was the stage's heading, then the sentence ("Waiting for ...: title") and then the label of the buttons that lead to no
    stage. The sentence has it; the group says "Or" and is named for the step by its aria-label (not by text)."""
    from tests.workshop_shapes import LAB, _pat
    from conftest import follow_up_run, item_for
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"), {"category": "abnormal", "rationale": "low"})
    amara, flagged = M(hub, "amara"), item_for(hub, run, "review")
    hub.engine.decide(amara, flagged, "call-customer", "", seen=hub.engine.shown_digest(amara, flagged))
    run = follow_up_run(hub, run)
    page = call(server, "GET", f"/records/{run['record']}", token(hub, "noor"))[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert "wfs-step" not in strip and strip.count("<b>Call the customer</b>") == 1
    group = strip.split('class="wfs-act"', 1)[1].split("</div>", 1)[0]
    assert re.search(r'class="wfs-k"><span aria-hidden="true">Or</span>', group) and "visually-hidden" not in group
    assert 'class="wfs-act" role="group" aria-label="Call the customer"' in strip  # the name is an attribute, not text
    # with no button beside a stage the group is not an "Or" to anything: no word over it
    app, ref = App(hub), run["record"]
    rt, rec = hub.record_type(ref.split("/", 1)[0]), hub.records.read(*ref.split("/", 1))
    me = M(hub, "noor")
    parts = app.record_work_parts({"me": me}, ref, rt, rec, schema.first(rec, rt.lifecycle["path"]), f"/records/{ref}")
    parts["act"]["buttons"] = [(None, '<a class="btn primary">Only way</a>')]
    alone = app.workflow_strip(me, ref, rt, rec, schema.first(rec, rt.lifecycle["path"]), f"/records/{ref}", parts)
    assert 'aria-hidden="true">Or<' not in alone and "Only way" in alone and "wfs-act" in alone


def test_the_spaces_landing_says_where_the_tree_is_when_it_is_folded_away():
    """F6: on a narrow screen the tree is behind the Navigator button; the landing tells where to look (the page text is checked in
    test_space_outline), and shows the older words only while the navigator is open."""
    css = CSS.replace(" ", "")
    assert re.search(r"\.tree-pick-folded\{display:none\}", css)
    assert re.search(r"html\.nav-hidden\.tree-pick\{display:none\}html\.nav-hidden\.tree-pick-folded\{display:block\}", css)


def test_a_workflow_diagram_page_scrolls_the_diagram_in_both_directions_inside_the_window_height():
    """The diagram's box was as tall as the diagram (3283 px) with its horizontal scrollbar at the bottom of it."""
    assert re.search(r"\.wf-view \.wf-canvas\{max-height:min\(80vh,\s*760px\)\}", CSS)
    assert "overflow:auto" in _rule(CSS, ".flowwrap")                        # the box that scrolls


def test_a_form_in_parts_puts_next_on_the_row_of_its_other_buttons():
    """Next sat under the last field and Cancel on a row of its own below it. The script puts each part's Next into the form's button row
    (the parent of its submit button), shown only for its own part, before Save and Cancel."""
    parts = JS.split("function formTabs(root)", 1)[1].split("\n}\n", 1)[0]
    assert re.search(r"const bar = submit && submit\.parentElement !== form \? submit\.parentElement : null", parts)
    assert re.search(r"bar\.insertBefore\(next, bar\.firstChild\)", parts)
    assert re.search(r"nexts\.forEach\(\(b, j\) => \{ b\.hidden = j !== i; \}\)", parts)
    assert re.search(r"\.filters \.tab-next\{margin-top:0\}", CSS)


def _fit() -> str:
    """The strip script's layout function (it runs for each strip box)."""
    return JS.split("function fit(ol)", 1)[1].split("var wide = new WeakMap()", 1)[0]


def test_the_strip_script_keeps_every_stage_with_a_move_in_view_the_ones_behind_the_current_stage_too():
    """Re-walk 4: a back move ("Send back to the SME…" under an earlier stage) was scrolled out of the strip, because the script only looked
    at the stages after the current one (``j = n + 1``). It now keeps the current stage and every stage that carries moves in view, and where
    they do not fit side by side it gives the box the row, shrinks the plain stages between them to a mark, and last wraps the box to rows."""
    fit = _fit()
    assert "j = n + 1" not in fit and "n + 1" not in fit                       # no longer only the stages after the current one
    assert re.search(r'classList\.contains\("wfs-now"\)\s*\|\|\s*k\.querySelector\("\.wfs-do"\)', fit)   # the current stage and each that carries moves
    for step in ("wfs-full", "wfs-skip", "wfs-wrap"):
        assert step in fit                                                     # the ways to make them fit, in this order
    assert fit.index('add("wfs-full")') < fit.index('add("wfs-skip")') < fit.index('add("wfs-wrap")')
    wide = _media(CSS, "min-width:641px", ".wf-strip>ol.wfs{")
    assert re.search(r"\.wf-strip>ol\.wfs\.wfs-wrap\{[^}]*flex-wrap:wrap[^}]*overflow:visible", wide)   # rows: nothing to scroll to
    assert re.search(r"\.wf-strip>ol\.wfs\.wfs-full\{[^}]*flex-basis:100%", wide)                       # the whole row: the link goes under
    assert re.search(r"\.wfs>li\.wfs-skip>\*\{display:none\}", CSS) and "wfs-skip::after{content:" in CSS   # a mark: an ellipsis, in a stage's place


def test_the_strip_script_never_leaves_a_stage_cut_at_the_start_of_its_box():
    """Re-walk 4: a released batch's strip began with the tail of a stage ("CS", the end of its label) when the end of the strip stopped the
    scroll short of the next stage's start. A stage cut at the box's start is now a mark (and a mark cut so is dropped)."""
    fit = _fit()
    assert "q.left < at - 1 && q.right > at + 1" in fit                        # it looks for a stage cut at the start
    assert 'classList.contains("wfs-skip") ? "wfs-hide" : "wfs-skip"' in fit  # and makes it a mark, or drops the mark
    assert re.search(r"\.wfs>li\.wfs-skip\+li\.wfs-skip,\.wfs>li\.wfs-hide\{display:none\}", CSS)


def test_the_due_date_in_the_strip_s_sentence_is_never_broken_across_lines(hub):
    """Re-walk 4: the sentence under the strip broke a due date in two ("due 2026-12-" / "25 10:50"). The date and its time are one unit."""
    from tests.workshop_shapes import LAB, _pat
    from conftest import item_for
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    item = hub.engine.item(item_for(hub, run, "sort"))
    said = App(hub)._waits_for({**item, "due_at": "2026-12-25T15:50:00Z", "status": "open"}, "a step", True)
    assert re.search(r'· due <span class="nobr">2026-12-25 \d\d:\d\d</span>', said), said
    assert re.search(r"\.nobr\{white-space:nowrap\}", CSS)


def test_while_the_document_is_saved_before_a_move_the_pressed_button_and_the_page_s_other_moves_look_busy():
    """Re-walk 4: under the pointer the pressed (disabled) button lit up again as an enabled one (``button.primary:hover`` is more specific than
    ``button:disabled``), and the other moves looked pressable. The disabled look holds under the pointer, the button says it is busy, and the
    page says it is saving so the strip's moves are dull and cannot be pressed too (the same code serves a Word and an Excel file)."""
    assert re.search(r"button:disabled:hover,button:disabled:active,\.btn\[aria-disabled=true\]:hover", CSS)
    rule = _rule(CSS, "button:disabled:hover,button:disabled:active,.btn[aria-disabled=true]:hover,.btn[aria-disabled=true]:active")
    assert "var(--disabled-bg)" in rule and "var(--disabled-fg)" in rule
    assert "button:disabled[aria-busy=true]{cursor:progress}" in CSS
    other = re.search(r"html\[data-saving-first\] :is\(([^)]*)\) :is\(\.btn,button\)\{([^}]*)\}", CSS)
    assert other and ".wfs-do" in other.group(1) and "pointer-events:none" in other.group(2) and "var(--disabled-bg)" in other.group(2)
    save = JS.split("function saveBeforeMove()", 1)[1]
    assert 'submitter.setAttribute("aria-busy", "true")' in save and 'document.documentElement.setAttribute("data-saving-first", "")' in save
    assert 'document.documentElement.removeAttribute("data-saving-first")' in save.split("const end = () => {", 1)[1].split("};", 1)[0]   # and it goes back

def test_the_sidebar_is_stacked_above_the_page_content_so_a_rail_flyout_is_not_painted_over_by_a_board():
    """The sidebar is sticky (a stacking context at level 0); a board after it in the markup is positioned and painted over its
    flyout ("Do" showing, the rest under the Draft column). On wide screens it has its own z-index: at least the resizers' (6, which
    come after it and must still paint over its edge), below the pane buttons' (7), the ribbon's (10) and the top bar's (20)."""
    def z(selector: str, css: str = CSS) -> int:
        return int(re.search(r"z-index:(\d+)", _rule(css, selector)).group(1))

    wide = CSS.split("@media (min-width:901px){", 1)[1].split("@media (max-width:900px)", 1)[0]
    side = z(".side", wide)
    assert z(".col-resizer", wide) <= side < z(".pane-tab", wide)
    ribbon = int(re.search(r"\.ribbon\{position:sticky;[^}]*z-index:(\d+)", CSS).group(1))
    assert side < ribbon < z(".top")
    # under 900 px the sidebar is a fixed overlay above everything it covers, and stays at 30
    narrow = CSS.split("@media (max-width:900px){", 1)[1]
    assert re.search(r"\.side\{display:none;position:fixed;[^}]*z-index:30", narrow)
