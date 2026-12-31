"""The lines a module or an overlay suggests for the record types it brings, and what whoever installs it does with them (#782):
takes each, changes it or leaves it out, in the one approval of the install."""
import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlencode

import pytest

from nova import pack as packmod, permission_lines as lines
from nova.hub import Hub, Invalid
from nova.web.server import App
from test_module_added_pages import _at, _get
from test_module_starts_with import ALONE, _install, hub  # noqa: F401 (a fixture)

ROOT = Path(packmod.__file__).resolve().parent.parent
CREW = ["document-controller"]



def line(hub, t: str) -> dict:
    [found] = [x for x in lines.in_force(hub, lines.STANDARD) if t in x["types"]]
    return {a: found[a] for a in lines.SUGGESTED}


def reviewed(hub, mid: str):
    owner = hub.member("olivia-owner")
    hub.approve_module_code(owner, mid)
    return owner


def test_lines_are_read_as_the_lists_of_the_schemes_their_types_name():
    sources = {"Den": '{"id": "Den", "scheme": "dens"}', "Nook": '{"id": "Nook", "extends": "Den"}', "Loft": '{"id": "Loft"}'}
    said = {"workflows": {}, "lines": [{"types": ["Den", "Nook"], "view": ["everyone"]}, {"types": ["Loft"], "view": CREW, "edit": CREW}],
            "schemes": {"dens": {"view": ["crew"]}}}
    assert packmod.schemes_of_lines(said, "here", sources) == {
        "workflows": {}, "schemes": {"dens": {"view": ["crew", "everyone"]}, "type-Loft": {"view": CREW, "edit": CREW}}}
    with pytest.raises(ValueError, match="there is no record type 'Cellar'"):
        packmod.schemes_of_lines({"lines": [{"types": ["Cellar"], "view": CREW}]}, "here", sources)
    with pytest.raises(ValueError, match="Nook shares its lists"):
        packmod.schemes_of_lines({"lines": [{"types": ["Den"], "view": CREW}, {"types": ["Nook"], "view": ["everyone"]}]}, "here", sources)


def test_what_nova_ships_suggests_lines():
    said = [json.loads(p.read_text())["module"].get("starts_with") or {} for p in sorted(ROOT.glob("modules/*/module.json"))]
    said += [json.loads(p.read_text())["access"] for p in sorted(ROOT.glob("overlays/*/pack.json"))]
    assert any("lines" in x for x in said)
    typed = {sid for k, v in packmod.shipped_types().items() if (sid := packmod.scheme_of(k, packmod.shipped_types()))}
    assert [sid for x in said for sid in x.get("schemes") or {} if sid in typed] == []


def test_the_suggestion_is_told_before_the_install_and_taken_when_nothing_is_said(hub):
    suggested = hub.module_plan("tasks")["lines"]
    assert suggested["Task"]["label"] == "Task" and suggested["Task"]["lists"]["view"] == ["everyone"]
    _install(hub, "tasks")
    assert line(hub, "Task")["view"] == ["everyone"] and line(hub, "Task")["create"] == ["everyone"]


def test_a_line_is_changed_or_left_out_in_the_install(hub):
    owner = reviewed(hub, "tasks")
    kept = line(hub, "Space") if any("Space" in x["types"] for x in lines.in_force(hub, lines.STANDARD)) else None
    hub.install_module(owner, "tasks", ALONE, lines={"Task": {"view": ["everyone"], "create": ["agent-sponsor"]}, "Section": {}})
    assert line(hub, "Task") == {"view": ["everyone"], "create": ["agent-sponsor"], "edit": [], "move": [], "delete": [], "limit": []}
    assert not any(line(hub, "Section").values())
    assert not hub.may(owner, "view", "Section") and not hub.may_create(owner, "Section")
    assert kept is None or line(hub, "Space") == kept
    [noted] = hub.track.trusted({"action": "access.changed", "subject": f"policy:access:{lines.STANDARD}"})
    assert noted["actor"] == "olivia-owner" and sorted(noted["data"]["after"]) == ["Section", "Task"]


@pytest.mark.parametrize("chosen, why", [({"Member": {}}, "does not bring"), ({"Task": {"view": ["nobody-here"]}}, "no group"),
                                         ({"Task": {"own": []}}, "no list")])
def test_what_is_refused_installs_nothing(hub, chosen, why):
    owner = reviewed(hub, "tasks")
    with pytest.raises(Invalid, match=why):
        hub.install_module(owner, "tasks", ALONE, lines=chosen)
    assert "tasks" not in hub.installed_modules() and hub.record_type("Task") is None


def test_the_install_page_shows_each_line_and_takes_what_is_sent(hub):
    owner = reviewed(hub, "tasks")
    page = _get(hub, "olivia-owner", "/modules/tasks")
    assert "Who may do what with the new record types" in page and 'name="line.Task.was"' in page
    assert re.search(r'name="line\.Task\.view" value="everyone" checked', page)
    was = {t: v for t, v in re.findall(r'name="line\.(\w+)\.was" value="(\{.*?\})">', page)}
    assert hub.module_plan("tasks")["lines"]["Task"]["lists"] == json.loads(was["Task"])
    sent = []
    for t, v in was.items():
        sent += [(f"line.{t}.was", v), *((f"line.{t}.{a}", g) for a, got in json.loads(v).items() for g in got)]
    sent = [(k, v) for k, v in sent if k != "line.Task.create"] + [("line.Section.out", "1")]
    got = App(hub, dev=False)._lines_chosen({k: [v for n, v in sent if n == k] for k, _ in sent} |
                                            {k: v for k, v in sent if k.endswith((".was", ".out"))})
    assert sorted(got) == ["Section", "Task"] and got["Task"]["create"] == [] and got["Task"]["view"] == ["everyone"]
    assert not any(got["Section"].values())
    body = urlencode([("name", "tasks"), ("alone", ALONE), *sent]).encode()
    form = re.search(r'<form id="module-change".*?</form>|<form method="post" action="/modules" class="inline" id="module-change">.*?</form>',
                     page, re.S).group(0)
    hidden = [(k, v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form) if k != "name"]
    code, _, said = App(hub, dev=True).handle(   # (no passphrase set: dev mode signs without one)
        "POST", "/modules", _at(hub, "olivia-owner", **{"content-type": "application/x-www-form-urlencoded"}), body + b"&" + urlencode(hidden).encode())
    assert code == 303, re.sub(r"<[^>]+>|\s+", " ", said.decode().split("<main", 1)[-1])[:600]
    assert line(hub, "Task")["create"] == [] and not any(line(hub, "Section").values())


def who_may(hub) -> tuple[dict, dict]:
    """Every line of Standard and every list of every scheme, by name."""
    said = {t: {a: line[a] for a in lines.ACTS} for line in lines.in_force(hub, lines.STANDARD) for t in line["types"]}
    return said, {d["id"]: {a: sorted(g) for a, g in hub.scheme_lists(d["id"]).items()} for d in hub.data_classes()}


def test_an_organization_with_modules_installed_before_is_answered_as_before(hub, tmp_path, monkeypatch):  # noqa: F811
    """The modules as they were, saying ``schemes``, are installed; then this version of each, saying lines. Who may do what stays."""
    old = tmp_path / "modules"
    shipped = packmod.shipped_types()
    shutil.copytree(ROOT / "modules", old)
    for name in ("spaces", "tasks", "dms"):
        path = old / name / "module.json"
        doc = json.loads(path.read_text())
        doc["module"]["starts_with"] = packmod.schemes_of_lines(doc["module"]["starts_with"], name, shipped)
        doc["module"]["version"] = str(int(doc["module"]["version"]) - 1)
        path.write_text(json.dumps(doc))
    monkeypatch.setattr(packmod, "MODULES_DIR", old)
    _install(hub, "tasks", "dms")
    before = who_may(hub)
    assert before[0]["Document"]["view"] == ["everyone"] and before[1]["tasks"]["delete"] == ["everyone"]
    monkeypatch.setattr(packmod, "MODULES_DIR", ROOT / "modules")
    owner = hub.member("olivia-owner")
    for name in ("spaces", "tasks", "dms"):
        hub.approve_module_code(owner, name)
        hub.upgrade_module(owner, name, ALONE)
    assert who_may(hub) == before


def test_what_installs_or_upgrades_is_one_step():
    """``upgrades.one_step``: one transaction, and everyone can be locked out for it."""
    for name in ("install_module", "upgrade_module", "upgrade_pack", "upgrade_overlay", "install_connector", "upgrade_connector"):
        assert getattr(Hub, name).__wrapped__.__name__ == name
    assert not hasattr(Hub._say_lines, "__wrapped__")
