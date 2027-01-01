"""A link to a record follows that record's access, wherever it is shown (#763): who may not open a record finds neither its id, nor its key, nor a word of
its title in anything they do open. The audit of every place that writes a reference out (``visibility.told``): each address of the API, for a record of
every type; the pages of each of these records, what is exported, each tool that reads, and what an agent is given. A new address or tool is in it by itself,
or in ``APART`` with why it is not.

In a yard with one document that a limit keeps from Jo and one quote, a type Jo doesn't read, both named by every field of a record of each type Jo does
read: in a reference, a list, a table, an object, a bare ``Type/id`` and a link in a text. Liam may open both, and finds them there. All invented."""
import dataclasses
import io
import json
import re
import zipfile

import pytest

import conftest
from conftest import M, snapshot_onto
from dmstree import doc, in_force, link, office, ref, space
from nova import acting, export, mcp, schema
from nova.hub import member_ref
from nova.limits import SEE
from nova.live import live_of
from nova.web.server import App
from test_core_is_neutral import _urls
from test_kept_in_a_place import QUOTE
from test_limits import AUTHORS, may_limit
from test_limits_everywhere import arguments, said, side_column_kept
from test_module_workflows import install
from test_unshown_is_kept import SHEET

NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
PARTS = 6   # of what is asked, each a test of its own
APART = {  # the API's addresses that the audit does not ask, and why
    "/api/events": "the track says of each event what its reader may be told (``Viewer.event``; tests/test_track_subjects.py)",
    "/api/pictures/(?P<run>[\\w-]+)": "nobody asked for a picture (tests/test_prompt_box.py)",
}
NOT_MADE = {  # types of which no record is made here, and why
    "View": "its fields are the settings of a view, and what it shows is asked for each reader (tests/test_one_access_answer.py)",
    "SpacePicture": "its table is what a drawing asks for, not a reference: ``visibility._places_told``",
}


# ------------------------------------------------------------------------------------------------ the yard
def filled(hub, rt, both: list[str]) -> dict:
    """A record of the type in which every field that can names both records."""
    named = {n for t in (rt, schema.bases().get(rt.base or "")) if t for n in schema.TITLE_PART.findall(t.title or "")}
    homes = {(rt.owner or {}).get("path"), rt.parent and rt.field(rt.parent)["path"], (rt.part_of or {}).get("path")}
    words = "See " + " and ".join(f"[[{x}]]" for r in both for x in (r, hub.key_of(r), hub.records.read(*r.split("/"))["title"])
                                  if hub.mention_ref(rt, x) == r) + " there."
    data: dict = {}
    for f in rt.fields:
        path, kind, one = f["path"], f["type"], both[len(data) % 2]
        if rt.lifecycle and path == rt.lifecycle["path"]:
            value = rt.lifecycle.get("initial")
        elif path in homes:
            value = link(both[1])   # (kept in the limited one, it would be under the limit itself)
        elif path == "space_specification":   # (a space that names anything else is open to nobody)
            value = link("SpaceSpecification/standard")
        elif kind == "reference":
            value = [link(r) for r in both] if f.get("list") or path.endswith(".*") else link(one)
        elif kind == "table":
            value = [{c["path"]: link(r) if c["type"] == "reference" else r for c in f["columns"] if c["type"] in ("reference", "string", "text") and "." not in c["path"]}
                     for r in both]
        elif kind == "choice":
            value = next(iter(f.get("choices") or ()), None)
        else:
            value = {"markdown": words, "string": one, "text": one, "list": None if f.get("people") else both,
                     "object": (held := {"in": [{"on": r, "said": "of it"} for r in both], "one": both[1], "two": both[0]}), "json": held}.get(kind)
            value = f"An open {rt.label.lower()}" if f["name"] in named and kind in ("string", "text") else value
        if value is not None and "*" not in (path := path.removesuffix(".*")):
            try:
                data = schema.put(data, path, value)
            except ValueError:   # a place inside a list that only a code writes
                continue
    return data


def build(h, *more: str) -> dict:
    """The yard, with each module in ``more`` installed beside its own (one with an audit of its types in a test file of its own)."""
    conftest.tree_org(h)
    for module in more:
        install(h, module)
    in_force(h, QUOTE, SHEET)
    may_limit(h, "Document", AUTHORS, "document-controller")
    unread = h.lists_for("Quote")
    h.authz.write([(x, rel, member_ref(who)) for who in ("jo", "liam") for x in sorted({h.lists_for(t) for t in h.record_types()} | {f"scheme:{c}" for c in h._field_schemes()}) if who == "liam" or x != unread
                   for rel in ("viewer", "editor", "deleter", "creator")] + [(h.lists_for("Sheet"), "viewer", member_ref("scribe-agent"))])
    top = ref(space(h, "The yard"))
    limited = ref(doc(h, "sam", "Zephyr overhaul", top, ("Zephyr overhaul.docx", office("docx", "Zephyr"))))
    quote = ref(h.create_record(NOVA, "Quote", {"title": "Quasar refit", "owned_by": link(top)}))
    both, at, jo = [limited, quote], {}, M(h, "jo")
    h.write_limit(M(h, "sam"), limited, SEE, ["sam", "liam"], [])
    for tid, rt in h.record_types().items():
        if rt.abstract or tid in NOT_MADE or tid in h.types_kept_apart() or not h.may_read(jo, tid):
            continue
        data = filled(h, rt, both)
        rec = h.records.create(tid, {k: v for k, v in data.items() if isinstance(v, str) and "[[" not in v or rt.owner and k == rt.owner["path"]})
        h._write_version(rt, rec, NOVA, None, limits=False)
        rec = h.records.update(tid, rec["id"], {**rec, **data})
        h._write_version(rt, rec, NOVA, None, limits=False)
        at[tid] = ref(rec)
    assert [r for r in at.values() if not h.may(jo, "view", r)] == [] and len(at) > 30 and not any(h.may(jo, "view", r) for r in both)
    for r in both:
        h.link(M(h, "liam"), at["Sheet"], "beside", r)
        live_of(h).comment(M(h, "sam"), at["Document"], f"As [[{r}]] has it, and [[{h.key_of(r)}]]")
    h.link(M(h, "liam"), at["Sheet"], "beside", at["Document"])
    return {"at": at, "both": both}


@pytest.fixture
def yard(hub, frozen_clock):
    """``(hub, a record of each type by the type, the two that Jo may not open)``."""
    got = snapshot_onto(hub, "links-follow-access", build, modules=["dms"])
    return hub, got["at"], got["both"]


def marks(hub, both) -> list[str]:
    """What would name one of them: its id, its key, a word of its title."""
    return [m for r in both for m in (r.partition("/")[2], hub.key_of(r), hub.records.read(*r.split("/"))["title"].split()[0])]


def words(body: bytes) -> str:
    if body[:2] == b"PK":   # an office file
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
    return body.decode("utf-8", "replace")


def named(text: str, those: list[str]) -> list[str]:
    return [m for m in those if re.search(rf"(?<![\w-]){re.escape(m)}(?![\w-])", text)]


def asked(app, who: str, url: str) -> tuple[int, str]:
    code, headers, body = app.handle("GET", url, {"cookie": f"nova_as={who}"}, b"")
    return code, f"{headers.get('Location', '')}\n{headers.get('Content-Disposition', '')}\n{words(body)}"


def addresses(hub, app, at: dict) -> list[str]:
    """Each address of the API for a record of every type, and what is drawn of each: its page, its history, its form."""
    ids = {**{t: r.partition("/")[2] for t, r in at.items()}, "Job": at["Document"].partition("/")[2], "items": [i["id"] for i in hub.db.items.find({}, sort=[("id", 1)], limit=4)],
           "run": hub.db.runs.find_one({}, sort=[("id", 1)])["id"], "seq": 1, "key": hub.key_of(at["Document"])}
    pick = {"blob": ["0" * 64], "sha": ["0" * 64], "mid": ["rana"], "sid": [ids["Space"]], "stype": ["Space"], "vid": ["all-documents"], "wid": ["dms-document"], "oid": ["1"],
            "ver": ["1"], "field": ["body"], **{k: ["none"] for k in ("bid", "tid", "lid", "aid", "run")}}
    out, unasked = [], []
    for method, rx, _fn, _auth in app.routes:
        pattern = rx.pattern.removesuffix("/?$")
        if method == "GET" and pattern.startswith("/api/") and pattern not in APART and not pattern.endswith("/poll"):   # (a poll waits; ``state`` says the same)
            urls = _urls(pattern, ids, [], types=list(at), defined={"types": "Document"}, pick=pick)
            out += urls
            unasked += [] if urls else [pattern]
    assert unasked == [], "the audit has no address for these (give it one, or say why not in APART):\n" + "\n".join(unasked)
    for t, r in at.items():
        out += [f"/api/records/{r}?format={x}" for x in ("json", "odt", "print")] + [f"/api/records/{t}/$export?format={x}" for x in ("csv", "ods")]
        out += [f"/records/{r}", f"/records/{r}?edit=1", *(f"/records/{r}?tab={x}" for x in ("links", "history", "work")), f"/records/{r}/changes", f"/records/{r}/history.csv", f"/records/{r}/compare?a=1&b=2"]
    return list(dict.fromkeys(out))


@pytest.mark.parametrize("part", range(PARTS))
def test_no_answer_names_a_record_that_its_reader_may_not_open(yard, part):
    """Undo: ``_api_told`` out of the dispatcher; ``text_told`` out of ``markdown_html``; ``told`` out of ``Live.comments``; ``_shut(owner)`` out of ``record_href``."""
    hub, at, both = yard
    app, those = App(hub, dev=True), marks(hub, both)
    side_column_kept(app)
    got = {url: asked(app, "jo", url) for url in addresses(hub, app, at)[part::PARTS]}
    assert [url for url, (code, _) in got.items() if code >= 500] == []
    assert {url: which for url, (_, text) in got.items() if (which := named(text, those))} == {}


def test_the_linked_tab_counts_what_it_lists_and_lists_what_its_reader_may_open(yard):
    """Undo: ``shut(to)`` at the end of ``RecordPages._link_sets``."""
    hub, at, _both = yard
    app = App(hub, dev=True)
    side_column_kept(app)
    listed = {}
    for t, r in at.items():
        for who in ("jo", "liam"):
            closed, tab = (asked(app, who, f"/records/{r}{x}")[1] for x in ("", "?tab=links"))
            panel = tab.partition('id="tab-links"')[2].partition("</ul></div>")[0]
            count = [int(n) for page in (closed, tab) for n in re.findall(r'<a href="\?tab=links#tabs"[^>]*>Linked (\d+)</a>', page)]
            assert "you may not open" not in panel and count == [panel.count("<li>")] * len(count), (t, who, count)
            listed[t, who] = count[:1]
    assert (listed["Sheet", "jo"], listed["Sheet", "liam"], listed["Document", "jo"]) == ([1], [3], [1])


def test_who_may_open_them_finds_them_in_each_answer(yard):
    """What the audit looks for is there to be found, in every form."""
    hub, at, both = yard
    app, those = App(hub, dev=True), marks(hub, both)
    ids = [r.partition("/")[2] for r in both]
    for t, r in at.items():
        code, text = asked(app, "liam", f"/api/records/{r}")
        assert code == 200 and named(text, ids) == named(json.dumps(hub.records.read(t, r.partition("/")[2])), ids) != [], t
    assert set(ids) <= set(named(asked(app, "liam", f"/records/{at['Sheet']}")[1], those))
    assert "Not shown" in asked(app, "jo", f"/records/{at['Sheet']}")[1]   # where a sentence had a link


@pytest.mark.parametrize("chat", ["", "a-chat"], ids=["the person", "their chat"])
def test_no_tool_that_reads_names_it(yard, chat):
    """Undo: ``told`` out of ``mcp.run_tool``."""
    hub, at, both = yard
    those, out, used = marks(hub, both), {}, set()
    with acting.acting_for(hub, M(hub, "jo"), chat) if chat else acting.at_a_page(M(hub, "jo")) as me:
        me = me or M(hub, "jo")
        for sid in (s["id"] for s in mcp.servers(hub)):
            try:
                listed = mcp.tools(hub, sid, me)
            except mcp.RpcError:   # not theirs to connect to
                continue
            for t in (t for t in listed if t["annotations"].get("readOnlyHint")):
                for args in arguments(hub, t, list(at.values()), ("Yard",)):
                    out[f"{sid} {t['name']} {args}"] = said(lambda: mcp.call_tool(hub, sid, me, t["name"], args, ts=listed))
                    used.add(t["name"])
            for x in mcp.resources(hub, sid, me):
                out[f"{sid} {x['uri']}"] = said(lambda: (x, mcp.read_resource(hub, sid, me, x["uri"])))
    assert {"read_sheet", "read_document", "query_records", "find_by_key"} <= used, sorted(used)
    assert {what: which for what, (_, text) in out.items() if (which := named(text, those))} == {}


def test_a_copy_of_the_organization_names_nothing_that_who_makes_it_may_not_open(yard):
    """Undo: ``told`` out of ``export.plain_json``."""
    hub, at, both = yard
    limited, amara = both[0], M(hub, "amara")   # a policy owner, whom the limit keeps out as well
    assert not hub.may(amara, "view", limited)
    for fmt in ("ndjson", "csv"):
        files, _ = export.everything(hub, amara, fmt)
        assert "Sheet" in {n.split(".")[0] for n in files}
        assert {n: which for n, body in files.items() if (which := named(words(body), marks(hub, [limited])))} == {}


def test_an_agent_is_given_nothing_that_names_it(yard):
    """Undo: ``handed`` in ``Engine._build_step_view``."""
    hub, at, both = yard
    item = hub.db.items.find_one({"kind": "task"}, sort=[("id", 1)]) or hub.db.items.find_one({}, sort=[("id", 1)])
    run = {**hub.db.runs.get(item["run_id"]), "record": at["Sheet"], "ctx": {"input": {"like": both[1], "why": f"As [[{both[0]}]] has it"}}}
    wf, _ = hub.workflow_of(run)
    step = dataclasses.replace(wf.step(item["step_id"]), kind="task", context=["record:documents", "input"], review_of=None)
    agent = M(hub, "scribe-agent")
    assert hub.may(agent, "view", at["Sheet"]) and not any(hub.may(agent, "view", r) for r in both)
    given = json.dumps(hub.engine._build_step_view(agent, item, run, wf, step)["context"], default=str)
    assert "Not shown" in given and at["Sheet"].partition("/")[2] in given and named(given, marks(hub, both)) == []


@pytest.mark.parametrize("which", [0, 1], ids=["limited", "unread"])
def test_work_that_is_theirs_is_there_without_the_record_it_is_about(yard, which):
    """Undo: ``Hub.ref_told`` for the ``record`` of ``Engine.inbox``."""
    hub, at, both = yard
    item = hub.db.items.find_one({"kind": "task"}, sort=[("id", 1)])
    hub.db.runs.set(item["run_id"], {"record": both[which], "subject": both[which]})
    hub.db.items.set(item["id"], {"assignee": "jo", "claimed_by": "jo", "status": "claimed"})
    got = json.loads(asked(App(hub, dev=True), "jo", "/api/inbox")[1])["items"]
    told = mcp.call_tool(hub, "core", M(hub, "jo"), "list_inbox", {})["structuredContent"]["items"]
    for items in (got, told):   # (one about a record that a limit keeps from them isn't there: ``Engine.inbox``)
        mine = [i for i in items if i["id"] == item["id"]]
        assert [i["record"] for i in mine] == ([None] if which else [])
        assert {k: v for i in items for k, v in i.items() if named(json.dumps(v, default=str), marks(hub, both))} == {}
    if which:   # by the key it goes by for them they find it, and others don't
        key = next(i["key"] for i in told if i["id"] == item["id"])
        assert hub.find_key(M(hub, "jo"), key) == {"key": key, "item": item["id"]} and hub.find_key(M(hub, "liam"), key) is None
        app = App(hub, dev=True)
        assert {url: got for url in ("/", "/inbox", "/board", f"/items/{item['id']}", f"/runs/{item['run_id']}") if (got := named(asked(app, "jo", url)[1], marks(hub, both)))} == {}
