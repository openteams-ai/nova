"""Definitions an organization has as files, proposed together and approved as one (#770): what the page "Bring in files" does with
the texts it has read (``nova/web/files_in_pages.py``).

**Nothing is decided here that a kind's own page does not decide.** Each file is asked what its own page asks (who may propose it, its
checks), the definitions are checked and proposed as one change (``Hub.check_together``, ``Hub.propose_together``), and specifications,
which are records, are written and sent by the record's own moves. What is never brought in (who may do what, people, groups and the
rest) has no reading here at all.

**The specifications of a change** are written as they are proposed, each naming the types, workflows and screens that come with them,
which are as if in force for that write alone. They wait with the change and are approved with it, in its transaction
(``Hub.approve_together``), or sent back with it."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import approved, config_ops, ids, remarks, schema, setup_flow, specification_set, specifications, state_moves
from .hub import Denied, HubError, Invalid

MOST = 100                   # the definitions of one change
MAX_TOTAL = 8 * 1024 * 1024  # all the files of one together, which the page carries from one step to the next
KEPT = "files_in:"           # the setting that keeps the specifications of a change: who sent them, and what each said
NOTE = "Brought in from files"

# the kinds of definition taken, and "fields" (added to a record type there is), which comes to be a change of that type
DEFINITIONS = ("type", "screen", "settings", "skill", "action", "workflow")
FIELDS = "fields"
SPECS = (specifications.RECORDS, specifications.WORKFLOWS, specifications.SCREENS, specifications.SPACE)   # never a permission one

READY, SAME, REFUSED, ALONE, WAITS, ELSEWHERE = "ready", "same", "refused", "alone", "waits", "elsewhere"


@dataclass
class Item:
    """One definition read from one file (an action: from its two)."""
    files: list[str]
    kind: str = ""
    did: str = ""
    source: str = ""
    state: str = ""                    # READY, SAME, REFUSED, ALONE, WAITS or ELSEWHERE; "" until it is looked at
    version: int | None = None         # the version in force that it changes
    said: list[str] = field(default_factory=list)
    href: str = ""                     # ELSEWHERE: the page it is made on
    text: str = ""                     # what is proposed: ``source``, but for fields the whole type

    def refuse(self, *why: str) -> None:
        self.state = REFUSED
        self.said += [w for w in why if w not in self.said]


def is_spec(kind: str) -> bool:
    return kind in SPECS


def _problems(exc: Exception) -> list[str]:
    return [str(p) for p in getattr(exc, "problems", None) or [exc]]


# ---------------------------------------------------------------------------------------------- each file by itself
def _fields_of(hub, item: Item) -> None:
    """A file of fields for a record type there is: the type's text in force with each added, as the chat adds one."""
    row = hub._active_row("type", item.did)
    if row is None:
        return item.refuse(f"there is no record type {item.did} in force to add fields to")
    had = {f.get("name"): f for f in remarks.raw(row["source"]).get("field") or []}
    ops = []
    for f in remarks.raw(item.source).get("field") or []:
        if not isinstance(f, dict):
            return item.refuse("field is a list of fields, each an object")
        if f.get("name") not in had:
            ops.append({"op": "add_field", **f})
        elif remarks.meaning(remarks.dumps(f)) != remarks.meaning(remarks.dumps(had[f["name"]])):
            item.refuse(f"{item.did} has a field {f.get('name')} already, which says something else: change the record type itself")
    if item.state:
        return None
    try:
        item.text = config_ops.apply_ops("type", row["source"], ops, []) if ops else row["source"]
    except config_ops.OpError as exc:
        item.refuse(str(exc))


def _asked(hub, actor: dict, item: Item) -> None:
    """Whether ``actor`` may propose it, asked of the functions that its own page asks."""
    kind = "type" if item.kind == FIELDS else item.kind
    if kind == "action" and "." in item.did and not (hub.action_versions(item.did) or hub.replaced(item.did)):
        raise Invalid(f"{item.did} is the id of a module's action: give yours an id of lower-case letters, digits and dashes")
    hub._check_writer(kind, actor, item.did, item.source)
    hub._setup_sends(actor, kind, item.did, NOTE)


def _in_force(hub, item: Item) -> None:
    """Mark the version it changes, and one that says what is in force already."""
    kind = "type" if item.kind == FIELDS else item.kind
    row = hub._active_row(kind, item.did)
    if row is None:
        return
    item.version = row["version"]
    try:
        written = hub._written(hub.with_module_additions(kind, item.text) if kind in ("type", "screen", "settings", "skill") else item.text)
    except Invalid as exc:
        return item.refuse(*_problems(exc))
    if written == row["source"]:
        item.state = SAME


def _records_asked(hub, item: Item) -> bool:
    """Whether approving this workflow asks what becomes of the records there are."""
    if item.kind != "workflow" or item.version is None:
        return False
    try:
        wf = hub._parsed_workflow(item.text)
    except Exception:  # noqa: BLE001 - what is wrong with it is said by its check
        return False
    return bool(state_moves.of_version(hub, item.did, wf))


def _alone(hub, actor: dict, item: Item) -> None:
    """One whose approval asks more is not approved with the others: it is checked by itself, against what is in force."""
    try:
        hub.check_workflow(item.text, member=actor)
    except Exception as exc:  # noqa: BLE001 - every problem comes back in words
        return item.refuse("records follow this workflow, so it waits on its own, and by itself it does not pass yet. Take it out, "
                           "and bring it in once the rest is approved", *_problems(exc))
    item.state = ALONE


# ---------------------------------------------------------------------------------------------- the definitions together
def _asks(defs: list[Item]) -> list[dict]:
    return [{"kind": "type" if i.kind == FIELDS else i.kind, "id": i.did, "source": i.text} for i in defs]


def _checked(hub, actor: dict, defs: list[Item]) -> list[tuple[Item, list[str]]]:
    """Those of ``defs`` that do not pass beside the rest, each with why."""
    got = hub.check_together(_asks(defs), member=actor) if defs else []
    return [(i, [*g["problems"], *g["broken"]]) for i, g in zip(defs, got, strict=True) if g["problems"] or g["broken"]]


def _wait(item: Item, alone: list[Item]) -> None:
    item.state = WAITS
    item.said = [f"it needs {', '.join(i.files[0] for i in alone)}, which waits on its own: bring this in once that is approved"]


def _together(hub, actor: dict, defs: list[Item], alone: list[Item]) -> None:
    """Check them as if all were in force. One that is refused is left out and the rest are checked again, for one that names
    it does not pass without it, and says so. ``alone``: those that are approved on their own; one that passes only beside them
    waits for them."""
    refused: list[Item] = []
    ready = list(defs)
    while bad := _checked(hub, actor, [*ready, *alone]):
        bad = [(i, said) for i, said in bad if i.state != ALONE]
        if not bad:
            break
        for item, said in bad:
            named = [r.files[0] for r in refused if any(r.did in p for p in said)]
            item.refuse(*said, *([f"It names {', '.join(named)}, which is refused."] if named else []))
        refused += [i for i, _ in bad]
        ready = [i for i in ready if not i.state]
    while alone and (bad := _checked(hub, actor, ready)):
        for item, _ in bad:
            _wait(item, alone)
        ready = [i for i in ready if not i.state]
    for item in ready:
        item.state = READY


# ---------------------------------------------------------------------------------------------- specifications
def _doc(item: Item) -> dict:
    return remarks.raw(item.source)


def _kind_of_spec(kind: str):
    from .mcp_setup import KIND_OF, KINDS   # (the chat's reading of a specification's record: one for both)
    return KINDS[KIND_OF[kind]]


def _new(item: Item) -> bool:
    return specification_set.is_new(item.did)


def _spec_alone(hub, actor: dict, item: Item) -> None:
    """What is asked of a specification before it is written."""
    doc = _doc(item)
    known = {"id", "remark", "name", "about", *(f["name"] for f in specifications.KINDS[item.kind].fields)}
    if not hub.record_type(item.kind):
        return item.refuse(f"this organization keeps no {schema.mid_sentence(specifications.KINDS[item.kind].label)}s")
    if other := sorted(set(doc) - known):
        return item.refuse(f"{schema.a_an(schema.mid_sentence(specifications.KINDS[item.kind].label))} says "
                           f"{', '.join(sorted(known - {'id', 'remark'}))}, not {', '.join(other)}")
    if "moves" in doc:
        return item.refuse("what becomes of the records that are there is chosen on the specification's own page: take moves out")
    permissions = schema.ref_of(doc.get(specifications.NAMES[specifications.PERMISSIONS]))
    if item.kind == specifications.SPACE and permissions and specifications.says(hub, permissions) is None:
        return item.refuse("a space specification is brought in only where the permission specification it names is in force already")
    if not _new(item):
        stored = _kind_of_spec(item.kind)._record(hub, actor, item.did)
        if stored is None:
            return item.refuse(f"there is no such specification {item.did!r}: a new one has the id new, or new:<a name>")
        said = _kind_of_spec(item.kind)._said(hub, item.did, stored)
        item.version = int(stored["meta"]["versionId"])
        if all(v == said.get(k) for k, v in doc.items() if k not in ("id", "remark")):
            item.state = SAME
        elif item.kind == specifications.SPACE and specifications.spaces_using(hub, f"{item.kind}/{item.did}") and \
                any(k in doc and schema.ref_of(doc[k]) != schema.ref_of(stored.get(k)) for k in specifications.NAMES.values()):
            # one line of a file among many would change who may see and do what in those spaces
            item.refuse("spaces use this space specification, so which specifications it names is not changed from a file: change that "
                        "on its own page. A file may change its name and what it is for")


def _write(hub, actor: dict, specs: list[Item]) -> dict[str, str]:
    """Write each as its record (made, or opened for a change) and send them all for review, as ``actor``; ``{file: reference}``.
    One that is refused is marked and left, with nothing of it written."""
    order = {k: n for n, k in enumerate((*specification_set.ORDER, specifications.SPACE))}
    made: dict[str, str] = {}
    written: list[tuple[Item, str]] = []
    for item in sorted(specs, key=lambda i: order[i.kind]):
        doc, missing = _doc(item), []
        data = specification_set._named_locally({k: v for k, v in doc.items() if k not in ("id", "remark")}, made, missing)
        if missing:
            item.refuse(f"it names {missing[0]}, which none of the specifications here is")
            continue
        try:
            with hub.db:
                if _new(item):
                    ref = f"{item.kind}/{hub.create_record(actor, item.kind, data)['id']}"
                else:
                    of = _kind_of_spec(item.kind)
                    rec = of._record(hub, actor, item.did)
                    ref = f"{item.kind}/{item.did}"
                    data = {k: v for k, v in data.items() if v != of._said(hub, item.did, rec).get(k)}
                    if state_moves.of_specification(hub, ref, {**rec, **data}):
                        raise Invalid("it asks what becomes of the records that are there: change it on its own page")
                    state = rec.get(approved.STATUS) or approved.DRAFT
                    if state == approved.IN_FORCE:
                        hub.move_record(actor, ref, of._move(hub, rec, state, approved.DRAFT))
                    elif state != approved.DRAFT:
                        raise Invalid("it waits for approval already: it is approved or sent back on its page before it is changed")
                    hub.update_record(actor, ref, data)
        except HubError as exc:
            item.refuse(*_problems(exc))
            continue
        made[item.did] = ref
        written.append((item, ref))
    from . import written_for
    with written_for.together([ref for _, ref in written]):
        for item, ref in written:
            try:
                with hub.db:
                    rec = hub.records.read(*ref.split("/", 1))
                    hub.move_record(actor, ref, _kind_of_spec(item.kind)._move(hub, rec, approved.DRAFT, approved.REVIEW))
            except HubError as exc:
                item.refuse(*_problems(exc))
    return {item.files[0]: ref for item, ref in written if item.state != REFUSED}


def _texts(defs: list[Item]) -> list[tuple[str, str, str]]:
    return [(x["kind"], x["id"], x["source"]) for x in _asks(defs)]


def _specs(hub, actor: dict, specs: list[Item], defs: list[Item], alone: list[Item]) -> None:
    """Try them as they would be written beside the definitions that come with them, and undo it. One that can be written only
    beside what is approved on its own, or beside what waits for that, waits too."""
    if not specs:
        return
    with hub._as_if_in_force(_texts([i for i in defs if i.state == READY])):
        _write(hub, actor, specs)
    refused = [i for i in specs if i.state == REFUSED]
    later = [i for i in defs if i.state == WAITS]
    if refused and alone:
        again = [Item(i.files, i.kind, i.did, i.source) for i in specs]
        with hub._as_if_in_force(_texts([i for i in defs if i.state in (READY, ALONE, WAITS)] + alone)):
            _write(hub, actor, again)
        for item, tried in zip(specs, again, strict=True):
            if item.state == REFUSED and tried.state != REFUSED:
                _wait(item, alone or later)
    for item in specs:
        item.state = item.state or READY


# ---------------------------------------------------------------------------------------------- the whole of it
def look(hub, actor: dict, items: list[Item]) -> None:
    """What each is and what is wrong with it, with nothing stored. ``items`` as read from the files, whose ``state`` is set
    already where the file could not be read or is of a kind made on its own page."""
    if actor.get("kind") != "person" or actor.get("status") != "active":
        raise Denied("definitions are brought in by a person")
    taken = [i for i in items if not i.state]
    if len(taken) > MOST:
        raise Invalid(f"at most {MOST} definitions are brought in at once, and these are {len(taken)}")
    seen: dict[tuple, Item] = {}
    for item in taken:
        key = ("type" if item.kind == FIELDS else item.kind, item.did)
        if item.did != "new" and (first := seen.setdefault(key, item)) is not item:
            item.refuse(f"{first.files[0]} is the same definition: keep one of them")
            first.refuse(f"{item.files[0]} is the same definition: keep one of them")
    for item in [i for i in taken if not i.state]:
        item.text = item.source
        try:
            if is_spec(item.kind):
                _spec_alone(hub, actor, item)
                continue
            if item.kind == "workflow" and item.did in (setup_flow.FLOW, *setup_flow.ASKS):
                item.state, item.href = ELSEWHERE, "/define/setup/new"
                continue
            _asked(hub, actor, item)
            if item.kind == FIELDS:
                _fields_of(hub, item)
            if item.state:
                continue
            _in_force(hub, item)
            if not item.state and _records_asked(hub, item):
                _alone(hub, actor, item)
        except (HubError, remarks.TextError) as exc:
            item.refuse(*_problems(exc))
    defs = [i for i in taken if not i.state and not is_spec(i.kind)]
    alone = [i for i in taken if i.state == ALONE]
    _together(hub, actor, defs, alone)
    _specs(hub, actor, [i for i in taken if not i.state and is_spec(i.kind)], defs, alone)


def propose(hub, actor: dict, items: list[Item], note: str = "") -> dict:
    """Propose what is ready, all or nothing; ``items`` are those the person kept, looked at again here. ``{"together", "alone"}``:
    the id of the one change (None: there is none), and what was proposed on its own."""
    note = note.strip() or NOTE
    with hub.db:
        look(hub, actor, items)
        if bad := [i for i in items if i.state == REFUSED]:
            raise Invalid("nothing was proposed: take out what is refused first", [f"{i.files[0]}: {'; '.join(i.said)}" for i in bad])
        defs = [i for i in items if i.state == READY and not is_spec(i.kind)]
        specs = [i for i in items if i.state == READY and is_spec(i.kind)]
        alone = [i for i in items if i.state == ALONE]
        if not (defs or specs or alone):
            raise Invalid("there is nothing to propose in these files")
        tid = None
        if defs:
            asks = [{**x, "extra": {"from_files": i.files}} for x, i in zip(_asks(defs), defs, strict=True)]
            tid = hub.propose_together(actor, asks, note, least=1)["together"]
        if specs:
            tid = tid or ids.new("set-")
            with hub._as_if_in_force(_texts(defs), keep=True):
                made = _write(hub, actor, specs)
            if wrong := [i for i in specs if i.state == REFUSED]:
                raise Invalid("nothing was proposed", [f"{i.files[0]}: {'; '.join(i.said)}" for i in wrong])
            refs = {ref: specification_set.content(hub, ref) for ref in made.values()}
            hub.db.set_setting(f"{KEPT}{tid}", {"by": actor["id"], "specs": refs})
        for item in alone:
            hub.propose_workflow(actor, item.text, note, shortcut=False, extra={"from_files": item.files})
    return {"together": tid, "alone": [i.did for i in alone]}


# ---------------------------------------------------------------------------------------------- the specifications of a change
def kept(hub, tid: str) -> dict | None:
    """``{"by", "specs": {ref: what it said}}`` of the change ``tid``, or None: it brought no specification."""
    return hub.db.get_setting(f"{KEPT}{tid}")


def waiting(hub, tid: str) -> list[str]:
    got = kept(hub, tid)
    return [r for r in got["specs"] if specification_set._power_move(hub, r)] if got else []


def approve(hub, actor: dict, tid: str, seen: dict[str, str], comment: str = "", alone: str = "") -> list[str]:
    """Put the specifications of a change into force, each signed as on its own, in the transaction of the change's approval
    (``Hub.approve_together``, which calls this once its definitions are in force). ``seen``: each one's digest as it was read."""
    got = kept(hub, tid)
    if not got:
        return []
    for ref, was in got["specs"].items():
        if specification_set.content(hub, ref) != was or not (specification_set._power_move(hub, ref) or specifications.says(hub, ref)):
            raise Invalid(f"{specifications.called(hub, ref, actor)} is not as it was proposed, so none of it is approved: propose "
                          f"all of it again")
    wait = waiting(hub, tid)
    why = hub.approval_refusal(actor, {"author": got["by"]}) if any(hub.signing_rule(r)[0] for r in wait) else None
    sole = hub._alone_data(actor, alone, all(hub.signing_rule(r)[1] for r in wait)) if alone and why else {}
    if why and not sole:
        raise Denied(why)
    from . import written_for
    with written_for.together(got["specs"]):
        for ref in wait:
            hub._request_forgets()
            move = specification_set._power_move(hub, ref)
            hub._move_record(actor, ref, approved.IN_FORCE, None, {"meaning": move["sign"], "comment": comment, "seen": seen.get(ref) or "-"},
                             comment=comment if move["comment"] else None, _sole=sole)
    return wait


def withdraw(hub, actor: dict, tid: str, reason: str = "") -> None:
    """Send back the specifications of a change that is withdrawn or declined, each by its own move; one that ``actor`` may not
    move stays, to be sent back on its page."""
    for ref in waiting(hub, tid):
        try:
            with hub.db:
                hub.move_record(actor, ref, approved.DRAFT, comment=reason or None)
        except HubError:
            pass
