"""A space lists a record that is kept in another, over MCP (#510): "show WEB-12 in Marketing too", and "take it out again". It is
"Add to space" on the record's page (``nova/space_lists.py``): the same spaces, the same refusals in the same words, and nothing of the
record changes, nor who may open it.

A person's tools, and a model's acting for one, never an agent's."""

from __future__ import annotations

from .hub import NotFound

KINDS = ("add_to_space", "take_out_of_space")


def tools(obj, write: dict, record: dict) -> list[dict]:
    space = {**record, "description": "the space: its name or Type/id"}
    return [
        {"name": "add_to_space", "title": "Add a record to another space",
         "description": "List a record in another space too. It stays kept where it is, with its key and its workflow, and nobody can open it who "
                        "could not before. Called again, it changes the section or the date there.",
         "inputSchema": obj({"record": record, "space": space,
                             "section": {"type": "string", "description": "a section of that space to list it under: its name"},
                             "needed_by": {"type": "string", "format": "date", "description": "the day that space needs it by"}}, ["record", "space"]),
         "annotations": {**write, "idempotentHint": True, "title": "Add a record to another space"}, "_call": ("add_to_space", None)},
        {"name": "take_out_of_space", "title": "Take a record out of a space",
         "description": "A space no longer lists a record that is kept in another. The record stays where it is kept. To move it, use move_to_place.",
         "inputSchema": obj({"record": record, "space": space}, ["record", "space"]),
         "annotations": {**write, "idempotentHint": True, "title": "Take a record out of a space"}, "_call": ("take_out_of_space", None)}]


def settled(names, a: dict) -> dict:
    """The arguments with the record, the space and its section settled. A section is one of that space's own, by its name."""
    hub = names.hub
    a = {**a, "record": names.record("record", a["record"], ["*"]), "space": names.record("space", a["space"], hub.space_types())}
    if names.problems:
        return a
    for ref in (a["record"], a["space"]):
        if names.before(ref) is None:
            raise NotFound(f"there is no {ref}")
    if said := str(a.get("section") or "").strip():
        a["section"] = _section(names, a["space"], said)
    return a


def _section(names, space: str, said: str) -> str:
    if said.startswith("$"):   # one an earlier change of the same call made: whether it is that space's is asked as it is listed
        return names.record("section", said, ["*"])
    hub = names.hub
    there = {f"{r['resourceType']}/{r['id']}": hub.title(r) for r in hub.sections_of(space)}
    there = {ref: title for ref, title in there.items() if names.before(ref) is not None}
    found = [ref for ref, title in there.items() if said in (ref, ref.partition("/")[2]) or said.casefold() == title.casefold()]
    if len(found) == 1:
        return found[0]
    if found:
        return names.ask("section", said, [{"ref": r, "title": there[r]} for r in found], found)
    return names.refuse("section", said, "is no section of that space" + (f": it has {', '.join(there.values())}" if there else ", which has none"))


def change(hub, member: dict, what: str, a: dict) -> dict:
    ref, space = a["record"], a["space"]
    if what == "add_to_space":
        hub.add_to_space(member, ref, space, section=a.get("section") or None, needed_by=a.get("needed_by") or None)
    else:
        hub.take_out_of_space(member, ref, space)
    rows, _ = hub.spaces_listing(member, ref)
    said, at = hub.key_of(ref) or ref, hub.title(hub.face_of(member, hub.records.read(*space.split("/", 1))))
    return {"also_in": [{"space": f"{r['space']['resourceType']}/{r['space']['id']}", "title": hub.title(r["space"]),
                         **{k: r[k] for k in ("section", "needed_by") if r[k]}} for r in rows],
            "link": f"/records/{ref}", "_text": f"{at} lists {said} too" if what == "add_to_space" else f"{at} no longer lists {said}"}
