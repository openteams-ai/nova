"""The owner of a Nova loaded from a seed, as a member of their own (``nova seed load --new-owner``, ``nova/seed.py``).

``--owner`` links the Tapas name of whoever runs this Nova to one of the seed's people, so that what they do goes under
that person's name. ``--new-owner`` makes them a member of their own instead and switches the seed's people off. It runs
inside the load, on the database still marked as loading, so one that fails leaves it empty.

**It may be left on.** An app whose database goes with its pod loads a seed at every start, and the next seed is an export
of that same app. A seed that has the owner as a member of their own is that app's state coming back: nothing is changed
(``_here_already``). Only where their Tapas name is nobody's, or was linked to one of the seed's people by a load, is the
rest of this done.

**The owner** is named by the readable part of their Tapas name until their first visit gives their own name
(``TapasMixin.follow_sign_in``). They have the organization's ``owner`` relation and are in every group a person may be in:
nobody changes their own groups, and there is nobody else here to do it for them.

**The seed's people** keep their groups, their history and their names on whatever they wrote and signed; they are switched
off and nothing signs them in. Their agents and services stay on, sponsored by the owner. **Whoever came in by themselves**
(they joined, or were admitted: ``came_in``) is a person who works here, not one of the seed's: they stay as they were, with
their Tapas name, their groups, their agents, their work and their records.

**What was theirs to do** goes to the owner:

- *open work* they had taken or were given, one person's own work too (``Engine.release_claims_of``). Work that is about
  the person themselves (their own reading of a document) is nobody else's to do, and is ended;
- *the records they keep*: a member field that gives whoever it names a right, or work, on the record (``fields_of``). It is
  found by what the types and the workflows in force say of it, or by the core's own words for who answers for a record
  (``KEPT_BY``), never by a module's name for it;
- *a scope's list of members* (a project's), or nobody could open what is in it again;
- *a limit that names them* (``nova/limits.py``; a private space has one), for the same reason;
- *a setting that names a person* (``kind = "person"``).

What stays as it was, on purpose:

- a field that says who did something (a move's ``stamp``) or whom the record is about (a field of its ``unique`` key), and a
  record that is final or was put aside: they are history;
- a field a ``not_by`` names: the owner in it would be kept from approving what they did not write. The work it names
  someone for goes to its group instead, and the owner is in it;
- a record a signature covers as it stands (its own, or that of a package or a record that holds it to its version): a
  change would make the signature read as given before it. The owner reaches it through their groups. Only where the field
  is all that lets anyone go on with the record (``_alone``) is it changed all the same, and the event says which.

Rules that keep an author from approving their own work hold for the owner as for anyone, so a second person approves what
the owner writes. What the seed's people wrote and sent for review, the owner may approve."""

from __future__ import annotations

import re

from . import limits, reach, schema
from .engine import OPEN_WORK
from .hub import Invalid
from .integrations import tapas
from .workflows import NAMED_MEMBERS

INSTALLER = {"id": "hub", "kind": "installer", "name": "Nova"}
EVENT = "member.owner_at_seed"
CAME_IN = ("member.joined", "access.admitted", "member.owner_first", EVENT)   # what the track says of who came in by themselves
KEPT_BY = ("keeper", "responsible")   # the core bases' own words for who answers for a record
WHY = "the seed's people were switched off when this Nova was loaded"
NOTE = f"{WHY[0].upper()}{WHY[1:]}: what they kept is its new owner's"
_FIELD = re.compile(r"\{\{\s*record\.([A-Za-z_]\w*)")   # the record's field a placeholder reads first


# ------------------------------------------------------------------------------------------ who they are
def _told_of(hub, *actions: str) -> set[str]:
    """The members one of ``actions`` is on the track about."""
    return {str(s).removeprefix("member:") for s in hub.db.events.distinct("subject", {"action": {"$in": list(actions)}})}


def came_in(hub) -> set[str]:
    """The people who came in by themselves: they have a Tapas name and the track says they joined, were admitted or were
    made the owner. Not one whose name a load linked to them (``--owner``): that is one of a seed's people."""
    named = {r["id"] for r in hub.db.members.find({"kind": "person", "external_id": {"$type": "string"}}, fields=["id"])}
    return (named & _told_of(hub, *CAME_IN)) - _told_of(hub, "member.linked_at_seed")


def lacks(hub, mid: str) -> list[str]:
    """What the member needs to run the organization and has not, in words: the owner is both."""
    who = hub.member(mid)
    return [words for relation, words in (("policy_owner", "a policy owner"), ("member_admin", "a member admin"))
            if not hub.can(who, relation, "organization:main")]


def _here_already(hub, tapas_name: str) -> dict | None:
    """The owner, where the seed has them as a member of their own (an export of this same Nova): whoever has the Tapas name,
    but for one a load linked it to. Refused in words when they could not run the organization."""
    there = hub.member_by_tapas(tapas_name)
    if there is None or there["id"] in _told_of(hub, "member.linked_at_seed"):
        return None
    said = f"the seed has {tapas_name} as a member of their own, {there['name']} (member {there['id']}), who "
    if there["status"] != "active":
        raise SystemExit(said + "is switched off, so cannot be the owner: switch them on where it was saved, and save it again")
    if missing := lacks(hub, there["id"]):
        raise SystemExit(said + f"is not {' or '.join(missing)}, so cannot be the owner: the owner is both. Give them those "
                                f"groups where it was saved, and save it again")
    return there


def readable(tapas_name: str) -> str:
    """The part of a Tapas name a person reads: ``ana-ng-1a2b3c4d`` gives ``ana-ng``."""
    tail = tapas.hex_part(tapas_name)
    return tapas_name.removesuffix(tail).strip("-") if tail else tapas_name


def _free_id(hub, tapas_name: str) -> str:
    """The new member's id: their Tapas name (its hash keeps it apart from an id a person chose, and from the hub's own
    actors), cut to the length of an id. Never one a member has, or that anything in the seed's history was done by."""
    tail = tapas.hex_part(tapas_name)[:12]
    base = f"{(readable(tapas_name) or 'owner')[:40].strip('-')}-{tail}" if tail else f"owner-{tapas_name}"[:56].strip("-")
    mid, n = base, 1
    while hub.db.members.get(mid) or hub.db.events.exists({"actor": mid}):
        n += 1
        mid = f"{base}-{n}"
    return mid


def _make(hub, tapas_name: str, people: set[str]) -> tuple[str, dict]:
    """The owner, made: the Tapas names of ``people`` are taken away first (theirs may be among them), then they are added, in
    every group a person may be in, with the organization's ``owner`` relation alone. Returns their id and what the event
    says of it."""
    db = hub.db
    with db:
        cleared = [{"member": r["id"], "tapas_id": r.get("external_id")}
                   for r in db.members.find(fields=["id", "external_id", "tapas_hash"], sort="_id")
                   if r["id"] in people and (r.get("external_id") or r.get("tapas_hash"))]
        for c in cleared:
            db.members.update({"_id": c["member"]}, {"$unset": {"external_id": "", "tapas_hash": ""}})
        groups = hub.groups_for_a_person()
        mid = _free_id(hub, tapas_name)
        name = " ".join(w.capitalize() for w in readable(tapas_name).split("-") if w) or "Owner"
        hub._create_member(INSTALLER, {"id": mid, "kind": "person", "name": name, "roles": groups, "external_id": tapas_name})
        held = hub.authz.read(obj="organization:main", relation="owner")
        if held:
            hub.authz.delete(held)
        hub.authz.write([("organization:main", "owner", f"member:{mid}")])   # which is a policy owner and a member admin
    return mid, {"groups": groups, "cleared": cleared,
                 "owner_from": sorted(t[2].removeprefix("member:") for t in held if t[2].startswith("member:"))}


# ------------------------------------------------------------------------------------------ the records they keep
def _workflows(hub) -> list:
    return [w["workflow"] for w in hub.workflows()]


def _worked_by(step) -> set[str]:
    """The fields of its record a step of people's work reads to know whom it goes to."""
    said = [step.assign_to, *(step.default_to or []), step.for_each if step.kind == "task" else None]
    return {n for s in said for n in _FIELD.findall(str(s or ""))}


def _about(rt) -> set[str]:
    """The fields that say what a record is about: those of its ``unique`` keys (one reading for each person and revision)."""
    return {n for key in rt.unique for n in key}


def fields_of(hub, rt, workflows: list) -> tuple[list[dict], set[str]]:
    """The member fields of ``rt`` that give whoever they name a right or work on the record, and the names of those among
    them a ``not_by`` names. A right: who edits it in some states (``edit_by``), makes a move of it (``only_by``), changes
    its kind or one of its fields (``change_kind_by``, ``change_by``), answers for it (``KEPT_BY``) or is in a
    scope (``[members]``). Work: a step of a workflow about it goes to them. Not a field a move stamps with who made it,
    nor one that says whom the record is about."""
    lc, scope = rt.lifecycle or {}, reach.plan_of(hub).scopes.get(rt.id)
    rules = [lc.get("edit_by"), *(t.get("only_by") for t in lc.get("transition", [])), (lc.get("drop_revision") or {}).get("only_by"),
             *(f.get("change_by") for f in rt.fields)]
    names = {n for r in rules if r for n in r.get("fields") or []} | ({scope.field} if scope else set())
    names |= {f["name"] for f in (rt.base_field(b) or rt.field(b) for b in KEPT_BY) if f}
    steps = [s for wf in workflows if wf.record and rt.is_a(wf.record) for s in wf.steps]
    worked = {n for s in steps for n in _worked_by(s)}
    kind_paths = (rt.change_kind_by or {}).get("fields") or []
    out = [f for f in rt.fields if f["type"] == "member" and "*" not in f["path"]
           and (f["name"] in names or f["path"] in kind_paths or f["name"] in worked or f["path"].split(".")[0] in worked)
           and f["name"] not in schema.stamped(rt) | _about(rt)]
    kept_out = {m.group(1) for said in [*(s.not_by for s in steps), *(g.get("not_by") or [] for g in rt.signatures)]
                for n in said if (m := NAMED_MEMBERS.fullmatch(str(n)))}
    return out, {f["name"] for f in out if f["name"] in kept_out}


def _alone(hub, rt, state, fields: list[dict]) -> set[str]:
    """The fields that are all that lets anyone go on with a record in ``state``: a rule of it names people and no group, or
    they are a scope's list of members. (Someone in no group the rule lists, as the owner is where it lists none, could never
    edit it or move it on.)"""
    lc, scope = rt.lifecycle or {}, reach.plan_of(hub).scopes.get(rt.id)
    rules = [r for r in [lc.get("edit_by")] if r and state in r["states"]]
    rules += [t["only_by"] for t in lc.get("transition", []) if t.get("only_by") and schema.leaves(lc, t, state)]
    rules += [f["change_by"] for f in rt.fields if f.get("change_by")]
    names = {n for r in rules if not r.get("roles") and not (r.get("escalation") and hub.organization.get("escalation_role"))
             for n in r.get("fields") or []} | ({scope.field} if scope else set())
    return {f["name"] for f in fields if f["name"] in names}


def _signed(hub) -> set[str]:
    """The records a signature covers as they stand now: each record signed, and what its digest reads (the records it holds
    to their version, its covered parts, what a package governs)."""
    db = hub.db
    refs = set(db.events.distinct("subject", {"action": {"$in": ["record.signed", "record.attested"]}}))
    refs |= set(db.events.distinct("data.signed.record", {"action": {"$in": ["gate.decided", "hold.decided"]}}))
    out: set[str] = set()
    for ref in sorted(r for r in refs if isinstance(r, str) and "/" in r):
        rec = hub.records.read(*ref.split("/", 1))
        if not rec or not any(s["current"] for s in hub._signatures_of(ref, rec)):
            continue
        here = f"{rec['resourceType']}/{rec['id']}"
        rt = hub.record_type_for_reading(rec["resourceType"])
        out.add(here)
        out |= {r for f in schema.pins(rt) for r in hub._pin_refs(f, rec)}
        out |= {f"{p['resourceType']}/{p['id']}" for t in rt.covers if (prt := hub.record_type_for_reading(t))
                for p in hub._part_records(here, prt)}
        out |= set(hub._content_digests(here)) if rt.package else set()
    return out


def _with_owner(value, people: set[str], mid: str):
    """What a member field holds with the owner in the place of each of ``people``, once."""
    def one(x):
        return mid if isinstance(x, str) and x.removeprefix("member:") in people else x
    return list(dict.fromkeys(one(x) for x in value)) if isinstance(value, list) else one(value)


def _hand_records(hub, mid: str, people: set[str], cause: int) -> dict:
    """The owner takes the place of ``people`` in the records they keep (``fields_of``). Each is a version of the record,
    written by the installer with why, and a ``record.updated`` event; it sets no work going and tells no one. Returns
    ``{"changed": refs, "changed_after_signing": refs, "kept_as_signed": refs}``."""
    out = {"changed": [], "changed_after_signing": [], "kept_as_signed": []}
    workflows, signed = _workflows(hub), None
    ids = sorted(people) + [f"member:{p}" for p in sorted(people)]
    for rt in hub.record_types().values():
        fields, barred = fields_of(hub, rt, workflows)
        if not fields:
            continue
        rows = hub.db.records.find({"type": rt.id, "data.meta.deleted": None,
                                    "$or": [{f"data.{f['path']}": {"$in": ids}} for f in fields]}, fields=["_id"], sort="_id")
        for ref in [r["_id"] for r in rows]:
            rec = hub.records.read(*ref.split("/", 1))
            own = hub.type_for(rt, rec)
            lc = own.lifecycle or {}
            state = schema.first(rec, lc["path"]) if lc else None
            if schema.sealed(own, state) or state in (lc.get("gone") or []):
                continue
            alone = _alone(hub, own, state, fields)
            signed = _signed(hub) if signed is None else signed
            give = [f for f in fields if f["name"] in alone or f["name"] not in barred and ref not in signed]
            new = rec
            for f in give:
                value = schema.first(rec, f["path"])
                if value is not None:
                    new = schema.put(new, f["path"], _with_owner(value, people, mid))
            if new == rec:
                if ref in signed and any(f["name"] not in barred for f in fields):
                    out["kept_as_signed"].append(ref)
                continue
            with hub.db:
                hub._check_period(own, rec, new)
                new = hub.records.update(rt.id, rec["id"], new)
                hub._write_version(own, new, INSTALLER, None, comment=NOTE, limits=False)
                hub.limit_as_said(INSTALLER, new, cause=cause, back=False)   # (their open work is handed over next)
                hub.track.append(INSTALLER, "record.updated", ref, cause=cause, data={
                    "changed": sorted(k for k in new if k != "meta" and new.get(k) != rec.get(k)), "comment": NOTE})
            out["changed_after_signing" if ref in signed else "changed"].append(ref)
    return out


def _hand_limits(hub, mid: str, people: set[str], cause: int) -> int:
    """The owner takes the place of ``people`` on each limit that names them, of either kind (``nova/limits.py``), or nobody could open or change
    what it is on again. One that a record's own fields say went with these. How many."""
    n = 0
    for kind in limits.KINDS:
        for row in hub.db.records.find({f"limits.{kind}.people": {"$in": sorted(people)}}, fields=["limits"], sort="_id"):
            on = row["limits"][kind]
            if kind == limits.SEE and hub.fields_say_who(row["_id"]):
                continue
            hub.write_limit(INSTALLER, row["_id"], kind, _with_owner(on["people"], people, mid), on["groups"], on["why"], cause=cause, back=False)
            n += 1
    return n


def _hand_assigned(hub, mid: str, people: set[str]) -> int:
    """The records ``people`` had, or asked for (``nova/reporters.py``), are the owner's (``nova/assignees.py``): no version, whatever
    state each is in and signed or not. The one event of the seed's new owner says how many they had."""
    hub.db.records.update({"reporter": {"$in": sorted(people)}}, {"$set": {"reporter": mid, "data.meta.reporter": mid}}, many=True)
    return hub.db.records.update({"assignee": {"$in": sorted(people)}},
                                 {"$set": {"assignee": mid, "data.meta.assignee": mid}}, many=True)


def _hand_settings(hub, mid: str, people: set[str], cause: int) -> list[str]:
    """The owner takes the place of ``people`` in the settings that name a person. Returns which."""
    now, local, changed = hub.organization, dict(hub.db.get_setting("organization_local", {}) or {}), {}
    for key, group in hub.declared_groups().items():
        cur = now.get(key) if isinstance(now.get(key), dict) else {}
        for f in group["fields"]:
            was = cur.get(f["name"])
            if f.get("kind") == "person" and isinstance(was, str) and was.removeprefix("member:") in people:
                local[key] = {**(local.get(key) if isinstance(local.get(key), dict) else {}), f["name"]: mid}
                changed[f"{key}.{f['name']}"] = {"from": was, "to": mid}
    if changed:
        with hub.db:
            hub.db.set_setting("organization_local", local)
            hub.track.append(INSTALLER, "organization.changed", f"organization:{now.get('id', 'main')}", cause=cause,
                             data={"changed": changed, "why": NOTE})
    return sorted(changed)


# ------------------------------------------------------------------------------------------ their agents and their work
def _hand_agents(hub, mid: str, people: set[str]) -> tuple[list[str], list[str]]:
    """Every agent and service of ``people`` has the owner as its sponsor, one switched off too (its sponsor must be here for it
    to be switched on again, and nobody makes themselves a sponsor). One that reaches what the owner does not (a directive on a
    file keeps it from them) is switched off instead: whoever sponsors an agent can act through it. Returns who has the new
    sponsor and who was switched off."""
    given, stopped = [], []
    for m in hub.members():
        if m["kind"] == "person" or m["sponsor"] not in people:
            continue
        with hub.db:
            if not hub.reach_beyond(hub.member(mid), m["id"]):
                hub._move_sponsor(INSTALLER, m["id"], mid, WHY)
                given.append(m["id"])
            elif m["status"] == "active":
                hub._switch(INSTALLER, m, "disabled", "it reaches what the new owner does not", None)
                stopped.append(m["id"])
    return given, stopped


def _close_told(hub, people: set[str], cause: int) -> int:
    """Notices that only told a person something are done: a change of a record they follow, and work they were given (the
    owner, who is given it now, is told anew). How many."""
    rows = hub.db.items.find({"kind": "notice", "status": {"$in": ["open", "claimed"]}, "assignee": {"$in": sorted(people)},
                              "$or": [{"hands": True}, {"output.follows": {"$ne": None}}]}, fields=["run_id"], sort="n")
    with hub.db:
        for row in rows:
            hub.db.items.set(row["_id"], {"status": "done"})
            hub.track.append(INSTALLER, "notice.closed", f"item:{row['_id']}", run_id=row.get("run_id"), cause=cause,
                             data={"why": f"it told someone who is not here now: {WHY}"})
    return len(rows)


def _hand_work(hub, mid: str, person: dict) -> tuple[list[str], list[str]]:
    """``person`` is switched off, and the open work they have goes to the owner where the owner may do it (else back to its
    group). One person's own work, which no group takes, goes to the owner too, unless it is about the person (the field it
    goes by says whom the record is about): nobody else can do that, so it is ended. Returns the work given and the work ended."""
    engine, ended = hub.engine, []
    give: dict[str, str] = {}
    for item in engine.work_of(person["id"]):
        if engine.item(item["id"])["status"] not in ("open", "claimed"):
            continue   # ended with the run of one before it
        run, _, step = engine.step_of(item)
        rt = hub.record_type(str(run.get("record") or "").split("/", 1)[0])
        if not item.get("role") and rt and _worked_by(step) & _about(rt):
            engine.cancel(INSTALLER, run["id"], f"It was {person['name']}'s own to do, and {WHY}")
            ended.append(item["id"])
        else:
            give[item["id"]] = mid
    own = {i: mid for i in give if not engine.item(i).get("role")}
    work = {**hub._work_plan(person, give, actor=hub.member(mid), strict=False), **own}
    if person["status"] == "active":
        hub._switch(INSTALLER, person, "disabled", WHY, {"hand_over": {}, "stop": [], "work": work}, keep=False)
    else:   # switched off where the seed was saved, with work left waiting on them
        with hub.db:
            engine.release_claims_of(person["id"], INSTALLER, WHY, give=work, off=True)
    return [i for i, to in work.items() if to == mid], ended


# ------------------------------------------------------------------------------------------ all of it
def make_owner(hub, tapas_name: str, end_carried) -> str:
    """The whole of ``--new-owner`` on a seed just loaded, in the order each part needs: the owner first (whoever takes
    something over is there and switched on), what the records say next (work goes by it), the agents, then each person with
    their work. ``end_carried`` ends what the seed carried that signs anyone in (``seed._end_carried``). The track holds each
    change and one ``member.owner_at_seed`` event that says all of it. Returns it in words."""
    if there := _here_already(hub, tapas_name):
        return (f"the seed has the owner ({tapas_name}) as a member of their own already, {there['name']} (member "
                f"{there['id']}): nobody is made or switched off, and everyone signs in as before")
    here = came_in(hub)
    seeds = [m for m in hub.members("person") if m["id"] not in here]
    people = {m["id"] for m in seeds}
    mid, said = _make(hub, tapas_name, people)
    # they joined: what every change below follows from (their record is made after it, so it is not the last on the track)
    cause = hub.db.events.find_one({"action": "member.added", "subject": f"member:{mid}"}, sort=[("seq", -1)], fields=["seq"])["seq"]
    with hub.db:
        carried = end_carried(hub)   # before anyone is switched off, which ends their own: the event counts them all
    records = _hand_records(hub, mid, people, cause)
    limited = _hand_limits(hub, mid, people, cause)
    had = _hand_assigned(hub, mid, people)
    settings = _hand_settings(hub, mid, people, cause)
    agents, stopped = _hand_agents(hub, mid, people)
    told = _close_told(hub, people, cause)
    work, over = [], []
    for person in seeds:
        given, ended = _hand_work(hub, mid, person)
        work, over = work + given, over + ended
    with hub.db:
        left = hub.db.items.count({"status": {"$in": list(OPEN_WORK)}, "$or": [{"assignee": {"$in": sorted(people)}},
                                                                              {"claimed_by": {"$in": sorted(people)}}]})
        if left:   # never served: the load fails, and the database is empty again
            raise Invalid(f"{left} piece(s) of open work are still with someone who was switched off")
        off = [m["id"] for m in seeds if m["status"] == "active"]
        hub.track.append(INSTALLER, EVENT, f"member:{mid}", cause=cause, data={
            "tapas_id": tapas_name, **said, "switched_off": off, "stayed": sorted(here), "agents": agents,
            "agents_switched_off": stopped, "records": records, "limits": limited, "assigned": had, "settings": settings,
            "work": {"given": work, "ended": over}, "notices_closed": told, "ended": carried})
    name = hub.member(mid)["name"]
    changed = len(records["changed"]) + len(records["changed_after_signing"])
    return "\n".join([
        f"made {name} (member {mid}) the owner, by the Tapas name {tapas_name}: they are in every group a person may be in, "
        f"and their first visit gives their own name",
        f"switched off the seed's people ({len(off)}): what they did and signed keeps their names",
        *([f"left as they were: {len(here)} person(s) who came in by themselves"] if here else []),
        f"handed to the owner: {changed} record(s), {limited} limit(s) on who may see or change one, {len(work)} piece(s) of open work, "
        f"{len(settings)} setting(s) and {len(agents)} agent(s) and service(s)",
        *([f"{len(records['kept_as_signed'])} record(s) keep who they named, because they are signed as they are"]
          if records["kept_as_signed"] else []),
        *([f"{len(over)} piece(s) of work only the person they were about could do were ended"] if over else []),
        *([f"switched off, because they reach what the owner does not: {', '.join(stopped)}"] if stopped else []),
        "ended what the seed carried: " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in carried.items())])
