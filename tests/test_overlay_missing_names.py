"""An overlay in force that names something Nova no longer gives: a module's new version dropped an action or a data provider
that a workflow in force still names. Nova says so in words (naming the workflow, the step and the name) when a command opens the
hub, in ``nova overlay status`` and to policy owners on the Modules page, and switches nothing off. The invented field station
(tests/station.py) over a copy of the modules."""
import html
import json
import shutil
import threading
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

import station
from conftest import M
from nova import cli, pack as packmod
from nova.hub import Hub
from nova.web.server import App, make_handler
from oldhub import lose_copies
from test_web import call, token

GONE = ["the station-pack workflow, step fill: there is no provider 'dms-next-to-fill'"] + [
    f"the station-permit workflow, step {s}: there is no action 'dms.withdraw-package'"
    for s in ("withdraw-missing-closed", "withdraw-closed", "withdraw-review-closed", "withdraw-control-closed")]


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """``(state directory, modules directory)`` of the station, installed with a copy of the modules."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    modules = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR, modules)
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    state = tmp_path / "state"
    hub = Hub(state, pack=station.NAME)
    station.install_with_people(hub)
    hub.db.set_setting("overlay", hub.db.get_setting("pack"))   # as ``nova init`` does: what ``overlay status`` looks for
    return state, modules


def new_version(modules) -> None:
    """A dms whose new version no longer has one action and one provider that only the station's workflows name (here each
    under another name), as an image with a newer module brings it."""
    dms = modules / "dms"
    for path in [dms / "pack.py", *(dms / "lib").glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace('"dms.withdraw-package"', '"dms.close-package"')
                        .replace('"dms-next-to-fill"', '"dms-next-chunk"'), encoding="utf-8")
    meta = json.loads((dms / "module.json").read_text(encoding="utf-8"))
    meta["module"]["version"] = str(int(meta["module"]["version"]) + 1)
    (dms / "module.json").write_text(json.dumps(meta), encoding="utf-8")


def upgrade(state) -> None:
    h = Hub(state)
    h.approve_module_code(M(h, "daniel"), "dms")
    h.upgrade_module(M(h, "sophie"), "dms")


def test_an_organization_whose_names_are_all_given_says_nothing(installed, capsys):
    state, _ = installed
    assert Hub(state).names_not_given() == []
    cli.main(["--state", str(state), "overlay", "status"])
    said = capsys.readouterr()
    assert "does not have" not in said.out + said.err


def test_a_module_that_is_not_running_is_said_once_by_its_own_warning(installed, capsys):
    state, modules = installed
    new_version(modules)
    lose_copies(Hub(state), "dms")
    hub = Hub(state)   # not reviewed yet, and no copy of the one before: none of the module's code runs
    assert "dms" in hub.module_problems and hub.names_not_given() == []
    cli.main(["--state", str(state), "overlay", "status"])
    said = capsys.readouterr()
    assert "the dms module is not running" in said.err and "does not have" not in said.out + said.err


def test_after_the_upgrade_each_workflow_step_and_missing_name_is_said_and_nothing_is_switched_off(installed, capsys):
    state, modules = installed
    new_version(modules)
    upgrade(state)
    hub = Hub(state)
    assert hub.names_not_given() == GONE
    assert hub.pack_problem is None and hub.module_problems == {}
    assert "dms.release-package" in hub.pack.actions and "station-permit" in {w["workflow"].id for w in hub.workflows()}
    line = f"{Hub.NAMES_NOT_GIVEN}: {'; '.join(GONE)}"
    capsys.readouterr()
    cli.build_hub(SimpleNamespace(state=str(state)))   # as ``nova serve`` opens it
    assert capsys.readouterr().err.splitlines().count(f"warning: {line}") == 1
    cli.main(["--state", str(state), "overlay", "status"])
    assert f"  {line}" in capsys.readouterr().out.splitlines()


def test_the_modules_page_says_it_to_a_policy_owner_and_to_no_one_else(installed):
    state, modules = installed
    new_version(modules)
    upgrade(state)
    hub = Hub(state)
    hub._create_member({"id": "pack:station", "kind": "installer"}, {"id": "jacob", "kind": "person", "name": "Jacob Martin", "roles": []})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{httpd.server_port}"
        owner = html.unescape(call(base, "GET", "/records/NovaModule", token(hub, "sophie"))[1])
        other = html.unescape(call(base, "GET", "/records/NovaModule", token(hub, "jacob"))[1])
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert all(f"<li>{words}</li>" in owner for words in GONE)
    assert "does not have" not in other and "Modules" in other


def step(sid, action=None, context=(), warn=None):
    return SimpleNamespace(id=sid, action=action, context=list(context), warn=warn, warns=lambda: [warn] if warn else [], subtasks=None, through=None)


def flow(*steps, start_guard=None, start_note=None, on_cancel=()):
    return SimpleNamespace(id="tide-round", start_guard=start_guard, start_note=start_note, on_cancel=list(on_cancel), steps=list(steps))


def test_a_start_guard_a_warning_and_a_cancel_step_are_looked_at_too(installed, monkeypatch):
    state, _ = installed
    hub = Hub(state)
    wf = flow(step("read", context=["provider:members", "provider:tide-table", "record:station-data"], warn="tide-warning"),
              step("write", action="record.update"), start_guard="tide.start", start_note="tide.note",
              on_cancel=[step("tell", action="tide.tell")])
    monkeypatch.setattr(hub, "workflows", lambda: [{"workflow": wf}])
    assert hub.names_not_given() == [
        "the tide-round workflow, its start: there is no guard 'tide.start'",
        "the tide-round workflow, its start: there is no guard 'tide.note'",
        "the tide-round workflow, on_cancel tell: there is no action 'tide.tell'",
        "the tide-round workflow, step read: there is no provider 'tide-table'",
        "the tide-round workflow, step read: there is no provider 'tide-warning'"]


def test_what_belongs_to_a_part_already_said_not_to_run_is_left_to_that_warning(installed, monkeypatch):
    state, _ = installed
    hub = Hub(state)
    wf = flow(step("a", action="station.sound"), step("b", context=["provider:beacon-tides"]),
              step("c", action="gauges.read"))
    monkeypatch.setattr(hub, "workflows", lambda: [{"workflow": wf}])
    assert len(hub.names_not_given()) == 3
    hub.pack_problem, hub.connector_problems = "the files differ", {"beacon": "not installed"}
    assert hub.names_not_given() == ["the tide-round workflow, step c: there is no action 'gauges.read'"]
