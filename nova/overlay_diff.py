"""When an overlay upgrade says something different about what the organization has already changed under Settings.

The organization's own version always stands over the overlay's, so an upgrade never overwrites it. Where the upgrade changes
the very thing the organization changed, a policy owner is shown both and decides: a proposal of kind ``overlay`` (one per
thing, keyed by what it is), which a second policy owner approves to take the overlay's version, dropping the organization's
own. Declining it keeps the organization's.

This is the one place that does it, so that every kind of setting kept apart from its overlay (models off the premises, the
internet tools of an agent; roles and the rest where they are kept the same way) uses it: a *finder* looks over the settings of
one kind, given the pack settings before and after the upgrade, and returns what changed under what the organization holds, as
``{"what": <kind>, "id": <what it is>, "title", "lines"}``; a *taker* of the same ``what`` drops the organization's version
when the proposal is approved. Register both with :func:`register`.

Mixed into nothing: called from ``Hub._upgrade_pack_in`` (:func:`propose_changes`) and ``Hub._apply_overlay`` (:func:`take`).
"""
from __future__ import annotations

from .setup_flow import RULES

FINDERS: dict = {}
TAKERS: dict = {}


def register(what: str, finder, taker) -> None:
    """``finder(hub, before, after)`` -> list of ``{"what", "id", "title", "lines"}``; ``taker(hub, actor, payload)``."""
    FINDERS[what] = finder
    TAKERS[what] = taker


def propose_changes(hub, actor: dict, before: dict, after: dict) -> list[dict]:
    """After an upgrade put ``after`` (the pack's settings, as ``Hub._pack_config`` gives them) into force over ``before``:
    a proposal for each thing the organization changed here that the upgrade changed too. Returns the proposals' rows."""
    out = []
    for what, find in sorted(FINDERS.items()):
        for diff in find(hub, before, after):
            payload = {"what": what, "id": diff["id"], "title": diff["title"], "lines": diff["lines"]}
            out.append(hub._policy_propose(
                actor, "overlay", f"{what}:{diff['id']}", payload, "An upgrade of the overlay changes it",
                f"The overlay upgrade: {diff['title']}",
                f"The overlay's upgrade changes something this organization changed under Settings. Its own version stands "
                f"until {hub.approver_of(RULES)} approves taking the overlay's, on Settings under Where data goes.",
                "/settings/data-location"))
    return out


def take(hub, actor: dict, payload: dict) -> None:
    """Approving the proposal: the overlay's version replaces the organization's own."""
    TAKERS[payload["what"]](hub, actor, payload)


# ------------------------------------------------------------------------------------------------ models off the premises
def _hosted_words(e: dict | None) -> str:
    if not e:
        return "not listed"
    return f"{e.get('provider', '')}, {e.get('region', '')}; " + ("may be given files" if e.get("files") else "is given no files")


def _hosted(models: dict | None, agent: str, spec: str) -> dict | None:
    from .pack import hosted_for
    return hosted_for({"hosted": (models or {}).get("hosted") or []}, agent).get(spec)


def _hosted_finder(hub, before: dict, after: dict) -> list[dict]:
    from .hub import member_ref  # noqa: F401
    stopped = hub.hosted_stopped()
    pairs = set(stopped) | {r["_id"] for r in hub.db.hosted_listings.find({})}
    out = []
    for lid in sorted(pairs):
        agent, _, spec = lid.partition("|")
        old, new = _hosted(before.get("models"), agent, spec), _hosted(after.get("models"), agent, spec)
        if old is None or old == new:
            continue   # the overlay never listed it, or said the same
        if new is None:   # it no longer lists it: a stop has nothing left to stop, a listing made here stands alone
            if lid in stopped:
                hub.db.set_setting(hub.HOSTED_STOPPED, sorted(stopped - {lid}))
            continue
        mine = hub.db.hosted_listings.get(lid)
        ours = "stopped here" if lid in stopped else _hosted_words({"provider": mine["provider"], "region": mine["region"],
                                                                     "files": mine.get("files")})
        who = hub.member_name_of(agent)
        out.append({"id": lid, "title": f"The overlay changes how {who} uses {spec}",
                    "lines": [f"The overlay now says: {_hosted_words(new)} (it said: {_hosted_words(old)}).",
                              f"Here, under Settings: {ours}. That stands until this is approved.",
                              "Approving puts the overlay's version in force and drops the one made here."]})
    return out


def _hosted_taker(hub, actor: dict, payload: dict) -> None:
    from .hub import member_ref
    lid = payload["id"]
    hub.db.set_setting(hub.HOSTED_STOPPED, sorted(hub.hosted_stopped() - {lid}))
    if hub.db.hosted_listings.get(lid) is not None:
        hub.db.hosted_listings.delete({"_id": lid})
    hub.track.append(actor, "agent.hosted_overlay_taken", member_ref(lid.partition("|")[0]),
                     data={"spec": lid.partition("|")[2], "approved_by": actor["id"]})


# ------------------------------------------------------------------------------------------------ internet, agent by agent
def _slice(table: dict | None, aid: str) -> dict:
    t = table or {}
    return {"web": aid in (t.get("agents") or []), "only": (t.get("only") or {}).get(aid),
            "comments": aid in (t.get("comments") or []),
            "mcp": sorted(x["id"] for x in t.get("mcp") or [] if aid in x["agents"])}


def _slice_words(sl: dict) -> str:
    if not sl["web"]:
        return "no internet access"
    return ("may read the internet with: " + (", ".join(sl["only"]) if sl["only"] else "all it is given")
            + ("; answers mentions" if sl["comments"] else "; does not answer mentions"))


def _internet_finder(hub, before: dict, after: dict) -> list[dict]:
    local = (hub.db.get_setting(hub.INTERNET_LOCAL, {}) or {}).get("agents") or {}
    out = []
    for aid in sorted(local):
        old, new = _slice(before.get("internet"), aid), _slice(after.get("internet"), aid)
        if old == new:
            continue
        out.append({"id": aid, "title": f"The overlay changes what {hub.member_name_of(aid)} may read on the internet",
                    "lines": [f"The overlay now says: {_slice_words(new)} (it said: {_slice_words(old)}).",
                              f"Here, under Settings: {hub.internet_words(aid)}. That stands until this is approved.",
                              "Approving puts the overlay's version in force and drops the one made here."]})
    return out


def _internet_taker(hub, actor: dict, payload: dict) -> None:
    from .hub import member_ref
    aid = payload["id"]
    local = dict(hub.db.get_setting(hub.INTERNET_LOCAL, {}) or {})
    agents = dict(local.get("agents") or {})
    agents.pop(aid, None)
    local["agents"] = agents
    pinned = (hub.db.get_setting("pack_config") or {}).get("internet") or {}
    table = hub._internet_with_local(pinned, local)
    hub._check_internet_table(aid, table)   # the overlay's own version is held to the same checks
    hub.db.set_setting(hub.INTERNET_LOCAL, local)
    hub.pack.internet = table
    hub.track.append(actor, "internet.overlay_taken", member_ref(aid), data={"approved_by": actor["id"]})


register("hosted", _hosted_finder, _hosted_taker)
register("internet_agent", _internet_finder, _internet_taker)
