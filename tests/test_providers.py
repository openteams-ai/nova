"""A module's data providers (its pack.py PROVIDERS) are loaded however the hub is made: from an overlay that lists the
module, from a module installed later, in a hub that starts afterwards; and a step that reads one that is not loaded
says why in words (never a bare TypeError)."""
from pathlib import Path

import pytest

import defs
from conftest import M, workshop_overlay
from oldhub import lose_copies

MODULE_TOML = '''[module]
requires_core = "1.0"
id = "shelf"
name = "Shelf"
version = "1"
summary = "A module with one data provider."
'''
PACK_PY = '''def provide_levels(engine, run, step, member):
    return [{"value": "a", "label": "Level A"}]


PROVIDERS = {"shelf-levels": provide_levels}
'''
FLOW = '''id = "shelf-check"
title = "Check the shelf"
summary = "One task that reads the module's data provider."
record = "Customer"

[start]
to = "open"
label = "Open"

[[state]]
id = "open"
label = "Open"
tone = "active"

[[state.work]]
id = "look"
title = "Look at the levels"
kind = "task"
persons_only = true
context = ["provider:shelf-levels"]
instructions = "Read the levels."
[[state.work.fields]]
name = "note"
label = "Note"
type = "text"

[[edge]]
id = "done"
label = "Done"
from = "open"
to = "closed"

[[state]]
id = "closed"
label = "Closed"
tone = "done"
terminal = true
'''


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """A module of its own, in a modules directory the test may edit; and a workshop overlay that requires it."""
    from nova import pack as packmod
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    mods = tmp_path / "modules"
    (mods / "shelf" / "workflows").mkdir(parents=True)
    for real in packmod.MODULES_DIR.iterdir():  # the shipped modules the organization requires stay findable
        if real.is_dir() and not (mods / real.name).exists():
            (mods / real.name).symlink_to(real)
    (mods / "shelf" / "module.toml").write_text(MODULE_TOML)
    (mods / "shelf" / "pack.py").write_text(PACK_PY)
    (mods / "shelf" / "workflows" / "shelf-check.toml").write_text(FLOW)
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)
    overlay = Path(workshop_overlay(tmp_path, requires=("shelf",)))
    # the module names no group: the organization says who starts its workflow and takes the exit out of its one task
    defs.edit(overlay / "pack", lambda d: d["access"]["workflows"].update(
        {"shelf-check": {"start": ["workshop-technician"], "exits": {"done": ["workshop-technician"]}}}))
    return mods / "shelf", overlay


def _look(hub):
    """The task of the module's workflow, open for a technician, and the member who may do it."""
    from conftest import item_for
    who = M(hub, "amara")
    from builders.workshop import _customer_rec
    customer = hub.create_record(M(hub, "jo"), "Customer", _customer_rec("Nadia", "Rahimi", "1979-05-08", "female"))
    run = hub.engine.start(who, "shelf-check", record="Customer/" + customer["id"])
    hub.engine.run(run["id"])
    return who, item_for(hub, run, "look")


def test_a_module_an_overlay_lists_brings_its_providers_to_the_hub_that_starts_later(shelf, tmp_path):
    """The overlay names the module; it is installed with the organization; a hub that opens the state afterwards (as
    serve and agents do) has its provider, and a step that reads it gets what it gives."""
    from nova.hub import Hub
    _, overlay = shelf
    state = tmp_path / "state"
    Hub(state, pack=str(overlay)).install(str(overlay))
    hub = Hub(state)
    assert not hub.module_problems, hub.module_problems
    assert "shelf-levels" in hub.pack.providers
    who, iid = _look(hub)
    assert hub.engine.context(who, iid)["context"]["provider:shelf-levels"][0]["label"] == "Level A"


def test_a_module_installed_later_brings_its_providers(shelf, tmp_path):
    """Installed by `module install` on an organization that did not list it: its provider is in this hub, and in a hub
    that starts afterwards."""
    from nova.hub import Hub
    state = tmp_path / "state"
    overlay = workshop_overlay()
    hub = Hub(state, pack=overlay)
    hub.install(overlay)
    assert "shelf-levels" not in hub.pack.providers
    hub.approve_module_code(M(hub, "amara"), "shelf")
    hub.install_module(M(hub, "rana"), "shelf")
    assert "shelf-levels" in hub.pack.providers
    assert "shelf-levels" in Hub(state).pack.providers


def test_a_step_that_reads_a_provider_whose_module_changed_says_why(shelf, tmp_path):
    """The module's code changed after it was approved: the copy that was approved goes on. With no copy left it does not run,
    and its provider is not loaded: reading it says that, with the module's name and what to do, not 'NoneType is not
    callable'."""
    from nova.hub import Hub, ProviderMissing
    code, overlay = shelf
    state = tmp_path / "state"
    Hub(state, pack=str(overlay)).install(str(overlay))
    who, iid = _look(Hub(state))  # open while the module is still as approved
    (code / "pack.py").write_text(PACK_PY + "\n# edited after the review\n")
    hub = Hub(state)
    assert hub.engine.context(who, iid)["context"]["provider:shelf-levels"][0]["label"] == "Level A"
    lose_copies(hub, "shelf")
    hub = Hub(state)
    assert "shelf-levels" not in hub.pack.providers and "shelf" in hub.module_problems
    with pytest.raises(ProviderMissing) as why:
        hub.engine.context(who, iid)
    words = str(why.value)
    assert "data provider 'shelf-levels' is not loaded" in words and "the shelf module is not running" in words
    assert "reviews and upgrades it" in words


def test_the_record_page_of_a_step_whose_module_changed_opens_and_says_why(shelf, tmp_path):
    """The step cannot be shown (its module is not running), but the page of the record it is about still opens: the step
    says which module and what to do, in a notice where its form would be."""
    import threading
    from http.server import ThreadingHTTPServer

    from nova.hub import Hub
    from nova.web.server import App, make_handler
    from test_web import call, token
    code, overlay = shelf
    state = tmp_path / "state"
    Hub(state, pack=str(overlay)).install(str(overlay))
    _, iid = _look(Hub(state))
    (code / "pack.py").write_text(PACK_PY + "\n# edited after the review\n")
    lose_copies(Hub(state), "shelf")
    hub = Hub(state)
    assert "shelf-levels" not in hub.pack.providers
    run = hub.engine.run(hub.engine.item(iid)["run_id"])
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        got, page = call(f"http://127.0.0.1:{httpd.server_port}", "GET", f"/records/{run['record']}", token(hub, "amara"))
    finally:
        httpd.shutdown()
    notice = page.split('<div class="flash error" role="alert"><p>This step cannot be shown: ', 1)[1].split("</p>", 1)[0]
    assert got == 200 and "data provider &#x27;shelf-levels&#x27; is not loaded" in notice
    assert "the shelf module is not running" in notice and "reviews and upgrades it" in notice
    # the step itself is not drawn: no "Do it" buttons that open its form, and not its instructions (the page's own
    # move forms, such as Give it, have a note field of their own and may stay)
    assert f"/items/{iid}/answer" not in page and "Read the levels." not in page and "About this step" not in page


def test_a_provider_no_part_has_is_named_as_missing(shelf, tmp_path):
    """Nothing is wrong with any module; the step names a provider none has: the words say so and list what there is."""
    from nova.hub import Hub
    _, overlay = shelf
    hub = Hub(tmp_path / "state", pack=str(overlay))
    hub.install(str(overlay))
    assert not hub.module_problems
    assert "no installed module or pack provides it" in hub.provider_missing("shelf-nothing")
    assert "shelf-levels" in hub.provider_missing("shelf-nothing")


def test_the_command_line_says_a_module_is_not_running_when_it_opens_the_hub(shelf, tmp_path, capsys):
    """verify, agents and serve open the hub through build_hub: a module whose code is not running is said on stderr."""
    from nova import cli
    from nova.hub import Hub
    code, overlay = shelf
    state = tmp_path / "state"
    Hub(state, pack=str(overlay)).install(str(overlay))
    (code / "pack.py").write_text(PACK_PY + "\n# edited after the review\n")
    capsys.readouterr()
    cli.main(["--state", str(state), "verify"])
    assert "is not running" not in capsys.readouterr().err   # the copy that was reviewed runs
    lose_copies(Hub(state), "shelf")
    cli.main(["--state", str(state), "verify"])
    err = capsys.readouterr().err
    assert "warning: the shelf module is not running" in err and "reviews and upgrades it" in err
