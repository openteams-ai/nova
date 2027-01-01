"""A document being revised is its revision in force to who is not shown the draft (``Hub.sees_draft``), wherever its type is listed,
filtered, sorted, counted, charted, exported or asked for over MCP: the status and every other field, and how many there are of each.
Who writes documents is told of the draft as before. Everything is invented and built in code (tests/dmstree.py)."""
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from nova import export, mcp, naming, query, schema, state_moves, views as viewmod
from nova.hub import Invalid
from nova.web.server import App

from conftest import M, tree_org
from dmstree import decide, doc, folder, in_force, link, pdf, read, ref, space
from test_dms_revision import _released_then_revised
from test_module_added_pages import _get
from test_web import call as web, server, token  # noqa: F401 - server is a fixture
from yardspace import shown, view_of

T = "Rigging the slip"
MINE = f"record.title == '{T}'"
NOTE = "Shackles are now moused"   # the draft's own words
LOOK = {"id": "Look", "key": "LK", "label": "Look", "plural": "Looks", "scheme": "documents", "title": "{what}",
        "field": [{"name": "what", "type": "string"},
                  {"name": "document", "type": "reference", "target": ["Document"], "rel": "looks-at"}]}
CARD = {"id": "Card", "key": "CRD", "label": "Card", "plural": "Cards", "scheme": "documents", "title": "{title}",
        "field": [{"name": "title", "type": "string"}, {"name": "status", "type": "choice", "choices": ["draft", "issued", "withdrawn"]},
                  {"name": "about", "type": "reference", "target": ["Document"], "rel": "is-about"}],
        "lifecycle": {"field": "status", "initial": "draft", "in_use": "issued", "terminal": ["withdrawn"], "transition": [
            {"from": ["draft"], "to": "issued"}, {"from": ["issued"], "to": "draft"}, {"from": ["issued"], "to": "withdrawn"}]}}


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


@pytest.fixture
def revised(dms):
    """The hub and a released document with a draft of its second revision: liam only reads documents, sam writes them."""
    d, _first, _draft = _released_then_revised(dms, T)
    dms.update_record(M(dms, "sam"), d, {"change_summary": NOTE})
    return dms, d


def _accepted(make, *args):
    """What ``make`` gives, or what is wrong with what it was given."""
    try:
        return make(*args)
    except Invalid as exc:
        raise AssertionError(exc.problems or str(exc)) from None


def _widget(h, who, chosen=None, **w):
    v, wrong = view_of(h, {"type": "Document", "where": MINE, **w})
    assert not wrong, wrong
    return viewmod.compute(h, M(h, who), v, None, chosen)[0]


def _asks(state: str) -> str:
    return f"{MINE} and record.status == '{state}'"


def _days(w) -> dict:
    return {s["name"]: s["values"] for s in w["history"]["series"]}


# ------------------------------------------------------------------------------------------------ a view's widgets
def _told(h, who) -> dict:
    """What each kind of widget of one type says of the document."""
    table = _widget(h, who, columns=["title", "status", "revision", "change_summary"])
    lanes = _widget(h, who, kind="board", group_by="keeper", lanes="status", columns=["title"])
    chip = _widget(h, who, {1: [0]}, kind="board", group_by="status", columns=["title"],
                   quick=[{"label": "Drafts", "where": "record.status == 'draft'"}])
    return {
        "the row": [(r["status"], r["revision"]) for r in table["rows"]],
        "cells": [[table["value"](r, c) for c in ("status", "revision")] for r in table["rows"]],
        "words of the draft": [table["value"](r, "change_summary") == NOTE for r in table["rows"]],
        **{f"{kind} of {st}": _widget(h, who, kind=kind, columns=["title", "status"], where=_asks(st))["total"]
           for kind in ("table", "list") for st in ("draft", "released")},
        "table of revision 2": _widget(h, who, columns=["title"], where=f"{MINE} and record.revision == 2")["total"],
        "board": _widget(h, who, kind="board", group_by="status", columns=["title"])["counts"],
        "board of drafts": _widget(h, who, kind="board", group_by="status", columns=["title"], where=_asks("draft"))["counts"],
        "quick filter": chip["counts"],
        "lanes": list(lanes["lane_names"].values()),
        "chart by status": _widget(h, who, kind="chart", group_by="status")["counts"],
        "chart by status, added up": _widget(h, who, kind="chart", group_by="status", measure="sum(revision)")["counts"],
        "chart of drafts": _widget(h, who, kind="chart", group_by="keeper", where=_asks("draft"))["counts"],
        **{f"number of {st}": _widget(h, who, kind="count", where=_asks(st))["total"] for st in ("draft", "released")},
        "number, the most": _widget(h, who, kind="count", measure="max(revision)")["stat"],
        "tree": [r["status"] for _, r in h.tree(M(h, who), "Document") if r["title"] == T],
    }


def test_a_widget_of_one_type_reads_the_revision_in_force_to_who_is_not_shown_the_draft(revised):
    h, _ = revised
    assert _told(h, "liam") == {
        "the row": [("released", 1)], "cells": [["Released", 1]], "words of the draft": [False],
        "table of draft": 0, "table of released": 1, "list of draft": 0, "list of released": 1, "table of revision 2": 0,
        "board": {"released": 1}, "board of drafts": {}, "quick filter": {}, "lanes": ["Released"],
        "chart by status": {"released": 1}, "chart by status, added up": {"Released": 1}, "chart of drafts": {},
        "number of draft": 0, "number of released": 1, "number, the most": "1", "tree": ["released"]}


def test_who_writes_it_is_told_of_the_draft_as_before(revised):
    h, _ = revised
    assert _told(h, "sam") == {
        "the row": [("draft", 2)], "cells": [["Released", 2]], "words of the draft": [True],
        "table of draft": 1, "table of released": 0, "list of draft": 1, "list of released": 0, "table of revision 2": 1,
        "board": {"released": 1}, "board of drafts": {"released": 1}, "quick filter": {"released": 1}, "lanes": ["Draft"],
        "chart by status": {"draft": 1}, "chart by status, added up": {"Draft": 2}, "chart of drafts": {"sam": 1},
        "number of draft": 1, "number of released": 0, "number, the most": "2", "tree": ["draft"]}


def test_a_sort_by_status_puts_it_where_its_revision_in_force_stands(revised):
    """Released comes after In review: sorted as a draft it would stand before the one in review, which says there is one."""
    h, _ = revised
    other = ref(doc(h, "sam", "Waiting", space(h, "Waiting room"), ("W.pdf", pdf("w")), keeper="sam"))
    h.update_record(M(h, "sam"), other, {"status": "review"})
    both = dict(columns=["title", "status"], sort="status", where=f"record.title in ['{T}', 'Waiting']")
    assert [r["title"] for r in _widget(h, "liam", **both)["rows"]] == ["Waiting", T]
    assert [r["title"] for r in _widget(h, "sam", **both)["rows"]] == [T, "Waiting"]


def test_a_history_chart_counts_no_day_of_the_draft(revised):
    h, d = revised
    released = h.faces(M(h, "liam"), ["Document"])[d]["version"]
    for v in h.db.record_versions.find({"type": "Document", "id": d.split("/")[1]}):   # released two days ago, revised yesterday
        day = 1 if v["version"] > released else 2
        at = (h.engine.now() - timedelta(days=day)).strftime("%Y-%m-%dT%H:%M:%SZ")
        h.db.record_versions.c.update_one({"_id": v["_id"]}, {"$set": {"at": at}})
    by = dict(kind="history", group_by="status")
    assert _days(_widget(h, "liam", days=4, **by)) == {"Released": [0, 1, 1, 1]}
    assert _days(_widget(h, "sam", days=4, **by)) == {"Released": [0, 1, 0, 0], "Draft": [0, 0, 1, 1]}
    # a window that opens after the draft's first version: how it stood is still said, as the one in force left it
    assert _days(_widget(h, "liam", days=1, **by)) == {"Released": [1]}
    assert _days(_widget(h, "sam", days=1, **by)) == {"Draft": [1]}
    assert not any(any(x) for x in _days(_widget(h, "liam", kind="history", days=4, where=_asks("draft"))).values())


def test_a_reference_followed_reads_the_revision_in_force(revised):
    h, d = revised
    in_force(h, LOOK)
    h.create_record(M(h, "rana"), "Look", {"what": "one", "document": link(d)})
    look = dict(type="Look", where=None)
    assert _widget(h, "liam", kind="chart", group_by="document.status", **look)["counts"] == {"Released": 1}
    assert _widget(h, "liam", kind="count", measure="max(document.revision)", **look)["stat"] == "1"
    assert _widget(h, "sam", kind="chart", group_by="document.status", **look)["counts"] == {"Draft": 1}
    assert _widget(h, "sam", kind="count", measure="max(document.revision)", **look)["stat"] == "2"


def test_a_view_of_one_record_lists_by_what_the_revision_in_force_names(revised):
    """A card issued about one document and redrafted about another: to who only reads, it is still about the first."""
    h, d = revised
    _accepted(in_force, h, CARD)
    rana = M(h, "rana")
    other = ref(doc(h, "sam", "Waiting", space(h, "Waiting room"), keeper="sam"))
    card = ref(h.create_record(rana, "Card", {"title": "Splice", "about": link(d)}))
    h.update_record(rana, card, {"status": "issued"})
    h.update_record(rana, card, {"status": "draft"})
    h.update_record(rana, card, {"about": link(other)})
    writer = "rana" if h.may_write(rana, "Card") else "sam"
    for who, is_of, is_not in (("liam", d, other), (writer, other, d)):
        for w in (dict(kind="table", columns=["title"]), dict(kind="count", measure="max(title)")):
            one = {"kind": w["kind"], "type": "Card", "via": "about", **{k: v for k, v in w.items() if k != "measure"}}
            assert shown(h, who, of=is_of, **one)["total"] == 1, (who, w)
            assert shown(h, who, of=is_not, **one)["total"] == 0, (who, w)
        by = dict(type="Card", kind="chart", via="about", group_by="status")
        assert sum(shown(h, who, of=is_of, **by)["counts"].values()) == 1, who
        assert not shown(h, who, of=is_not, **by)["counts"], who


# ------------------------------------------------------------------------------------------------ lists, searches and exports
def _listed(server, h, who, q: str) -> list[str]:
    code, body = web(server, "GET", f"/records/Document?{q}", token(h, who))
    assert code == 200, body[:300]
    return [re.sub(r"<[^>]+>|\s+", " ", x) for x in re.findall(r"<tr>.*?</tr>", body, re.S) if T in x]


def test_the_type_s_own_list_filters_and_searches_by_the_revision_in_force(revised, server):
    h, _ = revised
    found = {q: len(_listed(server, h, "liam", q)) for q in (
        "f.status=draft", "f.status=released", "f.status=revising", "f.revision=1", "f.revision=2", "q=moused", "q=rigging")}
    assert found == {"f.status=draft": 0, "f.status=released": 1, "f.status=revising": 0, "f.revision=1": 1, "f.revision=2": 0,
                     "q=moused": 0, "q=rigging": 1}
    assert "Released" in (row := _listed(server, h, "liam", "f.status=released")[0]) and "Draft" not in row and "revised" not in row
    found = {q: len(_listed(server, h, "sam", q)) for q in ("f.status=draft", "f.status=released", "f.status=revising", "f.revision=2", "q=moused")}
    assert found == {"f.status=draft": 0, "f.status=released": 1, "f.status=revising": 1, "f.revision=2": 1, "q=moused": 1}
    liam = M(h, "liam")
    assert h.count_records(liam, "Document", text="moused") == 0 == len(h.search_records(liam, None, text="moused"))
    assert h.count_records(M(h, "sam"), "Document", text="moused") == 1


def test_an_export_of_the_list_says_the_revision_in_force(revised):
    h, d = revised

    def said(who, out) -> set:
        lines = [x for x in out.body.decode().splitlines() if T in x]
        assert len(lines) == 1, lines
        return {w for w in ("draft", "released", "Draft", "Released") if w in lines[0].split(",")}
    assert said("liam", export.records_list(h, M(h, "liam"), "Document", "csv")) == {"released"}
    assert said("sam", export.records_list(h, M(h, "sam"), "Document", "csv")) == {"draft"}
    q = f'type = Document and title = "{T}"'
    assert said("liam", export.query_list(h, M(h, "liam"), q, "csv", ["title", "status"])) <= {"released", "Released"}
    assert query.run(h, M(h, "liam"), q + " and status = draft", limit=5).total == 0
    assert query.run(h, M(h, "liam"), q + " and status = released", limit=5).total == 1


def test_a_subject_s_file_the_records_linked_to_it_and_what_leads_there_say_the_revision_in_force(dms):
    """A card about a customer, issued as Splice and redrafted as Whipping: their file, their page, and the card that follows it and
    sits under it, name the one in force."""
    h = dms
    about = [{**f, "target": ["Customer"], "rel": "subject"} if f["name"] == "about" else f for f in CARD["field"]]
    _accepted(in_force, h, {**CARD, "parent": "under", "field": [
        *about, *({"name": n, "type": "reference", "target": ["Card"], "rel": rel} for n, rel in (("after", "follows"), ("under", "under")))]})
    rana = M(h, "rana")
    customer = f"Customer/{h.records.search('Customer', limit=1)[0]['id']}"
    card = ref(h.create_record(rana, "Card", {"title": "Splice", "about": link(customer)}))
    for change in ({"status": "issued"}, {"status": "draft"}, {"title": "Whipping"}):
        h.update_record(rana, card, change)
    last = ref(h.create_record(rana, "Card", {"title": "Seizing", "after": link(card), "under": link(card)}))
    pages = App(h, dev=False)
    for who, says in (("liam", ("Splice", "issued")), ("rana", ("Whipping", "draft"))):
        me = M(h, who)
        assert [(r["title"], r["status"]) for r in export.gather(h, me, customer)[0] if r["resourceType"] == "Card"] == [says]
        assert [(r["title"], r["status"]) for r in pages._linked_records(me, "Card", h.record_type("Card"), customer)] == [says]
        assert [(r["title"], r["status"]) for _, _, r, _, _ in h.graph_reach(me, last, "follows")["rows"]] == [says]
        assert [(r["title"], r["status"]) for r in h.ancestors(me, last)] == [says]
        assert [(r["title"], r["status"]) for kind in h.file_of(me, customer)["classes"].values() for r in kind if r["resourceType"] == "Card"] == [says]


def test_a_page_and_a_chat_that_name_it_use_the_title_and_the_status_in_force(revised):
    h, d = revised
    h.update_record(M(h, "sam"), d, {"title": "Rigging the new slip"})
    pages = App(h, dev=False)
    for who, title, state in (("liam", T, "released"), ("sam", "Rigging the new slip", "draft")):
        me = M(h, who)
        assert f">{title}<" in pages._family_link(d, me=me), who
        named = naming.told(h, me, d)
        assert (named["title"], named["status"]) == (title, state)


def test_a_document_moved_while_it_is_revised_is_listed_where_it_is_now(revised):
    """A move makes no version: the revision in force is read with the place the document is kept now, not where it was released."""
    h, d = revised
    was = schema.ref_of(read(h, d)["owned_by"])
    there = ref(folder(h, "sam", "Slipway", was))
    h.place(M(h, "sam"), d, there)
    place = lambda r: (schema.ref_of(r.get("parent")), r["revision"])   # noqa: E731
    liam = M(h, "liam")
    assert place(h.read_record(liam, d)) == (there, 1)
    assert [place(r) for r in h.search_records(liam, "Document", text="rigging")] == [(there, 1)]
    assert [place(r) for r in h.children(liam, there)] == [(there, 1)]
    assert _widget(h, "liam", kind="count", where=f"{MINE} and record.parent == '{there}'")["total"] == 1
    assert _widget(h, "liam", columns=["title"], where=f"{MINE} and record.parent == '{there}'")["total"] == 1
    h.place(M(h, "sam"), d, was)   # back at the top of its space: it has no folder now
    assert [place(r) for r in h.search_records(liam, "Document", text="rigging")] == [(None, 1)]


# ------------------------------------------------------------------------------------------------ over MCP
def test_mcp_tools_say_the_revision_in_force(revised):
    h, d = revised

    def tool(who, name, sid="dms", **args):
        res = mcp.call_tool(h, sid, M(h, who), name, args)
        assert not res.get("isError"), res
        return res["structuredContent"]
    key = h.key_of(d)
    for who, state, revision in (("liam", "released", 1), ("sam", "draft", 2)):
        got = tool(who, "read_document", id=d.split("/")[1])
        assert (got["record"]["status"], got["record"]["revision"], got["state"]) == (state, revision, state), who
        assert (NOTE in json.dumps(got)) == (who == "sam")
        assert tool(who, "find_by_key", "core", key=key)["state"] == state
        for st in ("draft", "released"):
            assert [r["ref"] for r in tool(who, "search_document", state=st)["records"] if r["ref"] == d] == ([d] if st == state else []), (who, st)
        rows = [r for w in tool(who, "view_dms_documents")["widgets"] for r in w["rows"] if r.get("ref") == d]
        assert rows and {(r["state"], r["title"]) for r in rows} == {(state, T)}, who
    asks = f'type = Document and title = "{T}" and status = '
    assert tool("liam", "query_records", "core", query=asks + "draft")["total"] == 0
    assert tool("liam", "query_records", "core", query=asks + "released")["total"] == 1


# ------------------------------------------------------------------------------------------------ its name, and its page by address
NEW = "Whipping the slip"   # what the draft is called now
RULE = {"id": "Rule", "key": "RUL", "label": "Rule", "scheme": "documents", "title": "{title}",
        "field": [*CARD["field"][:2], {"name": "text", "type": "markdown"}, {"name": "limit"}, {"name": "tag", "advanced": True},
                  {"name": "see", "type": "reference", "target": ["Rule"], "rel": "see"}],
        "lifecycle": CARD["lifecycle"]}
ISSUED = {"title": "Splicing", "text": "Tuck three strands", "limit": "ten fathoms", "tag": "with a fid"}
DRAFT = {"title": "Seizing", "text": "Frap the turns", "limit": "twelve ells", "tag": "with a marlinspike"}


def _rule(h, **more) -> str:
    """A rule made as Hitching, issued as Splicing (see Reeving) and being revised as Seizing (see Lashing)."""
    _accepted(in_force, h, {**RULE, **more})
    sam = M(h, "sam")
    reeving, lashing = (link(ref(h.create_record(sam, "Rule", {"title": t}))) for t in ("Reeving", "Lashing"))
    d = ref(h.create_record(sam, "Rule", {**ISSUED, "title": "Hitching", "see": reeving}))
    for change in ({"title": "Splicing"}, {"status": "issued"}, {"status": "draft"}, {**DRAFT, "see": lashing}):
        h.update_record(sam, d, change)
    return d


def test_no_page_calls_it_by_the_name_of_its_draft_to_who_is_not_shown_it(revised):
    """Undo: ``CatalogMixin._called_by`` gives back ``rec``."""
    h, d = revised
    in_force(h, LOOK)
    sam = M(h, "sam")
    look = ref(h.create_record(sam, "Look", {"what": "one", "document": link(d)}))
    h.update_record(sam, d, {"title": NEW})
    work = ["/board", "/runs", "/team/sam", "/views/dms-documents", "/api/runs", "/api/queue"]
    named = [f"/records/{look}", f"/records/{look}?tab=links", f"/records/{look}/export?format=print",
             "/records/Look"]   # (the list: the choices of its filter)
    asked = [f"/records/{d}{x}" for x in ("", "?edit=1", "/moves", "/workflow", "/not-allowed", "/assign", "/reporter", "/delete",
                                          "/drop-revision", "/take-back")]
    told = {p: (T in page, NEW in page) for p in (*work, *named, *asked) for page in [_get(h, "liam", p)]}
    assert {p: x for p, x in told.items() if x != (True, False)} == {}
    assert [p for p in (*work, *named, asked[1]) if NEW not in _get(h, "sam", p)] == []   # who writes it: as it is now


def test_a_version_from_before_the_one_in_force_keeps_its_own_name(dms):
    h = dms
    kind, _, rid = _rule(h).partition("/")
    rows = h.db.record_versions.find({"type": kind, "id": rid}, sort=[("version", 1)])
    for who, says in (("liam", ["Hitching", *["Splicing"] * 4]), ("sam", ["Hitching", *["Splicing"] * 3, "Seizing"])):
        with h.reading_as(M(h, who)):
            assert [h.title(r["data"]) for r in rows] == says, who


@pytest.mark.parametrize("layout", ["record", "page"])
def test_its_page_asked_for_any_way_says_no_value_of_its_draft_to_who_is_not_shown_it(dms, layout):
    """Undo: ``told`` in ``page_record``, or ``sees_draft`` in ``live_parts``."""
    h = dms
    d = _rule(h, layout=layout)
    draft, issued = [*DRAFT.values(), "Lashing"], [*ISSUED.values(), "Reeving"]
    for q in ("", "?edit=1", "?show=current", "?show=in-use", "?edit=1&show=current"):
        page = _get(h, "liam", f"/records/{d}{q}")
        assert [w for w in draft if w in page] == [] and [w for w in issued if w not in page] == [], q
    linked = {who: _get(h, who, f"/records/{d}?tab=links").split('id="tab-links"')[1] for who in ("liam", "sam")}
    assert {who: ("Reeving" in x, "Lashing" in x) for who, x in linked.items()} == {"liam": (True, False), "sam": (False, True)}
    assert [w for w in draft if w not in _get(h, "sam", f"/records/{d}?edit=1")] == []   # who writes it works on the draft


# ------------------------------------------------------------------------------------------------ where the work on the draft is
def test_the_stop_the_work_on_a_draft_waits_at_is_not_said_to_who_is_not_shown_it(dms, server):
    h = dms
    wf = json.loads((Path(__file__).parent.parent / "modules/dms/workflows/dms-document.json").read_text())
    d, _first, _draft = _released_then_revised(h, T)
    next(e for e in wf["edge"] if e["id"] == "approve")["to"] = "checking"
    wf["state"].append({"id": "checking", "label": "Being checked", "tone": "waiting",
                        "work": [{"id": "check", "title": "Check the document", "kind": "gate", "meaning": "I checked the document"}]})
    wf["edge"] += [{"id": "checked", "label": "Checked", "from": "checking", "to": "released"},
                   {"id": "unchecked", "label": "Failed the check", "from": "checking", "to": "draft"}]
    version = _accepted(h.propose_workflow, M(h, "rana"), json.dumps(wf), "a check")["version"]
    state_moves.say_for_version(h, M(h, "rana"), "dms-document", version, True, {"draft": "draft", "released": "released"})   # (the draft under way goes by it too)
    row = h.db.workflow_versions.find_one({"workflow_id": "dms-document", "version": version})
    h.approve_workflow(M(h, "amara"), "dms-document", version, records_seen=state_moves.seen_of(row))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    raw = [read(h, d)]
    assert raw[0]["status"] == "checking"
    assert h.stops_of(M(h, "liam"), raw) == {}
    assert h.read_record(M(h, "liam"), d)["status"] == "released"   # (the revision in force: where the draft waits is not theirs)
    assert "Being checked" not in "".join(_listed(server, h, "liam", "f.status=released"))
    assert _widget(h, "liam", kind="board", group_by="status", columns=["title", "status"])["counts"] == {"released": 1}
