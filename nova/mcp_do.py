"""The changes that have no tool of their own, over MCP (#790): *what can be done here*, *do it* and *remove it*, each by the
one list (``nova/doable.py``) and each through the Hub function the page calls, so what the page refuses is refused here in
its words. A person's tools, and a model's acting for one, never an agent's."""

from __future__ import annotations

from . import acting, doable, mcp_names, space_starts
from .hub import HubError, Invalid, NotFound

CALLS = ("doable", "do", "remove")
NO_WORK = "there is no such work"
_HOW = {"do": "do_it", "remove": "remove_it"}


def tools(obj, read: dict, write: dict, change: dict) -> list[dict]:
    of = {"type": "string", "maxLength": 200, "description": "a record (its key, its name or Type/id) or a piece of work's id"}
    given = {"type": "object", "description": "what the action needs, by name, as what_can_be_done says"}

    def one(how: tuple, name: str, title: str, words: str, hint: dict, required: list):
        ids = [e.id for e in doable.ENTRIES if e.how == how]
        return {"name": name, "title": title, "description": words,
                "inputSchema": obj({"action": {"type": "string", "enum": ids, "description": "the action's id"}, "of": of, "with": given},
                                   required),
                "annotations": {**hint, "title": title}, "_call": (how[0], None)}
    return [
        {"name": "what_can_be_done", "title": "What can be done here",
         "description": "What you may do now, beyond the other tools, to a record or a piece of work, and what each needs. "
                        "Without of: what is your own, such as notices to tick off.",
         "inputSchema": obj({"of": of}), "annotations": {**read, "title": "What can be done here"}, "_call": ("doable", None)},
        one(doable.DO, "do_it", "Do it", "Do one of the actions what_can_be_done lists for do_it.", write, ["action"]),
        one(doable.REMOVE, "remove_it", "Remove it",
            "Stop or remove: one of the actions what_can_be_done lists for remove_it. Ask the person first.", change, ["action"])]


def _run_of(hub, member: dict, said: str) -> dict | None:
    """The run ``said`` names, or NotFound where the member is told nothing of it; None where it names no run."""
    if "/" in said or hub.db.runs.get(said) is None:
        return None
    run = hub.engine.run(said)
    if acting.hides_run(hub, member, run) or space_starts.kept(hub, member, run):
        raise NotFound(NO_WORK)
    return run


def _record(hub, member: dict, said: str) -> str:
    names = mcp_names.Names(hub, member)
    ref = names.record("of", said, ["*"])
    names.done()
    return ref


def _offered(hub, member: dict, entry, thing, of: str | None) -> dict | None:
    """One action as it is listed, or None where the member may not do it to ``thing`` now."""
    try:
        choices = entry.may(hub, member, thing)
    except HubError:   # what they are refused is not offered
        return None
    if choices is None:
        return None
    needs = [{"name": n.name, "kind": n.kind, "words": n.words, "required": n.required,
              **({"choices": choices[n.name]} if n.name in choices else {})} for n in entry.needs]
    return {"action": entry.id, "title": entry.title, "says": entry.words, "tool": _HOW[entry.how[0]],
            **({"of": of} if of else {}), "needs": needs}


def _listing(hub, member: dict, said: str) -> dict:
    ours = [e for e in doable.ENTRIES if e.how[0] in _HOW]
    out, more = [], []
    if not said:
        out = [_offered(hub, member, e, None, None) for e in ours if e.about == doable.ORGANIZATION]
        if acting.notices_for_model(hub, member)["more"]:
            more.append(acting.SOME_NOTICES)
    else:
        run = _run_of(hub, member, said)
        if run is None:
            ref = _record(hub, member, said)
            hub.read_record(member, ref)   # refused as opening it is
            out = [_offered(hub, member, e, ref, ref) for e in ours if e.about == doable.RECORD]
            runs = [hub.engine.run(r["_id"]) for r in hub.db.runs.find({"record": ref, "status": "running"}, fields=["_id"])]
            runs = [r for r in runs if not acting.hides_run(hub, member, r) and not space_starts.kept(hub, member, r)]
        else:
            runs = [run]
        out += [_offered(hub, member, e, r, r["id"]) for r in runs for e in ours if e.about == doable.WORK]
    out = [x for x in out if x]
    text = f"{len(out)} action{'' if len(out) == 1 else 's'}" + (f": {', '.join(x['action'] for x in out)}" if out else "")
    return {"actions": out, "_text": " ".join([text + ".", *more])}


def run(hub, member: dict, what: str, a: dict) -> dict:
    said = str(a.get("of") or "").strip()
    if member.get("kind") != "person":
        raise Invalid("a person's chat does this")
    if what == "doable":
        return _listing(hub, member, said)
    entry = doable.BY_ID[a["action"]]
    given = a.get("with") or {}
    if unknown := [k for k in given if k not in {n.name for n in entry.needs}]:
        raise Invalid("the arguments have problems", [f"with.{k}: is not something {entry.id} takes" for k in unknown])
    if missing := [n.name for n in entry.needs if n.required and given.get(n.name) in (None, "", [])]:
        raise Invalid("the arguments have problems", [f"with.{k}: is required" for k in missing])
    thing = None
    if entry.about != doable.ORGANIZATION:
        if not said:
            raise Invalid("the arguments have problems", ["of: is required"])
        if entry.about == doable.WORK:
            thing = _run_of(hub, member, said)
            if thing is None:
                raise NotFound(NO_WORK)
        else:
            thing = _record(hub, member, said)
            hub.read_record(member, thing)   # refused as opening it is, before anything is asked
    out = entry.run(hub, member, thing, given)
    if "question" in out:   # the page asks first: nothing is done until the answer comes back
        then = f" Ask the person; if they agree, call again with the same arguments and confirm {out['confirm']!r}." if "confirm" in out else ""
        return {"done": False, **out, "_text": out["question"] + then}
    if "link" in out:   # a person's own to press, on the page
        said = out.pop("said")
        return {"done": False, **out, "_text": f"{said} {out['link']}"}
    if entry.about == doable.WORK:   # a model's words went into the work: the records it is about say so
        from .mcp import _mark_run
        _mark_run(hub, member, hub.engine.run(thing["id"]))
    words = out.pop("said", "done")
    return {"done": True, **out, "_text": words[:1].upper() + words[1:]}
