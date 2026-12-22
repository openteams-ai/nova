"""A hub made before ``[internet]`` was pinned. Its pinned settings hold no ``internet``, so at its first open on this
version the hub pins it, and what it pins depends on whether the files are the ones that were put into force. The fixture
is OpenTeams installed from a copy of its files in a temporary directory, whose one web agent is the SBIR analyst."""

import json
import shutil
from pathlib import Path

import pytest

import defs
from conftest import M
from openteams_people import add_people
from nova import pack as packmod
from nova import web_access
from nova.hub import Hub
from oldhub import install_as_before

ROOT = Path(__file__).parent.parent
OVERLAY = ROOT / "overlays" / "openteams"
WEB = "sbir-analyst"
DOCS = {"id": "docs", "transport": "http", "url": "https://example.org/mcp", "agents": [WEB], "tools": ["lookup"]}


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """OpenTeams installed from a copy of its files: the state, and the copy's directory."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    web_access.forget_tools()
    copy = tmp_path / "overlays" / "openteams"
    shutil.copytree(OVERLAY, copy, ignore=shutil.ignore_patterns("__pycache__"))
    state = tmp_path / "state"
    seeded = Hub(state, pack=str(copy))
    install_as_before(seeded, copy, monkeypatch)  # before the pin, so before Nova kept a copy of the files too
    add_people(seeded)
    return state, copy


def _loosen(copy):
    """Change the files as someone with file access would loosen them: the analyst's tool limit removed, a search service
    and a domain and an outside server added for it."""
    def loosen(data):
        net = data["internet"]
        assert net["only"].pop(WEB) == ["fetch"]
        net["search"] = {"provider": "searxng", "url": "http://search.example.org:8080"}
        net["allow_domains"] = ["example.org"]
        net["mcp"] = [DOCS]
    defs.edit(copy / "pack", loosen)


def test_a_hub_made_before_the_pin_keeps_what_the_files_it_runs_say_and_never_takes_an_unreviewed_change(
        installed, monkeypatch):
    """A hub made before ``[internet]`` was pinned has no ``internet`` in its pinned settings. At its first open, files that
    are the ones put into force are pinned as they are (it was running exactly them). Files that differ from those put
    into force are not taken: its web agents stay web agents with no tool, nothing of the search, the domains and the
    servers is pinned, and what the files say waits for review and upgrade."""
    state, copy = installed
    hub = Hub(state, keep_overlay=False)
    in_force = json.loads(json.dumps(hub.pack.internet))
    assert in_force["agents"] == [WEB] and in_force["only"] == {WEB: ["fetch"]}

    def before_the_pin():
        cfg = dict(hub.db.get_setting("pack_config"))
        cfg.pop("internet")
        hub.db.set_setting("pack_config", cfg)
    before_the_pin()
    first = Hub(state, keep_overlay=False)  # the files are those put into force
    assert first.pack_problem is None and first.pack.internet == in_force
    assert first.db.get_setting("pack_config")["internet"] == in_force

    before_the_pin()
    _loosen(copy)
    held = Hub(state)  # the files are not
    assert "(internet)" in held.pack_problem and "another upgrades to it" in held.pack_problem
    cfg = held.db.get_setting("pack_config")["internet"]
    assert cfg == held.pack.internet and cfg["mcp"] == [] and cfg["allow_domains"] == [] and cfg["search"] == {"provider": "none"}
    assert cfg["agents"] == [WEB]  # still isolated: a web agent
    assert all(held.is_web_agent(M(held, a)) for a in cfg["agents"])
    monkeypatch.setenv(web_access.ENV, "1")
    assert all(web_access.internet_tools(held, M(held, a)) == [] for a in cfg["agents"])  # and given nothing to read with
    assert Hub(state).pack.internet == cfg  # the same on the next start, until a reviewed upgrade
    disk = packmod.load(str(copy), run_code=False, run_modules=False).internet
    assert disk["mcp"][0]["id"] == "docs" and disk["allow_domains"] == ["example.org"] and disk != cfg  # what the files say
    owners = [m["id"] for m in held.members("person") if held.is_policy_owner(m)]
    held.review_pack(M(held, owners[0]))
    held.upgrade_pack(M(held, owners[1]))
    assert Hub(state).pack.internet == disk
