"""The lines a module or an overlay suggests for the record types it brings, and what whoever installs it does with them (#782):
takes each, changes it or leaves it out, in the one approval of the install."""
import json
import shutil
from pathlib import Path

import pytest

from nova import pack as packmod, permission_lines as lines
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
    said.append(json.loads((ROOT / "overlays/openteams/pack.json").read_text())["access"])
    assert any("lines" in x for x in said)
    typed = {sid for k, v in packmod.shipped_types().items() if (sid := packmod.scheme_of(k, packmod.shipped_types()))}
    assert [sid for x in said for sid in x.get("schemes") or {} if sid in typed] == []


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
