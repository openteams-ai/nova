"""The picker (tests/test_picker.py) as a person uses it, in headless Chrome with the browser's own keys and mouse: a small page
with a form, and an address that finds more. What a screen reader is told is asked of the browser's own accessibility tree.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import contextlib
import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chrome_helper import app_css, chrome_tab
from nova.web import assets
from nova.web.picker import Choice, picker
from test_narrow_a11y import _ratio
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # a browser

TOOLS = [Choice("saw", "Saw", "cuts along the grain"), Choice("plane", "Plane", "takes the rough off"), Choice("lathe", "Lathe", "turns", "already in"),
         Choice("chisel", "Chisel"), Choice("clamp", "Clamp"), Choice("rasp", "Rasp"), Choice("mallet", "Mallet"), Choice("planer", "Électrique, planer", "a machine")]
FEW = TOOLS[:3]
KEPT = [{"target": "Tool/9", "words": "Spokeshave", "about": "Tool · TL-9"}, {"target": "Tool/8", "words": "Spirit level", "about": "Tool · TL-8"}]


def _page(controls: str, dark: bool) -> bytes:
    return (f'<!doctype html><html lang="en"{" data-theme=dark" if dark else ""}><meta charset="utf-8"><title>Bench</title>'
            f'<meta name="viewport" content="width=device-width"><style>{app_css()}</style><body><main><form method="post" class="card stack">'
            f'{controls}<button class="primary">Save</button></form></main><script>{assets.JS}</script></body></html>').encode()


@contextlib.contextmanager
def bench(controls: str, window=(1280, 900), dark=False, script=True):
    """A page with ``controls`` in its form, and ``/find``, which knows what ``KEPT`` has."""
    class Bench(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            at = urllib.parse.urlsplit(self.path)
            if at.path == "/find":
                q = urllib.parse.parse_qs(at.query)
                asked.append(q)
                body, kind = json.dumps({"records": [r for r in KEPT if q["q"][0].lower() in r["words"].lower()]}).encode(), "application/json"
            else:
                body, kind = (_page(controls, dark), "text/html") if at.path == "/" else (b"", "text/plain")
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")   # as the app's pages: come back to, a page is loaded again
            self.end_headers()
            self.wfile.write(body)
    asked: list = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Bench)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/", window=window) as (chrome, tab, _):
            d = Driven(chrome, tab)
            d.asked = asked
            if not script:
                d.call("Emulation.setScriptExecutionDisabled", value=True)
                chrome.events.clear()
                d.call("Page.reload")
                chrome.event("Page.loadEventFired")
            d.run("window.heard = []; document.querySelector('form').addEventListener('change', (e) => heard.push(e.target.name + '=' + e.target.value)); 1")
            yield d
    finally:
        httpd.shutdown()
        httpd.server_close()


def label(words: str, control: str) -> str:
    return f'<div class="field"><label>{words}{control}</label><small id="h" class="help">What it is made with</small></div>'


ONE = label('Tool<span class="req" aria-hidden="true"> *</span>', picker("tool", TOOLS, "plane", attrs=' aria-describedby="h"', blank="No tool"))
BOX, ROWS = "document.querySelector('.picker>input[type=text]')", "[...document.querySelectorAll('.live-menu.over:not([hidden]) [role=option]')]"
SENT = "[...new FormData(document.querySelector('form'))].map(([k, v]) => k + '=' + v)"
SEEN = ROWS + ".map((r) => r.querySelector('b') ? r.querySelector('b').textContent : r.textContent)"
AT = "(() => { const id = document.activeElement.getAttribute('aria-activedescendant'), r = id && document.getElementById(id); return r ? r.querySelector('b').textContent : null; })()"
OPEN = "document.activeElement.getAttribute('aria-expanded')"


def heard_by_a_reader(d) -> dict:
    """What the browser gives a screen reader: the names and states of the combobox, its list and the rows in it."""
    out = {}
    for n in d.call("Accessibility.getFullAXTree")["nodes"]:
        role = (n.get("role") or {}).get("value")
        if n.get("ignored") or role not in ("combobox", "listbox", "option"):
            continue
        has = {p["name"]: p["value"].get("value") for p in n.get("properties", [])}
        said = {"name": n["name"]["value"], **{k: has[k] for k in ("expanded", "disabled", "required", "invalid") if k in has}}
        if "description" in n and n["description"].get("value"):
            said["description"] = n["description"]["value"]
        if role == "combobox":
            said["value"] = (n.get("value") or {}).get("value", "")
        out.setdefault(role, []).append(said)
    return out


def test_a_choice_is_made_with_the_keyboard_alone():
    with bench(ONE) as d:
        d.key("Tab")
        assert d.run(BOX + " === document.activeElement") and d.run(BOX + ".value") == "Plane"
        assert d.run(ROWS + ".length") == 0   # the focus alone opens nothing
        d.key("ArrowDown")
        assert d.run(OPEN) == "true" and d.run(AT) == "Plane"   # it opens on what is chosen
        assert d.run(SEEN) == ["No tool"] + [c.words for c in TOOLS]
        d.key("ArrowDown")
        d.key("Enter")   # one that cannot be taken: read, with why, and not taken
        assert d.run(AT) == "Lathe" and d.run(OPEN) == "true" and d.run("heard") == []
        d.key("ArrowDown")
        d.key("Escape")   # shut, and nothing changed
        assert d.run(OPEN) == "false" and d.run(BOX + ".value") == "Plane" and d.run(SENT) == ["tool=plane"]
        d.key("a", 2)
        d.type("electrique")   # typed without its accent
        assert d.run(SEEN) == ["Électrique, planer"] and d.run(AT) == "Électrique, planer"
        d.key("Enter")
        assert d.run(OPEN) == "false" and d.run(BOX + ".value") == "Électrique, planer" and d.run(SENT) == ["tool=planer"]
        assert d.run("heard") == ["tool=planer"] and d.run("location.pathname") == "/"   # heard once, as a drop-down's; nothing was sent
        d.key("a", 2)
        d.type("grain")   # found by its line too
        assert d.run(SEEN) == ["Saw"]
        d.key("Escape")
        d.key("Escape")
        assert d.run(BOX + ".value") == "Électrique, planer"
        d.key("ArrowUp")
        d.key("ArrowDown")   # from the last, round to the first: none
        assert d.run(AT) == "No tool"
        d.key("Enter")
        assert d.run(SENT) == ["tool="] and d.run(BOX + ".value") == "" and d.run(BOX + ".placeholder") == "No tool"


def test_words_that_name_nothing_do_not_stay_and_a_name_in_full_is_that_thing():
    with bench(ONE + '<input aria-label="The next box">') as d:
        d.key("Tab")
        d.key("a", 2)
        d.type("hammer")
        assert d.run(SEEN) == ["Nothing found."]
        d.key("Enter")
        d.key("Tab")
        assert d.run(BOX + ".value") == "Plane" and d.run(SENT) == ["tool=plane"] and d.run("heard") == []
        d.click(".picker>input[type=text]")
        assert d.run(ROWS + ".length") == 9
        d.type("rasp")   # what was there is replaced
        d.key("Tab")
        assert d.run(SENT) == ["tool=rasp"]
        d.click(".picker>input[type=text]")
        d.key("Backspace")   # emptied: none, as the list allows it
        d.key("Tab")
        assert d.run(SENT) == ["tool="]


def test_what_a_screen_reader_is_told():
    with bench(ONE.replace('name="tool"', 'name="tool" aria-invalid="true"').replace(" aria-describedby", " required aria-describedby")) as d:
        d.key("Tab")
        told = heard_by_a_reader(d)
        assert told == {"combobox": [{"name": "Tool", "expanded": False, "required": True, "invalid": "true", "description": "What it is made with", "value": "Plane"}]}
        d.key("ArrowDown")
        told = heard_by_a_reader(d)
        assert told["combobox"][0]["expanded"] is True and [x["name"] for x in told["listbox"]] == ["Tool"]
        assert told["option"][0]["name"].split() == ["Saw", "cuts", "along", "the", "grain"]   # required: nothing is no choice
        assert told["option"][2]["name"].split() == ["Lathe", "already", "in"]
        assert [bool(x.get("disabled")) for x in told["option"]] == [n == 2 for n in range(len(told["option"]))]
        assert d.run("document.querySelector('[role=status], [aria-live]') && [...document.querySelectorAll('[aria-live=polite]')].map((x) => x.textContent)") == ["8 choices"]
        d.type("pla")
        assert d.run("[...document.querySelectorAll('[aria-live=polite]')].map((x) => x.textContent)") == ["2 choices"]


def test_a_required_choice_is_asked_for_at_the_box():
    with bench(label("Tool", picker("tool", TOOLS, blank="Choose a tool", required=True))) as d:
        d.click("button.primary")
        assert d.run("document.activeElement === " + BOX) and d.run(BOX + ".validity.valueMissing") and d.run("location.pathname") == "/"
        assert d.run(BOX + ".placeholder") == "Choose a tool"


def test_several_are_chips_and_each_is_taken_off():
    with bench(label("Tools", picker("tools", TOOLS, ["saw"], several=True))) as d:
        chips = "[...document.querySelectorAll('.pick-chips .chip span')].map((x) => x.textContent)"
        d.key("Tab")
        d.type("ras")
        d.key("Enter")
        assert d.run(chips) == ["Saw", "Rasp"] and d.run(SENT) == ["tools=saw", "tools=rasp"] and d.run(BOX + ".value") == ""
        d.key("ArrowDown")
        assert "Saw" not in d.run(SEEN) and "Rasp" not in d.run(SEEN)   # what is chosen is not offered again
        d.key("Escape")
        d.key("Backspace")
        assert d.run(chips) == ["Saw"]
        d.click('.pick-chips button[aria-label="Take off Saw"]')
        assert d.run(SENT) == [] and d.run("document.activeElement === " + BOX)


def test_more_are_found_at_the_address_and_what_is_typed_is_kept_for_the_server():
    with bench(label("Tool", picker("tool", TOOLS, find="/find?of=Tool", hint="a name or key"))) as d:
        d.key("Tab")
        assert d.run(BOX + ".placeholder") == "a name or key"
        d.type("sp")
        d.until(SEEN + ".includes('Spokeshave')")
        assert d.run(SEEN) == ["Rasp", "Spokeshave", "Spirit level"] and d.asked == [{"of": ["Tool"], "q": ["sp"]}]
        d.key("ArrowDown")
        d.key("ArrowDown")
        d.key("Enter")
        assert d.run(SENT) == ["tool=Tool/8"] and d.run(BOX + ".value") == "Spirit level"
        d.key("a", 2)
        d.type("Marking gauge")
        d.key("Tab")
        assert d.run(SENT) == ["tool=Marking gauge"]


def test_what_the_page_does_to_the_control_shows_in_the_box():
    with bench(ONE + label("Few", picker("few", FEW)) + label("Asked", picker("asked", FEW, search=True))
               + label("Plain", picker("plain", TOOLS, attrs=" data-plain"))) as d:
        assert d.run("[...document.querySelectorAll('.picker select')].map((s) => s.name)") == ["tool", "asked"]   # few choices: a drop-down
        d.run("document.querySelector('[name=tool]').value = 'saw'")
        assert d.run(BOX + ".value") == "Saw"
        d.run("document.querySelector('[name=tool]').disabled = true")
        d.until(BOX + ".disabled")
        d.run("document.querySelector('[name=tool]').disabled = false; document.querySelector('[name=tool]').add(new Option('Level', 'level'))")
        d.until("!" + BOX + ".disabled")
        d.run("(() => { const c = document.querySelector('[name=tool]'); c.options[6].selected = true; c.dispatchEvent(new Event('input')); })()")
        assert d.run(BOX + ".value") == "Rasp" and d.run(SENT)[0] == "tool=rasp"
        d.click(".picker>input[type=text]")
        assert d.run(SEEN)[-1] == "Level"
        d.key("Escape")
        d.run("document.querySelector('form').reset()")
        d.until(BOX + ".value === 'Plane'")


def test_a_page_come_back_to_shows_what_its_form_holds():
    """The browser puts back what was chosen: the boxes and chips say it, and what has to be chosen is."""
    shown = "[...document.querySelectorAll('.picker>input[type=text]')].map((x) => x.value).concat([...document.querySelectorAll('.chip span')].map((x) => x.textContent))"
    with bench(ONE + label("Spare", picker("spare", TOOLS, blank="Choose", required=True)) + label("Tools", picker("tools", TOOLS, ["saw"], several=True))) as d:
        for name in ("Rasp", "Chisel", "Clamp"):
            d.key("Tab")
            d.key("a", 2)
            d.type(name)
            d.key("Enter")
        sent, says = ["tool=rasp", "spare=chisel", "tools=saw", "tools=clamp"], ["Rasp", "Chisel", "", "Saw", "Clamp"]
        assert d.run(SENT) == sent and d.run(shown) == says
        d.run("window.before = 1")
        for go in ("location.href = '/elsewhere'; 1", "history.back(); 1"):
            d.chrome.events.clear()
            d.run(go)
            d.chrome.event("Page.loadEventFired")
        d.until("location.pathname === '/' && !window.before && document.querySelector('.picker')")
        assert d.run(SENT) == sent and d.run(shown) == says and d.run("document.querySelector('form').checkValidity()")


def test_a_form_is_not_sent_without_what_the_words_in_the_box_were_for():
    with bench(ONE) as d:
        d.run("window.went = []; document.querySelector('form').addEventListener('submit', (e) => { e.preventDefault(); went.push(%s[0]); }); 1" % SENT)
        d.key("Tab")
        d.key("a", 2)
        d.type("ras")   # no name in full, and nothing taken from the list
        d.click("button.primary")
        assert d.run("went") == [] and d.run("document.activeElement === " + BOX) and d.run(BOX + ".value") == "ras"
        assert d.run(BOX + ".validationMessage") == "Choose one from the list, or empty this box."
        d.key("ArrowDown")
        assert d.run(SEEN) == ["Rasp"]
        d.key("Enter")
        d.click("button.primary")
        assert d.run("went") == ["tool=rasp"]


def test_a_value_changed_in_a_list_is_saved_with_the_name_typed():
    """Enter saves such a value once the list of choices is shut."""
    with bench(f'<div class="ip-open">{ONE}</div>') as d:
        d.run("window.went = []; document.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); "
              "went.push([%s[0], document.querySelector('form').checkValidity()]); } }); 1" % SENT)
        d.key("Tab")
        for typed in ("rasp", "chis"):
            d.key("a", 2)
            d.type(typed)
            d.key("Escape")
            d.key("Enter")
        assert d.run("went") == [["tool=rasp", True], ["tool=rasp", False]]


def test_without_scripts_it_is_a_drop_down_and_a_text_box():
    with bench(ONE + label("More", picker("more", TOOLS, find="/find")), script=False) as d:
        assert d.run("document.querySelectorAll('.picker').length") == 0
        assert d.run("[...document.querySelectorAll('select, input')].map((x) => x.tagName + x.getClientRects().length)") == ["SELECT1", "INPUT1"]
        assert d.run("document.querySelector('[value=lathe]').text") == "Lathe (already in)"


def _hex(said: str) -> str:
    """A colour as the browser says it (``rgb(23, 43, 77)``), which is not seen through."""
    return "#" + "".join(f"{int(n):02x}" for n in re.fullmatch(r"rgb\((\d+), (\d+), (\d+)\)", said).groups())


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
def test_the_list_lies_over_the_page_inside_the_window_and_is_read_in_both_themes(dark):
    """In a cell of a table that scrolls sideways, at a phone's width: nothing cuts the list off, and nothing is wider than the page."""
    grid = ('<fieldset class="grid"><legend>Bench</legend><div class="tablewrap"><table class="rows"><thead><tr><th>Tool</th><th>Spare</th></tr></thead><tbody><tr>'
            f'<td>{picker("a", TOOLS, "plane", attrs=" aria-label=\'Tool, row 1\'")}</td><td>{picker("b", TOOLS, attrs=" aria-label=\'Spare, row 1\'")}</td>'
            "</tr></tbody></table></div></fieldset>")
    with bench(grid, window=(390, 700), dark=dark) as d:
        d.click(".picker>input[type=text]")
        menu = d.run("(() => { const m = document.querySelector('.live-menu.over:not([hidden])'), r = m.getBoundingClientRect(), "
                     "o = m.querySelector('[role=option]').getBoundingClientRect(); return { left: r.left, right: r.right, bottom: r.bottom, row: o.height, "
                     "top: document.elementFromPoint(o.left + 20, o.top + 10).closest('.live-menu') === m }; })()")
        assert menu["left"] >= 0 and menu["right"] <= 390 and menu["bottom"] <= 700 and menu["top"] and menu["row"] >= 40, menu
        assert d.run("document.documentElement.scrollWidth") <= 390
        colours = d.run("[...document.querySelectorAll('.live-menu.over:not([hidden]) li')].flatMap((li) => { const back = (n) => { for (; n; n = n.parentElement) "
                        "{ const c = getComputedStyle(n).backgroundColor; if (c !== 'rgba(0, 0, 0, 0)') return c; } }; "
                        "return [...li.children].map((x) => [getComputedStyle(x).color, back(x), x.textContent]); })")
        assert len(colours) > 8 and all(_ratio(_hex(fg), _hex(bg)) >= 4.5 for fg, bg, _ in colours), colours
