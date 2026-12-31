"""The actions of ``nova/doable.py`` for everyday work (#790): comments, records, work and a person's own things. Each ``may`` and
``run`` asks the Hub, with the member as given (for a chat, as the model holds them), and ``run`` calls the function the page calls.

Where the page asks first, ``run`` gives the question and a mark of what was asked (:func:`asks`); it acts only when the mark
comes back. Where the Hub keeps a change for a person at a page, ``run`` gives the link to press it (:func:`on_the_page`)."""

from __future__ import annotations

import hashlib
import json
import urllib.parse
from dataclasses import dataclass

from . import acting, hooks, keep, learn, mcp_names, naming
from .hub import Denied, Invalid, NotFound
from .live import live_of
from .outbox import HELD, OPEN
from .panel import PIN
from .pull_back import NOTHING_TO_TAKE_BACK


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


# ------------------------------------------------------------------------------------------------- records
AGENT = Need("agent", "text", "the agent, by id or name")


def _rec(hub, ref):
    """The record as it is kept, and the type whose lifecycle and links it follows."""
    rec = hub.records.read(*ref.split("/", 1))
    return rec, hub.type_for(hub.record_type(rec["resourceType"]), rec)


def _title(hub, member, ref) -> str | None:
    rec = naming.told(hub, member, ref)
    return hub.title(rec) if rec else None


def may_ask_agent(hub, member, ref):
    rec, rt = _rec(hub, ref)
    if hub.draft_refusal(member, rt, rec, prepared=True):
        return None
    got = {m["id"]: m["name"] for m in hub.draft_agents(ref)}
    return {"agent": got} if got else None


def ask_agent(hub, member, ref, given):
    said = str(given["agent"]).strip()
    agent = next((m["id"] for m in hub.draft_agents(ref) if said.casefold() in (m["id"].casefold(), m["name"].casefold())), said)
    ref = hub.prepare_agent_ask(member, ref, agent, str(given.get("ask") or ""))
    return on_the_page(f"/records/{ref}/assign", f"Nothing is asked yet: the box on this page is filled in for {name_of(hub, agent)}. "
                                                 f"Check it and press Ask for a draft there.")


def may_stop_agent(hub, member, ref):
    rec, rt = _rec(hub, ref)
    return {} if hub.draft_agent(rec) and not hub.draft_refusal(member, rt, rec, prepared=True) else None


def stop_agent(hub, member, ref, given):
    hub.drop_agent(member, ref)
    return {"ref": ref, "said": "no agent writes for it now"}


def may_reporter(hub, member, ref):
    rec, _ = _rec(hub, ref)
    return {} if hub.following.may_read(member, ref) and hub.reporter_refusal(member, rec) is None else None


def reporter(hub, member, ref, given):
    said = str(given["to"])
    if may_reporter(hub, member, ref) is not None:   # (names are looked for only for whoever the page shows its picker)
        names = mcp_names.Names(hub, member)
        said = names.one_of("with.to", said, [m for m in hub.members("person") if m["status"] == "active"])
        names.done()
    hub.set_reporter(member, ref, said)
    return {"ref": ref, "said": "the reporter is changed"}


def _hand_links(rt) -> dict:
    return {x["rel"]: x["label"] for x in rt.allowed_links() if not x.get("field")}


def may_link(hub, member, ref):
    _, rt = _rec(hub, ref)
    got = _hand_links(rt)
    return {"rel": got} if got and hub.may_unlink(member, ref) else None   # (may write it, and it is not locked)


def may_unlink(hub, member, ref):
    _, rt = _rec(hub, ref)
    if not hub.may_unlink(member, ref):
        return None
    rows = [(x, _title(hub, member, x["to_ref"])) for x in hub.db.links.find({"from_ref": ref, "hand": True})]
    rows = [(x, t) for x, t in rows if t is not None]
    words = _hand_links(rt)
    return {"rel": {x["rel"]: words.get(x["rel"], x["rel"]) for x, _ in rows}, "to": {x["to_ref"]: t for x, t in rows}} if rows else None


def _other_end(hub, member, ref, given) -> str:
    """The record ``to`` names, among those the link may be to; one the member is told nothing of is one that isn't there."""
    _, rt = _rec(hub, ref)
    x = rt.link(str(given["rel"]))
    names = mcp_names.Names(hub, member)
    to = names.record("with.to", str(given["to"]), x["to"] if x and "*" not in x["to"] else ["*"])
    names.done()
    if not acting.may_see_ref(hub, member, to) or naming.told(hub, member, to) is None:
        raise NotFound(f"there is no {given['to']}")
    return to


def link(hub, member, ref, given):
    to = _other_end(hub, member, ref, given)
    out = hub.link(member, ref, str(given["rel"]), to)
    return {"ref": ref, "to": to, "said": "linked" if out["changed"] else "they are linked already"}


def unlink(hub, member, ref, given):
    to = _other_end(hub, member, ref, given)
    if ask := asks(member, "record.unlink", ref, given, f"Unlink {_title(hub, member, ref)} from {_title(hub, member, to)}?"):
        return ask
    hub.unlink(member, ref, str(given["rel"]), to)
    return {"ref": ref, "to": to, "said": "the link is taken off"}


def may_repin(hub, member, ref):
    rec, rt = _rec(hub, ref)
    if not hub.may(member, "edit", ref):
        return None
    behind = [(b, _title(hub, member, b["reference"])) for b in hub.pins_behind(rt, rec)]
    behind = [(b, t) for b, t in behind if t is not None]
    return {"field": {b["field"]: rt.field(b["field"])["label"] for b, _ in behind},
            "target": {b["reference"]: t for b, t in behind}} if behind else None


def repin(hub, member, ref, given):
    hub.repin(member, ref, str(given["field"]), str(given.get("target") or "") or None)
    return {"ref": ref, "said": "it points at the latest version"}


def may_take_back(hub, member, ref):
    offer = hub.take_back_offer(member, ref, prepared=True)
    return {} if offer and not offer["why"] else None


def take_back(hub, member, ref, given):
    offer = hub.take_back_offer(member, ref, prepared=True)
    if offer is None:
        raise Invalid(NOTHING_TO_TAKE_BACK)
    if offer["why"]:
        raise Invalid(offer["why"])
    return on_the_page(f"/records/{ref}/take-back", "Nothing is taken back yet: you do that yourself, on this page.")


def may_drop_revision(hub, member, ref):
    return None if hub.drop_refusal(member, ref, prepared=True) else {}


def drop_revision(hub, member, ref, given):
    if why := hub.drop_refusal(member, ref, prepared=True):
        raise Denied(why)
    return on_the_page(f"/records/{ref}/drop-revision", "Nothing is dropped yet: you do that yourself, on this page.")


# ------------------------------------------------------------------------------------------------- work
def _movable(hub, member, item) -> bool:
    eng = hub.engine
    return not acting.hides_item(hub, member, item) and (eng.may_reassign(member, item) or eng.may_take_over(member, item))


def may_take_over(hub, member, run):
    rows = hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}}, fields=["_id"])
    items = [hub.engine.item(r["_id"]) for r in rows]
    got = {i["id"]: hub.engine.what(hub.engine.item_told(member, i)) for i in items if _movable(hub, member, i)}
    return {"item": got} if got else None


def take_over(hub, member, run, given):
    eng, iid = hub.engine, str(given["item"])
    item = eng.item_for(member, iid, handing=True)
    if item["run_id"] != run["id"] or acting.hides_item(hub, member, item):
        raise NotFound(eng.NO_ITEM)
    to = str(given.get("to") or "").strip()
    if to.casefold() == "me":   # as the page's "Me": overdue work is claimed; else it is theirs by name
        to = "" if eng.may_take_over(member, item) else member["id"]
    elif to and to != "queue" and eng.may_reassign(member, item):   # (names are looked for only for who may give it on)
        names = mcp_names.Names(hub, member)
        to = names.one_of("with.to", to, eng.reassign_options(item))
        names.done()
    eng.take_over(member, iid, str(given["note"]), to=to or None)
    return {"said": "the work is moved"}


# ------------------------------------------------------------------------------------------------- the outbox
MESSAGE = Need("message", "text", "the message's number")


def _model_sees(hub, member, row) -> bool:
    """Whether the chat may be told of the message: of every record it has to do with."""
    return all(acting.may_see_ref(hub, member, r) for r in hub._message_records([row]).get(row["id"], []))


def _messages(hub, member, may) -> dict | None:
    if member.get("kind") != "person" or not hub.may_open_outbox(member):
        return None
    rows = hub.db.outbox.find({"status": {"$in": [*OPEN, HELD]}})
    got = {str(r["id"]): f"{r['channel']}, {r['at']}" for r in hub.messages_there(member, list(rows)) if may(member, r) and _model_sees(hub, member, r)}
    return {"message": got} if got else None


def may_delivered(hub, member, thing):
    return _messages(hub, member, hub.may_deliver_by_hand)


def may_drop(hub, member, thing):
    return _messages(hub, member, hub.may_decide_held)


def _message(hub, member, given):
    """The message's number, for who the outbox is there for. One the chat is told nothing of is one that isn't there."""
    if not hub.may_open_outbox(member):
        raise Denied(hub.outbox_words())
    row = hub._message(given["message"], member)
    if not _model_sees(hub, member, row):
        raise NotFound(f"there is no message {given['message']}")
    return row["id"]


def delivered(hub, member, thing, given):
    hub.outbox_delivered_by_hand(member, _message(hub, member, given), str(given["note"]))
    return {"said": "it is marked delivered"}


def drop(hub, member, thing, given):
    hub.outbox_drop(member, _message(hub, member, given))
    return {"said": "it is dropped: it is not sent"}


# ------------------------------------------------------------------------------------------------- files
def may_read_again(hub, member, ref):
    got = {a["blob"]: a.get("name") or a["blob"][:12] for a in hub.unread_files(member, ref)}
    return {"file": got} if got else None


def read_again(hub, member, ref, given):
    said = str(given["file"])
    blob = next((a["blob"] for a in hub.unread_files(member, ref) if said in (a["blob"], a.get("name"))), said)
    got = hub.read_again(member, ref, blob)
    return {"ref": ref, "said": "its words are read now" if got else "its words still could not be read"}


# ------------------------------------------------------------------------------------------------- one's own
def may_save_filter(hub, member, thing):
    return {} if member.get("kind") == "person" else None


def save_filter(hub, member, thing, given):
    query = dict(urllib.parse.parse_qsl(str(given["query"]).lstrip("?")))
    got = hub.save_filter(member, str(given["name"]), str(given["type"]), query)
    return {"filter": got["id"], "said": f"the filter {got['name']!r} is kept"}


def may_filters(hub, member, thing):
    got = {r["id"]: r["name"] for r in hub.saved_filters(member["id"])}
    return {"filter": got} if got else None


def _filter(hub, member, given) -> str:
    said = str(given["filter"])
    return next((r["id"] for r in hub.saved_filters(member["id"]) if said in (r["id"], r["name"])), said)


def rename_filter(hub, member, thing, given):
    hub.rename_filter(member, _filter(hub, member, given), str(given["name"]))
    return {"said": "the filter is renamed"}


def delete_filter(hub, member, thing, given):
    hub.delete_filter(member, _filter(hub, member, given))
    return {"said": "the filter is deleted"}


def may_settings(hub, member, thing):
    return {k: {v: v for v in choices} for k, choices in hub.PREFERENCES.items()}


def settings(hub, member, thing, given):
    got = hub.set_preferences(member, {k: str(v) for k, v in given.items()})
    return {**got, "said": "your settings are " + ", ".join(f"{k} {v}" for k, v in got.items())}


def may_pin(hub, member, thing):
    return {}


def _pinned(hub, member) -> list[str]:
    return hub.panel_pinned(member, hub.panel_kept(member)["pins"])


def pin(hub, member, thing, given):
    what = str(given["what"]).strip()
    if not PIN.fullmatch(what):
        names = mcp_names.Names(hub, member)
        what = names.record("with.what", what, ["*"])
        names.done()
    hub.panel_pin(member, what)
    return {"said": "it is pinned"}


def may_unpin(hub, member, thing):
    got = {n: n for n in _pinned(hub, member)}
    return {"what": got} if got else None


def unpin(hub, member, thing, given):
    what = str(given["what"]).strip()
    if what not in _pinned(hub, member):
        raise NotFound("That is not there.")
    hub.panel_pin(member, what, False)
    return {"said": "the pin is taken down"}


def may_put_off(hub, member, thing):
    return {} if learn.offered(hub, member) else None


def put_off(hub, member, thing, given):
    if not learn.offered(hub, member):
        raise Invalid("no lesson is offered to you")
    learn.put_offer_away(hub, member)
    return {"said": "no lesson is offered on your work"}


def _pages(hub, member) -> dict:
    """The module pages the member may use: ``{id: (title, address)}``."""
    out = {}
    for pid, spec in (getattr(hub.pack, "pages", None) or {}).items():
        try:
            if spec["exists"](hub) and spec["may"](hub, member):
                out[pid] = (spec["title"], spec.get("moved") or "/pages/" + pid.replace(".", "/", 1))
        except Exception:  # noqa: BLE001 - a module's check that fails is a page that is not there
            continue
    return out


def may_page(hub, member, thing):
    got = {pid: title for pid, (title, _) in _pages(hub, member).items()}
    return {"page": got} if got else None


def page(hub, member, thing, given):
    said = str(given["page"])
    got = next((at for pid, (title, at) in _pages(hub, member).items() if said in (pid, title)), None)
    if got is None:
        raise NotFound("there is no such page")
    return on_the_page(got, "what that page does is done on it:")


def may_module(hub, member, thing):
    """Who manages modules is offered those here, by id."""
    return {"module": {m: m for m in hub.modules_here()}} if member.get("kind") == "person" and hub.is_policy_owner(member) else None


def module(hub, member, thing, given):
    mid = str(given["module"])
    if may_module(hub, member, thing) is None or mid not in hub.modules_here():
        raise NotFound("there is no such module")
    return on_the_page(f"/modules/{mid}", "a module is added, upgraded and removed on its page:")


# ------------------------------------------------------------------------------------------------- the fields of a file
def may_fill(hub, member, ref):
    got = hooks.file_fields_told(hub, member, ref)
    kind, _, rid = ref.partition("/")
    return {} if got and hub.edit_refusal(member, hub.record_type_for_reading(kind), ref, hub.records.read(kind, rid)) is None else None


def _was_framed(hub, member, ref, changes):
    """What a field held is the file's words: framed for a model as every reading of it is."""
    rec = hub.records.read(*ref.split("/", 1))
    return [{**c, "was": keep.framed_words(member, rec, c["was"])} for c in changes]


def fill(hub, member, ref, given):
    values = given["values"]
    changes = _was_framed(hub, member, ref, hooks.fill_file_fields(hub, member, ref, values, False)["changes"])
    lines = "\n".join(f"{c['title']} ({c['tag']}): {c['was'] or '(empty)'} -> {c['now']}" for c in changes)
    said = {**given, "changes": changes}   # an answer holds only for what was shown: the fields as they stood too
    if ask := asks(member, "record.fill_fields", ref, said, f"Write these into the file?\n{lines}"):
        return {**ask, "changes": changes}
    out = hooks.fill_file_fields(hub, member, ref, values, True)
    left = f"; still to fill: {', '.join(out['left'])}" if out.get("left") else ""
    return {"ref": ref, "changes": changes, "said": f"{len(out['changes'])} field(s) are written{left}"}
