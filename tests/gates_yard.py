"""A boatyard whose jobs have the fields and the states a gate asks about, for the tests of gates (``test_gates.py`` and
those that ask them): ``tests/packs/neutral`` with a job that has a keeper, a due date and hours, walked by a workflow
written here. All of it is invented."""
import hashlib
import json
import shutil

from conftest import snapshot_hub
from nova import pack as packmod
from nova.hub import Hub
from test_core_is_neutral import NEUTRAL

FIELDS = [
    {"name": "holder", "label": "Berth holder", "type": "reference", "target": ["Holder"], "rel": "subject", "required": True},
    {"name": "what", "label": "What to do", "type": "string", "required": True},
    {"name": "keeper", "label": "Keeper", "type": "member"},
    {"name": "helpers", "label": "Helpers", "type": "member", "list": True},
    {"name": "due", "label": "Due", "type": "date"},
    {"name": "hours", "label": "Hours", "type": "number"},
    {"name": "paint", "label": "Paint", "type": "choice", "choices": ["red", "blue"]},
    {"name": "insured", "label": "Insured", "type": "boolean"},
    {"name": "survey", "label": "Survey", "type": "attachment"},
    {"name": "parts", "label": "Parts", "type": "table", "column": [{"name": "part", "type": "string"},
                                                                     {"name": "by", "type": "member"}]},
    {"name": "stage", "label": "Stage", "type": "choice", "choices": ["asked", "checking", "working", "done", "dropped"],
     "required": True},
]
STAGES = ["asked", "checking", "working", "done", "dropped"]


def holds(given, value) -> bool:
    """Whether what an action was given has ``value`` as one of its values. Not a search of its text: the day's clock and a
    record's random id are in it, and any short run of digits turns up in those now and then."""
    if isinstance(given, (dict, list)):
        return any(holds(v, value) for v in (given.values() if isinstance(given, dict) else given))
    return str(given) == str(value)


def a_task(wid, *fields, **more):
    return {"id": wid, "title": wid.capitalize(), "kind": "task",
            "fields": [{"name": f, "type": "text"} for f in fields or ("note",)], **more}


def job_type(**over) -> dict:
    return {"id": "Job", "key": "JOB", "label": "Yard job", "plural": "Yard jobs", "scheme": "yardwork", "strict": True,
            "part_of": "holder", "title": "{what}", "workflow": {"id": "yard-job", "when": "record.stage == 'asked'"},
            "field": FIELDS, "lifecycle": {"field": "stage", "initial": "asked",
                                           "abandoned": {"asked": "dropped", "checking": "dropped", "working": "dropped"}}, **over}


def job_flow(gates=None, on="pass", **over) -> dict:
    """Asked, checked (signed), worked on, done: ``gates`` on the edge ``on``."""
    edges = [{"id": "ask", "from": "asked", "to": "checking"},
             {"id": "pass", "label": "Pass", "from": "checking", "to": "working"},
             {"id": "back", "label": "Send back", "from": "checking", "to": "asked"},
             {"id": "finish", "label": "Finish", "from": "working", "to": "done"},
             {"id": "drop", "label": "Drop", "from": "working", "to": "dropped"}]
    for e in edges:
        if gates is not None and e["id"] == on:
            e["gates"] = gates
    return {"id": "yard-job", "title": "Yard job", "record": "Job", "start": {"to": "asked"},
            "state": [{"id": "asked", "label": "Asked", "work": [a_task("ask-for")]},
                      {"id": "checking", "label": "Checking", "work": [
                          {"id": "check", "title": "Check it", "kind": "gate", "signer": "person", "meaning": "I checked this job"}]},
                      {"id": "working", "label": "Being worked on", "work": [a_task("work")]},
                      {"id": "done", "label": "Done", "tone": "done", "terminal": True},
                      {"id": "dropped", "label": "Dropped", "tone": "ended", "terminal": True}],
            "edge": edges, **over}


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1))


def as_written(key, path) -> str:
    """The name a prepared yard is kept under: ``key`` with what the yard says, so a test that changes it never meets the one
    an earlier run left (``conftest``'s fingerprint reads the code that installs it, not these files)."""
    said = hashlib.sha256()
    for f in sorted(p for p in path.rglob("*") if p.is_file()):
        said.update(str(f.relative_to(path)).encode() + b"\0" + f.read_bytes())
    return f"{key}-{said.hexdigest()[:8]}"


def a_yard(tmp_path, monkeypatch, flow=None, *, job=None, files=None, edit=None, members=(), key=None):
    """The yard, installed: ``flow`` in place of its workflow, ``files`` (path -> what it says) beside its own, ``edit`` on
    its pack.json. Everybody of the yard may take every way out: a gate is what keeps anyone back. ``key``: the tests that say
    the same one share what was installed, each over a copy of its own (``conftest.snapshot_hub``)."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "no-modules")
    path = tmp_path / "yard"
    install = lambda h: h.install(str(path)) and None  # noqa: E731
    if path.exists():
        return snapshot_hub(as_written(key, path), str(path), install)
    shutil.copytree(NEUTRAL, path)
    shutil.rmtree(path / "views")
    doc = json.loads((path / "pack.json").read_text())
    doc.pop("portal")
    doc["access"]["workflows"]["yard-job"].pop("exits")
    doc["members"] += list(members)
    if edit:
        edit(doc)
    write(path / "pack.json", doc)
    write(path / "types" / "Job.json", job or job_type())
    write(path / "workflows" / "yard-job.json", flow or job_flow())
    for name, said in (files or {}).items():
        if isinstance(said, str):
            (path / name).parent.mkdir(parents=True, exist_ok=True)
            (path / name).write_text(said)
        else:
            write(path / name, said)
    if key:
        return snapshot_hub(as_written(key, path), str(path), install)
    hub = Hub(None, pack=str(path))
    hub.install(str(path))
    return hub
