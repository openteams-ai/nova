"""A record that counts once it is approved: what a definition is (a proposal, an approval by a second policy owner, a version in force
beside the draft of the next), for the kinds of definition that are records (a drawing, ``nova/drawings.py``; a specification,
``nova/specifications.py``). One way for all of them.

Its lifecycle is draft, in review, in force, retired (:func:`lifecycle`). The move into force is signed, and the signature is a power's
(:func:`signature`, ``Hub.approve_record``): a policy owner, and a second person where Setup's workflow asks for one when it is sent
(``Hub.signing_rule``). A change is a new version, and the one in force counts
until the new one is approved.

Which version counts is decided here and nowhere else, from the track and not from what the record says it is: :func:`in_force` is the
newest version that was put into force, if a power's signature covers exactly what it says, or Nova itself wrote it (:func:`put`: what
an organization starts with), and none once it is retired. What an automation or an own action writes as "in force" counts for nothing.

The types are Nova's own, made in an organization once it uses them (:func:`keep_types`).
"""
from __future__ import annotations

DRAFT, REVIEW, IN_FORCE, RETIRED = "draft", "review", "in-force", "retired"
STATUS = "status"
POWER = "policy_owner"
HUB = {"id": "hub", "kind": "automation", "name": "Nova"}
PUT = "put_in_force"   # on the event of Nova's own write (:func:`put`): the digest of what it wrote


def lifecycle(meaning: str, needs=(), flow=None) -> dict:
    """The lifecycle of a type whose records are approved this way. ``needs``: the fields it is sent for review with; ``flow``: Setup's
    workflow (``nova/setup_flow.py``), for what is kept there, whose states and moves these are then."""
    if flow is not None:
        from . import setup_flow   # not above: it leads back here, by the kinds that read ``opened`` as they are imported
        states = [s["id"] for s in flow.states]
        return {"field": STATUS, "states": states, "initial": DRAFT, "in_use": IN_FORCE, "locked": [s for s in states if s != DRAFT],
                "labels": {s["id"]: s["label"] for s in flow.states}, "transition": setup_flow.lifecycle_moves(flow, meaning, needs)[0]}
    return {
        "field": STATUS, "states": [DRAFT, REVIEW, IN_FORCE, RETIRED], "initial": DRAFT, "in_use": IN_FORCE,
        "locked": [REVIEW, IN_FORCE, RETIRED],
        "labels": {DRAFT: "Draft", REVIEW: "In review", IN_FORCE: "In force", RETIRED: "Retired"},
        "transition": [
            {"from": DRAFT, "to": REVIEW, "label": "Send for review", **({"requires": list(needs)} if needs else {})},
            {"from": REVIEW, "to": IN_FORCE, "label": "Approve", "sign": meaning, "comment": True},
            {"from": REVIEW, "to": DRAFT, "label": "Send back", "comment": True},
            {"from": IN_FORCE, "to": DRAFT, "label": "Change it"},
            {"from": IN_FORCE, "to": RETIRED, "label": "Retire", "comment": True},
            {"from": RETIRED, "to": DRAFT, "label": "Bring back"},
        ]}


def signature(meaning: str, flow=None) -> list[dict]:
    """What its records are signed with: the approval, which is a power's, and (``flow``) what else Setup's workflow asks a signature for."""
    also = []
    if flow is not None:
        from . import setup_flow
        also = setup_flow.lifecycle_moves(flow, meaning)[1]
    return [{"meaning": meaning, "power": POWER, "states": [REVIEW] if flow is None else flow.approves_from}, *also]


def opened(scheme: str) -> tuple:
    """Nova's own entries for such a type's scheme: everyone reads and writes one, for what makes it count is the approval. An agent is
    not in ``everyone``. No overlay gives or takes them away (``Hub._is_grant_tuple``); an organization changes the lists in Settings."""
    return tuple((f"scheme:{scheme}", rel, "group:everyone#member") for rel in ("viewer", "creator", "editor", "mover"))


def keep_types(hub, actor: dict, wanted: list[tuple[str, str, dict]], lists=opened) -> list[str]:
    """Types of Nova's own, each its id, its text and its access scheme (``id``, ``name``, ``description``), with who may read and write it
    (``lists``: the entries for a scheme's id), in force: made once, and each text kept in step with Nova's own until the organization
    changes it. Idempotent. All that is there is read first and once, and then what is missing is written, in one change. Returns the ids
    of those in force: not one that two policy owners retired, which Nova does not bring back."""
    table, col = hub.KINDS["type"]
    rows: dict[str, dict] = {}   # each type's version in force, else any
    for r in hub.db[table].find({col: {"$in": [tid for tid, *_ in wanted]}}):
        if r[col] not in rows or r["status"] == "active":
            rows[r[col]] = r
    wanted = [w for w in wanted if w[0] not in rows or rows[w[0]]["status"] == "active"]
    schemes = {scheme["id"]: scheme for *_, scheme in wanted}
    lacking = [s for s, there in zip(schemes.values(), hub.db.data_classes.get_many(schemes)) if there is None]
    new = [(tid, src) for tid, src, _ in wanted if tid not in rows]
    older = [(tid, src) for tid, src, _ in wanted if (row := rows.get(tid)) and not row.get("module") and row["source"] != src
             and row.get("author") == actor["id"]]   # an older text of Nova's own
    if lacking or new or older:
        with hub._definitions_change():
            for scheme in lacking:
                hub.db.data_classes.insert({"_id": scheme["id"], **scheme, "module": "", "made_by": None})
            if lacking:
                hub.authz.write([t for scheme in lacking for t in lists(scheme["id"])])
            for tid, src in new:
                hub._install_put(actor, "", None, "type", tid, src, tid, new=True)
            for tid, src in older:
                hub._put_version(actor, "type", tid, src, "Kept in step with Nova", "", None, "type.upgraded")
            hub._defs_reset()   # the change may go on: what is worked out next is from the types as they are now
    return [tid for tid, *_ in wanted]


def by_nova(actor: dict | None) -> dict:
    """Who writes what Nova keeps itself: the automation that asked for it, else Nova."""
    return actor if actor and actor.get("kind") == "automation" else HUB


def put(hub, brought: list[tuple[str, str, dict]], status: str = IN_FORCE) -> list[str]:
    """Records of approved types that Nova itself brings, each its type, its id and what it says, in force from the start: what an
    organization begins with, so that it has something to work by before anyone wrote or approved one. Written together. The references of
    those that were made: one that is there already stays, whatever became of it. ``status``: a draft instead, for what waits to be
    approved."""
    refs = [f"{tid}/{rid}" for tid, rid, _ in brought]
    with hub.db:
        there = hub.db.records.get_many(refs)
        new = [(hub.record_type(tid), rid, data) for (tid, rid, data), row in zip(brought, there) if row is None]
        if new:
            nobody = {"id": None}   # each is with whoever answers for the organization, from the start
            made = hub.records.create_many([
                (rt.id, hub.put_in_setup(rt, {"id": rid, **data, STATUS: status}),
                 {**hub._with_first(rt, data, nobody, None, None), **hub._with_reporter(rt, data, nobody, None, None)}) for rt, rid, data in new])
            hub._write_first_versions([(rt, rec) for (rt, *_), rec in zip(new, made)], HUB)
            for rec in made:
                hub.track.append(HUB, "record.created", f"{rec['resourceType']}/{rec['id']}", data={
                    "summary": hub.title_for_the_record(rec), PUT: hub._record_digest(rec),
                    **({"key": rec["meta"]["key"]} if (rec.get("meta") or {}).get("key") else {})})
    return [f"{rt.id}/{rid}" for rt, rid, _ in new]


def put_again(hub, ref: str, data: dict, why: str) -> None:
    """What Nova itself keeps in force says something else from now on: a version and an event of its own, as :func:`put` made the first."""
    tid, _, rid = ref.partition("/")
    rt = hub.record_type(tid)
    with hub.db:
        rec = hub.records.update(tid, rid, {**hub.records.read(tid, rid), **data, STATUS: IN_FORCE})
        hub._write_version(rt, rec, HUB, None, comment=why)
        hub.track.append(HUB, "record.updated", ref, data={"changed": sorted(data), PUT: hub._record_digest(rec)})


def in_force(hub, ref: str) -> tuple[dict, int] | None:
    """The version of the record that counts now, as its row (``version``, ``data``) and the event that put it there, or None: never put
    into force, retired since, or not covered by what is said to have put it there."""
    tid, _, rid = ref.partition("/")
    row = hub.db.record_versions.find_one({"type": tid, "id": rid, f"data.{STATUS}": {"$in": [IN_FORCE, RETIRED]}}, sort=[("version", -1)])
    if row is None or row["data"][STATUS] != IN_FORCE:
        return None
    digest, named = hub._record_digest(row["data"]), hub.refs_of(ref)
    events = hub.track.trusted({"subject": {"$in": named}, "$or": [{"action": "record.signed"}, {f"data.{PUT}": digest}]}, sort=[("seq", -1)])
    return _put_by(hub, row, named, digest, events)


def in_force_all(hub, tid: str, ids: list[str]) -> dict[str, tuple[dict, int] | None]:
    """:func:`in_force` of each of the records ``ids`` of the type ``tid``, by reference: two reads, however many they are."""
    latest: dict = {}
    for row in hub.db.record_versions.find({"type": tid, "id": {"$in": ids}, f"data.{STATUS}": {"$in": [IN_FORCE, RETIRED]}},
                                           sort=[("version", -1)]):
        latest.setdefault(row["id"], row)
    with hub.kind_changes_kept():
        named = {rid: hub.refs_of(f"{tid}/{rid}") for rid, row in latest.items() if row["data"][STATUS] == IN_FORCE}
    digests = {rid: hub._record_digest(latest[rid]["data"]) for rid in named}
    events = hub.track.trusted({"subject": {"$in": [n for names in named.values() for n in names]},
                                "$or": [{"action": "record.signed"}, {f"data.{PUT}": {"$in": list(digests.values())}}]},
                               sort=[("seq", -1)]) if named else []
    out: dict = {f"{tid}/{rid}": None for rid in ids}
    for rid, names in named.items():
        out[f"{tid}/{rid}"] = _put_by(hub, latest[rid], names, digests[rid], [ev for ev in events if ev["subject"] in names])
    return out


def _put_by(hub, row: dict, named: list[str], digest: str, events: list) -> tuple[dict, int] | None:
    """``row`` and the event of ``events`` (those of the record, the newest first) that put these very words into force, or None."""
    for ev in events:
        said = ev["data"].get("signed") or {}
        if said.get("power") == POWER and said.get("record_sha256") == digest and said.get("record") in named and hub.track.verify_signature(ev):
            return row, ev["seq"]
        if ev["data"].get(PUT) == digest and ev["actor"] == HUB["id"]:
            return row, ev["seq"]
    return None
