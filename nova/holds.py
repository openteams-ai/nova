"""Who decides an agent's held high-risk work: somebody who may open the record it is about, asked each time the hold is made or looked
at and kept nowhere else. That is whom it was given to (the agent's sponsor); where none of those may open it, whoever else may sponsor
the agent and may. With nobody at all, the group that may sponsor it sees that a hold waits, and not what it holds."""
from __future__ import annotations

from . import schema, space_starts
from .groups import SPONSORS

NOT_OPEN = "you may not open what it is about, so you do not decide what the agent wants to write there"


def shut(hub, member: dict, run: dict) -> bool:
    """Whether ``member`` may not open the record the run is about."""
    ref = str(run.get("record") or "")
    return space_starts.kept(hub, member, run) or "/" in ref and (hub.closed_record(member, ref) or hub.kept_from(member, ref, reaching=True))


def asked(hub, item: dict, run: dict) -> list[str]:
    """The people the hold ``item`` asks now."""
    given = ([hub.db.members.get(item["assignee"])] if item.get("assignee")
             else hub.active_holders(item["role"], persons_only=True) if item.get("role") else [])
    theirs = [m["id"] for m in given if m and m["status"] == "active" and not shut(hub, m, run)]
    if theirs or not run.get("record"):
        return theirs
    agent = (hub.db.items.get((item.get("output") or {}).get("holds")) or {}).get("claimed_by")
    return [m["id"] for m in hub.group_members(SPONSORS)
            if m["status"] == "active" and m["kind"] == "person" and not shut(hub, m, run) and not hub.reach_beyond(m, agent)]


def waits_for(hub, member: dict, item: dict, run: dict) -> bool:
    """Whether ``member``, who may sponsor, is to see that this open hold waits because nobody can decide it."""
    return (item["kind"] == "hold" and item["status"] == "open" and member.get("kind") == "person"
            and hub.may_sponsor(member["id"]) and not asked(hub, item, run))


def waiting(hub) -> list[str]:
    """For the policy owners: whose work waits for somebody who may open what it is about, by the agent and the kind of record only."""
    said = []
    for row in hub.db.items.find({"status": "open", "kind": "hold"}, sort="n"):
        run = hub.engine.run(row["run_id"])
        if asked(hub, row, run):
            continue
        agent = (hub.db.items.get((row.get("output") or {}).get("holds")) or {}).get("claimed_by")
        rt = hub.record_type(str(run.get("record") or "").partition("/")[0])
        who = (hub.db.members.get(agent or "") or {}).get("name") or "An agent"
        said.append(f"{who}'s work on {schema.a_an(schema.mid_sentence(rt.label)) if rt else 'a record'} waits for somebody who may open it")
    return list(dict.fromkeys(said))
