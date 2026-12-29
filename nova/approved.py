"""A record that counts once it is approved: what a definition is (a proposal, an approval by a second policy owner, a version in force
beside the draft of the next), for the kinds of definition that are records (a drawing, ``nova/drawings.py``; a specification,
``nova/specifications.py``). One way for all of them.

Its lifecycle is draft, in review, in force, retired (:func:`lifecycle`). The move into force is signed, and the signature is a power's
(:func:`signature`, ``Hub.approve_record``): a policy owner who did not write it. A change is a new version, and the one in force counts
until the new one is approved.

Which version counts is decided here and nowhere else, from the track and not from what the record says it is: :func:`in_force` is the
newest version that was put into force, if a power's signature covers exactly what it says, or Nova itself wrote it (:func:`put`: what
an organization starts with), and none once it is retired. What an automation or an own action writes as "in force" counts for nothing.

The types are Nova's own, made in an organization once it uses them (:func:`keep_type`).
"""
from __future__ import annotations

DRAFT, REVIEW, IN_FORCE, RETIRED = "draft", "review", "in-force", "retired"
STATUS = "status"
POWER = "policy_owner"
HUB = {"id": "hub", "kind": "automation", "name": "Nova"}
PUT = "put_in_force"   # on the event of Nova's own write (:func:`put`): the digest of what it wrote


def lifecycle(meaning: str, needs=()) -> dict:
    """The lifecycle of a type whose records are approved this way. ``needs``: the fields it is sent for review with."""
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


def signature(meaning: str) -> list[dict]:
    return [{"meaning": meaning, "power": POWER, "states": [REVIEW]}]


def opened(scheme: str) -> tuple:
    """Nova's own entries for such a type's scheme: everyone reads and writes one, for what makes it count is the approval. An agent is
    not in ``everyone``. No overlay gives or takes them away (``Hub._is_grant_tuple``); an organization changes the lists in Settings."""
    return tuple((f"scheme:{scheme}", rel, "group:everyone#member") for rel in ("viewer", "creator", "editor", "mover"))


def keep_type(hub, actor: dict, tid: str, src: str, scheme: dict) -> bool:
    """The type ``tid`` with the text ``src``, its access ``scheme`` (``id``, ``name``, ``description``) and who may read and write it, in
    force: made once, and its text kept in step with Nova's own until the organization changes it. Idempotent. False: two policy owners
    retired it, and Nova does not bring it back."""
    table, col = hub.KINDS["type"]
    row = hub._active_row("type", tid)
    if row is None and hub.db[table].exists({col: tid}):
        return False
    ours = row is not None and not row.get("module") and row["source"] != src and row.get("author") == actor["id"]   # an older text of Nova's own
    there = hub.db.data_classes.get(scheme["id"]) is not None
    if row is not None and there and not ours:
        return True
    with hub._definitions_change():
        if not there:
            hub.db.data_classes.insert({"_id": scheme["id"], **scheme, "module": "", "made_by": None})
            hub.authz.write(list(opened(scheme["id"])))
        if row is None:
            hub._install_put(actor, "", None, "type", tid, src, tid)
        elif ours:
            hub._put_version(actor, "type", tid, src, "Kept in step with Nova", "", None, "type.upgraded")
    return True


def by_nova(actor: dict | None) -> dict:
    """Who writes what Nova keeps itself: the automation that asked for it, else Nova."""
    return actor if actor and actor.get("kind") == "automation" else HUB


def put(hub, tid: str, rid: str, data: dict) -> str:
    """A record of an approved type that Nova itself brings, in force from the start: what an organization begins with, so that it has
    something to work by before anyone wrote or approved one. Its reference. Nothing when it is there already, whatever became of it."""
    ref = f"{tid}/{rid}"
    if hub.records.read(tid, rid) is not None:
        return ref
    rt = hub.record_type(tid)
    with hub.db:
        rec = hub.records.create(tid, {"id": rid, **data, STATUS: IN_FORCE})
        hub._write_version(rt, rec, HUB, None)
        hub.track.append(HUB, "record.created", ref, data={"summary": hub.title_for_the_record(rec), PUT: hub._record_digest(rec),
                                                           **({"key": rec["meta"]["key"]} if (rec.get("meta") or {}).get("key") else {})})
    return ref


def in_force(hub, ref: str) -> tuple[dict, int] | None:
    """The version of the record that counts now, as its row (``version``, ``data``) and the event that put it there, or None: never put
    into force, retired since, or not covered by what is said to have put it there."""
    tid, _, rid = ref.partition("/")
    row = hub.db.record_versions.find_one({"type": tid, "id": rid, f"data.{STATUS}": {"$in": [IN_FORCE, RETIRED]}}, sort=[("version", -1)])
    if row is None or row["data"][STATUS] != IN_FORCE:
        return None
    digest, named = hub._record_digest(row["data"]), hub.refs_of(ref)
    for ev in hub.track.trusted({"subject": {"$in": named}, "$or": [{"action": "record.signed"}, {f"data.{PUT}": digest}]}, sort=[("seq", -1)]):
        said = ev["data"].get("signed") or {}
        if said.get("power") == POWER and said.get("record_sha256") == digest and said.get("record") in named and hub.track.verify_signature(ev):
            return row, ev["seq"]
        if ev["data"].get(PUT) == digest and ev["actor"] == HUB["id"]:
            return row, ev["seq"]
    return None
