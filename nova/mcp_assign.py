"""Giving a record to someone over MCP (#510): "give ENG-12 to Sarah", whatever the record's type. It is the record page's own
Change beside its assignee (``Hub.assign``): the same people to choose among, the same refusals, work under way goes with the
record, and whoever is given it is told.

A person's tool, and a model's acting for one, never an agent's. It approves nothing and gives no right."""

from __future__ import annotations

from .hub import NotFound


def tool(obj, write: dict, record: dict, person: dict) -> dict:
    return {"name": "assign_record", "title": "Give a record to someone",
            "description": "Say who has a record from now on, of any type: a task, a document, a space. Work under way on it goes with it, and "
                           "they are told: a move of it that is yours to make comes before, in the same call. Only someone who can open the record can have it.",
            "inputSchema": obj({"record": record, "to": {**person, "description": f"who has it: {person['description']}"}}, ["record", "to"]),
            "annotations": {**write, "idempotentHint": True, "title": "Give a record to someone"}, "_call": ("assign", None)}


def settled(names, a: dict) -> dict:
    """The arguments with the record and the person settled: a person among those the page offers for the record. Nobody is named to
    one who may not say who has it; the call itself tells them why."""
    hub, a = names.hub, {**a, "record": names.record("record", a["record"], ["*"])}
    if names.problems:
        return a
    ref, rec = a["record"], names.before(a["record"])
    if rec is None:
        raise NotFound(f"there is no {ref}")
    rt = hub.type_for(hub.record_type(ref.split("/", 1)[0]), rec)
    if hub.assign_refusal(names.member, rt, rec) is None:
        a["to"] = names.one_of("to", a["to"], hub.assignable_people(ref))
    return a


def give(hub, member: dict, a: dict, seq: int, batch=None) -> dict:
    ref, was = a["record"], hub.records.read(*a["record"].split("/", 1))
    rec = hub.assign(member, ref, a["to"], cause=seq)
    if batch is not None:  # a type whose own field says who has it is edited: a later change of the call still goes by the version read
        batch.moved_on(ref, was["meta"].get("versionId"), rec["meta"].get("versionId"))
    has = hub.assignee_of(rec)
    name = hub.member(has)["name"]
    return {"assignee": {"id": f"member:{has}", "name": name}, "link": f"/records/{ref}",
            "_text": f"{(rec.get('meta') or {}).get('key') or ref} " + (f"was with {name} already" if hub.assignee_of(was) == has else f"is with {name} now")}
