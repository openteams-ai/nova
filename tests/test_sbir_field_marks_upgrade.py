"""An organization whose modules' types named the assignee and the due date in a key, upgraded to those whose fields say it (#783):
each record stays with whoever had it, is due when it was, and nobody is told anything."""
import json
import shutil
from pathlib import Path

from builders.sbir import ORG
from conftest import M, say_access
from nova import pack as packmod, remarks
from test_sbir import collabora, firm_of, pytestmark  # noqa: F401
from test_sbir_package_let_go import reviewed_by

# module -> type -> the key it had, and the field it named
KEYED = {"tasks": {"Task": ("due", "due")}, "dms": {"WatchedPage": ("assignee", "watcher")},
         "sbir": {"Agency": ("assignee", "responsible"), "SbirSolicitation": ("assignee", "keeper")}}


def as_before(modules: Path) -> None:
    for module, types in KEYED.items():
        for tid, (key, name) in types.items():
            path = modules / module / "types" / f"{tid}.json"
            doc = remarks.loads(path.read_text())
            for f in doc["field"]:
                f.pop(key, None)
            path.write_text(json.dumps({**doc, key: name}))


def next_version(path: Path) -> None:
    """The module as it is now, as one after the version installed (one before would not meet what other modules require)."""
    said = json.loads(path.read_text())
    said["module"]["version"] = str(int(said["module"]["version"]) + 1)
    path.write_text(json.dumps(said))


def held(h) -> dict:
    """Of every record: who has it and when its type says it is due; and what each person was told."""
    out = {}
    for row in h.db.records.find({}, fields=["_id", "type", "assignee", "data"]):
        rt = h.record_type(row["type"])
        due = row["data"].get(rt.due) if rt is not None and rt.due else None
        out[row["_id"]] = (row.get("assignee"), due)
    return {"records": out, "told": sorted((n["member"], n.get("ref") or "") for n in h.db.notifications.find({}))}


def test_nothing_changes_hands_over_the_upgrade_to_field_marks(tmp_path, monkeypatch):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    as_before(tmp_path / "modules")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    org = tmp_path / "keyed-firm"
    shutil.copytree(Path(ORG), org)
    said = remarks.loads((org / "pack.json").read_text())
    said["requires"] = [*said["requires"], "tasks>=1"]
    (org / "pack.json").write_text(json.dumps(said))
    h = firm_of(monkeypatch, str(org))
    say_access(h, "tasks", {a: ["everyone"] for a in ("view", "create", "edit", "move")})
    types = {t: (rt.assignee, rt.due) for t, rt in h.record_types().items()}
    lead = next(m["id"] for m in h.members("person") if "sbir-lead" in h.roles_of(m["id"]))
    space = next(r for r in h.records.search("Space", limit=None))
    made = [h.create_record(M(h, lead), "Task", {"title": "Ask the agency", "due": "2027-03-01",
                                                 "owned_by": {"reference": f"Space/{space['id']}"}}),
            h.create_record(M(h, lead), "Agency", {"name": "Harbour Office", "responsible": lead})]
    was = held(h)
    assert [was["records"][f"{r['resourceType']}/{r['id']}"] for r in made] == [(lead, "2027-03-01"), (lead, None)]
    for module in KEYED:
        for name in ("module.json", *(f"types/{t}.json" for t in KEYED[module])):
            shutil.copy(now / module / name, tmp_path / "modules" / module / name)
        next_version(tmp_path / "modules" / module / "module.json")
        h.upgrade_module(h.member(reviewed_by(h, module)), module)
    assert "assignee" not in h.record_type("Agency").doc and "due" not in h.record_type("Task").doc   # the marks are in force
    assert {t: (rt.assignee, rt.due) for t, rt in h.record_types().items()} == types
    after = held(h)
    # (records of the setup that nobody had yet are given to someone at any change of the types: none that somebody had moves)
    assert {r: x for r, x in after["records"].items() if was["records"][r][0]} == {r: x for r, x in was["records"].items() if x[0]}
    assert {r: x[1] for r, x in after["records"].items()} == {r: x[1] for r, x in was["records"].items()}
    assert after["told"] == was["told"]
