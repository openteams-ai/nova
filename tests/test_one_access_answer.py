"""Every widget gives one answer about what its viewer may read (issue #554, phase 2): a count, a table, a list, a board, a
chart, a line, a history, a tree, a timeline and a calendar over the same records read the same kinds of record, stop in the same
words where a condition reads a field that isn't the viewer's to read, and say "Not shown" once for every reference to a
record the viewer can't open (``nova/views_access.py``).

Held on the boatyard (tests/packs/neutral) with types of its own. Una, the yard lead, reads all of it. Kit, at the online
desk, reads the yard's work (the scheme ``yardwork``) and nothing in the scheme ``berths``: not a cost, not a sponsor, not
a sealed task, and not the crew that Kit isn't in.
"""
import json

import pytest

from conftest import own_line, snapshot_hub
from nova import export, importer, mcp
from nova import pack as packmod
from nova import views as viewmod
from nova.web.server import App
from test_core_is_neutral import NEUTRAL

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

CREW = {"id": "Crew", "label": "Crew", "scheme": "yardwork", "title": "{name}",
        "members": {"field": "members", "override": ["yard-lead"], "restricted": "private"},
        "field": [{"name": "name", "required": True}, {"name": "members", "type": "member", "list": True},
                  {"name": "private", "type": "boolean"}]}
SPONSOR = {"id": "Sponsor", "label": "Sponsor", "key": "SPN", "scheme": "berths", "title": "{name}",
           "field": [{"name": "name", "required": True}, {"name": "region"}]}
QUAY = {"id": "Quay", "label": "Quay", "scheme": "yardwork", "title": "{name}",
        "field": [{"name": "name", "required": True}, {"name": "shut", "type": "date", "scheme": "berths"}]}
TASK = {"id": "DockTask", "label": "Dock task", "key": "DTK", "scheme": "yardwork", "title": "{what}", "parent": "under",
        "field": [{"name": "what", "required": True},
                  {"name": "quay", "type": "reference", "target": ["Quay"]},
                  {"name": "under", "type": "reference", "target": ["DockTask"]},
                  {"name": "sponsor", "type": "reference", "target": ["Sponsor"]},
                  {"name": "crew", "type": "reference", "target": ["Crew"]},
                  {"name": "helpers", "type": "reference", "target": ["Crew"], "list": True},
                  {"name": "status", "type": "choice", "choices": ["open", "done"]},
                  {"name": "on", "type": "date"}, {"name": "until", "type": "date"},
                  {"name": "hours", "type": "number"},
                  {"name": "place", "type": "string", "rank": True},
                  {"name": "cost", "type": "number", "scheme": "berths"},
                  {"name": "billed", "type": "date", "scheme": "berths"},
                  {"name": "payer", "type": "reference", "target": ["Quay"], "scheme": "berths"}]}
NAVAL = {"id": "NavalQuay", "label": "Naval quay", "scheme": "berths", "extends": "Quay", "title": "{name}"}
SEALED = {"id": "SealedTask", "label": "Sealed task", "key": "SLT", "scheme": "berths", "extends": "DockTask", "title": "{what}"}

KINDS = {  # every kind of widget over records, as each draws the same dock tasks
    "count": {}, "summed": {"kind": "count", "measure": "sum(hours)"}, "table": {"columns": ["what"]}, "list": {"columns": ["what"]},
    "board": {"group_by": "status"}, "chart": {"group_by": "status"}, "by month": {"kind": "chart", "group_by": "on:month"},
    "line": {"x": "on:month"}, "history": {"days": 3}, "tree": {}, "timeline": {"start": "on", "end": "until"},
    "calendar": {"date": "meta.lastUpdated"}}


def _build(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")
    h.add_member(una, {"id": "kit", "name": "Kit Boudreau", "kind": "person", "roles": ["online-desk"]})
    for doc in (CREW, SPONSOR, QUAY, NAVAL, TASK, SEALED):
        h.approve(finn, "type", doc["id"], h.propose("type", una, json.dumps(doc), "what the quays need")["version"])
    for kind in ("NavalQuay", "SealedTask"):   # read by whoever reads their scheme, and not by all who read what they are under
        own_line(h, kind)

    def make(t, **data):
        return f"{t}/{h.create_record(una, t, data)['id']}"
    ids = {"quay": make("Quay", name="North quay", shut="2026-12-31"), "gang": make("Crew", name="Hull gang", private=True, members=["finn"]),
           "watch": make("Crew", name="Night watch", private=True, members=["finn"]),
           "ours": make("Crew", name="Open crew", private=False, members=["kit"]),
           "acme": make("Sponsor", name="Acme Marine", region="Fundy"), "bolt": make("Sponsor", name="Bolt Rigging", region="Minas")}

    def task(t, what, day, hours, **more):
        ids[what] = make(t, what=what, on=day, until=day, hours=hours, status=more.pop("status", "open"), quay=ids["quay"], **more)
    task("DockTask", "Fix the ladder", "2026-11-03", 1, cost=5, sponsor=ids["acme"], crew=ids["gang"], place="a", billed="2026-11-05")
    task("DockTask", "Paint the bollards", "2026-11-10", 2, cost=50, sponsor=ids["bolt"], crew=ids["watch"], place="b", status="done")
    task("DockTask", "Sweep the slip", "2026-12-01", 4, cost=500, crew=ids["ours"], place="c", payer=ids["quay"])
    task("SealedTask", "Settle the claim", "2026-12-02", 8, cost=5, place="d")
    return ids


@pytest.fixture
def quays(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path)
    return snapshot_hub("one-access-answer", NEUTRAL, _build, result=True)


def shown(hub, who, name=None, of=None, **w):
    """One widget over the dock tasks as ``who`` is shown it, by its name in ``KINDS`` (or as given); ``of``: in a view of it."""
    one, wrong = viewmod.widget({"kind": name, "type": "DockTask", **(KINDS[name] if name else {}), **w}, 0)
    assert not wrong, wrong
    v = viewmod.View(id="t", title="T", widgets=[one], of=of.split("/")[0] if of else None)
    assert not hub.check_view(v), hub.check_view(v)
    me = hub.member(who)
    return viewmod.compute(hub, me, v, viewmod.context(hub, me, v, of))[0]


def number(d) -> float:
    """What a widget says there is: the hours, for the one that adds them up; else how many records."""
    if d["kind"] == "history":
        return sum(s["values"][-1] for s in d["history"]["series"])
    if d["kind"] == "line":
        return sum(sum(s["values"]) for s in d["line"]["series"])
    if d["kind"] in ("chart", "board"):
        return sum(d["counts"].values())
    if d["kind"] == "timeline":
        return len(d["bars"]) + d["undated"]
    return d["number"] if d.get("measure") else d["total"] if d["kind"] == "count" else len(d["rows"])


def html(hub, who, d) -> str:
    me = hub.member(who)
    app = App(hub, dev=False)
    app._local.me = me
    return app.view_widget({"me": me, "query": {}, "path": "/views/t"}, me, d)


def said(d) -> str:
    return json.dumps({k: v for k, v in d.items() if k != "value"}, default=str)


# ------------------------------------------------------------------------------------------ a kind of record of its own
@pytest.mark.parametrize("via", [None, "quay"])
def test_every_widget_reads_the_kinds_its_viewer_may_read(quays, via):
    """A sealed task is a dock task with a scheme of its own: whoever reads that scheme sees four tasks in every widget, and
    whoever doesn't sees three, in the widgets of one quay's page as in any other."""
    hub, ids = quays
    of = {"of": ids["quay"], "via": via} if via else {}
    for who, n, hours in (("una", 4, 15), ("kit", 3, 7)):
        got = {k: number(shown(hub, who, k, **of)) for k in KINDS}
        assert got == {k: hours if k == "summed" else n for k in KINDS}, who
    assert "Settle" not in " ".join(said(shown(hub, "kit", k, **of)) for k in KINDS)


def test_a_reference_followed_reads_the_kinds_its_viewer_may_read(quays):
    """A chart by the name of the quay each task is at: a naval quay, a kind of quay with a scheme of its own, is named to who
    reads that scheme, and is no value to anyone else, as a quay out of reach is."""
    hub, _ = quays
    una = hub.member("una")
    naval = hub.create_record(una, "NavalQuay", {"name": "Jetty Nine"})
    hub.create_record(una, "DockTask", {"what": "Guard the jetty", "quay": f"NavalQuay/{naval['id']}", "on": "2026-12-03"})
    by_name = {who: shown(hub, who, "chart", group_by="quay.name")["counts"] for who in ("una", "kit")}
    assert by_name == {"una": {"Jetty Nine": 1, "North quay": 4}, "kit": {"North quay": 3, "none": 1}}


# ------------------------------------------------------------------------------------------ a record out of reach, named
CLOSED = {"sponsor": ("acme", "bolt"), "crew": ("gang", "watch")}  # of a kind Kit doesn't read; of a crew Kit isn't in


def groups(d) -> dict:
    """The groups a widget draws, by what each is called, and how many each holds."""
    if d["kind"] == "history":
        return {s["name"]: s["values"][-1] for s in d["history"]["series"]}
    if d["kind"] == "line":
        return {s["name"]: sum(s["values"]) for s in d["line"]["series"]}
    if d["kind"] == "timeline":
        return {g: sum(b["group"] == g for b in d["bars"]) for g in {b["group"] for b in d["bars"]}}
    if d.get("lanes"):
        return {d["lane_names"].get(k, k): n for k, n in d["lane_counts"].items()}
    if d.get("split"):
        return {**{s["title"]: len(s["rows"]) for s in d["split"]["sections"] if s["rows"]}, **({"none": len(d["split"]["unsectioned"])} if d["split"]["unsectioned"] else {})}
    return dict(d["counts"])


@pytest.mark.parametrize("field", list(CLOSED))
def test_every_reference_to_a_record_out_of_reach_is_one_group_not_shown_or_as_if_there_were_none(quays, field):
    """In a cell, a group, a lane, a section, a series and a band, the records whose kind isn't the viewer's to read are "Not shown", together.
    One that is limited to a crew the viewer isn't in is told to nobody else: the row is with those that name none. Una sees each by name."""
    hub, ids = quays
    drawn = {"board": {"group_by": field}, "lanes": {"kind": "board", "group_by": "status", "lanes": field},
             "chart": {"group_by": field}, "measured": {"kind": "chart", "group_by": field, "measure": "sum(hours)"},
             "line": {"series": field}, "history": {"group_by": field}, "timeline": {"group_by": field},
             "sections": {"kind": "list", "order": "rank", "sections": field}}
    where = "record.what != 'Settle the claim'"
    rest = 1 if field == "crew" else 0   # the third task's crew is one Kit may open; it has no sponsor
    for name, w in drawn.items():
        for who in ("kit", "una"):
            d = shown(hub, who, name if name in KINDS else None, where=where, columns=["what", field] if name != "history" else None, **w)
            got, page = groups(d), html(hub, who, d)
            tells = [x for x in CLOSED[field] if ids[x] in page or ids[x] in json.dumps(got)] + [
                x for x in ("Acme Marine", "Bolt Rigging", "Hull gang", "Night watch", "SPN-") if x in page]
            if who == "una":
                assert "Not shown" not in got and len(got) == 3, (name, got)
                continue
            if field == "crew":
                assert "Not shown" not in got and "Not shown" not in page, (name, got)
            apart = "Not shown" if field == "sponsor" else "" if d["kind"] == "timeline" else "none"
            assert got.pop(apart, None) == (3 if name == "measured" else 2), (name, got)
            assert len([k for k in got if k not in ("none", "")]) == rest, (name, got)
            assert not tells and ("Not shown" in page) == (field == "sponsor"), (name, tells)
    for kind in ("table", "list", "tree", "board"):
        d = shown(hub, "kit", kind, where=where, columns=["what", field])
        cells = [d["value"](r, field) for r in d.get("rows") or [r for g in d["groups"].values() for r in g]]
        assert cells.count("Not shown") == (2 if field == "sponsor" else 0) and not any(ids[x] in str(c) for x in CLOSED[field] for c in cells), (kind, cells)
    rows = [shown(hub, "una", "table", where=where, sort="on")["value"](hub.records.read(*ids[t].split("/")), field)
            for t in ("Fix the ladder", "Paint the bollards")]
    assert rows == [hub.labelled(hub.records.read(*ids[x].split("/")), short=True) for x in CLOSED[field]]


def test_an_export_and_a_view_read_over_mcp_say_the_same_of_a_record_out_of_reach(quays):
    """The words of a list's export, and the groups of a view an agent or a connected client reads, are the page's."""
    hub, ids = quays
    kit, una, rt = hub.member("kit"), hub.member("una"), hub.record_type("DockTask")
    rec = hub.records.read(*ids["Fix the ladder"].split("/"))
    f = {n: rt.field(n) for n in CLOSED}
    assert [export.value_words(hub, kit, f[n], rec) for n in CLOSED] == ["Not shown", "Not shown"]
    assert export.value_words(hub, una, f["sponsor"], rec) == f"Acme Marine ({ids['acme']})"
    view = {"id": "by-sponsor", "title": "By sponsor", "widget": [{"kind": "chart", "title": "Sponsors", "type": "DockTask", "group_by": "sponsor"}]}
    hub.save_view(una, json.dumps(view))
    got = mcp.call_tool(hub, "organization", kit, "view_by_sponsor", {})
    assert not got["isError"], got
    assert got["structuredContent"]["widgets"][0]["counts"] == {"Not shown": 2, "none": 1}


# ------------------------------------------------------------------------------------------ a field that isn't theirs
def test_a_condition_on_a_field_the_viewer_may_not_read_stops_every_widget_in_the_same_words(quays):
    """No rows, no number, and a line that doesn't name the field: of the widget's own condition, a chip switched on, and a
    condition on the record the view is of."""
    hub, ids = quays
    asks = "needs access to berths records"
    conditions = {"record.cost > 10": 2, "record.cost != 5": 2, "record.on < of.shut": 4}
    for where, n in conditions.items():
        for k in KINDS:
            of = {"of": ids["quay"], "via": "quay"}
            full, none = (shown(hub, who, k, where=where, **of) for who in ("una", "kit"))
            assert full["note"] is None and (k == "summed" or number(full) == n), (where, k)
            page = html(hub, "kit", none)
            assert none["note"] == asks and not none["rows"] and not none["total"] and not none.get("groups"), (where, k)
            assert "Not shown: needs access" in page and "badge" not in page and "cost" not in page.lower() and "shut" not in page.lower(), (where, k)
    one, _ = viewmod.widget({"kind": "board", "type": "DockTask", "group_by": "status", "quick": [
        {"label": "Dear", "where": "record.cost > 10"}, {"label": "Open", "where": "record.status == 'open'"}]}, 0)
    v = viewmod.View(id="t", title="T", widgets=[one])
    for on, note, n in (({}, None, 3), ({1: [1]}, None, 2), ({1: [0]}, asks, 0)):
        d = viewmod.compute(hub, hub.member("kit"), v, quick=on)[0]
        assert (d["note"], d["total"]) == (note, n), on


def test_a_column_a_sort_and_a_group_on_such_a_field_are_left_out(quays):
    """What only dresses the records is left out, and the records stay; what a widget can't be drawn without (a chart's and a
    board's group, a line's, a timeline's and a calendar's dates, a measure) is asked for as a condition is."""
    hub, _ = quays
    for kind in ("table", "list", "tree", "board"):
        w = dict(columns=["what", "cost", "payer"], **({"sort": "cost", "descending": True} if kind in ("table", "list") else {}))
        una, kit = shown(hub, "una", kind, **w), shown(hub, "kit", kind, **w)
        assert [c["path"] for c in una["columns"]] == ["what", "cost", "payer"] and number(una) == 4, kind
        assert [c["path"] for c in kit["columns"]] == ["what"] and number(kit) == 3 and kit["note"] is None, kind
        assert "Cost" in html(hub, "una", una) or kind in ("list", "board"), kind
        assert "Cost" not in html(hub, "kit", kit) and "Payer" not in html(hub, "kit", kit), kind
    plain = [r["what"] for r in shown(hub, "kit", "table")["rows"]]
    assert [r["what"] for r in shown(hub, "kit", "table", sort="cost", descending=True)["rows"]] == plain
    assert [r["what"] for r in shown(hub, "una", "table", sort="cost", descending=True)["rows"]][:2] == ["Sweep the slip", "Paint the bollards"]
    for left_out in ({"name": "board", "lanes": "payer"}, {"name": "list", "order": "rank", "sections": "payer"},
                     {"name": "timeline", "group_by": "payer"}):
        una, kit = shown(hub, "una", **left_out), shown(hub, "kit", **left_out)
        assert number(una) == 4 and number(kit) == 3 and kit["note"] is None, left_out
        assert una.get("lanes_of") or una.get("split") or una.get("group_by") and una["kind"] == "timeline", left_out
        assert not kit.get("lanes_of") and not kit.get("split") and not (kit["kind"] == "timeline" and kit["group_by"]), left_out
    for asked in ({"name": "board", "group_by": "payer"}, {"name": "chart", "group_by": "payer"}, {"name": "line", "x": "billed:month"},
                  {"name": "line", "series": "payer"}, {"name": "history", "group_by": "payer"}, {"name": "count", "measure": "sum(cost)"},
                  {"name": "timeline", "start": "billed"}, {"name": "calendar", "date": "billed"}):
        assert shown(hub, "una", **asked)["note"] is None, asked
        kit = shown(hub, "kit", **asked)
        assert kit["note"] == "needs access to berths records" and not kit["total"] and not kit["rows"], asked


def test_how_far_along_a_bar_is_is_said_only_to_who_may_read_what_it_counts_by(quays):
    hub, ids = quays
    bars = dict(kind="timeline", start="meta.lastUpdated", end="meta.lastUpdated")
    for done, una, kit in (("record.status == 'done'", (1, 4), (1, 3)), ("record.cost > 10", (2, 4), (None, None))):
        for who, want in (("una", una), ("kit", kit)):
            one, wrong = viewmod.widget({**bars, "type": "Quay", "progress": {"type": "DockTask", "via": "quay", "done": done}}, 0)
            assert not wrong, wrong
            bar = viewmod.compute(hub, hub.member(who), viewmod.View(id="t", title="T", widgets=[one]))[0]["bars"][0]
            assert (bar.get("done"), bar.get("of")) == want, (done, who)


def test_a_list_exported_with_records_out_of_reach_imports_back_as_it_was(quays):
    """A cell names the records of it that the viewer may open and none of the others; an import leaves what was not shown in the field as it is, and
    writes the others."""
    hub, ids = quays
    una, kit, rt = hub.member("una"), hub.member("kit"), hub.record_type("DockTask")
    ref = ids["Fix the ladder"]
    hub.update_record(una, ref, {"helpers": [{"reference": ids[x]} for x in ("gang", "ours", "watch")]})
    before = hub.records.read(*ref.split("/"))
    header, rows = ["id", "what", "crew", "helpers"], [[before["id"], "Mend the ladder", *(
        export.value_words(hub, kit, rt.field(n), before) for n in ("crew", "helpers"))]]
    assert rows[0][3].endswith(f"Open crew ({ids['ours']})")
    assert not [x for x in ("Hull gang", "Night watch", ids["gang"], ids["watch"]) if x in str(rows[0][2:])]
    got = shown(hub, "kit", "table", columns=["what", "helpers"], sort="on")
    cell = [got["value"](r, "helpers") for r in got["rows"]][0]
    assert cell.endswith(" Open crew") and "Not shown" not in cell and "," not in cell
    done = importer.run(hub, kit, {"type": "DockTask", "match": ["id"], "on_match": "update", "columns": {h: h for h in header}},
                        export.csv_bytes(header, rows))
    after = hub.records.read(*ref.split("/"))
    assert not done["problems"] and after["what"] == "Mend the ladder"
    assert (after["crew"], after["helpers"]) == (before["crew"], before["helpers"])
