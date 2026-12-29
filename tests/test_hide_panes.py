"""The two left panes (the sidebar, and a record page's navigator) can each be narrowed: a button on each, the "[" key for
the sidebar, and the state kept per browser the way the widths are, applied before first paint. The navigator hides to a thin
strip; the sidebar collapses to the rail of icons (and widens again), never to an empty strip."""

import pytest
import json
import re

from notes import notes  # noqa: F401 - a fixture: dms and its test data, with a few notes
from test_web import call, server, token  # noqa: F401 - server is a fixture the notes use
from chrome_helper import find_chrome as _chrome
from test_page_editor import _run_in_chrome
from nova.web import assets

pytestmark = pytest.mark.integration   # a browser


def _buttons(page):
    return {m.group(1): m.group(0) for m in re.finditer(r'<button type="button" class="pane-toggle" data-col="(\w+)"[^>]*>', page)}


def test_each_left_pane_has_its_own_toggle_and_the_saved_state_is_drawn_before_first_paint(notes):  # noqa: F811
    hub, srv = notes
    page_ = hub.records.search("Document", limit=None)[0]
    sam = token(hub, "sam")
    two = call(srv, "GET", f"/records/Document/{page_['id']}", sam)[1]
    one = call(srv, "GET", "/", sam)[1]
    # a button on each pane, with its name, state, what it controls, and a tooltip; the key only on the sidebar's
    b = _buttons(two)
    assert set(b) == {"side", "nav"}
    for col, label in (("side", "Collapse the sidebar"), ("nav", "Hide the navigator")):
        assert f'aria-label="{label}"' in b[col] and 'aria-expanded="true"' in b[col] and "title=" in b[col]
    assert 'aria-controls="side"' in b["side"] and 'aria-controls="subnav"' in b["nav"] and re.search(r'<nav class="subnav"[^>]* id="subnav">', two)
    assert 'aria-keyshortcuts="["' in b["side"] and "aria-keyshortcuts" not in b["nav"]
    assert set(_buttons(one)) == {"side"}                       # no navigator, no button for it
    # the state is read in the page, before the shell, from the same place as the widths; the key and the strip are in the script
    boot = re.search(r"<script>(\(function\(\)\{\nvar P=.*?)</script>", two, re.S).group(1)
    assert boot.index("NovaCols") < two.index('<div class="shell has-subnav">') and '".hidden"' in boot
    css, js = assets.CSS, assets.JS
    assert "html.nav-hidden .subnav>*" in css and "side-hidden" not in css and ".pane-toggle:focus-visible" in css
    assert 'ev.key !== "["' in js and "contenteditable" in js and "fetch" not in js[js.index("Hiding a pane"):][:2500]
    # run the boot script on a saved state: only the sidebar collapsed (the rail), then only the navigator hidden, then neither
    # (at 1500 px: not a rail by default, so the rail is the saved choice)
    out = _run_in_chrome("""
      var boot = %s, rows = [];
      Object.defineProperty(document.documentElement, "clientWidth", { value: 1500, configurable: true });   // not the menu drawer
      [["side"], ["nav"], []].forEach(function (hidden) {
        localStorage.clear();
        ["side", "nav"].forEach(function (c) { localStorage.setItem("nova.cols./." + c + ".hidden", hidden.indexOf(c) >= 0 ? "1" : "0"); });
        document.documentElement.className = "";
        (new Function(boot))();
        var r = document.documentElement;
        rows.push([r.classList.contains("side-icons"), r.classList.contains("nav-hidden"),
                   r.style.getPropertyValue("--side-w"), r.style.getPropertyValue("--nav-w")]);
      });
      document.getElementById("out").textContent = JSON.stringify(rows);
    """ % json.dumps(boot)) if _chrome() else None
    if out is not None:
        wide = json.loads(out)
        assert wide[0][:2] == [True, False] and wide[0][2] == "56px" and wide[0][3] != "28px"   # the sidebar alone: the rail, not a strip
        assert wide[1][:2] == [False, True] and wide[1][3] == "28px" and wide[1][2] != "28px"   # the navigator alone
        assert wide[2][:2] == [False, False] and "28px" not in wide[2][2:] and wide[2][2] != "56px"
