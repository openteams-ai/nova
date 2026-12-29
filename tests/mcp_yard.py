"""The boatyard the MCP tools are tested on (#510, phase 4): the neutral organization with chores kept in crews (a crew lists
its people, and may be private), disputes only the harbour master reads, and two people called Sarah."""
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from conftest import snapshot_hub
from nova import acting, mcp

NEUTRAL = Path(__file__).parent / "packs" / "neutral"
ORG = "organization"
CLIENT = "desk-model"
WHAT = {"name": "what", "label": "What", "type": "string", "required": True}


def _type(tid, scheme, fields, **more):
    return {"id": tid, "label": tid, "plural": f"{tid}s", "scheme": scheme, "title": "{what}", "key": tid[:4].upper(),
            "field": [WHAT, *fields], **more}


TYPES = [
    _type("Dispute", "disputes", []),
    _type("Crew", "yardwork", [{"name": "people", "type": "member", "list": True}, {"name": "private", "type": "boolean"}],
          members={"field": "people", "override": ["harbour-master"], "restricted": "private"}),
    _type("Chore", "yardwork", [
        {"name": "crew", "label": "Crew", "type": "reference", "target": ["Crew"], "required": True},
        {"name": "doer", "label": "Doer", "type": "member"},
        {"name": "steps", "label": "Steps", "type": "table", "column": [
            {"name": "step", "label": "Step", "type": "string"}, {"name": "who", "label": "Who", "type": "member"},
            {"name": "boat", "label": "Boat", "type": "reference", "target": ["Vessel"]}]}], access={"scope": "crew"}),
    _type("Errand", "yardwork", [
        {"name": "doer", "label": "Doer", "type": "member"},
        {"name": "helpers", "label": "Helpers", "type": "member", "list": True},
        {"name": "mender", "label": "Mender", "type": "member", "roles": ["shipwright"]},
        {"name": "boat", "label": "Boat", "type": "reference", "target": ["Vessel"]},
        {"name": "about", "label": "About", "type": "reference", "target": ["Dispute", "Errand"]}]),
]
WORKFLOWS = [
    {"id": "fetch", "title": "Fetch", "record": "Errand", "summary": "Fetch something.",
     "input": [{"name": "driver", "type": "member"}, {"name": "after", "type": "reference", "target": "Errand"}],
     "start": {"to": "open"},
     "state": [{"id": "open", "label": "Open", "tone": "active", "work": [
         {"id": "plan", "title": "Plan it", "kind": "task", "fields": [{"name": "next_driver", "type": "member"}]}]},
               {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
     "edge": [{"id": "fetched", "from": "open", "to": "done"}]}]
PEOPLE = [{"id": "sarah", "name": "Sarah Martin", "groups": ["shipwright"]},
          {"id": "s-chen", "name": "Sarah Chen", "groups": ["dock-office"]},
          {"id": "e-roy", "name": "Émilie Roy", "groups": ["shipwright"]},
          {"id": "olive", "name": "Olive Ash", "groups": ["shipwright", "harbour-master"]}]


def overlay(name: str, *, types=(), workflows=(), files=None, change=None) -> str:
    """The folder of the yard's overlay, with more ``types``, ``workflows`` and ``files``; ``change(pack)`` edits its pack."""
    pack = json.loads((NEUTRAL / "pack.json").read_text())
    types, workflows = [*TYPES, *types], [*WORKFLOWS, *workflows]
    pack["groups"].append({"id": "harbour-master", "name": "Harbour master", "people_only": True, "description": "Settles disputes."})
    pack["schemes"].append({"id": "disputes", "name": "Disputes", "record_types": ["Dispute"]})
    pack["schemes"][1]["record_types"] += [t["id"] for t in types if t["scheme"] == "yardwork"]
    pack["access"]["schemes"]["disputes"] = {a: ["harbour-master"] for a in ("view", "create", "edit", "delete", "move")}
    for w in workflows:
        pack["access"]["workflows"][w["id"]] = {"start": ["shipwright"], "exits": {e["id"]: ["shipwright"] for e in w["edge"]}}
    pack["members"] += PEOPLE
    if change:
        change(pack)
    out = {"pack.json": pack, **{f"types/{t['id']}.json": t for t in types},
           **{f"workflows/{w['id']}.json": w for w in workflows}, **(files or {})}
    text = json.dumps(out, sort_keys=True) + "".join(p.read_text() for p in sorted(NEUTRAL.rglob("*.json")))
    d = Path(tempfile.gettempdir()) / "nova-test-overlays" / f"{name}-{hashlib.sha256(text.encode()).hexdigest()[:16]}"
    if not d.exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix="stage-", dir=d.parent))
        shutil.rmtree(stage)
        shutil.copytree(NEUTRAL, stage)
        for path, body in out.items():
            (stage / path).parent.mkdir(exist_ok=True)
            (stage / path).write_text(json.dumps(body))
        try:
            os.rename(stage, d)
        except OSError:  # another process wrote the same bytes first
            shutil.rmtree(stage, ignore_errors=True)
    return str(d)


def yard(name: str, pack: str, build):
    """A hub of that overlay with what ``build(hub)`` makes in it, and what it returned."""
    def made(hub):
        hub.install(pack)
        return build(hub)
    return snapshot_hub(name, pack, made, result=True)


def call(hub, mid, tool, args=None, *, sid=ORG, model=False):
    """One tool, called with ``mid``'s own token or (``model``) by a model acting for them: the whole result."""
    if not model:
        return mcp.call_tool(hub, sid, hub.member(mid), tool, args or {})
    with acting.acting_for(hub, hub.member(mid), CLIENT) as me:
        return mcp.call_tool(hub, sid, me, tool, args or {})


def ok(res):
    assert not res["isError"], res["content"][0]["text"]
    return res["structuredContent"]


def refused(res, *kinds):
    """The words of a refusal of one of these ``kinds``."""
    assert res["isError"], res
    assert res["structuredContent"]["error"] in kinds, res["structuredContent"]
    return res["content"][0]["text"]


def last_seq(hub):
    return hub.track.list(limit=1)[0]["seq"]


def events(hub, after):
    return [e for e in hub.track.list(limit=300) if e["seq"] > after]
