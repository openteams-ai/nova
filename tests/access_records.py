"""What every member of an organization may do with every record of it, found out by trying (#682): each member, a chat acting
for a person among them, opens, changes, moves, comments on and deletes each record and makes one in each place, in a
transaction that is undone, and lists and counts the records of each type. ``tests/access_matrix.py`` reads the lists of who
may do what to a type; this is about the records themselves, so it holds what a private space keeps from someone too.

It asks nothing of how the answer is worked out: only the calls a page, the API and a tool make. So the same table can be made
with the code of before a change and with the code of after it, and the two compared (``tests/test_access_same.py``)."""
from __future__ import annotations

from conftest import M
from nova.live import Live

ACTS = ("view", "edit", "move", "comment", "delete")


class _Undone(Exception):
    """Raised to undo what was tried."""


def _tried(hub, act) -> str:
    """What came of ``act()``, which is then undone: ``yes``; ``no``, it is not theirs to do; or ``not now``, it is refused for
    another reason, whoever asks (its state, a field that is missing)."""
    from nova.hub import Denied, HubError, NotFound
    try:
        with hub.db:
            act()
            raise _Undone
    except _Undone:
        return "yes"
    except (Denied, NotFound):   # (one they may not open can answer as none does)
        return "no"
    except HubError:
        return "not now"


def _change(hub, rec: dict) -> dict:
    """A change anyone who may write the record can make: a word more in the first line of text it holds."""
    from nova import schema
    rt = hub.record_type(rec["resourceType"])
    for f in rt.fields:
        v = rec.get(f["path"])
        if f["type"] == "text" and isinstance(v, str) and v and not f.get("choices") and not f.get("identifier"):
            return schema.put({}, f["path"], v + " again")
    return {}


def _acts(hub, member: dict, ref: str, rec: dict) -> dict:
    rt = hub.type_for(hub.record_type(rec["resourceType"]), rec)
    to = next((t["to"] for t in (rt.lifecycle or {}).get("transition", []) if rt.state_of(rec) in t["from"]
               and t["to"] not in (rt.lifecycle.get("gone") or [])), None)
    out = {"view": lambda: hub.read_record(member, ref),
           "edit": lambda: hub.update_record(member, ref, _change(hub, rec)),
           "comment": lambda: Live(hub).comment(member, ref, "Looks right to me."),
           "delete": lambda: hub.delete_record(member, ref, "Made by mistake")}
    if to:
        out["move"] = lambda: hub.move_record(member, ref, to, comment="On it goes")
    return out


def members_of(hub) -> list[tuple[str, dict, str]]:
    """Everyone the table is about: ``(name, member, chat)``; ``chat``: the client of a model acting for them, or none."""
    everyone = sorted(hub.members(), key=lambda m: m["id"])
    return [(m["id"], M(hub, m["id"]), "") for m in everyone] + \
           [(f"{m['id']} by a chat", M(hub, m["id"]), "a-chat") for m in everyone if m["kind"] == "person"]


def table(hub, records: dict[str, str], places: dict[str, tuple[str, dict]]) -> dict[str, dict]:
    """``{member: {act: {outcome: [names]}}}``. ``records``: a name for each record's reference; ``places``: a name for each
    record to make, with its type and what it says. An act nobody is told ``yes`` or ``not now`` for is left out: it is a no."""
    from nova import acting
    of_members = set(hub.member_kind_types().values())
    kinds = sorted({"Member" if (t := r.split("/", 1)[0]) in of_members else t for r in records.values()})   # (asked for by the type of them all, as it was)
    stored = {name: hub.records.read(*ref.split("/", 1)) for name, ref in records.items()}
    named = {ref: name for name, ref in records.items()}

    def of(member: dict) -> dict:
        got: dict[str, dict[str, list[str]]] = {}
        for name, ref in records.items():
            for act, do in _acts(hub, member, ref, stored[name]).items():
                got.setdefault(act, {}).setdefault(_tried(hub, do), []).append(name)
        for name, (rtype, data) in places.items():
            got.setdefault("create", {}).setdefault(_tried(hub, lambda: hub.create_record(member, rtype, dict(data))), []).append(name)
        for t in kinds:
            def rows():
                found = hub.search_records(member, t, limit=None)
                return [r for r in found if not ((r.get("meta") or {}).get("withheld") or {}).get("scope")]
            if _tried(hub, rows) == "yes":
                seen = {f"{r['resourceType']}/{r['id']}" for r in rows()}
                got.setdefault("listed", {})[t] = sorted(named[r] for r in seen if r in named)
                got.setdefault("counted", {})[t] = hub.count_records(member, t)
        return {act: {k: v for k, v in found.items() if k != "no"} for act, found in got.items()}
    out = {}
    for name, member, chat in members_of(hub):
        if chat:
            with acting.acting_for(hub, member, chat) as held:
                out[name] = of(held)
        else:
            out[name] = of(member)
    return out
