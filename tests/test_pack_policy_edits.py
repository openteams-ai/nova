"""What an overlay's upgrade does to the groups and schemes it defines, and what the Settings page says the organization is
built from. A group and a scheme are the overlay's own (the Settings pages for roles and access classes, and their
proposals, are gone): an upgrade of the overlay gives each the overlay's new name and description, and asks nobody. The
Settings page says what the organization is built from (the base, each module, the overlay) and that these change by an
upgrade, not on a page.

The boatyard (una and finn own policy; bo and mel do not) is the organization; the upgrade tests work on a scratch copy of it."""

import json
import shutil
import urllib.parse
from pathlib import Path

from conftest import M
from nova import pack as packmod
from nova.hub import Hub
from test_core_is_neutral import NEUTRAL
from test_load_order import make_module, make_root, modules_dir  # noqa: F401  (fixture)

FORM = {"content-type": "application/x-www-form-urlencoded"}


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def _get(app, mid, path) -> str:
    code, _h, body = app.handle("GET", path, {"cookie": f"nova_as={mid}"}, b"")
    assert code == 200, (code, path)
    return body.decode()


def _post(app, mid, path, **form):
    headers = {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", **FORM}
    return app.handle("POST", path, headers, urllib.parse.urlencode(form).encode())


# ------------------------------------------------------------------------------------------ the About card
def test_the_settings_page_says_what_the_organization_is_built_from_and_that_it_changes_by_an_upgrade(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    root = make_root(tmp_path, ["alpha"], requires=["alpha"])
    hub = Hub(None, pack=str(root))
    hub.install(str(root))
    page = " ".join(_get(_app(hub), "lee", "/settings/organization").split())
    card = page[page.index("About this organization"):]
    assert f"Base</th><td>version {packmod.base_version()}</td>" in card
    assert f"<td>version {hub.module_version('alpha')}</td>" in card and "Module: " in card
    assert f"Overlay: {hub.pack.name}</th><td>version {hub.pack.version}</td>" in card
    assert "change when they are upgraded" in card
    assert "<form" not in card.split("</section>")[0]  # read-only: nothing to change there


# ------------------------------------------------------------------------------------------ an upgrade of the overlay
def _scratch(tmp_path, monkeypatch):
    """A copy of the boatyard's overlay in force, and a function that rewrites its pack.json."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "no-modules")
    path = tmp_path / "yard"
    shutil.copytree(NEUTRAL, path)
    hub = Hub(None, pack=str(path))
    hub.install(str(path))

    def edit(fn):
        doc = json.loads((Path(path) / "pack.json").read_text())
        fn(doc)
        doc["version"] = str(int(doc.get("version", "1") or "1") + 1) if isinstance(doc.get("version", "1"), str) else 2
        (Path(path) / "pack.json").write_text(json.dumps(doc, indent=1))
        hub.review_pack(M(hub, "finn"))
        return hub.upgrade_pack(M(hub, "una"))
    return hub, edit


def _group(doc, gid):
    return next(r for r in doc["groups"] if r["id"] == gid)


def _scheme(doc, sid):
    return next(d for d in doc["schemes"] if d["id"] == sid)


def test_an_upgrade_gives_a_group_and_a_scheme_the_overlays_new_words_and_proposes_nothing(tmp_path, monkeypatch):
    hub, edit = _scratch(tmp_path, monkeypatch)

    def new_text(doc):
        _group(doc, "shipwright")["description"] = "Estimates, does the work and signs it off"
        _group(doc, "dock-office")["name"] = "Front desk"
        _scheme(doc, "berths")["name"] = "Berths and haul-outs"
    done = edit(new_text)
    assert "policy_proposed" not in done
    row = hub.db.roles.get("shipwright")
    assert row["description"] == "Estimates, does the work and signs it off" and row["name"] == "Shipwright"
    assert hub.db.roles.get("dock-office")["name"] == "Front desk"
    assert hub.db.data_classes.get("berths")["name"] == "Berths and haul-outs"
    assert not hub.policy_waiting()
    words = hub.db.events.find({"action": {"$in": ["role.words_set", "data_class.words_set"]}})
    assert {e["subject"] for e in words} == {"role:shipwright", "role:dock-office", "data_class:berths"}
    assert next(e for e in words if e["subject"] == "role:dock-office")["data"]["was"] == {"name": "Dock office"}
    # an upgrade that says the same again changes nothing
    edit(lambda doc: None)
    assert len(hub.db.events.find({"action": {"$in": ["role.words_set", "data_class.words_set"]}})) == len(words)
