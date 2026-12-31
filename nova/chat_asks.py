"""A chat's request that waits for one yes (#790): what decides who may see or do something, and what changes the organization's own
settings, is not done by a chat, also where its page would do it at once. ``do_it`` keeps what was asked (``make``), and it holds only
once a person presses Yes on the page it is about, signed in there. Yes calls the same Hub function the page calls, as whoever pressed it,
so every check is made then. What is already a proposal on its page stays that proposal, and none of this.

An ask is dead, shown to nobody and pressed by nobody, once what it is about or the rights it was worked out from changed
(its fingerprint), whoever's chat asked may no longer do it, or ``DAYS`` days have passed. No agent makes one."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import acting, approved, gates, specification_set, specifications
from .db import utcnow
from .hub import Conflict, Denied, HubError, Invalid, NotFound, member_ref

DAYS = 14
WAITS = "It waits for somebody to say yes on this page; nothing has changed:"
ADDS = ("id", "name", "kind", "roles", "sponsor")


@dataclass(frozen=True)
class Kind:
    title: str
    target: object      # (args) -> what it is one ask of: a repeat replaces it
    about: object       # (args) -> the path of the page it waits on
    refusal: object     # (hub, person, args) -> why that person could not do it on the page, or None
    state: object       # (hub, args) -> what it was worked out from, as data
    apply: object       # (hub, person, args) -> does it, as that person


def _group_people(hub, groups) -> dict:
    return {g: sorted(sub for _, _, sub in hub.authz.read(obj=f"group:{g}", relation="member")) for g in groups}


def _limit_refusal(hub, who, a):
    ref = a["ref"]
    if a["lift"]:
        told = hub.limits_told(who, ref)
        if not told.may:
            return "You may not change this record, so you may not limit it."
        return None if getattr(told, a["kind"]) else "There is no such limit on it."
    got = hub.limit_refusal(who, ref, a["kind"], a["people"], a["groups"])
    return "; ".join(got) if got else None


def _limit_state(hub, a):
    ref = a["ref"]
    row = hub.db.records.get(ref) or {}
    above = [hub.db.records.get(x) or {} for x in [row.get("limit")] if x]
    held = [r.get("limits") or {} for r in (row, *above)]
    on = sorted({*a["groups"], *(g for h in held for x in h.values() for g in x["groups"])})
    rec = hub.records.read(*ref.split("/", 1)) or {}
    spec = specifications.followed(hub, specifications.PERMISSIONS, rec)
    said = hub.records.read(*spec.split("/", 1)) if "/" in spec else None
    return [held, _group_people(hub, on), rec.get("owned_by"), (rec.get("meta") or {}).get("versionId"), spec, ((said or {}).get("meta") or {}).get("versionId")]


def _limit_apply(hub, who, a):
    now = getattr(hub.limits_told(who, a["ref"]), a["kind"])
    seen = now.at if now else ""
    if a["lift"]:
        hub.lift_limit(who, a["ref"], a["kind"], a["why"], seen=seen)
    else:
        hub.set_limit(who, a["ref"], a["kind"], a["people"], a["groups"], a["why"], seen=seen)


def _member(hub, mid) -> dict:
    """The member as they stand, with the groups they hold; {} for none."""
    return hub.member(mid) if hub.db.members.get(mid) else {}


def _manages(hub, who) -> bool:
    return hub.can(who, "member_admin", "organization:main")


def _groups_refusal(hub, who, a):
    if not _manages(hub, who) and not hub.is_policy_owner(who):
        return f"{who['name']} may not change groups"
    if a["member"] == who["id"]:
        return "nobody changes their own groups"
    if bad := [g for g in a["roles"] if not hub.db.roles.get(g)]:
        return f"there is no group {', '.join(bad)}"
    return None


def _member_state(hub, a):
    m = _member(hub, a["member"])
    groups = sorted({*(m.get("roles") or []), *a.get("roles", [])})
    return [m.get("roles"), m.get("status"), m.get("sponsor"), _group_people(hub, groups), sorted(hub.privileged_roles())]


def _status_refusal(hub, who, a):
    target = _member(hub, a["member"])
    if not target:
        return "there is no such member"
    if not (_manages(hub, who) or target.get("sponsor") == who["id"] and a["status"] == "disabled"):
        return f"{who['name']} may not {'disable' if a['status'] == 'disabled' else 'enable'} {target.get('name')}"
    if (target.get("status") == "active") == (a["status"] == "active"):
        return f"{target.get('name')} is {'on' if a['status'] == 'active' else 'off'} already"
    return None


def _sponsor_refusal(hub, who, a):
    target = _member(hub, a["member"])
    if not _manages(hub, who):
        return f"{who['name']} may not change a sponsor"
    if target.get("kind") == "person":
        return "people do not have sponsors"
    return hub.sponsor_refusal(hub.member(a["sponsor"]))


def _add_refusal(hub, who, a):
    if not _manages(hub, who):
        return f"{who['name']} may not add members"
    if _member(hub, a["id"]):
        return f"there is a member {a['id']} already"
    if bad := [g for g in a["roles"] if not hub.db.roles.get(g)]:
        return f"there is no group {', '.join(bad)}"
    return None


def _settings_refusal(hub, who, a):
    if not hub.is_policy_owner(who):
        return f"{who['name']} may not change the organization's settings"
    if bad := [k for k in a["changes"] if k not in hub.organization_editable() or k in hub.ORGANIZATION_PROPOSED or k in hub.declared_groups()]:
        return f"{', '.join(bad)} is not a setting that is changed at once"
    return None


def _space_refusal(hub, who, a):
    hub.space_permissions_asked(who, a["ref"], a["to"], None, a["move"], {})
    return None


def _versions(hub, refs) -> list:
    return [[r, ((hub.records.read(*r.split("/", 1)) or {}).get("meta") or {}).get("versionId"),
             (hub.records.read(*r.split("/", 1)) or {}).get(approved.STATUS)] for r in refs]


def _space_state(hub, a):
    specs = [x for x in (hub.followed_choice(a["ref"]), a["to"]) if "/" in x]
    return _versions(hub, [a["ref"], *specs, *(p for x in specs if x.startswith(f"{specifications.SPACE}/")
                                               for p in specification_set.named(hub, x).values())])


class Undone(Exception):
    """What was only tried: raised so that its transaction is undone."""

    def __init__(self, got) -> None:
        self.got = got


def tried(hub, who: dict, parts: list[dict], tell=None):
    """``tell`` (a function of the space specification's reference) of a set as it would be if ``who`` wrote it; nothing is kept."""
    def body():
        ref = specification_set.write_new(hub, who, parts)
        specification_set.send(hub, who, ref)
        raise Undone(tell(ref) if tell else None)
    try:
        with gates.quietly(not_asked=True):
            hub.db.atomic(body)
    except Undone as done:
        return done.got


def _set_refusal(hub, who, a):
    tried(hub, who, a["parts"])
    return None


def _set_state(hub, a):
    """The specifications that are there which the parts name."""
    def named(value):
        if isinstance(value, dict):
            if set(value) == {"reference"}:
                yield str(value["reference"])
            for v in value.values():
                yield from named(v)
        elif isinstance(value, list):
            for v in value:
                yield from named(v)
    return _versions(hub, sorted({r for p in a["parts"] for r in named(p["data"]) if "/" in r}))


def _set_apply(hub, who, a):
    def body():
        ref = specification_set.write_new(hub, who, a["parts"])
        for p in specification_set.send(hub, who, ref):
            hub.track.append(who, WRITTEN, p, data={"by_chat_of": a["chat_of"], "content": specification_set.content(hub, p),
                                                    "set": ref, "why": a["why"]})
        return ref
    return f"/specification-sets/{hub.db.atomic(body).partition('/')[2]}"


WRITTEN = "specification.written_in_chat"


def _team(a) -> str:
    return f"/team/{a['member']}"


KINDS = {
    "limit": Kind("Who may see or change it", lambda a: f"{a['ref']}|{a['kind']}", lambda a: f"/records/{a['ref']}",
                  _limit_refusal, _limit_state, _limit_apply),
    "groups": Kind("Groups", lambda a: a["member"], _team, _groups_refusal, _member_state,
                   lambda hub, who, a: hub.set_roles(who, a["member"], a["roles"])),
    "status": Kind("Switch on or off", lambda a: a["member"], _team, _status_refusal, _member_state,
                   lambda hub, who, a: hub.set_status(who, a["member"], a["status"], a["reason"])),
    "sponsor": Kind("Sponsor", lambda a: a["member"], _team, _sponsor_refusal, _member_state,
                    lambda hub, who, a: hub.set_sponsor(who, a["member"], a["sponsor"])),
    "add": Kind("Add a member", lambda a: a["id"], lambda a: "/team", _add_refusal,
                lambda hub, a: [bool(_member(hub, a["id"])), _group_people(hub, a["roles"]), sorted(hub.privileged_roles())],
                lambda hub, who, a: hub.add_member(who, {k: a[k] for k in ADDS if a.get(k)})),
    "settings": Kind("Organization settings", lambda a: ",".join(sorted(a["changes"])), lambda a: "/settings/organization",
                     _settings_refusal, lambda hub, a: {k: hub.organization.get(k) for k in a["changes"]},
                     lambda hub, who, a: hub.set_organization(who, a["changes"])),
    "space": Kind("What holds in a space", lambda a: a["ref"], lambda a: f"/records/{a['ref']}", _space_refusal, _space_state,
                  lambda hub, who, a: hub.propose_space_permissions(who, a["ref"], a["to"], a["note"], None, a["move"], {})),
    "specset": Kind("A space specification and what it names", lambda a: ",".join(sorted(p["id"] + "=" + str(p["data"].get("name")) for p in a["parts"])),
                    lambda a: "/asks/{ask}", _set_refusal, _set_state, _set_apply),
}


def _mark(hub, kind: str, args: dict) -> str:
    return hashlib.sha256(json.dumps(KINDS[kind].state(hub, args), sort_keys=True, default=str).encode()).hexdigest()


def _could(hub, person: dict, kind: str, args: dict) -> str | None:
    """Why ``person``, at a page of their own, could not do it, or None. A question only: nothing is written in it."""
    try:
        with acting.asking_for_themselves(hub, person) as who:
            return KINDS[kind].refusal(hub, who, args)
    except HubError as exc:
        return str(exc)


def make(hub, member: dict, kind: str, args: dict) -> str:
    """Keep what the chat of ``member`` asked, and give the page it waits on. Refused as that page refuses the person; a chat of a
    person alone makes one. The same thing asked again replaces it."""
    got = acting.current()
    if member.get("kind") != "person" or not got or got[0] != member["id"]:
        raise Denied("only a person's own chat asks this")
    person = hub.member(member["id"])
    if why := _could(hub, person, kind, args):
        raise Denied(why)
    spec = KINDS[kind]
    target = spec.target(args)
    aid = f"ask-{secrets.token_hex(8)}"
    about = spec.about(args).replace("{ask}", aid)   # what has no page yet may wait on one of its own
    with hub.db:
        hub.db.chat_asks.delete({"by": member["id"], "kind": kind, "target": target})
        hub.db.chat_asks.insert({"_id": aid, "kind": kind, "target": target, "by": member["id"],
                                 "client": got[1], "args": args, "about": about, "ref": args.get("ref"),
                                 "at": utcnow(), "mark": _mark(hub, kind, args)})
    return about


def alive(hub, row: dict) -> bool:
    asker = hub.db.members.get(row["by"])
    if not asker or asker.get("status") != "active" or row["kind"] not in KINDS:
        return False
    if datetime.fromisoformat(utcnow().replace("Z", "+00:00")) - datetime.fromisoformat(row["at"].replace("Z", "+00:00")) > timedelta(days=DAYS):
        return False
    try:
        return row["mark"] == _mark(hub, row["kind"], row["args"]) and not _could(hub, hub.member(row["by"]), row["kind"], row["args"])
    except HubError:
        return False


def waiting(hub, viewer: dict, about: str | None = None) -> list[dict]:
    """The asks of ``viewer``'s own chat that they, on a page, could say yes to: all of them, or those of one page. Nothing for a chat, and
    nobody answers what another person's chat asked: whoever says yes is the author, who then doesn't approve it."""
    if viewer.get("kind") != "person" or acting.is_model(viewer):
        return []
    rows = hub.db.chat_asks.find({"by": viewer["id"], **({"about": about} if about else {})}, sort=[("at", 1)])
    return [r for r in rows if alive(hub, r) and not _could(hub, viewer, r["kind"], r["args"])]


def answer(hub, viewer: dict, aid: str, yes: bool) -> str:
    """Yes or No, pressed on the page by the person whose chat asked, signed in there. Returns the page to show next: the one it was about, or the
    one a kind gives for what it made."""
    if not acting.is_at_a_page(viewer):
        raise Denied("This is answered by a person who is signed in on a page of Nova's: not with a token and not by a tool.")
    row = hub.db.chat_asks.get(aid)
    if not row or row["by"] != viewer["id"] or _could(hub, viewer, row["kind"], row["args"]):
        raise NotFound("there is no such request")
    if not alive(hub, row):
        raise Conflict("What this was asked about has changed, or it waited too long: ask again.")
    if not hub.db.chat_asks.delete({"_id": aid}):
        raise NotFound("there is no such request")
    made = None
    if yes:
        try:
            made = KINDS[row["kind"]].apply(hub, viewer, row["args"])
        except (Denied, Invalid, Conflict):
            hub.db.chat_asks.insert(row)   # refused: it waits still
            raise
        subject = row["ref"] or member_ref(row["args"].get("member") or row["args"].get("id") or viewer["id"])
        hub.track.append(viewer, "access.asked_in_chat", subject, data={"by_chat_of": row["by"], "client": row["client"], "what": row["kind"]})
    return made if isinstance(made, str) and made.startswith("/") else row["about"]
