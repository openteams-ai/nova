"""The actions of ``nova/doable.py`` for everyday work (#790): comments, records, work and a person's own things. Each ``may`` and
``run`` asks the Hub, with the member as given (for a chat, as the model holds them), and ``run`` calls the function the page calls.

Where the page asks first, ``run`` gives the question and a mark of what was asked (:func:`asks`); it acts only when the mark
comes back. Where the Hub keeps a change for a person at a page, ``run`` gives the link to press it (:func:`on_the_page`)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from .hub import Denied, NotFound
from .live import live_of


@dataclass(frozen=True)
class Need:
    name: str
    kind: str          # "record", "space", "version", "text", "ids", "values", "step"
    words: str
    required: bool = True


CONFIRM = Need("confirm", "text", "the mark the question gave, only once the person has agreed", False)


def asks(member: dict, what: str, thing, given: dict, question: str) -> dict | None:
    """The question the page asks, unless ``given`` answers this very one. ``what`` and ``thing`` say which it is."""
    said = [member["id"], what, str(thing), {k: v for k, v in given.items() if k != "confirm"}]
    mark = hashlib.sha256(json.dumps(said, sort_keys=True, default=str).encode()).hexdigest()[:16]
    if given.get("confirm") == mark:
        return None
    return {"question": question, "confirm": mark, "needs": [{"name": CONFIRM.name, "kind": CONFIRM.kind, "words": CONFIRM.words}]}


def on_the_page(ref_or_path: str, said: str) -> dict:
    return {"link": ref_or_path if ref_or_path.startswith("/") else f"/records/{ref_or_path}", "said": said}


def name_of(hub, mid: str) -> str:
    return (hub.db.members.get(mid) or {}).get("name") or mid


# ------------------------------------------------------------------------------------------------- comments
COMMENT = Need("comment", "text", "the comment's id, or a reply's (comment/reply), as read_comments gives it")
SUGGESTION = Need("comment", "text", "the reply that suggests the edit (comment/reply), as read_comments gives it")


def _threads(hub, member, ref):
    from . import mcp_comments
    return mcp_comments.visible(hub, member, ref)


def _label(hub, x: dict) -> str:
    return f"by {name_of(hub, x['by'])}, {x['at']}"


def may_resolve(resolve: bool):
    def may(hub, member, ref):
        live = live_of(hub)
        got = {c["id"]: _label(hub, c) for c in _threads(hub, member, ref)[0]
               if bool(c.get("resolved")) is not resolve and live.may_move(member, ref, c)}
        return {"comment": got} if got else None
    return may


def resolve(resolved: bool):
    def run(hub, member, ref, given):
        live_of(hub).resolve(member, ref, str(given["comment"]).partition("/")[0], resolved)
        return {"ref": ref, "said": "resolved" if resolved else "opened again"}
    return run


def may_delete_comment(hub, member, ref):
    live, got = live_of(hub), {}
    for c in _threads(hub, member, ref)[0]:
        for x, rid in ((c, ""), *((r, r["id"]) for r in c["replies"])):
            if not x.get("deleted") and live.delete_refusal(member, c, x, rid) is None:
                got[f"{c['id']}/{rid}" if rid else c["id"]] = _label(hub, x)
    return {"comment": got} if got else None


def delete_comment(hub, member, ref, given):
    live = live_of(hub)
    cid, _, rid = str(given["comment"]).partition("/")
    if ask := asks(member, "comment.delete", ref, given, live.DELETE_ASK):
        c = live._comment(member, ref, cid)   # (a comment that is not theirs to see is not asked about)
        x = next((r for r in c["replies"] if r["id"] == rid), None) if rid else c
        if x is None:
            raise NotFound("there is no such comment")
        if why := live.delete_refusal(member, c, x, rid):
            raise Denied(why)
        return ask
    live.delete(member, ref, cid, rid)
    return {"ref": ref, "said": "the comment is deleted"}


def _suggestions(hub, member, ref):
    threads, hidden = _threads(hub, member, ref)
    return {f"{c['id']}/{r['id']}": r for c in threads for r in c["replies"]
            if (s := r.get("suggestion")) and s["status"] == "open" and s["field"] not in hidden}


def may_suggestion(accept: bool):
    def may(hub, member, ref):
        if member.get("kind") != "person" or not hub.may(member, "edit", ref):
            return None
        got = {k: f"{r['suggestion']['field']}, {_label(hub, r)}" for k, r in _suggestions(hub, member, ref).items()
               if not (accept and r["suggestion"].get("file"))}
        return {"comment": got} if got else None
    return may


def suggestion(accept: bool):
    def run(hub, member, ref, given):
        live, key = live_of(hub), str(given["comment"])
        cid, _, rid = key.partition("/")
        if accept and (r := _suggestions(hub, member, ref).get(key)) and r["suggestion"].get("file"):
            return on_the_page(ref, "Accepting a change to a file says that you made it yourself: do that on the record's page.")
        live.decide_suggestion(member, ref, cid, rid, accept)
        return {"ref": ref, "said": "the change is made" if accept else "turned down"}
    return run
