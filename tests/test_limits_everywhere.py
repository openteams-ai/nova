"""A record with a limit on who sees it is not there for somebody kept out: one walk of every way out of Nova, as that person (#682).

Every address Nova answers, every tool of its MCP servers, themselves and through a chat, a page open for its live changes, what waits for
them, what was sent to them. What was done before the limit is in it (a mention, a notice, a message, a link, a comment, a file) as well as
what is done after. It is told by asking everything again: nothing says the record's title, key, id, words or file, and more of the same made
under the limit changes no answer, so no number either. In a yard whose documents everybody reads; all invented."""
import html as htmllib
import json
import re
import urllib.parse

import pytest

import conftest
from conftest import M, failure_told, private, snapshot_onto, tree_org
from dmstree import MIME, doc, folder, in_force, link, office, package, ref, release_document, space
from nova import acting, mcp
from nova.engine import NEUTRAL_WORDS_BODY, act_message_send
from nova.hub import HubError
from nova.limits import SEE
from nova.live import live_of
from nova.mentions import mentions_of
from nova.views_access import NOT_SHOWN
from nova.visibility import Viewer
from nova.web.server import App
from panel_lines import said as panel_said
from test_core_is_neutral import _urls
from test_limits import AUTHORS, groups, may_limit
from test_one_access_answer import html, shown
from test_one_access_answer import said as said_of

WORD = "Zephyr"   # in every title, comment, file name and message under the limit, and in nothing else
SLIP = {"id": "Slip", "label": "Slip", "plural": "Slips", "key": "SLP", "scheme": "documents", "title": "{name}",
        "field": [{"name": "name", "required": True}, {"name": "about", "type": "reference", "target": ["Document"], "label": "About"},
                  {"name": "words", "type": "markdown"}, {"name": "also", "type": "reference", "target": ["Document"], "list": True},
                  {"name": "lines", "type": "table", "column": [{"name": "item", "type": "reference", "target": ["Document"]}, {"name": "said"},
                                                                 {"name": "see", "type": "reference", "target": ["Document"], "row_link": True}]},
                  {"name": "found", "type": "object", "by": "workflow"}],
        "link": [{"rel": "beside", "label": "Beside", "to": ["Document", "DocumentFolder"]}]}
AUTOMATION = {"id": "fixture", "kind": "automation", "name": "Fixture", "status": "active"}
TYPES = ("Space", "DocumentFolder", "Document", "Slip")   # whose addresses are asked, one record of each

SKIP = {  # GET routes the walk does not ask for, and why
    "/logout": "signs the member out",
    "/api/pictures/(?P<run>[\\w-]+)": "nobody asked for a picture (tests/test_prompt_box.py)",
    "/api/frames/(?P<sha>[0-9a-f]{64})": "no Frame is kept, and none is a record's",
    "/pages/(?P<mod>[a-z0-9-]+)/(?P<name>[a-z0-9-]+)": "the old address of a page that is a view now: it only sends on",
    "/settings/declared/(?P<key>[a-z][a-z0-9_]*)": "the organization's overlay declares no settings of its own",
    "/api/members/(?P<mid>[\\w-]+)/dependents": "the owner's, who is refused as everybody else is",
}


class Yard:
    """The yard, and what is in it by name (``at``): what everybody opens, and once :meth:`limited`, what is under the limit (``kept``)."""

    def __init__(self, hub):
        self.hub, self.at, self.kept, self.blobs, self.fresh = hub, {}, {}, [], None

    def by(self, who: str, what: str, *args, **more):
        """What somebody does on a page of Nova's (whoever limits a record has to be there)."""
        me = M(self.hub, who)
        with acting.at_a_page(me):
            return getattr(self.hub, what)(me, *args, **more)

    def written(self, title: str, at: str) -> str:
        """A document with a file, by Sam."""
        r = ref(doc(self.hub, "sam", title, at, (f"{title}.docx", office("docx", title)), change_summary=f"{title} written"))
        self.blobs += [self.hub.records.read(*r.split("/", 1))["file"]["blob"]]
        return r

    def more(self, n: int) -> list[str]:
        """More of everything under the limit, the ``n``th time: made, changed, said, linked, sent and told."""
        hub, top = self.hub, self.kept["folder"]
        made = {"doc": self.written(f"{WORD} overhaul {n}", top), "gone": ref(doc(hub, "sam", f"{WORD} scrap {n}", top)),
                "pack": ref(package(hub, f"{WORD} pack {n}", top)), "sub": ref(folder(hub, "sam", f"{WORD} annexes {n}", top))}
        self.by("sam", "place", made["pack"], made["sub"])
        self.by("sam", "delete_record", made["gone"], f"{WORD} is not needed")
        release_document(hub, made["doc"])
        cid = live_of(hub).comment(M(hub, "sam"), made["doc"], f"The {WORD} waits for @rana")["id"]
        live_of(hub).reply(M(hub, "rana"), made["doc"], cid, f"The {WORD} is ready")
        self.by("sam", "link", self.at["slip"], "beside", made["doc"])
        self.message(made["doc"], f"{WORD} message {n}")
        self.kept |= {f"{k} {n}": r for k, r in made.items()}
        return list(made.values())

    def message(self, about: str, subject: str, to: str | None = None) -> int:
        """A message about a record, to somebody or to the record itself."""
        hub = self.hub
        n = hub.db.next_seq("outbox")
        hub.db.outbox.insert({"_id": n, "id": n, "at": "2026-12-08T09:00:00Z", "channel": "fax", "recipient": to or about, "subject": subject, "body": f"{subject}, in words",
                              "run_id": (hub.db.runs.find_one({"record": about}) or {}).get("id"), "sent_by": "sam", "status": "failed", "classes": [hub.message_class], "claimed_by": None, "claimed_at": None,
                              "done_at": None, "done_by": None, "note": f"{subject}: no answer", "escalated": 0, "purpose": None, "address": None, "files": []})
        return n


def _build(hub) -> tuple[dict, list[str]]:
    tree_org(hub)
    in_force(hub, SLIP)
    may_limit(hub, "Document", AUTHORS, "document-controller")
    groups(hub, "jo", AUTHORS, "workshop-front-desk")   # who writes documents too, and reads what is sent
    y = Yard(hub)
    top = space(hub, "The yard")
    y.at = {"space": ref(top), "folder": ref(folder(hub, "sam", "Plans of the yard", top)), "pack": ref(package(hub, "The pack", top))}
    y.at["doc"] = y.written("A plan of the yard", y.at["folder"])
    y.at["slip"] = ref(y.by("sam", "create_record", "Slip", {"name": "A slip"}))
    note = next(r for r in hub.records.search("Note", limit=None) if r["title"] == "Workshop handbook")
    y.at |= {"note": ref(note), "book": note["owned_by"]["reference"]}
    return y.at, y.blobs


@pytest.fixture
def yard(hub, frozen_clock):
    y = Yard(hub)
    y.at, y.blobs = snapshot_onto(hub, "limits-everywhere:yard", _build, modules=["dms"])
    assert [k for k, r in y.at.items() if not hub.may(M(hub, "jo"), "view", r)] == []
    assert [k for k, r in y.at.items() if not hub.may(M(hub, "jo"), "edit", r)] == ["space"]
    y.fresh = conftest.STANDIN and conftest.STANDIN.of(hub.db.name).snapshot()
    return y


# ------------------------------------------------------------------------------------------------ the walk
def queries(y: Yard, refs, names) -> list[str]:
    """What is asked with words after the address: lists, searches, pickers and @, about the records ``refs`` and the words ``names``."""
    out = ["/records/Document?group=folder", "/records/Document?sort=-updated", "/records?all=1", "/runs?all=1", "/api/events?limit=20", "/api/events?limit=500",
           "/settings/deleted", "/settings/access?as=jo", "/api/places", "/search/advanced?q=type+%3D+Document", "/search/advanced/export?q=type+%3D+Document",
           "/api/analytics?q=type+%3D+Document", "/create?type=Document", "/api/places?type=Document", "/api/mentions/candidates?q=ra"]
    for r in refs:
        q = urllib.parse.quote(r, safe="")
        out += [f"/records/Document?linked={q}", f"/records/Slip?linked={q}", f"/api/mentions/candidates?ref={q}", f"/api/places?ref={q}", f"/create?at={q}",
                f"/api/links/suggest?ref={q}&q=", f"/api/links/suggest?type=Document&ref={q}&q=plan", f"/records/Document/new?owned_by={q}",
                f"/search?q={q}", f"/api/sources/suggest?ref={q}&q=", f"/panel/in?node={q}"]
        t = r.partition("/")[0]
        out += [f"/panel/in?node={q}%23{k}" for k in ("Document", "Note", "Slip")] if t in ("Space", "Notebook") else []
        out += [f"/records/{r}?tab={x}" for x in ("links", "history", "work", "signatures", "revisions", "comments")]
        out += [f"/api/live/{r}/{f}/{x}" for f in ("body", "words") for x in ("state", "poll?since=0&wait=0")] if t in ("Note", "Slip") else []
    for w in names:
        q = urllib.parse.quote(w, safe="")
        out += [f"/search?q={q}", f"/search/suggest?q={q}", f"/records/Document?q={q}", f"/records?q={q}", f"/api/places?q={q}", f"/api/links/suggest?type=Document&q={q}",
                f"/api/choices?q={q}", f"/api/choices?of=Document,Slip&q={q}",
                f"/api/sources/suggest?q={q}", f"/settings/search?q={q}", f"/search/advanced?q=text+~+%22{q}%22", f"/search/advanced/export?q=text+~+%22{q}%22",
                f"/api/mentions/candidates?q={q}", f"/search/advanced/suggest?q={q}", f"/board?q={q}", f"/runs?q={q}"]
    return out


def addresses(y: Yard, app, who: str) -> list[str]:
    """Every address there is for what everybody opens in the yard: a route the walk has none for is named in ``SKIP`` with its reason."""
    hub = y.hub
    first = {t: next(r for r in y.at.values() if r.startswith(f"{t}/")).partition("/")[2] for t in TYPES}
    items = [i["id"] for i in hub.db.items.find({}, sort=[("id", 1)], limit=6)]
    run = hub.db.runs.find_one({}, sort=[("id", 1)])["id"]
    ids = {**first, "Job": first["Document"], "items": items, "run": run, "seq": hub.db.events.find_one({"subject": y.at["doc"]})["seq"], "key": hub.key_of(y.at["doc"])}
    views = [v.id for v in hub.record_views(M(hub, who), "Document")][:3] or ["all-documents"]
    pick = {"blob": [y.blobs[0]], "mid": ["rana", who], "sid": [first["Space"]], "stype": ["Space"], "vid": views, "wid": ["dms-document"], "bid": ["none"], "oid": ["1"],
            "tid": ["none"], "lid": ["none"], "aid": ["none"], "did": ["Document"], "field": ["body"]}
    out, unwalked = [], []
    for method, rx, _fn, _auth in app.routes:
        pattern = rx.pattern.removesuffix("/?$")
        if method != "GET" or pattern in SKIP or re.search(r"/poll$", pattern):   # (a poll waits; ``queries`` asks it with no wait)
            continue
        urls = _urls(pattern, ids, [], types=TYPES, defined={"types": "Document", "views": views[0], "skills": "none"}, pick=pick)
        out += urls
        unwalked += [] if urls else [pattern]
    assert unwalked == [], "the walk has no address for these routes (give it one, or say why not in SKIP):\n" + "\n".join(unwalked)
    for r in y.at.values():   # each of them, not only the first of its type
        out += [f"/records/{r}", f"/records/{r}/edit", f"/api/records/{r}", f"/api/records/{r}/links", f"/records/{r}/history.csv", f"/records/{r}/export"]
    return list(dict.fromkeys(out))


def asked(app, who: str, url: str) -> tuple[int, str]:
    code, headers, body = app.handle("GET", url, {"cookie": f"nova_as={who}"}, b"")
    return code, f"{headers.get('Location', '')}\n{headers.get('Content-Disposition', '')}\n" + body.decode("utf-8", "replace")


def tools_asked(y: Yard, who: str, refs, names, chats=("", "a-chat")) -> dict[str, tuple[int, str]]:
    """Every reading tool of every MCP server, by the person and by a chat of theirs; what waits for them; the left panel of each page.
    A call finds the tools listed and the definitions as they are, as one that comes over the net does."""
    hub, out = y.hub, {}
    for chat in chats:
        holder = acting.acting_for(hub, M(hub, who), chat) if chat else None
        me = holder.__enter__() if holder else M(hub, who)
        try:
            for sid in ("core", "dms", "setup") if not chat else ("core", "dms"):
                listed = mcp.tools(hub, sid, me)
                for t in listed:
                    if not t["annotations"].get("readOnlyHint"):
                        continue
                    for args in arguments(hub, t, refs, names):
                        out[f"{chat or 'mcp'} {sid} {t['name']} {json.dumps(args, sort_keys=True)}"] = said(lambda: mcp.call_tool(hub, sid, me, t["name"], args, ts=listed))
                out[f"{chat or 'mcp'} {sid} resources"] = said(lambda: mcp.resources(hub, sid, me))
            for r in refs:
                out[f"{chat or 'mcp'} left panel {r}"] = said(lambda: json.loads(panel_said(hub, me, r)))
            out[f"{chat or 'mcp'} inbox"] = said(lambda: hub.engine.inbox(me))
            out[f"{chat or 'mcp'} messages"] = said(lambda: hub.outbox_pending(me))
        finally:
            if holder:
                holder.__exit__(None, None, None)
    return out


def arguments(hub, tool: dict, refs, names) -> list[dict]:
    name, props, need = tool["name"], tool["inputSchema"].get("properties", {}), tool["inputSchema"].get("required", [])
    if name == "query_records":
        return [{"query": q} for q in ("type = Document", *(f'text ~ "{w}"' for w in names[:1]),
                                       *(f'under "{hub.short_title(hub.records.read(*r.split("/", 1)))}"' for r in refs if r.startswith("DocumentFolder/")))]
    if name == "find_by_key":
        return [{"key": hub.key_of(r)} for r in refs]
    word, one = (next((p for p in some if p in props), None) for some in (("text", "query", "q", "words"), ("id", "ref", "record", "about")))
    out = [{word: w} for w in (WORD, "")] if word and all(n == word for n in need) else [{}] if not need else []
    if one and all(n == one for n in need):   # a type's own tool takes the id of one of its records, any other tool a whole reference
        mine = [r for r in refs if one != "id" or name.endswith("_" + mcp.slug(r.partition("/")[0]))]
        out += [{one: r.partition("/")[2] if one == "id" else r} for r in mine]
    return out


def said(what) -> tuple[int, str]:
    try:
        return 200, json.dumps(what(), sort_keys=True, default=str)
    except (HubError, mcp.RpcError) as exc:
        return 400, f"{type(exc).__name__}: {exc} {getattr(exc, 'problems', '')}"


PARTS = (0, 1, 2, 3, "", "a-chat")   # of a walk, each a test of its own: every fourth address, and what is asked of the tools by the person and by their chat


def side_column_kept(app) -> None:
    """Half of a page's time is its side column, which says the same on every page of one person but for what the page is of, to which the left panel
    opens: ``app`` draws it once for each place a link leads to (``/records/Document``) and each thing a page is of, and gives it to every such page."""
    drawn, draw = {}, app._sidebar

    def kept(req, me) -> str:
        place = (me and me["id"], me and app.panel_here(req, me), *req["path"].split("/")[1:3])
        if place not in drawn:
            drawn[place] = draw(req, me)
        return drawn[place]
    app._sidebar = kept


def walk(y: Yard, who: str, part=None, again: dict | None = None) -> dict[str, tuple[int, str]]:
    """All there is to ask as ``who`` (or one of its ``PARTS``), and what is answered. They ask by what they know: the open records, and the words
    they search for. ``again``: the same is asked as in that walk."""
    app, refs, names, out = App(y.hub, dev=True), list(y.at.values()), (WORD, "overhaul"), {}
    side_column_kept(app)
    if not isinstance(part, str):
        urls = [u for u in again if u.startswith("/")] if again is not None else list(dict.fromkeys([*addresses(y, app, who), *queries(y, refs, names)]))
        if part is not None and again is None:
            urls = urls[part::sum(isinstance(p, int) for p in PARTS)]
        out |= {url: asked(app, who, url) for url in urls}
    if not isinstance(part, int):
        out |= tools_asked(y, who, refs, names, *([] if part is None else [(part,)]))
    failed = [f"{code} {what}" for what, (code, _) in out.items() if code >= 500]
    assert failed == []
    return out


def plain(got: str) -> str:
    """An answer without what differs each time it is asked: a form's own number, those of its fields, and an event's place in the chain of all events."""
    got = re.sub(r'name="_(?:form|submit)" value="[^"]*"|(?<=[\w-])-\d+(?:-help)?(?=")', "", got)
    got = re.sub(r'"(_id|seq|cause)": \d+|"(prev|hash|mac)": "\w+"|/track/\d+">#\d+', "", got)
    return " ".join(htmllib.unescape(got).split())


def tells(y: Yard, got: dict, asked_for=(WORD, "overhaul")) -> dict[str, list[str]]:
    """What of the limited records each answer says: their words, keys, refs, ids and files. (Not the words asked for, which come back.)"""
    refs = list(y.kept.values())
    marks = [*(y.hub.key_of(r) for r in refs), *refs, *(r.partition("/")[2] for r in refs), *y.blobs[1:]]
    out = {}
    for what, (_, text) in got.items():
        asks = urllib.parse.unquote_plus(what)
        said_ = [m for m in marks if m and m in text and re.search(rf"(?<![\w-]){re.escape(m)}(?![\w-])", text)]
        said_ += [WORD] if WORD in text and WORD not in asks else [x for x in (f"{WORD} overhaul", f"{WORD} scrap", f"{WORD} pack") if x in text and x not in asks]
        if said_:
            out[what] = said_
    return out


def differs(before: dict, after: dict) -> dict[str, tuple]:
    """Every question answered in another way: what stood there and what stands there now, from a little before the first difference."""
    out = {}
    for what in before.keys() & after.keys():
        if before[what] == after[what]:
            continue
        a, b = (before[what][0], plain(before[what][1])), (after[what][0], plain(after[what][1]))
        if a != b:
            i = next((n for n, (x, z) in enumerate(zip(a[1], b[1])) if x != z), min(len(a[1]), len(b[1])))
            out[what] = (a[0], a[1][max(0, i - 80):i + 160], b[0], b[1][max(0, i - 80):i + 160])
    return out


def limited(y: Yard, *people: str) -> None:
    """A folder with everything in it that there is to have, told to Jo and tied to what Jo opens; then limited to three others (or to ``people``).
    Made once and copied, for a test that has changed nothing in the yard before."""
    if y.fresh is None or not conftest.STANDIN.of(y.hub.db.name).is_at(y.fresh):
        return _limited(y, people)

    def build(hub) -> tuple[dict, dict, list[str]]:
        _limited(y, people)
        return y.at, y.kept, y.blobs
    y.at, y.kept, y.blobs = snapshot_onto(y.hub, "-".join(("limits-everywhere:limited", *people)), build)


def _limited(y: Yard, people) -> None:
    hub = y.hub
    y.kept["folder"] = ref(folder(hub, "sam", f"{WORD} contracts", y.at["space"]))
    y.kept["draft"] = y.written(f"{WORD} overhaul", y.kept["folder"])
    y.more(1)
    cid = live_of(hub).comment(M(hub, "sam"), y.kept["draft"], f"@jo the {WORD} needs your eye")["id"]
    live_of(hub).reply(M(hub, "jo"), y.kept["draft"], cid, f"I read the {WORD}")
    y.message(y.kept["draft"], f"{WORD} for Jo", "member:jo")
    y.message(y.kept["draft"], f"{WORD} for the desk", "role:workshop-front-desk")
    one, other = link(y.kept["draft"]), link(y.at["doc"])
    y.at["about"] = ref(y.by("sam", "create_record", "Slip", {"name": "Another slip", "about": one, "also": [one, other], "lines": [
        {"item": one, "said": f"The {WORD} first"}, {"item": other, "said": "Then the plan", "see": one}]}))
    hub.update_record(AUTOMATION, y.at["about"], {"found": {"in": [{"on": y.kept["draft"], "said": f"The {WORD} is short"}, {"on": y.at["doc"], "said": "The plan is long"}]}})
    for r in (y.kept["draft"], y.kept["folder"]):
        hub.following.follow(M(hub, "jo"), r)
    run = hub.db.runs.find_one({"record": y.at["doc"]})   # work on a record that Jo opens, which names one of these
    hub.db.runs.set(run["id"], {"ctx": {**(run.get("ctx") or {}), "input": {"like": y.kept["draft"], "why": f"As the {WORD} has it"}}})
    y.message(y.at["doc"], f"{WORD} and the plan", "member:jo")
    y.by("sam", "set_limit", y.kept["folder"], SEE, people=list(people or ("sam", "rana", "amara")), why=f"The {WORD} is not for everybody")


@pytest.mark.parametrize("part", PARTS, ids=lambda part: str(part) or "tools")
def test_nothing_says_what_is_under_a_limit_and_more_of_it_changes_no_answer(yard, part):
    limited(yard)
    asked_from = yard.hub.db.events.find_one({}, sort=[("seq", -1)])["seq"]
    before = walk(yard, "jo", part)
    told = tells(yard, before)
    yard.hub.db.events.delete({"actor": "jo", "seq": {"$gt": asked_from}})   # (what they asked is told to them: it is not what others did)
    yard.more(2)
    after = walk(yard, "jo", part, again=before)
    differ = differs(before, after)
    assert (told, differ) == ({}, {}), json.dumps({"told": told, "differ": differ}, indent=1)
    assert before.keys() == after.keys()


@pytest.mark.parametrize("part", PARTS, ids=lambda part: str(part) or "tools")
def test_who_is_on_the_limit_is_told_all_of_it(yard, part):
    """So that the walk above asks where there is something to be told."""
    limited(yard)
    told = tells(yard, walk(yard, "sam", part))
    assert len(told) > 10, sorted(told)


@pytest.mark.parametrize("part", PARTS, ids=lambda part: str(part) or "tools")
def test_a_policy_owner_who_is_kept_out_is_told_of_it_nowhere(yard, part):
    """On the track they read that something happened to a limited record, not what or which (tests/test_track_limited.py)."""
    limited(yard, "sam", "rana")
    assert tells(yard, walk(yard, "amara", part)) == {}


# ------------------------------------------------------------------------------------------------ its own address, and what is done to it
def in_a_private_space(y: Yard) -> dict[str, str]:
    """A folder and a document of a space that Jo is not in, as the folder and the document under the limit are."""
    hub = y.hub
    shed = space(hub, "The shed")
    top = ref(folder(hub, "rana", "Contracts of the shed", shed))
    out = {"folder": top, "draft": ref(doc(hub, "rana", "An overhaul of the shed", top, ("shed.docx", office("docx", "The shed")), change_summary="Written"))}
    private(hub, shed, ["sam", "rana", "amara"])
    return out


@pytest.mark.parametrize("which", ["draft", "folder"])
def test_its_address_answers_as_that_of_a_record_of_a_private_space(yard, which):
    """Every address of a limited record, and of what is under it, by its ref and by its key."""
    limited(yard)
    hub, app, r, other, differ = yard.hub, App(yard.hub, dev=True), yard.kept[which], in_a_private_space(yard)[which], {}
    file = {ref_: hub.records.read(*ref_.split("/", 1)).get("file", {}).get("blob", yard.blobs[0]) for ref_ in (r, other)}

    def urls(ref_: str) -> list[str]:
        t, _, rid = ref_.partition("/")
        ids, out = {t: rid, "Job": rid, "items": [], "run": "none", "seq": 1, "key": hub.key_of(ref_)}, []
        for method, rx, _fn, _auth in app.routes:
            if method == "GET" and ("rtype" in rx.groupindex and "rid" in rx.groupindex or "key" in rx.groupindex):
                out += _urls(rx.pattern.removesuffix("/?$"), ids, [], types=(t,), pick={"blob": [file[ref_]], "stype": ["Space"], "sid": [yard.at["space"].partition("/")[2]],
                                                                                       "field": ["file"], "version": ["1"]})
        return out

    def answer(ref_: str, url: str) -> tuple[int, str]:
        code, text = asked(app, "jo", url)
        for mark, as_ in ((ref_.partition("/")[2], "ID"), (hub.key_of(ref_), "KEY"), (file[ref_], "FILE")):
            text = text.replace(mark, as_)
        return code, plain(text)
    pairs = list(zip(urls(r), urls(other), strict=True))
    for mine, theirs in pairs:
        if (got := answer(r, mine)) != (like := answer(other, theirs)):
            differ[mine] = (got[0], got[1][-300:], like[0], like[1][-300:])
    assert len(pairs) > 20 and differ == {}, json.dumps(differ, indent=1)


@pytest.mark.parametrize("which", ["draft", "folder"])
def test_what_is_asked_about_it_is_answered_as_about_a_record_of_a_private_space(yard, which):
    """Every list, search, picker and tool that is asked with a record or its id, as somebody asks who knew it before."""
    y, hub, app = yard, yard.hub, App(yard.hub, dev=True)
    limited(y)
    r, other = y.kept[which], in_a_private_space(y)[which]

    def answers(ref_: str) -> list[tuple]:
        key, rid = hub.key_of(ref_), ref_.partition("/")[2]
        as_one = lambda x: plain(x.replace(urllib.parse.quote(ref_, safe=""), "REF").replace(rid, "ID").replace(key, "KEY").replace(key.lower(), "KEY"))   # noqa: E731
        urls = [u for u in queries(y, [ref_], (rid,)) if urllib.parse.quote(ref_, safe="") in u or rid in u]
        urls += [f"/search/advanced?q={urllib.parse.quote(q)}" for q in (f'about = "{ref_}"', f'type = Slip and also = "{ref_}"', f'under "{ref_}"')]
        out = [(as_one(u), code, as_one(text)) for u in urls for code, text in [asked(app, "jo", u)]]
        return out + [(as_one(what), code, as_one(text)) for what, (code, text) in tools_asked(y, "jo", [ref_], ()).items() if rid in what or key in what]
    differ = {a[0]: (a[1], a[2][-300:], b[1], b[2][-300:]) for a, b in zip(answers(r), answers(other), strict=True) if a != b}
    assert differ == {}, json.dumps(differ, indent=1)


def calls(y: Yard, r: str, blob: str) -> dict:
    """What somebody may try with the record ``r``, by name."""
    hub, open_, folder_, t = y.hub, y.at["slip"], y.at["folder"], r.partition("/")[0]
    live, eng = live_of(hub), hub.engine
    return {
        "read": lambda me: hub.read_record(me, r), "history": lambda me: hub.record_history(me, r), "timeline": lambda me: hub.record_timeline(me, r),
        "activity": lambda me: hub.record_activity(me, r), "signatures": lambda me: hub.signatures(me, r), "moves": lambda me: hub.transition_screen(me, r),
        "linked": lambda me: hub.linked(me, r) or hub.read_record(me, r), "limits": lambda me: hub.limits_told(me, r), "file": lambda me: hub.read_file(me, r, blob),
        "change": lambda me: hub.update_record(me, r, {"title": "Mine"}), "move": lambda me: hub.move_record(me, r, "review"), "delete": lambda me: hub.delete_record(me, r, "Not needed"),
        "place": lambda me: hub.place(me, r, folder_), "place into": lambda me: hub.place(me, open_ if t == "DocumentFolder" else y.at["pack"], r),
        "link to": lambda me: hub.link(me, open_, "beside", r), "unlink": lambda me: hub.unlink(me, open_, "beside", r), "give": lambda me: hub.assign(me, r, "sam"),
        "sign": lambda me: hub.sign_record(me, r, "approved"), "limit": lambda me: hub.set_limit(me, r, SEE, people=["jo"]), "lift": lambda me: hub.lift_limit(me, r, SEE),
        "comment": lambda me: live.comment(me, r, "Hello"), "comments": lambda me: live.comments(me, r), "join": lambda me: live.join(me, r, "body"),
        "watch": lambda me: live.watch(me, r, "body"), "follow": lambda me: hub.following.follow(me, r), "whom to mention": lambda me: live.mentions.candidates(me, r),
        "ask an agent": lambda me: hub.ask_agent(me, r, "scribe-agent"), "start": lambda me: eng.start(me, "dms-document", record=r),
        "make in it": lambda me: hub.create_record(me, "Document", {"title": "Mine", "owned_by": link(r), "parent": link(r)}),
        "refer to it": lambda me: hub.create_record(me, "Slip", {"name": "Mine", "about": link(r)}),
        "change a reference to it": lambda me: hub.update_record(me, open_, {"about": link(r)}),
    }


@pytest.mark.parametrize("which", ["draft", "folder"])
def test_what_is_tried_with_it_is_refused_as_with_a_record_of_a_private_space(yard, which):
    limited(yard)
    hub, r, other = yard.hub, yard.kept[which], in_a_private_space(yard)[which]

    def answer(ref_: str, what) -> tuple:
        try:
            return "done", str(what(M(hub, "jo")))
        except HubError as exc:
            return tuple(x.replace(ref_, "REF").replace(ref_.partition("/")[2], "ID") for x in (type(exc).__name__, str(exc), str(getattr(exc, "problems", None) or "")))
    mine, theirs = calls(yard, r, yard.blobs[1]), calls(yard, other, yard.blobs[1])
    got = {name: (answer(r, mine[name]), answer(other, theirs[name])) for name in mine}
    assert {name: x for name, x in got.items() if x[0] != x[1] or x[0][0] == "done"} == {}


# ------------------------------------------------------------------------------------------------ what names it
def test_a_field_that_names_it_reads_as_an_empty_one_and_a_save_keeps_it(yard):
    limited(yard)
    hub, slip, one, other = yard.hub, yard.at["about"], link(yard.kept["draft"]), link(yard.at["doc"])
    told = hub.read_record(M(hub, "jo"), slip)
    assert "about" not in told and told["also"] == [other] and told["lines"] == [{"item": other, "said": "Then the plan"}]
    assert told["found"] == {"in": [{"on": yard.at["doc"], "said": "The plan is long"}]} and "rows_left_out" not in told["meta"]
    assert "not shown" not in asked(App(hub, dev=True), "jo", f"/records/{slip}")[1] and hub.read_record(M(hub, "sam"), slip)["about"] == one
    held = lambda: {k: v for k, v in hub.records.read(*slip.split("/", 1)).items() if k in ("about", "also", "lines")}   # noqa: E731
    before, found = held(), hub.records.read(*slip.split("/", 1))["found"]
    yard.by("jo", "update_record", slip, {**{k: v for k, v in told.items() if k not in ("meta", "id", "resourceType")}, "name": "By Jo", "about": None})
    assert held() == before and hub.records.read(*slip.split("/", 1))["found"] == found
    more = {"item": other, "said": "And last"}
    yard.by("jo", "update_record", slip, {"also": [], "lines": [{"item": other, "said": "The plan, then"}, more]})
    assert held() == {"about": one, "also": [one], "lines": [before["lines"][0], {**before["lines"][1], "said": "The plan, then"}, more]}   # (with the link in it that they weren't shown)
    yard.by("jo", "update_record", slip, {"about": other, "lines": [{"item": other, "said": "The plan alone"}, more]})
    assert held()["about"] == other and [x["said"] for x in held()["lines"]] == [f"The {WORD} first", "The plan alone", "And last"]


def test_a_list_asks_the_database_once_about_all_that_its_records_refer_to(yard):
    limited(yard)
    hub, jo = yard.hub, M(yard.hub, "jo")
    for n in range(8):
        yard.by("sam", "create_record", "Slip", {"name": f"Slip {n}", "about": link(ref(doc(hub, "sam", f"Plan {n}", yard.at["folder"])))})

    def reads(limit: int) -> int:
        n, coll = [0], type(hub.db.records)
        with pytest.MonkeyPatch.context() as mp:
            for name in ("find", "get", "get_many"):
                was = getattr(coll, name)
                mp.setattr(coll, name, lambda self, *a, _was=was, **k: (n.__setitem__(0, n[0] + (self.name == "records")), _was(self, *a, **k))[1])
            assert len(hub.search_records(jo, "Slip", limit=limit)) == limit
        return n[0]
    assert reads(2) == reads(8)


def test_no_search_finds_a_record_by_what_it_says_of_it(yard):
    """By the words of a row about it, those that a workflow wrote of it, its id or its key."""
    limited(yard)
    hub, app, draft = yard.hub, App(yard.hub, dev=True), yard.kept["draft"]
    yard.by("sam", "create_record", "Slip", {"name": "Another slip, by hand", "about": link(draft), "lines": [{"item": link(draft), "said": f"The {WORD} first"}]})

    def found(who: str, words: str) -> dict[str, bool]:
        q, me = urllib.parse.quote(words, safe=""), M(hub, who)
        some = {url: asked(app, who, url)[1] for url in (f"/search?q={q}", f"/records/Slip?q={q}", f"/records?q={q}", f"/search/advanced?q=text+~+%22{q}%22",
                                                         f"/search/advanced?q=type+%3D+Slip+and+text+~+%22{q}%22")}
        some |= {f"mcp {ask}": said(lambda ask=ask: mcp.call_tool(hub, "core", me, "query_records", {"query": ask}))[1]
                 for ask in (f'text ~ "{words}"', f'type = Slip and text ~ "{words}"')}
        return {**{k: "Another slip" in x for k, x in some.items()}, "list": len(hub.search_records(me, "Slip", text=words)) > 0, "count": hub.count_records(me, "Slip", text=words) > 0}
    for words in (WORD, f"{WORD} first", f"{WORD} is short", draft.partition("/")[2]):
        assert set(found("sam", words).values()) == {True}, words
        assert [k for k, x in found("jo", words).items() if x] == [], words
    assert set(found("jo", "Then the plan").values()) == {True}


def test_a_view_counts_what_names_it_with_what_names_nothing(yard):
    limited(yard)
    hub, w = yard.hub, {"type": "Slip"}
    assert shown(hub, "sam", "chart", **{**w, "group_by": "about"})["counts"] == {hub.read_record(M(hub, "sam"), yard.kept["draft"])["title"]: 1, "none": 1}
    assert shown(hub, "jo", "chart", **{**w, "group_by": "about"})["counts"] == {"none": 2}
    days = shown(hub, "jo", "history", **{**w, "group_by": "about"})
    assert [(x["name"], x["values"][-1]) for x in days["history"]["series"]] == [("none", 2)]
    by_row, one_row = {**w, "rows": "lines", "group_by": "lines.*.said"}, {**w, "where": "count(record.lines.*) == 1"}
    assert shown(hub, "sam", "chart", **by_row)["counts"] == {f"The {WORD} first": 1, "Then the plan": 1}
    of_rows, over_time = shown(hub, "jo", "chart", **by_row), shown(hub, "jo", "history", **one_row)
    assert of_rows["counts"] == {"Then the plan": 1} and [shown(hub, who, "history", **one_row)["total"] for who in ("jo", "sam")] == [1, 0]
    board, table = shown(hub, "jo", "board", **{**w, "group_by": "about"}), shown(hub, "jo", "table", **{**w, "columns": ["name", "about", "also"]})
    for d in (board, table, days, of_rows, over_time):
        assert not d.get("aside") and not [x for x in (WORD, NOT_SHOWN, "may not open") if x in said_of(d) + html(hub, "jo", d)]


def test_no_number_of_what_is_kept_from_somebody_counts_it(yard):
    """Where a page says that there is more than its reader may open, a limited record is not part of that."""
    y, hub = yard, yard.hub
    limited(y)
    annex, private = ref(space(hub, "The annex")), f"{WORD} space"
    closed = y.kept["space"] = ref(space(hub, private))
    y.by("rana", "add_to_space", y.kept["draft"], annex)
    y.by("rana", "add_to_space", y.at["doc"], closed)
    seal = {"id": "Seal", "label": "Seal", "plural": "Seals", "scheme": "workshop-billing", "title": "{name}",
            "field": [{"name": "name", "required": True}, {"name": "about", "type": "reference", "target": ["Document"]}]}
    in_force(hub, seal)
    groups(hub, "sam", AUTHORS, "workshop-billing")
    may_limit(hub, "Seal", "workshop-billing")
    may_limit(hub, "Space", "document-controller")
    y.kept["seal"] = ref(y.by("sam", "create_record", "Seal", {"name": f"{WORD} seal", "about": link(y.at["doc"])}))
    app, jo = App(hub, dev=True), M(hub, "jo")

    def told() -> dict:
        listed, others = hub.listed_by_space(jo, annex)
        listing, more = hub.spaces_listing(jo, y.at["doc"])
        return {"the space lists": (len(listed), others), "it is listed in": (len(listing), more), "something under the yard": hub.under(jo, y.at["space"]).hidden,
                "of two spaces": app.spaces_told(jo, [annex, closed]), "a note on its page": "kept from you" in asked(app, "jo", f"/records/{y.at['doc']}")[1],
                "its history": len([x for x in hub.record_timeline(jo, y.at["doc"]) if x["text"].startswith("Added to ")])}
    was = {"the space lists": (0, False), "it is listed in": (1, False), "something under the yard": False, "of two spaces": ([annex, closed], 0), "a note on its page": True,
           "its history": 1}
    assert not hub.may_read(jo, "Seal") and told() == was
    y.by("sam", "set_limit", y.kept["seal"], SEE, people=["sam"], why="Not yet")
    y.by("rana", "set_limit", closed, SEE, people=["rana", "amara"], why="Not yet")
    assert told() == {**was, "it is listed in": (0, False), "of two spaces": ([annex], 0), "a note on its page": False, "its history": 0}


def test_an_agents_queue_does_not_count_work_about_it(yard):
    limited(yard)
    hub, agent = yard.hub, "scribe-agent"
    count = lambda who: (sum(hub.agent_queue_counts(M(hub, who))[agent].values()), hub.agent_queue(M(hub, who), agent)["hidden"])   # noqa: E731
    before = {who: count(who) for who in ("jo", "sam")}
    run = hub.db.runs.find_one({"record": yard.kept["draft"]})
    hub.db.items.set(hub.db.items.find_one({"run_id": run["id"]})["id"], {"claimed_by": agent, "status": "claimed", "kind": "task"})
    assert count("jo") == before["jo"] and count("sam")[0] == before["sam"][0] + 1


def test_a_message_tells_nobody_kept_out_of_it(yard):
    """Of the people a message goes to: whoever a limit keeps from its record is sent nothing; from a record that its work only names, a message
    without its words."""
    y, hub = yard, yard.hub
    limited(y)
    step = next(iter(hub.workflow_of(hub.db.runs.find_one({"record": y.kept["draft"]}))[0].steps))

    def sent(who: str, run: dict) -> str:
        """What the message says that goes to them from a run, or why none does."""
        before = hub.db.outbox.count({})
        try:
            act_message_send(hub.engine, hub.engine.run(run["id"]), step, {"to": f"member:{who}", "subject": f"The {WORD}", "body": f"Read the {WORD}"}, M(hub, "sam"))
        except ValueError as exc:
            assert hub.db.outbox.count({}) == before
            return f"none: {exc}"
        return hub.db.outbox.find_one({}, sort=[("id", -1)])["body"]
    about = hub.db.runs.find_one({"record": y.kept["draft"]})
    assert sent("jo", about) == "none: Jo Tremblay may not open the record it is about" and sent("sam", about) == f"Read the {WORD}"
    names = hub.db.runs.find_one({"record": y.at["doc"]})   # (it names the draft: ``limited``)
    assert sent("jo", names) == NEUTRAL_WORDS_BODY and sent("sam", names) == f"Read the {WORD}"


def test_a_notice_of_a_failed_step_quotes_no_error_of_work_that_names_it(yard):
    """An error quotes what it was working on: it is quoted to whoever may open every record that the work names. Sam is on the limit, Jo is not."""
    y = yard
    limited(y)
    told = lambda who, record, named: "no such page" in failure_told(y.hub, who, record, named, "no such page")   # noqa: E731
    draft, plan = y.kept["draft"], y.at["doc"]
    for record, named, jo in ((plan, draft, False), (y.kept["doc 1"], draft, False), (draft, plan, False), (plan, y.at["slip"], True)):
        assert (told("sam", record, named), told("jo", record, named)) == (True, jo), (record, named)


def test_a_message_about_it_is_in_no_list_and_answers_as_one_that_never_was(yard):
    y, hub = yard, yard.hub
    limited(y)
    app, n = App(hub, dev=True), y.message(y.kept["draft"], f"{WORD} by fax", "member:jo")
    post = y.message(y.kept["draft"], f"{WORD} by post", y.at["slip"])   # to a record that Jo opens, by work on this one
    open_ = y.message(y.at["slip"], "The slip by post")
    listed = lambda who: [k for k in (n, post, open_) if f'id="msg-{k}"' in asked(app, who, "/outbox")[1]]   # noqa: E731
    assert listed("amara") == [n, post, open_] and listed("jo") == [open_]
    refused = lambda k: [said(lambda: hub.outbox_delivered_by_hand(M(hub, "jo"), k, "By hand")), said(lambda: hub.outbox_file(M(hub, "jo"), k, y.blobs[0])),   # noqa: E731
                         [(c, plain(t)) for c, t in (asked(app, "jo", f"/outbox?msg={k}"), asked(app, "jo", f"/outbox?refused={k}"))]]
    as_one = lambda got: re.sub(rf"\b({n}|{n + 1000})\b", "N", json.dumps(got))   # noqa: E731
    assert as_one(refused(n)) == as_one(refused(n + 1000))


def test_a_mention_in_it_is_no_longer_theirs_to_read(yard):
    """Whoever was mentioned under the limit is refused in the words of any record that isn't there for them."""
    limited(yard)
    hub, jo = yard.hub, M(yard.hub, "jo")
    row = hub.db.mentions.find_one({"member": "jo", "ref": yard.kept["draft"]})
    got = said(lambda: mentions_of(hub).context(jo, row["id"]))
    assert got == (400, f"Denied: {hub.out_of_reach_words(jo, 'Document', 'read where you were mentioned')} ")


def test_a_file_is_an_event_only_beside_a_record_its_reader_may_open(yard):
    limited(yard)
    told = lambda who: {ev["subject"] for ev in Viewer(yard.hub, M(yard.hub, who)).events(yard.hub.db.events.find({"action": "file.added"}))}   # noqa: E731
    open_, kept = f"file:{yard.blobs[0]}", {f"file:{b}" for b in yard.blobs[1:]}
    assert open_ in told("jo") and not kept & told("jo") and kept <= told("sam")
