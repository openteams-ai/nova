"""The top of a record's page (#610): the path to it, its title, one line about it, a warning that is never folded, and its
actions: Edit, and a "…" menu with what is done now and then. Each thing is said once, and everything that went into the menu
works from there, by keyboard too."""
import html
import json
import re
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M, item_for, tree_org, visit_run
from dmstree import doc, folder, ref, space
from nova.web.record_head import unsaid
from nova.web.server import App, make_handler
from test_web import _ellen, token


def ask(hub, method, path, form=None, who="amara", **headers):
    """(status, where it sends the browser, the page)."""
    head = {"authorization": f"Bearer {token(hub, who)}", "content-type": "application/x-www-form-urlencoded", **headers}
    code, got, page = App(hub, dev=False).handle(method, path, head, urllib.parse.urlencode(form or {}).encode())
    return code, got.get("Location") or got.get("X-Redirect") or "", page.decode()


def top(hub, ref, who="amara", own=False):
    """The page's own top: from its path to its workflow strip or, with none, its content. ``own``: of whom records are about,
    their own record, not the page of all that is kept about them."""
    page = ask(hub, "GET", f"/records/{ref}" if own else App(hub, dev=False).record_href(ref), who=who)[2]
    main = page.split('<main id="main"', 1)[1]
    return re.split(r'<section class="wf-strip"|<div class="rec-page"', main, maxsplit=1)[0]


def words(page):
    return " ".join(re.sub(r"<[^>]+>", " ", page).split())


def path(head):
    nav = head.split("<nav ", 1)[1].split("</nav>", 1)[0]
    return re.findall(r'<a href="([^"]*)"[^>]*>([^<]*)</a>', nav)


def menu(head):
    """The menu's items, by their words: the address a link opens, or that its form is sent to."""
    ul = head.split('class="menu-pop rec-menu"', 1)[1].split("</details>", 1)[0]
    return {words(x).replace("…", "").strip(): re.search(r'(?:href|action)="([^"]*)"', x).group(1)
            for x in re.findall(r"<a .*?</a>|<form .*?</form>", ul, re.S)}


def test_a_title_leaves_out_only_whole_parts_that_are_said_beside_it():
    said = ["Note being drafted", "active", "Born 1958-03-14"]
    assert unsaid("Visit Tue Dec 8, 09:45; in workshop; note being drafted", said) == "Visit Tue Dec 8, 09:45; in workshop"
    assert unsaid("Gasket kit (active, ordered 2026-06-21)", said) == "Gasket kit (ordered 2026-06-21)"
    assert unsaid("Ellen MacLeod (born 1958-03-14) · card 12", said) == "Ellen MacLeod · card 12"
    assert unsaid("Active", said) == "Active" and unsaid("An active volcano; asleep", said) == "An active volcano; asleep"


def test_a_visits_top_says_each_thing_once(hub):
    at = hub.engine.run(visit_run(hub)["id"])["record"]
    head, customer = top(hub, at), hub.owner_of(hub.records.read(*at.split("/", 1)))
    name, key = "Priya Nair", hub.key_of(at)
    assert [w for _, w in path(head)] == ["Visits", key]                       # whom it is about is in the line, not in the path
    assert path(head)[0][0].endswith(f"{App(hub).record_href(customer)}#part-Visit") and path(head)[1][0] == f"/{key}"
    title = re.search(r"<h1>(.*?)</h1>", head, re.S).group(1)
    assert re.fullmatch(r"Visit \w+ \w+ \d+, \d\d:\d\d; in workshop", title)   # the strip says its state: the note is being drafted
    line = head.split('class="rec-line"', 1)[1]
    first, rest = line.split('<details class="rl-more">', 1)
    assert f">{name}</a>" in first and "Born" in first and "902-555-0123" in first
    assert "45 Spring Garden Road" in rest and "45 Spring Garden Road" not in first   # the rest of what is known of them is one press away
    assert words(head).count(name) == 1 and words(head).count("1984-11-20") == 1


def test_the_page_of_whom_records_are_about_says_the_first_facts_under_the_name_and_a_hazard_in_sight(hub):
    who = _ellen(hub)
    head = top(hub, who, own=True)
    assert path(head)[-1][1] == hub.key_of(who) and re.search(r"<h1>(.*?)</h1>", head).group(1) == "Ellen MacLeod"
    assert words(head).count("1958-03-14") == 1 and "rl-more" not in head      # (its Details have the rest)
    alert = head.split('class="rec-alert"', 1)[1].split("</p>", 1)[0]
    assert "Solvent X" in alert and "Solvent X" not in head.split('class="rec-alert"', 1)[0]   # and in no menu or fold


def test_a_document_is_under_its_space_and_folders_by_name_and_ends_in_its_key(hub):
    tree_org(hub)
    sp = ref(space(hub, "Projects"))
    inside = ref(folder(hub, "sam", "Drafts", sp))
    at = ref(doc(hub, "sam", "Field notes", inside))
    app = App(hub, dev=False)
    assert path(top(hub, at, "sam")) == [(app.record_href(sp), "Projects"), (app.record_href(inside), "Drafts"), (f"/{hub.key_of(at)}", hub.key_of(at))]


def test_what_is_done_now_and_then_is_in_the_menu_and_each_of_it_opens(hub):
    at = hub.engine.run(visit_run(hub)["id"])["record"]
    head = top(hub, at)
    got = menu(head)
    # (its open step is an agent's: there is nobody it could be given to, so it is not offered. Amara ended the visit and the agent has not
    # begun, so she may take it back: #602)
    assert list(got) == ["Move to another time", "Follow", "View workflow", "Who may see this", "What I can’t do here, and why",
                         "Sign this version", "Export", "Who opened this", "Why can’t someone open this?", "Take back", "Entered in error", "Delete"]
    assert head.index("menu-end") < head.index("Take back") < head.index("Entered in error")   # last, apart: what undoes it or sets it aside
    page = ask(hub, "GET", App(hub).record_href(at))[2]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert "Entered in error" not in strip and "View workflow" not in strip    # and each is said once
    for name in ("Move to another time", "View workflow", "Who may see this", "What I can’t do here, and why", "Export", "Why can’t someone open this?", "Take back", "Delete"):
        code, _, dialog = ask(hub, "GET", html.unescape(got[name]))
        assert code == 200 and "data-modal-body" in dialog, name
    ask(hub, "POST", got["Follow"], {"_back": f"/records/{at}"})
    assert "Unfollow" in words(top(hub, at))
    version = re.search(r'name="_version" value="(\d+)"', head).group(1)
    assert ask(hub, "POST", got["Entered in error"], {"to": "entered-in-error", "_version": version})[0] == 303
    assert hub.records.read(*at.split("/", 1))["status"] == "entered-in-error"


def test_the_dialog_of_what_can_t_be_done_gives_each_reason(hub):
    at = hub.engine.run(visit_run(hub)["id"])["record"]
    dialog = words(ask(hub, "GET", html.unescape(menu(top(hub, at))["What I can’t do here, and why"]))[2].split("data-modal-body", 1)[1])
    refused = hub.transition_screen(M(hub, "amara"), at)["may_not"]
    assert refused and all(html.escape(m["label"]) in dialog for m in refused)


def intake(hub):
    """An open review of a new customer's form: (its record, its work item). Jo, or anyone else in the group, may take it."""
    run = next(r for r in hub.engine.runs(limit=1000) if r["workflow_id"] == "workshop-new-customer-intake" and r["status"] == "running")
    return run["record"], item_for(hub, run, "review")


def test_work_is_given_to_someone_from_its_dialog_and_a_refusal_keeps_what_was_typed(hub):
    at, iid = intake(hub)
    go = html.unescape(menu(top(hub, at))["Give it to someone else"])
    dialog = ask(hub, "GET", go)[2].split("data-modal-body", 1)[1]
    assert go.startswith(f"/items/{iid}/take-over?") and f'action="/items/{iid}/take-over"' in dialog
    assert 'name="to" required' in dialog and 'name="note" required' in dialog and '<option value="jo">' in dialog
    sent = {"pick": "1", "note": "They know this one", "_back": f"/records/{at}"}
    code, _, page = ask(hub, "POST", f"/items/{iid}/take-over", {**sent, "to": ""})
    assert code >= 400 and "choose who the work goes to" in page and 'value="They know this one"' in page
    assert not hub.engine.holder(hub.engine.item(iid))
    code, where, _ = ask(hub, "POST", f"/items/{iid}/take-over", {**sent, "to": "jo"})
    assert code == 303 and where.startswith(f"/records/{at}") and hub.engine.holder(hub.engine.item(iid)) == "jo"
    assert "Move it from" in head_words(hub, at) and "to someone else" in head_words(hub, at)


def head_words(hub, at, who="amara"):
    return words(top(hub, at, who))


def test_work_someone_has_taken_is_given_back_from_its_dialog(hub):
    at, iid = intake(hub)
    assert "Give it back" not in head_words(hub, at, "jo")                     # nothing is theirs yet
    hub.engine.claim(M(hub, "jo"), iid)
    go = html.unescape(menu(top(hub, at, "jo"))["Give it back"])
    assert f'action="/items/{iid}/release"' in ask(hub, "GET", go, who="jo")[2]
    assert ask(hub, "POST", f"/items/{iid}/release", {"note": "Away tomorrow", "_back": f"/records/{at}"}, who="jo")[0] == 303
    assert not hub.engine.holder(hub.engine.item(iid)) and "Give it back" not in head_words(hub, at, "jo")


def test_the_form_that_hands_work_on_is_only_for_whoever_may(hub):
    at, iid = intake(hub)
    for verb, who in (("take-over", "liam"), ("release", "amara")):
        code, _, page = ask(hub, "GET", f"/items/{iid}/{verb}", who=who)
        assert code == 403 and "<select" not in page.split("<main ", 1)[1] and 'name="note"' not in page, (verb, who)


# ---- in a browser
@pytest.fixture
def site(hub):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


KEYS = {"Enter": {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"},
        "Tab": {"key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}, "Escape": {"key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27}}
UNTIL = "new Promise((ok) => { const n = Date.now(), t = () => (%s) ? ok(true) : Date.now() - n > 20000 ? ok(false) : setTimeout(t, 20); t(); })"


@pytest.mark.integration   # a browser
def test_the_menu_is_used_with_the_keyboard_and_closes_back_onto_its_button(hub, site):
    at = hub.engine.run(visit_run(hub)["id"])["record"]
    with chrome_tab(f"{site}/records/{at}", cookie=("nova_as", "amara"), window=(1280, 800)) as (chrome, tab, run):
        def press(key):
            for kind in ("keyDown", "keyUp"):
                chrome.call("Input.dispatchKeyEvent", {"type": kind, **KEYS[key]}, tab)
        on = "(document.activeElement.getAttribute('aria-label') || document.activeElement.textContent).trim()"
        is_open = "document.querySelector('.rec-menu').open"
        run("document.querySelector('.rec-menu > summary').focus()")
        press("Enter")
        assert run(UNTIL % is_open)
        press("Tab")
        assert run(on) == "Move to another time…"
        press("Escape")
        assert run(f"[{is_open}, {on}]") == [False, "More actions"]
        press("Enter"), press("Tab"), press("Enter")                            # and one of its items opens its dialog
        assert run(UNTIL % "document.querySelector('dialog[open] form')") and run(is_open) is False
        press("Escape")
        assert run(UNTIL % "!document.querySelector('dialog[open]')") and run(on) == "More actions"
        run("document.querySelector('.rec-menu > summary').click()")
        run("document.querySelector('h1').click()")                             # a press outside it closes it too
        assert run(is_open) is False


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("wide", [1280, 390])
def test_a_warning_is_in_sight_with_the_menu_closed_and_nothing_scrolls_sideways(hub, site, wide):
    with chrome_tab(f"{site}/records/{_ellen(hub)}", cookie=("nova_as", "amara"), window=(wide, 800)) as (_, _, run):
        got = run("""(() => { const box = (s) => { const b = document.querySelector(s).getBoundingClientRect(); return [b.left, b.right, b.top, b.bottom]; };
          const alert = box('.rec-alert'), shut = !document.querySelector('.rec-menu').open; document.querySelector('.rec-menu > summary').click();
          return { shut, alert, menu: box('.rec-menu > ul'), page: document.documentElement.scrollWidth, inner: innerWidth }; })()""")
    assert got["shut"] and got["alert"][3] <= 800 and got["alert"][3] - got["alert"][2] >= 16, got
    assert got["page"] <= got["inner"] and got["menu"][0] >= 0 and got["menu"][1] <= got["inner"], got


TOKENS = """(() => {
  const root = document.documentElement, all = [...document.styleSheets].flatMap((s) => [...s.cssRules]).filter((r) => r.selectorText === ':root')
    .flatMap((r) => [...r.style]).filter((n) => n.startsWith('--'));
  const probe = document.body.appendChild(document.createElement('i')), colours = new Set(['rgba(0, 0, 0, 0)']), sizes = new Set();
  for (const n of new Set(all)) {
    const v = getComputedStyle(root).getPropertyValue(n).trim();
    if (n.startsWith('--fs-')) sizes.add(v);
    else if (CSS.supports('color', v)) { probe.style.color = v; colours.add(getComputedStyle(probe).color); }
  }
  probe.remove();
  document.querySelectorAll('.rec-menu, .rl-more').forEach((d) => { d.open = true; });
  const off = [];
  for (const n of document.querySelectorAll('main.record, main.record *')) {
    if (n.closest('svg') || n.closest('.av') || !n.getClientRects().length) continue;
    const s = getComputedStyle(n), said = n.className + ' <' + n.tagName + '>';
    if (!sizes.has(s.fontSize)) off.push([said, 'size', s.fontSize]);
    for (const p of ['color', 'backgroundColor']) if (!colours.has(s[p])) off.push([said, p, s[p]]);
    for (const side of ['Top', 'Right', 'Bottom', 'Left']) if (parseFloat(s['border' + side + 'Width']) && !colours.has(s['border' + side + 'Color'])) off.push([said, 'border', s['border' + side + 'Color']]);
  }
  return { off: off.slice(0, 20), sizes: [...sizes], title: getComputedStyle(document.querySelector('h1')).fontSize };
})()"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_colour_and_text_size_on_the_page_comes_from_a_token(hub, site, theme):
    hub.set_preferences(M(hub, "amara"), {"theme": theme})
    for at in (_ellen(hub), hub.engine.run(visit_run(hub)["id"])["record"]):
        with chrome_tab(f"{site}/records/{at}", cookie=("nova_as", "amara"), window=(1280, 800)) as (_, _, run):
            got = run(TOKENS)
        assert len(got["sizes"]) == 7 and got["title"] == "28px", got
        assert got["off"] == [], json.dumps(got["off"], indent=1)
