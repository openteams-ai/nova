"""Document control's test data: the organization's policy owners are in the groups its access lists give the module's
workflows, and there is one released procedure in its third revision, the two before it kept. Written for tests, over a hub
whose document control is installed; the data is invented."""

from nova import office_write
from nova.store import utcnow


def _work_groups(hub, module) -> list[str]:
    """The groups the organization's access lists give the module's workflows (who starts each, who takes each exit), in the
    order they are listed: the groups the people a test plays are given. The module itself names none."""
    found: list[str] = []
    lists = (getattr(hub.pack, "access", None) or {}).get("workflows") or {}
    for wid in sorted(set(module.workflow_sources) & set(lists)):
        for groups in [lists[wid].get("start") or [], *(lists[wid].get("exits") or {}).values()]:
            found += [g for g in groups if g not in found and g != "everyone"]
    return found


def build(hub) -> None:
    """The organization's policy owners are in the groups its access lists give the module's workflows, and there is one released procedure, in its third revision, the two before it kept."""
    from nova.hub import member_ref

    owners = [m for m in hub.members("person") if hub.is_policy_owner(m)]
    if not owners:
        return
    mine = next((m for m in hub.pack.modules if m.id == "dms"), None)
    groups = [g for g in (_work_groups(hub, mine) if mine else []) if hub.db.roles.get(g)]
    hub.authz.write([(f"group:{r}", "member", member_ref(m["id"])) for m in owners for r in groups])
    installer = {"id": "module:dms", "kind": "automation", "name": "Document control test data", "status": "active"}
    manual = hub.create_record(installer, "DocumentSpace", {
        "name": "Quality manual", "description": "The procedures and forms everyone here works under."})
    procedures = hub.create_record(installer, "DocumentFolder", {
        "title": "Procedures", "owned_by": {"reference": f"DocumentSpace/{manual['id']}"}})
    _procedure(hub, installer, procedures["id"], owners[0]["id"])


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# the procedure as each of its revisions was released: (on, what changed, what it says)
_REVISIONS = [
    ("2025-09-01", "", ["Call the patient the same day."]),
    ("2026-03-02", "Says who decides when the physician is away",
     ["Call the patient the same day.", "If the physician is away, the covering physician decides."]),
    ("2026-09-01", "The call is written in the patient's record",
     ["Call the patient the same day. If the physician is away, the covering physician decides.",
      "Write the time of the call, and who took it, in the patient's record."]),
]


def _procedure(hub, installer: dict, folder: str, keeper: str) -> None:
    """The released procedure with its history: released, then revised and released again, each revision with
    its own Word file, so there is something to look back at."""
    title, ref = "Handling a critical lab result", ""
    for number, (on, changed, says) in enumerate(_REVISIONS, start=1):
        data = office_write.docx(title, [("h1", title), *(("p", line) for line in says)])
        file = hub.add_file(installer, "Document", data, f"SOP-014 revision {number}.docx", DOCX)
        released = {"revision": number, "status": "released", "effective": on, "change_summary": changed,
                    "file": file, "body": "\n\n".join(says)}
        if not ref:
            made = hub.create_record(installer, "Document", {
                "title": title, "number": "SOP-014", "owned_by": {"reference": f"DocumentFolder/{folder}"},
                "keeper": keeper, **released})
            ref = f"Document/{made['id']}"
            continue
        # out of use first (a revision is what one release held). The history is written, not walked: the run on the
        # procedure is closed before each move, so nobody is left a task, and its workflow takes it up where it lands.
        for move in ({"status": "draft", "revision": number, "revision_reason": changed}, released):
            for run in hub.db.runs.find({"record": ref, "status": "running"}, fields=["id"]):
                hub.engine.stop(installer, run["id"], "the history of this procedure is written", None)
            hub.update_record(installer, ref, {**hub.records.read(*ref.split("/", 1)), **move})
    hub.db.items.update({"kind": "notice", "output.follows": ref, "status": "open"},   # nothing here is news to its keeper
                        {"$set": {"status": "cancelled", "updated_at": utcnow()}}, many=True)
