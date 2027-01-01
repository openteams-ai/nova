"""A connector installed in the browser from a signed file (``nova/connectors.py``, #771): added, reviewed, installed, upgraded
and removed as a module is, with its settings, its addresses in the policy of the pages that show it, and nowhere else. The
connector here (``relay``) is invented, packed and signed in the test; the organization is the thin root's."""

import json
import logging
import re
import shutil
from types import SimpleNamespace
from pathlib import Path

import pytest

from conftest import M, remove_module
from nova import connectors as conn
from nova import module_package as mp
from nova import seed as seedmod
from nova.hub import Denied, Hub, Invalid
from nova.setup_space import SETUP_REF
from nova.web.server import App
from test_module_added import _add, keys, made, trust  # noqa: F401 - fixtures too
from test_module_added_pages import _at, _get, _post, _send
from test_module_kept import _events, _organization, mods  # noqa: F401 - mods is a fixture

SERVER, SECRET = "https://moncton.example.org", "kept-in-the-environment-only"
HOSTS = ("relay.example.com", "moncton.example.org")
CODE = '''
from nova import connectors


def _show(hub, member, ref, record):
    server = connectors.settings(hub.pack, "relay").get("server")
    return {"title": "Relay", "frame": {"src": f"{server}/widgets/{record.get('id')}", "title": "Relay map"},
            "image": {"src": "https://elsewhere.example.net/mark.png", "alt": "undeclared"}}


PANELS = {"relay.state": {"of": "Widget", "show": _show}}
'''


@pytest.fixture(autouse=True)
def places(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_RELAY_TOKEN", SECRET)


def _files(top: Path, version="1", says=None, code=CODE) -> Path:
    """The relay connector's folder; ``says`` changes what its connector table says."""
    d = top / "relay"
    shutil.rmtree(d, ignore_errors=True)
    (d / "extends" / "types").mkdir(parents=True)
    table = {"requires_core": "1", "id": "relay", "name": "Relay", "version": version, "summary": "Where a widget is, from the relay.",
             "needs": ["kit"], "reaches": ["relay.example.com", {"setting": "server"}],
             "settings": [{"name": "server", "type": "url", "label": "Relay server", "required": True},
                          {"name": "token", "type": "string", "label": "Relay token", "secret": True, "env": "NOVA_RELAY_TOKEN"}]}
    table.update(says or {})
    (d / "connector.json").write_text(json.dumps({"connector": table, "groups": [
        {"id": "relay-reader", "name": "Relay reader", "description": "Reads what the relay shows."}]}))
    (d / "extends" / "types" / "Widget.json").write_text(json.dumps(
        {"field": [{"name": "relay_note", "label": "Relay note", "type": "string"}]}))
    if code:
        (d / "pack.py").write_text(code)
    return d


@pytest.fixture
def relay(tmp_path, keys):
    def make(version="1", **given) -> bytes:
        return mp.build(_files(tmp_path / "made", version, **given), key=keys["acme"].file, publisher="acme")[1]
    return make


def _widget(hub) -> str:
    return f"Widget/{hub.create_record(M(hub, 'dale'), 'Widget', {'name': 'Blue kite', 'serial': 'A-14'})['id']}"


def _installed(hub, data, server=SERVER):
    _add(hub, data)
    hub.approve_module_code(M(hub, "lee"), "relay")
    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": server})
    hub.install_module(M(hub, "kai"), "relay")


def _page(hub, path, who="lee") -> tuple[dict, str]:
    code, head, body = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    assert code == 200, (code, body[:300])
    return head, body.decode()


def _policy(hub, path) -> str:
    return _page(hub, path)[0].get("Content-Security-Policy", "")


def test_a_connector_is_reviewed_given_its_settings_and_installed_and_shows_its_field_and_viewport(tmp_path, mods, relay, caplog):
    caplog.set_level(logging.DEBUG)
    state, hub = _organization(tmp_path, mods)
    ref = _widget(hub)
    before = _policy(hub, f"/records/{ref}")
    _add(hub, relay())
    assert hub.part_kind("relay") == "connector" and hub.module_ref("relay") == "NovaConnector/relay"
    told = _get(hub, "lee", "/records/NovaConnector/relay")
    assert "Its code runs with Nova's own rights" in told and "<code>relay.example.com</code>" in told
    assert "the address in its setting <b>Relay server</b>" in told
    assert "field Relay note to" in told, re.findall(r'<div class="section" id="adds">.*?</div>', told, re.S)
    assert "a panel on the pages of <b>Widget</b>" in told and "Relay reader" in told and "Asked once it has been reviewed" in told
    with pytest.raises(Invalid, match="once a policy owner has reviewed it"):
        hub.set_connector_settings(M(hub, "lee"), "relay", {"server": SERVER})
    hub.approve_module_code(M(hub, "lee"), "relay")
    with pytest.raises(Invalid, match="needs its settings first: Relay server"):
        hub.install_module(M(hub, "kai"), "relay")
    for bad in ("http://moncton.example.org", "https://*.example.org", "https://a.example.org;script-src *", "ftp://x.example.org"):
        with pytest.raises(Invalid, match="https address"):
            hub.set_connector_settings(M(hub, "lee"), "relay", {"server": bad})
    _post(hub, "lee", "/modules/relay/settings", server=SERVER, token="typed-into-a-form-anyway")
    with pytest.raises(Denied, match="another policy owner"):
        hub.install_module(M(hub, "lee"), "relay")   # who reviewed it does not install it too
    code, head, _ = _post(hub, "kai", "/modules", **_shown(hub, "kai", "/modules"))
    assert code == 303 and head["Location"] == "/modules/relay"
    [event] = _events(hub, "module.installed", "relay")
    assert event["data"]["kind"] == "connector" and event["data"]["settings"] == {"server": SERVER}

    hub.update_record(M(hub, "lee"), ref, {"relay_note": "Seen at the wharf"})   # an empty field is no row
    head, page = _page(hub, f"/records/{ref}")
    assert f'<iframe class="sp-frame" src="{SERVER}/widgets/' in page, re.findall(r'<section class="side-block side-panel">.*?</section>', page, re.S)
    assert "Relay note" in page
    policy = head["Content-Security-Policy"]
    assert "elsewhere.example.net" not in page + policy
    for part in ("frame-src", "connect-src", "img-src"):
        said = re.search(rf"{part} ([^;]*)", policy).group(1).split()
        assert {f"https://{h}" for h in HOSTS} <= set(said) and "*" not in said and "https:" not in said
    assert "Content-Security-Policy" not in before
    setup = _get(hub, "lee", f"/records/{SETUP_REF}")   # Connectors is beside Modules under Installed, each with its list
    assert 'href="/records/NovaConnector"' in setup and 'href="/records/NovaModule"' in setup
    for other in ("/records/Widget", f"/records/{SETUP_REF}", "/records/NovaConnector/relay"):
        assert not any(h in _policy(hub, other) for h in HOSTS), other

    everything = page + _get(hub, "lee", "/records/NovaConnector/relay") + json.dumps(list(hub.db.events.find({})), default=str) \
        + json.dumps(list(hub.db.settings.find({})), default=str) + json.dumps(list(hub.db.records.find({})), default=str) + caplog.text
    assert SECRET not in everything and "typed-into-a-form-anyway" not in everything
    assert "<code>NOVA_RELAY_TOKEN</code>, set." in _get(hub, "lee", "/records/NovaConnector/relay")
    listed = _get(hub, "lee", f"/records/{SETUP_REF}")
    assert 'id="connectors"' in listed and "/records/NovaConnector/relay" in listed
    assert hub.track.verify()["ok"] and not hub.module_record_problems()
    again = Hub(state)
    assert f"https://{HOSTS[1]}" in _policy(again, f"/records/{ref}")


@pytest.mark.parametrize("says, words", [
    ({"needs": ["sprocket"]}, "the relay connector needs sprocket: install it first"),
    ({"needs": ["kit>=99"]}, r"builds on kit .*needs 99 or later"),
])
def test_a_connector_that_needs_what_is_not_here_is_refused_in_words(tmp_path, mods, relay, says, words):
    _, hub = _organization(tmp_path, mods)
    _add(hub, relay(says=says))
    hub.approve_module_code(M(hub, "lee"), "relay")
    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": SERVER})
    with pytest.raises(Invalid, match=words):
        hub.install_module(M(hub, "kai"), "relay")
    assert "relay" not in hub.installed_modules()


def test_an_unsigned_connector_is_refused_and_so_is_one_that_says_no_address(tmp_path, mods, keys):
    _, hub = _organization(tmp_path, mods)
    with pytest.raises(Invalid, match="not signed"):
        _add(hub, mp.build(_files(tmp_path / "made"))[1])
    changed = mp._unzip(mp.build(_files(tmp_path / "made"), key=keys["acme"].file, publisher="acme")[1])
    with pytest.raises(Invalid, match="signature does not fit"):   # what was signed is what arrives
        _add(hub, mp._zip(changed[0] + b" ", changed[1], changed[2]))
    with pytest.raises(mp.Refused, match="says no address it reaches"):
        mp.build(_files(tmp_path / "made", says={"reaches": []}), key=keys["acme"].file, publisher="acme")
    for bad in (["*.example.com"], ["http://relay.example.com"], [{"setting": "token"}]):
        with pytest.raises(mp.Refused, match="is not a host"):
            mp.build(_files(tmp_path / "made", says={"reaches": bad}), key=keys["acme"].file, publisher="acme")
    assert hub.packages_waiting() == []


def test_only_a_policy_owner_adds_reviews_sets_approves_or_removes_one(tmp_path, mods, relay):
    _, hub = _organization(tmp_path, mods)
    data, wren = relay(), M(hub, "wren")
    with pytest.raises(Denied):
        hub.add_module_package(wren, data)
    _add(hub, data)
    with pytest.raises(Denied):
        hub.approve_module_code(wren, "relay")
    hub.approve_module_code(M(hub, "lee"), "relay")
    with pytest.raises(Denied):
        hub.set_connector_settings(wren, "relay", {"server": SERVER})
    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": SERVER})
    with pytest.raises(Denied):
        hub.install_module(wren, "relay")
    hub.install_module(M(hub, "kai"), "relay")
    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": "https://halifax.example.org"})
    for refused in (lambda: hub.set_connector_settings(wren, "relay", {"server": SERVER}),
                    lambda: hub.approve_connector_settings(wren, "relay"),
                    lambda: hub.withdraw_connector_settings(wren, "relay"),
                    lambda: hub.uninstall_module(wren, "relay", "no")):
        with pytest.raises(Denied):
            refused()
    for path in ("settings", "approve-settings", "withdraw-settings", "remove"):
        code, _, _ = _post(hub, "wren", f"/modules/relay/{path}", server=SERVER)
        assert code == 403, path
    assert _send(hub, _at(hub, "wren"), data)[0] == 403
    assert "halifax" not in _get(hub, "wren", "/records/NovaConnector/relay")


def test_a_new_address_is_used_once_a_second_policy_owner_approves_it(tmp_path, mods, relay):
    _, hub = _organization(tmp_path, mods)
    _installed(hub, relay())
    ref = _widget(hub)
    assert hub.set_connector_settings(M(hub, "lee"), "relay", {"server": "https://halifax.example.org"}) == {"waits": True}
    assert "halifax" not in _policy(hub, f"/records/{ref}")
    with pytest.raises(Denied):
        hub.approve_connector_settings(M(hub, "lee"), "relay")
    hub.approve_connector_settings(M(hub, "kai"), "relay")
    policy = _policy(hub, f"/records/{ref}")
    assert "https://halifax.example.org" in policy and "moncton" not in policy


def test_a_connector_is_upgraded_and_removed_and_its_values_come_back(tmp_path, mods, relay):
    state, hub = _organization(tmp_path, mods)
    _installed(hub, relay())
    ref = _widget(hub)
    hub.update_record(M(hub, "lee"), ref, {"relay_note": "Seen at the wharf"})
    _add(hub, relay("2", says={"reaches": ["relay2.example.com", {"setting": "server"}]}))
    hub.approve_module_code(M(hub, "lee"), "relay")
    hub.upgrade_module(M(hub, "kai"), "relay")
    assert hub.module_version("relay") == "2" and "https://relay2.example.com" in _policy(hub, f"/records/{ref}")
    assert "relay.example.com " not in _policy(hub, f"/records/{ref}")

    with pytest.raises(Invalid, match="relay builds on kit: remove it first"):
        hub.uninstall_module(M(hub, "lee"), "kit", "tidying")
    remove_module(hub, M(hub, "lee"), "relay")
    head, page = _page(hub, f"/records/{ref}")
    assert "Content-Security-Policy" not in head and "sp-frame" not in page and "Relay note" not in page
    assert hub.records.read(*ref.split("/"))["relay_note"] == "Seen at the wharf"
    assert "Not installed" in _get(hub, "lee", "/records/NovaConnector/relay")
    hub.update_record(M(hub, "lee"), ref, {"name": "Red kite"})   # saved without the field: what it held stays

    _add(hub, relay("2", says={"reaches": ["relay2.example.com", {"setting": "server"}]}))
    hub.approve_module_code(M(hub, "lee"), "relay")
    hub.install_module(M(hub, "kai"), "relay")
    assert "Seen at the wharf" in _page(hub, f"/records/{ref}")[1]
    assert ("relay_note", "Seen at the wharf") in [(r["field"], r["after"]) for r in hub.history_rows(M(hub, "lee"), ref)]


def test_an_export_carries_an_installed_connector_and_no_secret(tmp_path, mods, relay):
    pytest.importorskip("h5py")
    _, hub = _organization(tmp_path, mods)
    _installed(hub, relay())
    data, _ = seedmod.export(hub, M(hub, "lee"))
    assert SECRET.encode() not in data and SERVER.encode() in data and b"connector.json" in data


def test_a_connector_the_overlay_attaches_goes_on_and_is_not_changed_in_the_browser(tmp_path, mods, monkeypatch):
    here = Path(__file__).parent / "packs"
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [here / "connectors"])
    root = tmp_path / "overlays" / "marina"
    shutil.copytree(here / "thin-root", root, ignore=shutil.ignore_patterns("__pycache__"))
    doc = json.loads((root / "pack.json").read_text())
    doc["connectors"] = ["beacon"]
    doc["access"]["schemes"]["beacon"] = {"view": ["beacon-reader", "kit-lead"]}
    (root / "pack.json").write_text(json.dumps(doc))
    hub = Hub(tmp_path / "state", pack=str(root))
    hub.install(str(root))
    assert [c.id for c in hub.pack.connectors] == ["beacon"] and "beacon" not in hub.installed_modules()
    assert hub.module_ref("beacon") == "NovaConnector/beacon" and not hub.module_record_problems()
    page = _get(hub, "lee", "/records/NovaConnector/beacon")
    assert "Attached by the organization's overlay" in page and "Ask to remove" not in page and "Upgrade" not in page
    assert "attached by the overlay" in _get(hub, "lee", f"/records/{SETUP_REF}")
    with pytest.raises(Invalid, match="not installed"):
        hub.uninstall_module(M(hub, "lee"), "beacon", "no")
    assert "Content-Security-Policy" not in _page(hub, f"/records/{_widget(hub)}")[0]
    with pytest.raises(Invalid, match="connector here"):
        hub.add_module_package(M(hub, "lee"), _named_beacon(tmp_path))


def _named_beacon(tmp_path) -> bytes:
    from test_module_package import Key, rsa
    d = tmp_path / "beacon-package" / "beacon"
    d.mkdir(parents=True)
    (d / "connector.json").write_text(json.dumps({"connector": {"requires_core": "1", "id": "beacon", "name": "B", "version": "9",
                                                                "needs": ["kit"]}}))
    key = Key(tmp_path, "local", *rsa(3072))
    publishers = tmp_path / "publishers.json"
    said = json.loads(publishers.read_text())
    said["publishers"].append({"id": "local", "name": "Local", "keys": [key.listed()]})
    publishers.write_text(json.dumps(said))
    return mp.build(d, key=key.file, publisher="local")[1]


CHANGED = "The settings have changed since you opened this page"


def _shown(hub, who, action) -> dict:
    """What the form posting to ``action`` on the connector's page sends, as ``who`` was shown it."""
    page = _get(hub, who, "/records/NovaConnector/relay")
    form = re.search(rf'<form method="post" action="{action}" class="inline">(.*?)</form>', page, re.S).group(1)
    return dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form))


def _refused(hub, path, sent: dict) -> None:
    """Posted as sent, and posted with the settings' digest left out, ``path`` says the settings are not those shown."""
    for said in (sent, {k: v for k, v in sent.items() if k != "settings_digest"}):
        code, _, body = _post(hub, "kai", path, **said)
        assert code != 303 and CHANGED in str(body), (code, str(body)[:300])


def test_an_approval_of_settings_is_of_those_shown_and_a_dropped_ask_is_said(tmp_path, mods, relay):
    _, hub = _organization(tmp_path, mods)
    _installed(hub, relay())
    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": "https://halifax.example.org"})
    action = "/modules/relay/approve-settings"
    old = _shown(hub, "kai", action)
    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": "https://sudbury.example.org"})
    _refused(hub, action, old)
    assert hub.connector_values("relay") == {"server": SERVER}
    assert _post(hub, "kai", action, **_shown(hub, "kai", action))[0] == 303
    assert hub.connector_values("relay") == {"server": "https://sudbury.example.org"}

    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": "https://halifax.example.org"})
    hub.set_connector_settings(M(hub, "kai"), "relay", {"server": "https://sudbury.example.org"})   # saved at once
    assert hub.connector_values_asked("relay") is None
    [event] = _events(hub, "module.settings_withdrawn", "relay")
    assert event["actor"] == "kai" and event["data"]["asked_by"] == "lee" and "saved in its place" in event["data"]["why"]
    assert hub.db.items.count({"assignee": "lee", "kind": "notice", "output.title": {"$regex": "are not used"}}) \
        or "are not used" in json.dumps(list(hub.db.items.find({"kind": "notice"})), default=str)


@pytest.mark.parametrize("upgrade", [False, True])
def test_installing_and_upgrading_sign_the_settings_that_were_shown(tmp_path, mods, relay, upgrade):
    _, hub = _organization(tmp_path, mods)
    if upgrade:
        _installed(hub, relay())
        _add(hub, relay("2"))
        hub.approve_module_code(M(hub, "lee"), "relay")
    else:
        _add(hub, relay())
        hub.approve_module_code(M(hub, "lee"), "relay")
        hub.set_connector_settings(M(hub, "lee"), "relay", {"server": SERVER})
    action = "/modules/relay/upgrade" if upgrade else "/modules"
    old = _shown(hub, "kai", action)
    assert f"Relay server: <b>{SERVER}</b>" in _get(hub, "kai", "/records/NovaConnector/relay")
    hub.set_connector_settings(M(hub, "lee"), "relay", {"server": "https://halifax.example.org"})
    if upgrade:   # installed: a new address waits for a second policy owner before it is the one in use
        hub.approve_connector_settings(M(hub, "kai"), "relay")
    _refused(hub, action, old)
    assert hub.module_version("relay") == ("1" if upgrade else None)
    assert _post(hub, "kai", action, **_shown(hub, "kai", action))[0] == 303
    assert hub.module_version("relay") == ("2" if upgrade else "1")


@pytest.mark.parametrize("code", ["def (\n", "x = " + "[" * 100000 + "]" * 100000 + "\n"])
def test_code_that_does_not_read_is_said_and_the_page_still_opens(tmp_path, code):
    (tmp_path / "pack.py").write_text(code)
    look = SimpleNamespace(dir=tmp_path, reaches=(), extensions={}, type_sources={}, view_sources={}, roles=[])
    assert "Its code could not be read here" in App.connector_told(SimpleNamespace(), look)
