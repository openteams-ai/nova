"""What a module or a connector brings to the core's pages, walked over the test connector beacon
(tests/packs/connectors/beacon, invented and neutral) on the kit module of the thin root (tests/packs/thin-root):

- a record page's side panels (``PANELS``; ``nova/pack.py`` ``_panels``, ``RecordPages._side_panels``, ``_outward``, the
  copy button's script ``PANEL_JS``);
- a page of its own (``PAGES``; ``_pages``, ``nova/web/module_pages.py``: ``exists``, ``may``, ``show``, ``act``,
  ``list_of``);
- its clock work named in words where it acted (``TICKS`` ``name``, ``Hub.actor_words``) and its events named on the track
  by their labels (``[[events]]``, ``Pack.event_label``), whose refusal names who holds it here;
- what it adds to another part's type and view (``extends/``), in with the overlay's install."""

import re
import threading
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import M, overlay_on, scheme_write
from nova import connectors as conn
from nova import definitions
from nova import pack as packmod
from nova.hub import Hub, member_ref
from test_web import call, token

HERE = Path(__file__).parent / "packs"
ROOT = Path(__file__).resolve().parent.parent
PAGE = "/pages/beacon/stand-in"


@pytest.fixture(autouse=True)
def places(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", HERE / "thin-modules")
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [HERE / "connectors"])


@pytest.fixture
def marina():
    """The thin root with the beacon attached (``[connectors.beacon] site = "north"``: not a stand-in), installed. Lee and
    Kai lead the kit (policy owners, who read what the beacon brings); Wren is a kit worker; Dale is at the desk."""
    pack = overlay_on(str(HERE / "thin-root"), connectors={"beacon": {"site": "north"}},
                      schemes={"beacon": {"view": ["beacon-reader", "kit-lead"]}})
    h = Hub(None, pack=pack)
    h.install(pack)
    return h


@pytest.fixture
def web(marina):
    """The hub served, as a person's browser reads it."""
    from nova.web.server import App, make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(marina, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def stand_in(h, on=True):
    """As the overlay's ``[connectors.beacon]`` says it, with ``stand_in``."""
    h.pack.connector_settings["beacon"] = {**conn.settings(h.pack, "beacon"), "stand_in": on}


def widget(h, name="Harbour buoy", serial="HB-1"):
    return f"Widget/{h.create_record(M(h, 'lee'), 'Widget', {'name': name, 'serial': serial})['id']}"


def signal(h, name="Pier light", strength=3):
    return f"BeaconSignal/{h.create_record(M(h, 'lee'), 'BeaconSignal', {'name': name, 'strength': strength})['id']}"


def act(h, verb, who="lee", **fields):
    return h.pack.pages["beacon.stand-in"]["act"](h, M(h, who), verb, fields)


def page_of(h, base, ref, who):
    code, page = call(base, "GET", f"/records/{ref}", token(h, who))
    assert code == 200, page[:300]
    return page


def side_panel(page, title):
    """The side panel titled ``title`` on a record's page, or None."""
    for part in page.split('<section class="side-block side-panel"')[1:]:
        part = part.split("</section>", 1)[0]
        if f">{title}<" in part:
            return part
    return None


# ================================================================================================ side panels
def test_a_module_s_side_panels_are_checked_when_it_loads():
    from nova.pack import _panels
    show = lambda *a: None   # noqa: E731
    assert _panels({"beacon.state": {"of": "Widget", "show": show}}, "beacon", "the connector beacon") == {
        "beacon.state": {"of": "Widget", "show": show}}
    for bad, words in [({"state": {"of": "Widget", "show": show}}, "<module>.<name>"),
                       ({"other.state": {"of": "Widget", "show": show}}, "(beacon.)"),
                       ({"beacon.state": {"of": "", "show": show}}, "of"),
                       ({"beacon.state": {"of": "Widget", "show": "x"}}, "show"),
                       ([], "table")]:
        with pytest.raises(ValueError) as e:
            _panels(bad, "beacon", "the connector beacon")
        assert words in str(e.value), (bad, str(e.value))


def test_a_connector_s_panel_is_on_its_type_s_pages_and_those_under_it_and_reads_as_the_person_may(marina, web):
    w = widget(marina)
    wid = w.split("/", 1)[1]
    panel = side_panel(page_of(marina, web, w, "lee"), "Beacon")
    assert panel, "a kit lead, who reads what the beacon brings, sees the widget's Beacon panel"
    assert "No beacon" in panel and "No signal yet." in panel
    assert (f'<a class="sp-out" href="https://north.beacons.example/widgets/{wid}" target="_blank" '
            f'rel="noopener noreferrer">Open on the beacon&#x27;s site') in panel     # outside Nova: a new tab
    assert "(opens in a new tab)" in panel
    assert 'data-copy="beacon-HB-1">Copy beacon tag</button> <code>beacon-HB-1</code>' in panel
    # the connector's grants: its class is read by the roles it names, and by no one else
    assert marina.allowed(M(marina, "lee"), "view", ("scheme", "beacon"))
    assert not marina.allowed(M(marina, "wren"), "view", ("scheme", "beacon"))
    assert side_panel(page_of(marina, web, w, "wren"), "Beacon") is None                # Wren may read the widget, not the beacon
    s = signal(marina)
    panel = side_panel(page_of(marina, web, w, "lee"), "Beacon")
    sid = s.split("/", 1)[1]
    assert f'href="/widgets/{sid}"' in panel and "Pier light" in panel and "strength 3" in panel   # a row is its record's page (a Widget is the shop's subject, at /widgets)
    on_signal = side_panel(page_of(marina, web, s, "lee"), "Beacon")                    # a type under Widget has it too
    assert on_signal and f'href="/widgets/{sid}"' not in on_signal                       # (it does not list itself)


def test_a_panel_links_to_a_module_page_only_where_the_page_is_there_and_for_whoever_may_use_it(marina, web):
    w = widget(marina)
    assert PAGE not in side_panel(page_of(marina, web, w, "lee"), "Beacon")
    stand_in(marina)
    panel = side_panel(page_of(marina, web, w, "lee"), "Beacon")
    assert f'<a href="{PAGE}">Beacon stand-in</a>' in panel
    assert "The beacon is not connected here: its signals come from the Beacon stand-in page." in panel
    marina._create_member(M(marina, "lee"), {"id": "ren", "kind": "person", "name": "Ren Ellis", "roles": []})
    scheme_write(marina, [("group:beacon-reader", "member", member_ref("ren")),           # reads beacons and widgets,
                          ("scheme:widgets", "viewer", member_ref("ren"))])            # changes no widget...
    panel = side_panel(page_of(marina, web, w, "ren"), "Beacon")
    assert panel and PAGE not in panel                                                  # ...so the page is not offered


def test_a_side_panel_draws_only_a_web_link_opens_it_in_a_new_tab_and_one_that_fails_hides_itself(marina, web, monkeypatch):
    w = widget(marina)
    shown = {"title": "Odd <i>one</i>", "tags": [{"text": "x", "tone": "attention"}], "lines": ["<b>a</b>"],
             "link": {"href": "javascript:alert(1)", "text": "bad"},
             "rows": [{"ref": w, "text": "me", "link": {"href": "https://u:p@example.com/x", "text": "creds"}},
                      {"text": "plain", "link": {"href": "http://example.com/ok?a=1&b=2", "text": "ok"}}],
             "copy": [{"label": "Copy", "text": "a\"b<c"}], "note": ["one", "two"]}

    def boom(hub, me, ref, rec):
        raise RuntimeError("broken")
    panels = {**marina.pack.panels, "t.odd": {"of": "Widget", "show": lambda hub, me, ref, rec: shown},
              "t.boom": {"of": "Widget", "show": boom}, "t.other": {"of": "BeaconSignal", "show": lambda *a: shown}}
    monkeypatch.setattr(marina.pack, "panels", panels)
    page = page_of(marina, web, w, "lee")
    panel = side_panel(page, "Odd &lt;i&gt;one&lt;/i&gt;")
    assert panel and page.count("Odd &lt;i&gt;one&lt;/i&gt;") == 1     # of Widget: once; the BeaconSignal one is not here
    assert "javascript:" not in panel and "bad" not in panel             # only an http(s) address is a link
    assert "u:p@" not in panel and "creds" not in panel                  # nor one that carries a credential
    assert 'href="http://example.com/ok?a=1&amp;b=2" target="_blank" rel="noopener noreferrer"' in panel
    assert f'href="/widgets/{w.split("/", 1)[1]}"' in panel and "&lt;b&gt;a&lt;/b&gt;" in panel and "<b>a</b>" not in panel
    assert 'data-copy="a&quot;b&lt;c"' in panel and '<p class="muted small sp-note">two</p>' in panel
    assert "broken" not in page and side_panel(page, "Beacon")           # the failing one hides; the page and others draw
    on_signal = page_of(marina, web, signal(marina), "lee")
    assert on_signal.count("Odd &lt;i&gt;one&lt;/i&gt;") == 2            # a BeaconSignal is a Widget: both are on its page


@pytest.mark.integration   # a browser
def test_the_copy_button_puts_its_text_on_the_clipboard_and_says_so_or_selects_it_to_copy_by_hand():
    from test_drag_in_browser import _in_chrome
    frag = ('<section class="side-block side-panel"><p class="sp-copy"><button type="button" class="btn" '
            'data-copy="beacon-hb-1">Copy beacon tag</button> <code>beacon-hb-1</code></p></section>')
    got = _in_chrome(frag, """
      const b = document.querySelector("button[data-copy]"), copied = [];
      Object.defineProperty(window, "isSecureContext", { value: true });
      Object.defineProperty(navigator, "clipboard", { value: { writeText: (t) => { copied.push(t); return Promise.resolve(); } } });
      b.click();
      until(() => b.textContent === "Copied", "the button to say Copied").then(() => {
        out.copied = copied; out.said = b.textContent;
        navigator.clipboard.writeText = () => Promise.reject(new Error("denied"));
        b.click();
        return until(() => b.textContent.startsWith("Selected"), "the fallback");
      }).then(() => { out.fallback = b.textContent; out.selected = String(getSelection()); say(); })
        .catch((e) => { out.error = e.message; say(); });
    """)
    assert got["copied"] == ["beacon-hb-1"] and got["said"] == "Copied"
    assert got["fallback"] == "Selected: press Ctrl+C" and got["selected"] == "beacon-hb-1"


# ================================================================================================ a page of its own
def test_a_module_s_own_pages_are_checked_when_it_loads():
    from nova.pack import _pages
    fn = lambda *a: None   # noqa: E731
    ok = {"beacon.page": {"title": "A page", "show": fn, "act": fn, "list_of": "BeaconSignal"}}
    got = _pages(ok, "beacon", "the connector beacon")["beacon.page"]
    assert got["title"] == "A page" and got["list_of"] == "BeaconSignal" and got["exists"](None)
    assert got["may"](None, {"kind": "person"}) and not got["may"](None, {"kind": "agent"})   # people only, unless it says
    mine = _pages({"beacon.page": {"title": "A page", "show": fn, "act": fn, "may": lambda hub, m: True}}, "beacon", "x")
    assert mine["beacon.page"]["may"](None, {"kind": "agent"})
    for bad, words in [({"page": {"title": "x", "show": fn, "act": fn}}, "<module>.<name>"),
                       ({"other.page": {"title": "x", "show": fn, "act": fn}}, "(beacon.)"),
                       ({"beacon.page": {"title": "", "show": fn, "act": fn}}, "title"),
                       ({"beacon.page": {"title": "x", "show": "no", "act": fn}}, "show"),
                       ({"beacon.page": {"title": "x", "show": fn, "act": None}}, "act"),
                       ({"beacon.page": {"title": "x", "show": fn, "act": fn, "may": "yes"}}, "may"),
                       ({"beacon.page": {"title": "x", "show": fn, "act": fn, "exists": 1}}, "exists"),
                       ({"beacon.page": {"title": "x", "show": fn, "act": fn, "list_of": ""}}, "list_of"),
                       ([], "table")]:
        with pytest.raises(ValueError) as e:
            _pages(bad, "beacon", "the connector beacon")
        assert words in str(e.value), (bad, str(e.value))


def test_the_page_is_not_found_where_the_module_says_it_is_not_there_and_is_refused_to_who_may_not_use_it(marina, web):
    lee = token(marina, "lee")
    assert call(web, "GET", PAGE, lee)[0] == 404                                         # not a stand-in: no such page
    assert call(web, "POST", PAGE, lee, form={"verb": "sync"})[0] == 404
    code, text = call(web, "GET", "/records/BeaconSignal", lee)
    assert code == 200 and "Beacon stand-in" not in text                                 # nor is it linked
    assert call(web, "GET", "/pages/beacon/nothing-like-it", lee)[0] == 404
    stand_in(marina)
    code, text = call(web, "GET", PAGE, lee)
    assert code == 200 and "This page plays it: a signal sent here is what the beacon would send." in text
    code, text = call(web, "GET", "/records/BeaconSignal", lee)
    assert f'href="{PAGE}"' in text                                                      # linked from the list of its type
    assert f'href="{PAGE}"' not in call(web, "GET", "/records/Widget", lee)[1]          # not from the type above it
    code, text = call(web, "GET", PAGE, token(marina, "wren"))
    assert code == 403 and "Wren Doucet may not use this page" in text                   # changes widgets, may not read beacons
    marina._create_member(M(marina, "lee"), {"id": "ren", "kind": "person", "name": "Ren Ellis", "roles": []})
    marina.authz.write([("group:beacon-reader", "member", member_ref("ren"))])          # reads beacons, changes no widget
    assert call(web, "GET", PAGE, token(marina, "ren"))[0] == 403
    assert call(web, "POST", PAGE, token(marina, "ren"), form={"verb": "send", "name": "x", "strength": "1"})[0] == 403
    assert not marina.db.get_setting("beacon_stand_in")                                  # the refused wrote nothing


def test_a_form_on_the_page_does_what_it_says_and_one_that_is_wrong_keeps_what_was_typed(marina, web):
    stand_in(marina)
    lee = token(marina, "lee")
    code, _ = call(web, "POST", PAGE, lee, form={"verb": "send", "name": "Harbour buoy", "strength": "4"})
    assert code == 303                                                                    # back to the page
    code, text = call(web, "GET", PAGE, lee)
    assert '<div class="flash success" role="status"><p>A signal from Harbour buoy was sent.</p></div>' in text
    assert "Harbour buoy" in text.split("Sent, not synced yet", 1)[1] and "strength 4" in text
    code, text = call(web, "POST", PAGE, lee, form={"verb": "send", "name": "Pier light", "strength": "lots"})
    assert code == 422 and "the strength is a whole number" in text
    assert 'name="name" value="Pier light"' in text and 'name="strength" value="lots"' in text   # kept as typed
    assert call(web, "POST", PAGE, lee, form={"verb": "nothing"})[0] == 422
    assert call(web, "POST", PAGE, lee, form={"verb": "sync"})[0] == 303
    assert "1 signal synced." in call(web, "GET", PAGE, lee)[1]
    (made,) = marina.search_records(M(marina, "lee"), "BeaconSignal")
    assert made["name"] == "Harbour buoy" and made["strength"] == 4 and not marina.db.get_setting("beacon_stand_in")


def test_a_module_page_escapes_every_word_it_is_given(marina, web, monkeypatch):
    stand_in(marina)
    shown = {"intro": "<i>hi</i>", "lines": ["<em>l</em>"], "sections": [{"title": "<b>t</b>", "rows": [{"text": "<u>r</u>", "forms": [
        {"label": "<s>go</s>", "verb": "x", "hidden": {"a": '"><x>'}, "fields": [{"name": "f", "label": "<l>", "value": '"v'}]}]}]}]}
    pages = {**marina.pack.pages, "beacon.stand-in": {**marina.pack.pages["beacon.stand-in"], "show": lambda *a: shown}}
    monkeypatch.setattr(marina.pack, "pages", pages)
    code, text = call(web, "GET", PAGE, token(marina, "lee"))
    assert code == 200 and "<i>hi</i>" not in text and "&lt;i&gt;hi&lt;/i&gt;" in text and "<em>l</em>" not in text
    assert "<b>t</b>" not in text and "<u>r</u>" not in text and "<s>go</s>" not in text and 'value="&quot;&gt;&lt;x&gt;"' in text
    assert "<l>" not in text and 'value="&quot;v"' in text


def _page_showing(marina, web, monkeypatch, shown: dict) -> str:
    """The beacon's page, drawn from ``shown`` instead of what its module shows."""
    stand_in(marina)
    pages = {**marina.pack.pages, "beacon.stand-in": {**marina.pack.pages["beacon.stand-in"], "show": lambda *a: shown}}
    monkeypatch.setattr(marina.pack, "pages", pages)
    code, text = call(web, "GET", PAGE, token(marina, "lee"))
    assert code == 200
    return text


def _form_of(*fields) -> dict:
    return {"sections": [{"rows": [{"text": "A row", "forms": [{"label": "Edit", "verb": "x", "fields": list(fields)}]}]}]}


def test_a_row_of_a_module_page_that_names_a_record_is_a_link_to_it_and_any_other_is_words_only(marina, web, monkeypatch):
    ref = widget(marina)
    text = _page_showing(marina, web, monkeypatch, {"sections": [{"title": "Things", "rows": [
        {"text": "The buoy", "ref": ref}, {"text": "Not a record", "ref": "no-slash-here"}, {"text": "Not a ref either"}]}]})
    assert f'<b><a href="/widgets/{ref.split("/")[1]}">The buoy</a></b>' in text
    assert "<b>Not a record</b>" in text and "<b>Not a ref either</b>" in text


def test_a_select_field_of_a_module_page_offers_its_options_with_the_one_it_holds_chosen(marina, web, monkeypatch):
    text = _page_showing(marina, web, monkeypatch, _form_of(
        {"name": "size", "label": "Size", "kind": "select", "value": "m", "required": True,
         "options": [["s", "Small"], ["m", "Medium <b>"], [3, "Three"]]}))
    assert ('<select name="size" required><option value="s">Small</option>'
            '<option value="m" selected>Medium &lt;b&gt;</option><option value="3">Three</option></select>') in text


def test_a_textarea_field_of_a_module_page_holds_what_it_is_given_as_written(marina, web, monkeypatch):
    text = _page_showing(marina, web, monkeypatch, _form_of(
        {"name": "about", "label": "About", "kind": "textarea", "value": "line one\nline <two>", "required": True}))
    assert '<textarea name="about" rows="6" required>line one\nline &lt;two&gt;</textarea>' in text


def test_a_text_field_of_a_module_page_lists_its_suggestions_only_when_it_has_some(marina, web, monkeypatch):
    text = _page_showing(marina, web, monkeypatch, _form_of(
        {"name": "port", "label": "Port", "suggest": ["Halifax", "Sydney"], "value": "Halifax"},
        {"name": "plain", "label": "Plain"}))
    assert ('<input name="port" value="Halifax" list="mp-port"><datalist id="mp-port"><option value="Halifax">'
            '<option value="Sydney"></datalist>') in text
    assert '<input name="plain" value="">' in text and 'list="mp-plain"' not in text


def test_the_words_a_page_shows_as_done_are_nova_s_own_and_shown_once_never_taken_from_the_address(marina, web):
    stand_in(marina)
    lee = token(marina, "lee")
    fake = "Your session expired, re-enter your passphrase at evil.example"
    code, text = call(web, "GET", PAGE + "?said=" + urllib.parse.quote(fake), lee)
    assert code == 200 and "evil.example" not in text and 'class="flash success"' not in text
    code, _ = call(web, "POST", PAGE, lee, form={"verb": "sync"})
    assert code == 303
    code, text = call(web, "GET", PAGE + "?said=" + urllib.parse.quote(fake), lee)    # Nova's own act said it
    assert 'class="flash success"' in text and "0 signals synced." in text and "evil.example" not in text
    assert 'class="flash success"' not in call(web, "GET", PAGE, lee)[1]               # once
    call(web, "POST", PAGE, lee, form={"verb": "sync"})
    assert 'class="flash success"' not in call(web, "GET", PAGE, token(marina, "kai"))[1]   # someone else's page, not theirs


def test_no_page_takes_a_success_message_from_the_address():
    hits = [f"{p.name}:{n}" for p in [*(ROOT / "nova" / "web").glob("*.py"), *(ROOT / "modules").glob("*/lib/*.py")] for n, line in enumerate(p.read_text().splitlines(), 1)
            if re.search(r"""query.*["'](said|proposed)["']|[?&](said|proposed)=""", line)]
    assert not hits, hits


def test_a_page_with_no_may_of_its_own_is_for_people_only(marina, web, monkeypatch):
    stand_in(marina)
    from nova.pack import _pages
    spec = marina.pack.pages["beacon.stand-in"]
    plain = _pages({"beacon.stand-in": {"title": "T", "exists": spec["exists"], "show": spec["show"], "act": spec["act"]}},
                   "beacon", "x")
    monkeypatch.setattr(marina.pack, "pages", plain)
    marina._create_member(M(marina, "lee"), {"id": "scout", "kind": "agent", "name": "Scout agent", "sponsor": "lee",
                                             "roles": ["kit-lead"], "profile": {"model": "standin"}})
    t = token(marina, "scout")
    assert call(web, "GET", PAGE, t)[0] == 403
    assert call(web, "POST", PAGE, t, form={"verb": "sync"})[0] == 403
    assert call(web, "GET", PAGE, token(marina, "lee"))[0] == 200


# ================================================================================================ the track and the clock
def test_the_track_names_a_connector_s_events_by_their_labels_never_as_the_key_they_are_kept_under(marina, web):
    stand_in(marina)
    act(marina, "send", name="Harbour buoy", strength="2")
    act(marina, "sync")
    code, page = call(web, "GET", "/track", token(marina, "lee"))
    assert code == 200
    assert "Beacon stand-in: signal sent" in page and "Beacons synced" in page
    assert "Beacon stand in sent" not in page and "Beacon synced" not in page
    (connector,) = [c for c in marina.pack.connectors if c.id == "beacon"]
    assert {ev["id"] for ev in connector.events} == {"beacon.synced", "beacon.stand_in.sent"}
    assert marina.pack.event_label("beacon.stand_in.sent") == "Beacon stand-in: signal sent"


def test_the_track_s_refusal_names_who_holds_it_here(marina, web):
    code, text = call(web, "GET", "/track", token(marina, "wren"))
    assert code == 403 and "a policy owner (someone in the Kit lead group)" in text
    code, text = call(web, "GET", "/access", token(marina, "wren"))
    assert code == 403 and "Who accessed a file is reported by a policy owner (someone in the Kit lead group)" in text
    marina.authz.write([("organization:main", "policy_owner", member_ref("dale"))])      # a person it is given to, by name
    assert marina.policy_owners_words() == "a policy owner (someone in the Kit lead group or Dale Hines)"


def test_the_sync_s_work_is_named_in_words_on_the_banner_and_in_history(marina, web):
    stand_in(marina)
    act(marina, "send", name="Harbour buoy", strength="2")
    marina.pack.ticks["beacon.sync"]["run"](marina, None)                                # the clock runs the sync
    (made,) = marina.search_records(M(marina, "lee"), "BeaconSignal")
    ref = f"BeaconSignal/{made['id']}"
    first = list(marina.db.record_versions.find({"type": "BeaconSignal", "id": made["id"]}, sort="version"))[0]
    assert "tick:beacon.sync" in str(first)                                              # the sync wrote it
    seen = 0
    for tab in ("", "?tab=history"):   # the page, and its History
        code, page = call(web, "GET", f"/records/{ref}{tab}", token(marina, "lee"))
        assert code == 200 and "tick:" not in page, "no raw actor id on the page"
        seen += page.count("Beacon sync")
    assert seen, "the sync is named where it acted (banner, History)"
    assert marina.actor_words("tick:beacon.sync") == "Beacon sync"
    assert marina.actor_words("tick:beacon.nothing") == "Scheduled work (beacon)"       # no name given: its part
    assert marina.actor_words("clock") == "Nova" and marina.actor_words("lee") is None
    from nova.web.server import App
    app = App(marina, dev=False)
    assert app.who("tick:beacon.sync").count("Beacon sync") == 1 and app.member_name("tick:beacon.sync") == "Beacon sync"


def test_a_scheme_is_named_mid_sentence_keeping_a_capital_inside_a_word(marina, web):
    assert "Kept with" not in page_of(marina, web, widget(marina), "lee")   # the page does not say the class (the words are not a record's)
    from nova.web.server import App
    app = App(marina, dev=False)
    for named, said in (("Kit messages", "kit messages"), ("Widgets", "widgets"), ("SMS and Notes", "SMS and notes"),
                        ("BeaconHQ", "BeaconHQ"), ("ISO records", "ISO records")):
        app._class_title = lambda cid, named=named: named
        assert app._class_in_a_sentence("x") == said


# ================================================================================================ what it adds
def test_what_the_connector_adds_to_a_module_s_type_and_view_comes_with_the_overlay_s_install(marina):
    """The overlay attaches the beacon: its additions to the kit's Widget and to the kit's board are in with the install,
    marked as the beacon's in the data, the definitions still the kit's, and the files on disk are the ones in force."""
    assert marina.record_type("Widget").field("beacon_state") and marina.record_type("BeaconSignal").field("beacon_state")
    titles = [w.get("title") for w in marina.view("kit-board").widgets]
    assert titles == ["Widgets", "Widgets by beacon state"]
    by_title = {w.get("title"): w for w in marina.view("kit-board").widgets}
    assert by_title["Widgets by beacon state"]["empty"] == "No beacon heard yet."
    for kind, did in (("type", "Widget"), ("view", "kit-board")):
        assert definitions.added_by(marina._def_row(kind, did)["source"]) == ["beacon"], (kind, did)
        assert marina._owner_of(kind, did) == "kit"
    (status,) = marina.connector_status()
    assert status["id"] == "beacon" and not status["changed"] and status["running"] and not status["problem"]
