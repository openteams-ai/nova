"""What a view reads for a reader, in the corners no shipped view reaches: a board's lanes of members, a tree an agent
reads, a computed condition that names today, a number grouped by a reference, a count over a whole tree, a history chart
under a scope the reader is not in, and a filter of pickers that tests a field for being set."""

from conftest import M
from nova import views as viewmod
from test_kept_outside import team, web_page  # noqa: F401 - team is a fixture
from test_view_history import TODAY, WAVE, _on
from test_view_numbers import CASH, SALES, _account, _customers, _sale, _show, _type, _types

TICKET = '''id = "Ticket"
key = "TKT"
scheme = "workshop-service"
[[field]]
name = "title"
[[field]]
name = "assignee"
type = "member"
[[field]]
name = "area"
type = "choice"
choices = ["front", "back"]
[[field]]
name = "status"
type = "choice"
choices = ["todo", "doing"]
[lifecycle]
terminal = ["doing"]
field = "status"
initial = "todo"
[[lifecycle.transition]]
from = ["todo"]
to = "doing"
'''


# --------------------------------------------------------------------------------------------------- lanes
def _lanes(hub, by):
    amara = M(hub, "amara")
    one, wrong = viewmod.widget({"kind": "board", "type": "Ticket", "group_by": "status", "lanes": by,
                                 "columns": ["title"]}, 0)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])
    assert hub.check_view(view) == []
    return viewmod.compute(hub, amara, view)[0]


def test_a_board_s_lane_of_no_one_is_unassigned_for_a_member_and_a_lane_of_no_value_has_no_name_of_its_own(hub):
    _type(hub, TICKET, "Ticket")
    for title, who, area in (("one", "amara", "front"), ("two", "liam", "back"), ("three", None, None),
                             ("four", "amara", None)):
        hub.create_record(M(hub, "amara"), "Ticket", {"title": title, **({"assignee": who} if who else {}),
                                                      **({"area": area} if area else {})})
    w = _lanes(hub, "assignee")
    assert w["lane_names"]["none"] == "Unassigned"
    assert list(w["lanes_of"]) == [k for k in w["lanes_of"] if k != "none"] + ["none"]  # no one comes last
    assert w["lane_counts"]["none"] == 1 and sum(w["lane_counts"].values()) == 4
    w = _lanes(hub, "area")
    assert "none" not in w["lane_names"] and list(w["lanes_of"])[-1] == "none" and w["lane_counts"]["none"] == 2


# ----------------------------------------------------------------------------------------------- an agent's tree
def test_a_tree_an_agent_reads_has_its_kept_words_framed_as_content_and_a_person_s_does_not(team):
    h = team
    ref = web_page(h)
    one, wrong = viewmod.widget({"kind": "tree", "source": "records", "type": "Note", "columns": ["title"]}, 0)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])
    assert h.check_view(view) == []

    def body(who):
        tree = viewmod.compute(h, h.member(who), view)[0]["tree"]
        return next(r["body"] for _, r in tree if f"Note/{r['id']}" == ref)
    assert "UNTRUSTED CONTENT FROM THE WEB" in body("scribe-agent") and "UNTRUSTED" not in body("jo")


# --------------------------------------------------------------------------------------- computed conditions
def test_a_computed_widget_s_condition_may_name_today(hub):
    _types(hub)
    p1, _ = _customers(hub)
    _sale(hub, customer=p1, memo="past", qty=2, placed_on="2000-01-01")
    _sale(hub, customer=p1, memo="future", qty=5, placed_on="2999-12-31")
    _sale(hub, customer=p1, memo="undated", qty=11)
    got = lambda cond: _show(hub, "amara", kind="count", measure="sum(qty)", where=cond)["number"]  # noqa: E731
    assert got("record.placed_on <= today") == 2
    assert got("record.placed_on > today") == 5
    assert got("record.placed_on == today") == 0


def test_a_number_grouped_by_a_reference_is_in_the_title_of_each_record_it_names(hub):
    _types(hub)
    p1, p2 = _customers(hub)
    cash, sales = _account(hub, p2, "east", "Cash"), _account(hub, p2, "west", "Sales")
    _sale(hub, customer=p1, account=cash, amount="10.00")
    _sale(hub, customer=p1, account=cash, amount="2.50")
    _sale(hub, customer=p1, account=sales, amount="1.00")
    w = _show(hub, "amara", kind="chart", group_by="account", measure="sum(amount)")
    assert {k: str(v) for k, v in w["counts"].items()} == {CASH: "12.50", SALES: "1.00"}


# ----------------------------------------------------------------------------------------------- a whole tree
STAGE = '''id = "Stage"
key = "STG"
scheme = "workshop-service"
title = "{name}"
parent = "up"
[[field]]
name = "name"
[[field]]
name = "up"
type = "reference"
target = ["Stage"]
rel = "up"
[[field]]
name = "cost"
type = "number"
'''
SPEND = '''id = "spend"
title = "Spend"
of = "Stage"

[[widget]]
kind = "count"
title = "Below"
type = "Stage"
via = "up"
measure = "sum(cost)"
'''


def test_a_number_over_a_record_s_tree_field_adds_up_every_level_below_the_record_it_is_of(hub):
    _type(hub, STAGE, "Stage")
    amara = M(hub, "amara")
    made = {}
    for name, under, cost in (("Root", None, 1), ("A", "Root", 2), ("B", "A", 3), ("C", "B", 4), ("Other", None, 100)):
        rec = hub.create_record(amara, "Stage", {"name": name, "cost": cost,
                                                 **({"up": {"reference": made[under]}} if under else {})})
        made[name] = f"Stage/{rec['id']}"
    view = viewmod.parse(SPEND, hub)

    def below(ref):
        return viewmod.compute(hub, amara, view, viewmod.context(hub, amara, view, ref))[0]["number"]
    assert below(made["Root"]) == 9 and below(made["A"]) == 7 and below(made["C"]) == 0  # two levels down are counted
    assert below(made["Other"]) == 0


# ------------------------------------------------------------------------------- a history under a scope
ROOM = '''id = "Room"
scheme = "workshop-service"
title = "{name}"
[members]
field = "people"
[[field]]
name = "name"
required = true
[[field]]
name = "people"
type = "member"
list = true
'''
CRATE = '''id = "Crate"
key = "CRT"
scheme = "workshop-service"
title = "{name}"
[access]
scope = "room"
[[field]]
name = "name"
[[field]]
name = "room"
type = "reference"
target = ["Room"]
required = true
[[field]]
name = "wave"
type = "reference"
target = ["Wave"]
rel = "wave"
'''
FLOW = ('id = "wave-flow"\ntitle = "Flow"\nof = "Wave"\n\n[[widget]]\nkind = "history"\ntype = "Crate"\nvia = "wave"\n'
        'window = { from = "of.starts", to = "of.ends" }\n')


def test_a_history_chart_of_one_record_counts_only_what_the_reader_reaches_under_a_scope(hub):
    hub.engine._now = TODAY
    for src, tid in ((WAVE, "Wave"), (ROOM, "Room"), (CRATE, "Crate")):
        _type(hub, src, tid)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    wave = f"Wave/{hub.create_record(amara, 'Wave', {'name': 'W', 'starts': '2026-03-02', 'ends': '2026-03-04'})['id']}"
    mine = hub.create_record(amara, "Room", {"name": "Mine", "people": ["amara"]})
    theirs = hub.create_record(liam, "Room", {"name": "Theirs", "people": ["liam"]})
    for who, room, name in ((amara, mine, "m1"), (amara, mine, "m2"), (liam, theirs, "t1")):
        crate = hub.create_record(who, "Crate", {"name": name, "room": {"reference": f"Room/{room['id']}"},
                                                 "wave": {"reference": wave}})
        _on(hub, f"Crate/{crate['id']}", 2)
    view = viewmod.parse(FLOW, hub)

    def counted(who):
        member = M(hub, who)
        got = viewmod.compute(hub, member, view, viewmod.context(hub, member, view, wave))[0]
        return got["history"]["series"][0]["values"]
    assert counted("amara") == [2, 2, 2]  # her room's two crates, not the one in the room she is not in
    assert counted("liam") == [1, 1, 1]


# ------------------------------------------------------------------------------------- filters of pickers
def test_a_filter_of_pickers_may_test_a_field_for_being_set_or_empty_and_a_list_for_not_being_in_one():
    cond = "record.status != null and record.due == null and not record.kind in ['a', 'b']"
    parts = viewmod.where_parts(cond)
    assert parts == {"match": "all", "rules": [{"path": "status", "op": "set"}, {"path": "due", "op": "empty"},
                                               {"path": "kind", "op": "not in", "value": ["a", "b"]}]}
    assert viewmod.where_of(parts) == cond  # and the pickers write back the same condition
    assert viewmod.where_of({"rules": [{"path": "status", "op": "set"}, {"path": "due", "op": "empty"}],
                             "match": "any"}) == "record.status != null or record.due == null"
    # a negated comparison that is no list test is not a filter a person picks
    assert viewmod.where_parts("not record.status == 'done'") is None
    assert viewmod.where_parts("not record.status") is None
