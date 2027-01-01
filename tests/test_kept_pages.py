"""What is in force already and still declares a side panel or a page of its own (``PANELS``, ``PAGES``): a module's kept
copy, an overlay's scripts, a connector. Nova runs it and shows neither; only what is read to be put in force is refused.
Each organization here is made as an older Nova made it (nothing of the two tables refused) and then opened again."""

import shutil
from pathlib import Path

import pytest

from conftest import M
from nova import connectors as conn
from nova import pack as packmod
from nova.hub import Hub, Invalid
from test_connectors import _connector, _installed
from test_module_added_pages import _at, _get
from nova.web.server import App

HERE = Path(__file__).parent / "packs"
IGNORE = shutil.ignore_patterns("__pycache__")
OLD = '''
def act_hello(engine, run, step, params, actor):
    return {"summary": "still here"}


def _card(hub, member, ref, record):
    return {"title": "The old card"}


ACTIONS = {"%(id)s.hello": act_hello}
PANELS = {"%(id)s.card": {"of": "Widget", "show": _card}}
PAGES = {"%(id)s.list": {"title": "The old list", "show": lambda hub, member, query: {}, "act": None},
         "%(id)s.board": {"title": "Board", "moved": "/views/kit-board"}}
'''
NOT_SHOWN = "has a side panel or a page of its own, which Nova no longer shows"


@pytest.fixture(autouse=True)
def mods(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    mods = tmp_path / "modules"
    shutil.copytree(HERE / "thin-modules", mods, ignore=IGNORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [HERE / "connectors"])
    return mods


def older_nova(monkeypatch):
    """Inside it, the two tables are nothing Nova refuses or notes."""
    context = monkeypatch.context()
    old = context.__enter__()
    old.setattr(packmod, "no_longer_read", lambda mod, where: None)
    return context


def visit(hub, who: str, path: str) -> tuple[int, dict, str]:
    code, head, body = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    return code, head, body.decode()


def _organization(tmp_path, monkeypatch, overlay: Path) -> Path:
    state = tmp_path / "state"
    old = older_nova(monkeypatch)
    hub = Hub(state, pack=str(overlay))
    hub.install(str(overlay))
    old.__exit__(None, None, None)
    return state


def _harbour(tmp_path, script: str = "") -> Path:
    d = tmp_path / "overlays" / "harbour"
    shutil.copytree(HERE / "thin-root", d, ignore=IGNORE)
    if script:
        (d / "scripts").mkdir()
        (d / "scripts" / "old.py").write_text(script)
    return d


def test_a_kept_module_runs_without_its_panel_and_pages_until_its_next_version_is_put_in_force(tmp_path, monkeypatch, mods):
    kit = mods / "kit" / "pack.py"
    facts = kit.read_text()
    kit.write_text(facts + OLD % {"id": "kit"})
    state = _organization(tmp_path, monkeypatch, _harbour(tmp_path))

    hub = Hub(state)
    assert hub.module_problems == {} and hub.module_status("kit")["running"] and "kit.hello" in hub.pack.actions
    ref = f"Widget/{hub.create_record(M(hub, 'lee'), 'Widget', {'name': 'Blue kite', 'serial': 'A-14'})['id']}"
    code, _, page = visit(hub, "lee", f"/records/{ref}")
    assert code == 200 and "The old card" not in page
    code, _, page = visit(hub, "wren", "/pages/kit/list")
    assert code == 200 and "This page is in the next version of" in page and "on Modules" in page
    code, head, _ = visit(hub, "wren", "/pages/kit/board")   # one that had moved leads there as it did
    assert code == 303 and head["Location"] == "/views/kit-board"
    assert visit(hub, "wren", "/pages/kit/never")[0] == 404
    assert NOT_SHOWN in _get(hub, "lee", "/modules/kit")

    kit.write_text(facts + OLD % {"id": "kit"} + "\n# a later version that still has them\n")
    hub = Hub(state)
    with pytest.raises(Invalid, match="is no longer read"):
        hub.approve_module_code(M(hub, "lee"), "kit")
        hub.upgrade_module(M(hub, "kai"), "kit")
    assert Hub(state).module_status("kit")["running"]

    kit.write_text(facts + 'MOVED = {"/pages/kit/list": "/views/kit-board"}\n')
    hub = Hub(state)
    assert "Upgrade" in _get(hub, "lee", "/modules/kit") or "Other files" in _get(hub, "lee", "/modules/kit")
    hub.approve_module_code(M(hub, "lee"), "kit")
    hub.upgrade_module(M(hub, "kai"), "kit")
    hub = Hub(state)
    assert visit(hub, "wren", "/pages/kit/list")[1]["Location"] == "/views/kit-board"
    assert NOT_SHOWN not in _get(hub, "lee", "/modules/kit")


def test_an_overlay_s_scripts_in_force_run_on_and_its_next_version_is_refused(tmp_path, monkeypatch):
    overlay = _harbour(tmp_path, OLD % {"id": "harbour"})
    state = _organization(tmp_path, monkeypatch, overlay)

    hub = Hub(state)
    assert hub.pack_problem is None and "harbour.hello" in hub.pack.actions
    assert any("no longer shows" in w for w in hub.pack_warnings)
    page = visit(hub, "wren", "/pages/harbour/list")[2]
    assert "This page is in the next version of the organization" in page

    (overlay / "scripts" / "old.py").write_text(OLD % {"id": "harbour"} + "\n# changed\n")
    hub = Hub(state)
    hub.review_pack(M(hub, "lee"))
    with pytest.raises((Invalid, ValueError), match="is no longer read"):
        hub.upgrade_pack(M(hub, "kai"))
    assert "harbour.hello" in Hub(state).pack.actions


def test_a_connector_in_force_runs_on(tmp_path, monkeypatch):
    d = _connector(tmp_path)
    with (d / "pack.py").open("a") as f:
        f.write(OLD.replace("ACTIONS = ", "_UNUSED = ") % {"id": "beacon"})
    old = older_nova(monkeypatch)
    state, _, _ = _installed(tmp_path)
    old.__exit__(None, None, None)

    hub = Hub(state)
    assert hub.connector_problems == {} and "beacon.ping" in hub.pack.actions and "beacon.sync" in hub.pack.ticks
    code, _, page = visit(hub, "wren", "/pages/beacon/list")
    assert code == 200 and "This page is in the next version of Beacon" in page
    assert NOT_SHOWN in _get(hub, "lee", "/records/NovaConnector/beacon")
