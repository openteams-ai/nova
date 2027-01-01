"""One search, read, delete and move for a person's chat, whatever the type (#790): ``search_records``, ``read_record``,
``delete_record`` and ``move_record``. The list goes to the chat's model with every message, and four tools for each type are a
third of it.

The tools of each type are still made for the member, as before, and only left out of the list (``_unlisted``), so they are
answered when called by name. A general tool finds the type (:func:`resolve`) and then the very tool of that type is run, with
its own check of the arguments and its own call: who may do what is decided there and nowhere else. An agent and a service
have the tools of each type, unchanged.

A general tool says nothing of a record its caller may not be told of, nor of a type they have no tool for: both are answered
as a record that is not there."""

from __future__ import annotations

from . import fields as fieldmod
from . import mcp_address, mcp_moves, mcp_names, naming, schema
from .hub import Denied, Invalid, NotFound

NAMES = {"search": "search_records", "read": "read_record", "delete": "delete_record", "move": "move_record"}
DOING = {"delete": "deleting", "move": "moving"}


def over(hub, ts: list[dict], obj) -> list[dict]:
    """``ts``, the tools of a person, with those of each type left out of the list and the general ones beside them. Where there
    are several servers (``all``), each tool says which it is of, and the general ones are one for all of them."""
    from .mcp import CHANGE, MAX_LIMIT, READ, VERSION_PROP, WRITE
    by = {what: [t for t in ts if t["_call"][0] == what] for what in NAMES}
    if not by["search"]:
        return ts
    version = {**VERSION_PROP, "description": VERSION_PROP["description"].replace("read_*", NAMES["read"])}

    def told(t: dict) -> dict:
        schema_ = t.get("inputSchema") or {}
        if (schema_.get("properties") or {}).get("version") == VERSION_PROP:
            t = {**t, "inputSchema": {**schema_, "properties": {**schema_["properties"], "version": version}}}
        return {**t, "_unlisted": True} if t["_call"][0] in NAMES else t
    out = [told(t) for t in ts]
    kinds = sorted((hub.record_type(t["_call"][1]) for t in by["search"]), key=lambda rt: rt.label.casefold())
    types = ", ".join(rt.label if rt.label == rt.id else f"{rt.label} ({rt.id})" for rt in kinds)
    record = {**mcp_names.RECORD, "description": "the record: its key (ENG-12), its name or Type/id"}
    made = {
        "search": ("Search records", "Find records of one type. Gives each one's ref (Type/id), title and state.",
                   obj({"type": {"type": "string", "maxLength": 100, "description": f"the type of record, one of: {types}"},
                        "text": {"type": "string", "description": "words in the record"},
                        "state": {"type": "string", "description": "only those in this state (a wrong one is answered with the states there are)"},
                        "about": {**mcp_names.RECORD, "description": "only those about this record (their subject): its key, its name or Type/id"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT, "default": 25}}, ["type"]), READ),
        "read": ("Read a record", "Read one record, whole (the read is recorded, as on its page), with the moves on from where "
                                  "it stands and what each asks.",
                 obj({"id": record}, ["id"]), READ),
        "delete": ("Delete a record", "Delete a record, saying why. It is put aside, never erased: it leaves every list, search and "
                                      "tree, keeps its history, and an administrator can restore it. Refused, in words, for one that "
                                      "is released or signed, one that still holds records, and one with work open on it.",
                   obj({"id": record, "version": version,
                        "reason": {"type": "string", "maxLength": hub.DELETE_WHY_MAX, "description": "why it is deleted (kept with the record)"}},
                       ["id", "version", "reason"]), CHANGE),
        "move": ("Move a record", f"Move a record along its lifecycle. {NAMES['read']} gives the moves from where it stands and "
                                  "what each asks. When something is needed first, nothing is changed and the answer lists it under "
                                  "missing. Approving and signing are a person's, on the record's page.",
                 obj({"id": record, "version": version,
                      "fields": {"type": "object", "description": "the record's own fields the move asks, by name"},
                      "to": {"type": "string", "maxLength": 200, "description": "the state to move it to, or the move's own name where two lead there"},
                      **mcp_moves.WORK,
                      "comment": {"type": "string", "description": "why (kept when the move asks for one)"}},
                     ["id", "version", "to"]),
                 CHANGE if any(t["annotations"]["destructiveHint"] for t in by["move"]) else WRITE),
    }
    for what, (title, words, arguments, notes) in made.items():
        if by[what]:
            out.append({"name": NAMES[what], "title": title, "description": words, "inputSchema": arguments,
                        "annotations": {**notes, "title": title}, "_call": ("general", what)})
    return out


def resolve(hub, member: dict, tool: dict, args: dict, ts: list[dict], batch=None) -> tuple[dict, dict]:
    """The tool of one type that the general ``tool`` means with ``args``, among ``ts`` (the member's), and the arguments it is
    given. Only what the general tool alone takes is checked here: the rest is checked by the tool of the type."""
    from .mcp import Refused, check_args
    what = tool["_call"][1]
    problems = check_args({**tool["inputSchema"], "required": ["type" if what == "search" else "id"]}, args)
    if problems:
        raise Invalid("the arguments have problems", problems)
    own = {t["_call"][1]: t for t in ts if t["_call"][0] == what}
    given = {k: v for k, v in args.items() if v is not None}
    if what == "search":
        return own[_type(hub, str(given.pop("type")), own)], given
    readable = {t["_call"][1] for t in ts if t["_call"][0] == "read"}
    ref = _record(hub, member, str(given["id"]), readable, batch)
    tid = ref.partition("/")[0]
    if tid not in own:   # (the words go by the type alone, which they read: nothing of the record)
        raise Refused(f"{DOING[what]} {schema.a_an(schema.mid_sentence(hub.record_type(tid).label))} is not one of the things {member['name']} may do here"
                      + (": what a person decides is on the record's page" if what == "move" else ""))
    if not (batch is not None and mcp_names.MADE.fullmatch(str(given["id"]).strip())):
        given["id"] = ref
    if what == "move":
        fields = given.pop("fields", None) or {}
        if both := [k for k in fields if k in mcp_moves.ARGUMENTS]:
            raise Invalid("the arguments have problems", [f"fields.{k}: give {k} beside fields, not in it" for k in both])
        given = {**given, **fields}
    return own[tid], given


def _type(hub, said: str, own: dict) -> str:
    """The type meant: its id or its name, among those the member searches."""
    folded = naming.fold(said).strip()
    now = hub.renamed_type(said.strip())
    fits = [t for t in own if t == now] or [t for t in own if folded in {naming.fold(x) for x in
            (t, hub.record_type(t).label, hub.record_type(t).plural)}]
    if len(fits) == 1:
        return fits[0]
    there = ", ".join(sorted(fits or own))
    raise Invalid("the arguments have problems", [f"type: {said[:80]!r} " + (f"may mean {there}: give one of these" if fits else
                                                  f"is no type you may search here: it is one of {there}")])


def _record(hub, member: dict, said: str, readable: set[str], batch) -> str:
    """The ``Type/id`` of the record meant, of a type in ``readable`` (those the member has a tool to read)."""
    said = mcp_address.record_of(said.strip())
    none = NotFound(f"there is no record {said[:80]!r} you may read: search for it, or give its key")

    def of_ours(ref: str) -> str:
        if ref.partition("/")[0] not in readable:
            raise none
        return ref
    with hub.reading_as(member):
        if batch is not None and (m := mcp_names.MADE.fullmatch(said)):
            return of_ours(batch.named(int(m.group(1))))
        if schema.REF_TEXT.fullmatch(said):
            tid = said.partition("/")[0]
            if hub.record_type(tid) is None and tid not in readable:
                raise none
            real = hub.resolve_ref(said)   # named by a type above its own: the record's own type is the one
            if real and real.partition("/")[0] != tid and naming.may_be_told(hub, member, real):
                return of_ours(real)
            return of_ours(hub.own_ref(said))   # (what is or is not there is answered by the type's own tool)
        if mcp_names.IDENT.fullmatch(said):  # its own id, as an answer before gave it
            hits = [f"{t}/{said}" for t in sorted(readable) if naming.told(hub, member, f"{t}/{said}")]
            if len(hits) == 1:
                return hits[0]
        found, more = naming.records_called(hub, member, said, sorted(readable))
        names = mcp_names.Names(hub, member)
        if more:
            names.refuse("id", said, "is in the words of too many records to tell which is meant: give its key")
        elif len(found) == 1:
            return f"{found[0]['resourceType']}/{found[0]['id']}"
        elif found:
            hub.db.surviving(lambda: hub.note_list(member, found, how="mcp", what="records", text=said))  # told, though the call is undone
            rows = [names.shown(r) for r in found]
            names.ask("id", said, rows, [f"{r['title']} ({r.get('key') or r['ref']})" for r in rows])
        names.done()
    raise none


# ---------------------------------------------------------------------------------- the ways on, as a read gives them
def moves(hub, member: dict, ref: str, ts: list[dict]) -> list[dict]:
    """The ways on from where the record ``ref`` stands, as its page has them for the member: each with the state it leads to,
    the fields it asks, and whether it is a person's on the page, refused now, or cannot be taken back. Where the member has no
    tool to move a record of the type, only what is a person's on the page."""
    from .mcp import puts_in_force
    tid, _, rid = ref.partition("/")
    hub.require_reach(member, ref)
    raw = hub.records.read(tid, rid)   # only where it stands is read of it here: its state, its workflow, whether it is deleted
    rt = hub.type_for(hub.record_type(tid), raw)
    if not rt.lifecycle or hub.is_gone(raw, rt):
        return []
    mine = next((t for t in ts if t["_call"] == ("move", tid)), None)
    offered = set(mine["inputSchema"]["properties"]) if mine else set()
    opened = hub.open_step(rt, ref) or False
    cur = rt.state_of(raw)
    at_gate = bool(opened) and opened[2].kind == "gate" and opened[2].at_state == cur
    ways = mcp_moves.ways(hub, member, rt, ref, raw, opened, cur)
    if at_gate:   # a decision is a person's: the work of it is not given to a chat, the way on is still there to be told
        seen = {(w["t"]["to"], w["t"]["label"]) for w in ways}
        ways += [{"t": t, "why": None, "step": None} for t in rt.lifecycle["transition"]
                 if t["by"] == "workflow" and t.get("edge") and not t.get("abandon") and not t.get("entry")
                 and schema.leaves(rt.lifecycle, t, cur) and t["to"] != cur and (t["to"], t["label"]) not in seen]
    out = []
    for w in ways:
        t = w["t"]
        one = {"label": t["label"], "to": t["to"], "state": rt.state_label(t["to"])}
        if t.get("sign") or puts_in_force(rt, t) or at_gate and t["by"] == "workflow":
            one["on_the_page"] = True   # a person makes it there, never a chat
        elif mine is None:
            continue
        elif w["why"]:
            one["refused"] = w["why"]
        else:
            if asked := [f for f in _asks(hub, member, rt, ref, w) if f["argument"] == "answer" or f["field"] in offered]:
                one["asks"] = asked
            if mcp_moves.for_good(rt, t):
                one["cannot_be_taken_back"] = True
        out.append(one)
    return out


def _asks(hub, member: dict, rt, ref: str, way: dict) -> list[dict]:
    """What the way asks: the record's own fields (``fields``) and what its open task asks (``answer``), each said to be
    required or not."""
    t = way["t"]
    if way["step"] is None:
        kept = hub.move_kept(member, rt, ref, t)
        own = [(f, f.get("required") is True or f["name"] in t["requires"]) for f in (rt.field(n) for n in t["asks"] if not kept(n))]
        task = hub.move_answers(member, ref, t["to"])
    else:
        step, run, item, eng = way["step"], way["run"], way["item"], hub.engine
        outcome = t["edge"] if step.outcomes else ""
        own = [(f, f.get("required") is True)
               for tab in (eng.screen_view(member, run, step, outcome) or {"tabs": []})["tabs"] for f in tab["fields"]]
        task = [f for f in eng.fields_for(step, run, member, item) if f["name"] != "outcome" and fieldmod.asked(f, outcome)]

    def row(f, argument, required):
        got = mcp_moves.field_row(f, argument)
        return {**{k: v for k, v in got.items() if k != "needs"}, "required": bool(required)}
    return [row(f, "fields", required) for f, required in own] \
        + [row(f, "answer", f.get("required") and fieldmod.blank(f.get("default"))) for f in task]
