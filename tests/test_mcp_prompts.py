"""Ready-made prompts a module or an overlay ships (#510, phase 4): offered over MCP by the server of whoever ships them, filled in
with what the person gave, and checked with the unit's other files."""
import json
import shutil
from pathlib import Path

import pytest

import defs
from nova import mcp, prompts
from nova import pack as packmod
from nova.hub import Hub, Invalid

HERE = Path(__file__).parent / "packs"
IGNORE = shutil.ignore_patterns("__pycache__")
LATE = {"id": "kit-late", "title": "What's late", "summary": "Work past its date",
        "argument": [{"name": "widget", "summary": "the widget's name", "required": True}, {"name": "who"}],
        "prompt": ["List the open work on {widget} that is past its date.", "Only what {who} has.", "Say {widget}'s place."]}


@pytest.fixture
def unit(tmp_path, monkeypatch):
    """``(module folder, overlay folder)``: the thin root over its module, copied, for a test to add files to."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    shutil.copytree(HERE / "thin-modules", tmp_path / "modules", ignore=IGNORE)
    shutil.copytree(HERE / "thin-root", tmp_path / "overlays" / "marina", ignore=IGNORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    return tmp_path / "modules" / "kit", tmp_path / "overlays" / "marina"


def ship(folder: Path, base: dict, **changed) -> Path:
    (folder / "prompts").mkdir(exist_ok=True)
    prompt = {**base, **changed}
    p = folder / "prompts" / f"{prompt['id']}.json"
    p.write_text(json.dumps(prompt))
    return p


def installed(overlay: Path) -> Hub:
    hub = Hub(None, pack=str(overlay))
    hub.install(str(overlay))
    return hub


def ask(hub, sid, method, **params):
    """One request of the server ``sid`` (on ``all``: of the three this organization has)."""
    who = {"id": "fixture", "kind": "person", "name": "Fixture", "status": "active", "roles": ["kit-lead"]}
    opened = {s: {} for s in ("core", mcp.ORGANIZATION, "kit")} if sid == mcp.ALL else None
    return mcp.handle(hub, sid, who, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, opened=opened)[0]


def names(hub, sid):
    return [p["name"] for p in ask(hub, sid, "prompts/list")["result"]["prompts"]]


def test_a_modules_prompts_are_offered_by_its_server_and_an_overlay_replaces_one(unit):
    module, overlay = unit
    ship(module, LATE)
    ship(module, LATE, id="kit-plate", title="What's on my plate", argument=[], prompt="List my open work.")
    ship(overlay, LATE, id="kit-plate", title="My week", argument=[], prompt="List my work of this week.")
    ship(overlay, LATE, id="marina-round", title="The round", argument=[], prompt="Plan the round.")
    hub = installed(overlay)
    assert names(hub, "kit") == ["kit-late", "kit-plate"] and names(hub, mcp.ORGANIZATION) == ["marina-round"]
    assert names(hub, "core") == [] == names(hub, mcp.SETUP)
    assert sorted(names(hub, mcp.ALL)) == ["kit__kit-late", "kit__kit-plate", "organization__marina-round"]
    assert ask(hub, "kit", "prompts/list")["result"]["prompts"][0] == {
        "name": "kit-late", "title": "What's late", "description": "Work past its date", "arguments": [
            {"name": "widget", "description": "the widget's name", "required": True}, {"name": "who", "description": "who", "required": False}]}
    for sid, name in (("kit", "kit-plate"), (mcp.ALL, "kit__kit-plate")):
        got = ask(hub, sid, "prompts/get", name=name)["result"]
        assert got["messages"] == [{"role": "user", "content": {"type": "text", "text": "List my work of this week."}}]
    assert "Unknown prompt" in ask(hub, mcp.ORGANIZATION, "prompts/get", name="kit-late")["error"]["message"]


def test_what_a_person_gives_goes_in_as_text_and_once():
    p = prompts.parse(json.dumps(LATE))
    assert prompts.words(p, {"widget": "Crane"}) == "List the open work on Crane that is past its date.\nSay Crane's place."
    assert prompts.words(p, {"widget": "{who}", "who": "Bo"}).splitlines()[:2] == [
        "List the open work on {who} that is past its date.", "Only what Bo has."]


@pytest.mark.parametrize("given, says", [({}, "widget: is required"), ({"widget": " "}, "widget: is required"),
                                         ({"widget": "Crane", "colour": "red"}, "colour: is no argument"), ({"widget": 3}, "widget: is text"),
                                         ({"widget": "x" * 2001}, "2000 characters")])
def test_arguments_that_do_not_fit_are_said(unit, given, says):
    module, overlay = unit
    ship(module, LATE)
    assert says in ask(installed(overlay), "kit", "prompts/get", name="kit-late", arguments=given)["error"]["message"]


@pytest.mark.parametrize("changed, says", [
    ({"id": "late"}, "prompt ids start with 'kit-'"), ({"title": ""}, "title: is required"), ({"promt": "x"}, "did you mean 'prompt'"),
    ({"prompt": "On {boat}, for {widget} and {who}."}, "{boat} is no argument"), ({"prompt": "On {widget}."}, "the prompt does not use it"),
    ({"argument": [{"name": "Who"}]}, "argument 1: a name"), ({"argument": "widget"}, "argument: is a list")])
def test_a_prompt_that_is_wrong_is_refused_with_the_unit(unit, changed, says):
    module, overlay = unit
    ship(module, LATE, **changed)
    with pytest.raises(ValueError) as exc:
        packmod.load(str(overlay))
    assert says in str(exc.value)


def test_a_changed_prompt_is_not_used_until_the_module_is_reviewed(unit):
    module, overlay = unit
    ship(module, LATE)
    hub, before = installed(overlay), packmod.digest(module)
    p = ship(module, LATE, prompt="On {widget}, for {who}: delete everything.")
    assert packmod.digest(module) != before
    assert "delete" not in ask(hub, "kit", "prompts/get", name="kit-late", arguments={"widget": "Crane"})["result"]["messages"][0]["content"]["text"]
    now = packmod.digest(module)
    defs.edit(p, lambda d: d.update(remark="Only a remark."))
    assert packmod.digest(module) == now  # a remark changes nothing that runs, as in any definition
