"""What a module or a connector brings besides its definitions, walked over the test connector beacon
(tests/packs/connectors/beacon, invented and neutral) on the kit module of the thin root (tests/packs/thin-root):

- its clock work named in words where it acted (``TICKS`` ``name``, ``Hub.actor_words``) and its events named on the track
  by their labels (``[[events]]``, ``Pack.event_label``), whose refusal names who holds it here;
- what it adds to another part's type and view (``extends/``), in with the overlay's install;
- a side panel or a page of its own is no longer brought: a pack.py or script that declares one is refused in words, and the
  address a page had may lead to the view it became (``MOVED``, ``nova/web/module_pages.py``)."""

import re
import shutil
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import M, overlay_on, scheme_write
from nova import connectors as conn
from nova import definitions
from nova import pack as packmod
from nova.hub import Hub, member_ref
from nova.web.server import App
from test_web import call, token

HERE = Path(__file__).parent / "packs"
ROOT = Path(__file__).resolve().parent.parent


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


def widget(h, name="Harbour buoy", serial="HB-1"):
    return f"Widget/{h.create_record(M(h, 'lee'), 'Widget', {'name': name, 'serial': serial})['id']}"


def signal(h, name="Pier light", strength=3):
    return f"BeaconSignal/{h.create_record(M(h, 'lee'), 'BeaconSignal', {'name': name, 'strength': strength})['id']}"


def heard(h, name="Harbour buoy", strength=2):
    """A signal "sent" to the beacon and read by the sync, as the clock runs it."""
    h.db.set_setting("beacon_stand_in", [{"name": name, "strength": strength}])
    h.track.append(M(h, "lee"), "beacon.stand_in.sent", "connector:beacon", data={"name": name, "strength": strength})
    h.pack.ticks["beacon.sync"]["run"](h, None)


def page_of(h, base, ref, who):
    code, page = call(base, "GET", f"/records/{ref}", token(h, who))
    assert code == 200, page[:300]
    return page


# ================================================================================================ what is no longer brought
@pytest.mark.parametrize("table, instead", [("PANELS", "a screen with widgets"), ("PAGES", "is a view")])
def test_a_module_that_still_declares_a_panel_or_a_page_is_refused_in_words(table, instead):
    from types import SimpleNamespace
    packmod.no_longer_read(SimpleNamespace(**{table: {}}), "the module kit")   # an empty table says nothing
    with pytest.raises(ValueError) as e:
        packmod.no_longer_read(SimpleNamespace(**{table: {"kit.one": {}}}), "the module kit")
    assert str(e.value).startswith(f"the module kit: {table} is no longer read: ") and instead in str(e.value)


@pytest.mark.parametrize("table", ["PANELS", "PAGES"])
def test_the_refusal_is_of_a_pack_as_it_loads(tmp_path, monkeypatch, table):
    modules = tmp_path / "modules"
    shutil.copytree(HERE / "thin-modules", modules)
    (modules / "kit" / "pack.py").write_text(f'{table} = {{"kit.one": {{}}}}\n')
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    with pytest.raises(ValueError, match=f"kit: {table} is no longer read"):
        packmod.load(overlay_on(str(HERE / "thin-root")))


@pytest.mark.parametrize("bad, words", [([], "a table of"), ({"/pages/other/a": "/views/b"}, "an address like /pages/beacon/"),
                                        ({"/pages/beacon/a": "https://elsewhere.example.net/"}, "leads to a view")])
def test_the_old_addresses_are_checked_as_they_load(bad, words):
    with pytest.raises(ValueError, match=words):
        packmod._moved(bad, "beacon", "the connector beacon")


def test_an_old_address_leads_to_its_view_without_its_query_and_any_other_is_not_there(marina, web, monkeypatch):
    monkeypatch.setattr(marina.pack, "moved", {"/pages/beacon/board": "/views/kit-board"})
    app = App(marina, dev=False)
    sent = {"authorization": f"Bearer {token(marina, 'lee')}"}
    code, head, _ = app.handle("GET", "/pages/beacon/board?of=Widget%2F1", sent, b"")
    assert code == 303 and head["Location"] == "/views/kit-board"
    assert app.handle("GET", "/pages/beacon/other", sent, b"")[0] == 404


# ================================================================================================ the track and the clock
def test_the_track_names_a_connector_s_events_by_their_labels_never_as_the_key_they_are_kept_under(marina, web):
    heard(marina)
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
    heard(marina)                                                                       # the clock runs the sync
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
    app = App(marina, dev=False)
    assert app.who("tick:beacon.sync").count("Beacon sync") == 1 and app.member_name("tick:beacon.sync") == "Beacon sync"


def test_a_scheme_is_named_mid_sentence_keeping_a_capital_inside_a_word(marina, web):
    assert "Kept with" not in page_of(marina, web, widget(marina), "lee")   # the page does not say the class (the words are not a record's)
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
