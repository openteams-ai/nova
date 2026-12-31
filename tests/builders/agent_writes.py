"""The world of tests/test_agent_unread.py and tests/test_action_as_workflow.py: batches, sheets that belong to a batch and are released when
ready, an agent who drafts a sheet, and an action of the organization's own that keeps what was written."""
import json

from conftest import M, set_access

AGENT = "service-admin-agent"
SKILL = "workshop-reorder-prep"
OUTSIDE = {"agents": [AGENT], "mcp": []}

BATCH = {"id": "Batch", "scheme": "workshop-service", "label": "Batch", "plural": "Batches",
         "field": [{"name": "title", "type": "string"}, {"name": "note", "type": "string"}]}
SHEET = {"id": "Sheet", "scheme": "workshop-service", "label": "Sheet", "owner": "Batch",
         "field": [{"name": "title", "type": "string"}, {"name": "summary", "type": "text"}, {"name": "extract", "type": "attachment", "by": "workflow"}, {"name": "status", "type": "choice", "choices": ["draft", "released", "held", "filed"]}],
         "lifecycle": {"field": "status", "initial": "draft", "states": ["draft", "released", "held", "filed"], "in_use": "released",
                       "locked": ["held"], "terminal": ["filed"],
                       "transition": [{"from": ["draft"], "to": to} for to in ("released", "held", "filed")] + [{"from": ["released"], "to": "draft"}, {"from": ["held"], "to": "draft"}]}}

KEEP = "def run(input):\n    return {'set': {'summary': input['params']['body']}}\n"


def keep(**over):
    doc = {"id": "keep", "title": "Keep the draft", "record": "Sheet", "params": [{"name": "body", "type": "string"}],
           "writes": {"set": ["summary"]}, "code": KEEP}
    return json.dumps({**doc, **over})


def build(hub) -> dict:
    """The types, one batch each sheet belongs to and another, and the records: their references by a name."""
    for t in (BATCH, SHEET):
        hub.approve(M(hub, "amara"), "type", t["id"], hub.propose("type", M(hub, "rana"), json.dumps(t), t["id"])["version"])
    refs = {}
    for name, note in (("mine", "Paint and brooms"), ("other", "Sand")):
        refs[name] = f"Batch/{hub.create_record(M(hub, 'amara'), 'Batch', {'title': name, 'note': note})['id']}"
    refs["sheet"] = sheet(hub, refs)
    seat(hub)
    return refs


def sheet(hub, refs) -> str:
    return f"Sheet/{hub.create_record(M(hub, 'amara'), 'Sheet', {'title': 'Sheet', 'owned_by': {'reference': refs['mine']}})['id']}"


def drafting(step, wid="drafting", check=None, done=None, web=False) -> str:
    """An agent writes (on the web, when ``web``: its answer is then a draft of outside words), the edge runs ``step``, a person checks."""
    check = {"context": ["write"], **(check or {})}
    return json.dumps({"id": wid, "title": "Drafting", "record": "Sheet", "trigger": {}, "start": {"to": "writing"}, "state": [
        {"id": "writing", "label": "Writing", "work": [{"id": "write", "title": "Write", "kind": "task", "skill": SKILL, "risk": "low", **({"internet": ["search"]} if web else {}),
                                                    "fields": [{"name": "body", "label": "Body", "type": "text", "required": True}]}]},
        {"id": "check", "label": "Check", "work": [{"id": "check", "title": "Check", "kind": "task", "persons_only": True,
                                                    "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}], **check}]},
        {"id": "done", "label": "Done", "terminal": True, **(done or {})}],
        "edge": [{"id": "to-check", "from": "writing", "to": "check", "do": [{"id": "keep", "title": "Keep it", **step}]},
                 {"id": "finish", "from": "check", "to": (done or {}).get("id", "done")}]})


def step(**over) -> dict:
    return {"action": "own.keep", "params": {"body": "{{write.body}}"}, **over}


def in_force(hub, source) -> str:
    wid = json.loads(source)["id"]
    hub.approve_workflow(M(hub, "rana"), wid, hub.propose_workflow(M(hub, "jo"), source, "x")["version"])
    return wid


def seat(hub, wid="drafting", second=False) -> None:
    """A first version of the workflow in force and who takes its exits: the agent the first (and, when ``second``, the last too), people
    the rest. Who takes a step is what decides whether an agent may, so it is said before a version about an agent is proposed."""
    in_force(hub, drafting({"action": "record.comment", "params": {"body": "x", "by": "amara"}}, wid))
    people, agent = M(hub, "amara")["roles"], M(hub, AGENT)["roles"]
    set_access(hub, wid, start=people, exits={"to-check": agent, "finish": people + agent if second else people})


def item(hub, run, step_id):
    return next(i for i in hub.db.items.find({"run_id": run["id"], "step_id": step_id}) if i["status"] in ("open", "claimed", "held"))


def drafted(hub, wid, ref, body="Order the brooms"):
    """A run on ``ref``, the agent's answer taken: ``(the run as it is then, the step that keeps it)``."""
    run = hub.engine.start(M(hub, "rana"), wid, record=ref)
    hub.engine.complete(M(hub, AGENT), item(hub, run, "write")["_id"], {"body": body})
    run = hub.engine.run(run["id"])
    return run, run["steps"]["keep"]


def rec(hub, ref):
    return hub.records.read(*ref.split("/", 1))
