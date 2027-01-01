"""The actions of ``nova/doable.py`` for everyday work (#790): comments, records, work and a person's own things. Each ``may`` and
``run`` asks the Hub, with the member as given (for a chat, as the model holds them), and ``run`` calls the function the page calls.

Where the page asks first, ``run`` gives the question and a mark of what was asked (:func:`asks`); it acts only when the mark
comes back. Where the Hub keeps a change for a person at a page, ``run`` gives the link to press it (:func:`on_the_page`)."""

from __future__ import annotations

import hashlib
import json
import urllib.parse
from dataclasses import dataclass

from . import acting, chat_asks, hooks, keep, learn, mcp_names, naming, permission_lines
from .hub import Denied, HubError, Invalid, NotFound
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
    return {} if hub.draft_agent(rec) and not hub.draft_refusal(member, rt, rec, prepared=True, stopping=True) else None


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


# ------------------------------------------------------------------------------------------- what waits for one yes on a page
SEEING = {"see": "who sees it", "change": "who changes it"}


def _person(hub, member, fn) -> bool:
    """Whether the person could, at a page of their own, what ``fn`` asks; their chat is offered it only then."""
    try:
        with acting.asking_for_themselves(hub, member) as who:
            return bool(fn(who))
    except HubError:
        return False


def _waits(hub, member, kind: str, args: dict) -> dict:
    return on_the_page(chat_asks.make(hub, member, kind, args), chat_asks.WAITS)


def _many(value) -> list[str]:
    said = value if isinstance(value, list) else str(value or "").split(",")
    return list(dict.fromkeys(str(x).strip() for x in said if str(x).strip()))


def _one(value, name: str, choices) -> str:
    said = str(value).strip()
    if said not in choices:
        raise Invalid("the arguments have problems", [f"with.{name}: one of {', '.join(choices)}"])
    return said


def _people(hub, member, said, kind: str | None = "person") -> list[str]:
    if not said:
        return []
    names = mcp_names.Names(hub, member)
    rows = [m for m in hub.members(kind) if m["status"] in ("active", "disabled")]
    got = [names.one_of("with.people", x, rows) for x in said]
    names.done()
    return got


def _groups(hub, said) -> list[str]:
    known = {str(n).casefold(): g for g, n in hub.group_names().items()} | {g.casefold(): g for g in hub.group_names()}
    if bad := [x for x in said if x.casefold() not in known]:
        raise Invalid(f"there is no group {', '.join(bad)}")
    return [known[x.casefold()] for x in said]


def may_limit(hub, member, ref):
    return {"kind": SEEING} if _person(hub, member, lambda who: hub.limits_told(who, ref).may) else None


def may_lift(hub, member, ref):
    def now(who):
        told = hub.limits_told(who, ref)
        return {k: v for k, v in SEEING.items() if told.may and getattr(told, k)}
    with acting.asking_for_themselves(hub, member) as who:
        got = now(who)
    return {"kind": got} if got else None


def limit(hub, member, ref, given):
    people, groups = _people(hub, member, _many(given.get("people"))), _groups(hub, _many(given.get("groups")))
    return _waits(hub, member, "limit", {"ref": ref, "kind": _one(given["kind"], "kind", SEEING), "lift": False, "people": sorted(people),
                                         "groups": sorted(groups), "why": str(given.get("why") or "")[:300]})


def lift(hub, member, ref, given):
    return _waits(hub, member, "limit", {"ref": ref, "kind": _one(given["kind"], "kind", SEEING), "lift": True, "people": [], "groups": [],
                                         "why": str(given.get("why") or "")[:300]})


def may_member(hub, member, thing):
    return {} if member.get("kind") == "person" and _person(hub, member, lambda who: chat_asks._manages(hub, who) or hub.is_policy_owner(who)) else None


def may_member_status(hub, member, thing):
    return {"status": {"active": "on", "disabled": "off"}} if may_member(hub, member, thing) is not None else None


def _who_is(hub, member, said, kind=None) -> str:
    return _people(hub, member, [str(said).strip()], kind)[0]


def member_groups(hub, member, thing, given):
    return _waits(hub, member, "groups", {"member": _who_is(hub, member, given["member"]), "roles": sorted(_groups(hub, _many(given["groups"]))),
                                          "why": str(given.get("why") or "")[:300]})


def member_status(hub, member, thing, given):
    return _waits(hub, member, "status", {"member": _who_is(hub, member, given["member"]), "status": _one(given["status"], "status", ("active", "disabled")),
                                          "reason": str(given.get("why") or "")[:300]})


def member_sponsor(hub, member, thing, given):
    return _waits(hub, member, "sponsor", {"member": _who_is(hub, member, given["member"]), "sponsor": _who_is(hub, member, given["sponsor"], "person"),
                                           "why": str(given.get("why") or "")[:300]})


def member_page(hub, member, thing, given):
    return on_the_page(f"/team/{_who_is(hub, member, given['member'])}", "That is done on their page:")


def may_add(hub, member, thing):
    ok = member.get("kind") == "person" and _person(hub, member, lambda who: chat_asks._manages(hub, who))
    return {} if ok else None


def add(hub, member, thing, given):
    mid = str(given["id"]).strip()
    args = {"id": mid, "name": " ".join(str(given["name"]).split()), "kind": _one(given["kind"], "kind", ("person", "agent", "service")),
            "roles": sorted(_groups(hub, _many(given.get("groups"))))}
    if given.get("sponsor"):
        args["sponsor"] = _who_is(hub, member, given["sponsor"], "person")
    if given.get("why"):
        args["why"] = str(given["why"])[:300]
    return _waits(hub, member, "add", args)


def invite_page(hub, member, thing, given):
    return on_the_page("/team", "That is done on the team's page:")


def may_stuck(hub, member, thing):
    """Offered to the organization's owner whether or not there is such a limit: a chat is not told which records nobody can open."""
    return {} if member.get("kind") == "person" and _person(hub, member, hub.is_organization_owner) else None


def stuck_page(hub, member, thing, given):
    return on_the_page("/settings/limits", "That is done on this page:")


def _owns_policy(hub, member) -> bool:
    return member.get("kind") == "person" and _person(hub, member, hub.is_policy_owner)


def may_settings_of(hub, member, thing):
    return {} if _owns_policy(hub, member) else None


def organization_setting(hub, member, thing, given):
    key, value = str(given["setting"]).strip(), given["value"]
    if key in hub.ORGANIZATION_PROPOSED or key in hub.declared_groups():   # a proposal on the page, so one here
        hub.propose_setting(member, key, value if isinstance(value, dict) else {"value": value}, str(given.get("note") or ""))
        return {"said": "it is proposed; it holds once it is approved in Nova"}
    return _waits(hub, member, "settings", {"changes": {key: value}, "why": str(given.get("note") or "")[:300]})


PAGES_OF_SETTINGS = {"logo": "/settings/organization", "sign-in-groups": "/settings/sign-in-groups", "frames": "/settings/frames"}


def may_settings_pages(hub, member, thing):
    return {"page": {k: k for k in PAGES_OF_SETTINGS}} if _owns_policy(hub, member) else None


def settings_page(hub, member, thing, given):
    return on_the_page(PAGES_OF_SETTINGS[_one(given["page"], "page", PAGES_OF_SETTINGS)], "That is set on its page:")


def may_export(hub, member, thing):
    return may_settings_of(hub, member, thing)


def export_page(hub, member, thing, given):
    return on_the_page("/settings/organization", "An export is made on this page:")


def may_space_permissions(hub, member, ref):
    ok = member.get("kind") == "person" and ref.partition("/")[0] in hub.space_types() \
        and _person(hub, member, lambda who: permission_lines.holds(hub, who, "editor"))
    return {"records": {"move": "the records there move to the workflows of the new one", "leave": "they stay as they are"}} if ok else None


def space_permissions(hub, member, ref, given):
    names = mcp_names.Names(hub, member)
    to = names.record("with.to", str(given["to"]), ["*"])
    names.done()
    for named in (ref, to):   # the chat opens both itself, before anything is asked with the person's standing
        hub.read_record(member, named)
    why = str(given.get("why") or given.get("note") or "")[:300]
    move = None if not given.get("records") else _one(given["records"], "records", ("move", "leave")) == "move"
    return _waits(hub, member, "space", {"ref": ref, "to": to, "move": move, "why": why,
                                         "note": f"The chat’s words (a model wrote them): {why}" if why else ""})


def may_newer_version(hub, member, run):
    return {} if hub.is_policy_owner(member) else None


def newer_version(hub, member, run, given):
    hub.move_run_to_version_in_force(member, run["id"], str(given["why"]))
    return {"said": "the work is on the version in force"}


def may_access(hub, member, thing):
    return {} if _owns_policy(hub, member) else None


def access(hub, member, thing, given):
    said = str(given["workflow"]).strip()
    try:
        hub.workflow(said)
    except NotFound:
        raise NotFound(f"there is no workflow {said}") from None
    return on_the_page(f"/workflows/{said}/access", "Who may is proposed on this page:")


def may_connections(hub, member, thing):
    return may_settings_of(hub, member, thing)


def connections_page(hub, member, thing, given):
    return on_the_page("/settings/connections", "That is done on this page:")


def may_withdraw_policy(hub, member, thing):
    got = {r["_id"]: f"{r['kind']} {r['key']}" for r in hub.policy_waiting()
           if r["author"] == member["id"] or hub.is_policy_owner(member)}
    return {"change": got} if got else None


def withdraw_policy(hub, member, thing, given):
    row = next((r for r in hub.policy_waiting() if r["_id"] == str(given["change"])), None)
    if row is None:
        raise NotFound("there is no such change waiting")
    hub.withdraw_policy(member, row["kind"], row["key"], row["version"], str(given.get("why") or ""))
    return {"said": "the change is withdrawn"}


WHO_IN_A_GROUP = {"anyone": "people, and agents too", "people": "only people, never an agent or a service",
                  "agents": "only agents and services, never a person"}   # the choices of the page's form


def may_group(hub, member, thing):
    return {"who_can": WHO_IN_A_GROUP} if _owns_policy(hub, member) else None


def may_group_chat(hub, member, thing):
    if not _owns_policy(hub, member):
        return None
    got = {r["id"]: r.get("name") or r["id"] for r in hub.roles() if not hub.chat_opening_refusal(r["id"])}
    return {"group": got, "chats": {"may": "a person's own chat may act with it", "not": "it may not"}} if got else None


def group_chat(hub, member, thing, given):
    said = _one(given.get("chats"), "chats", ("may", "not"))
    hub.propose_group_chat(member, str(given["group"]), said == "may", note=str(given.get("note") or ""))
    return {"said": "the change is proposed; it holds once it is approved in Nova"}


def new_group(hub, member, thing, given):
    people = _people(hub, member, _many(given.get("people")), None)
    who = _one(given.get("who_can") or "anyone", "who_can", WHO_IN_A_GROUP)
    hub.propose_group(member, str(given["name"]), str(given.get("description") or ""), people, people_only=who == "people",
                      agents_only=who == "agents", note=str(given.get("note") or ""))
    return {"said": "the group is proposed; it holds once it is approved in Nova"}
