"""A history chart (``nova/views_history.py``): how many records, or the sum of a measure, stood under a condition on
each day of a window, read from each record's versions. Exact numbers on records that change state on known days,
the guide line, the refusals in words, and the page."""

from datetime import datetime

import pytest

from conftest import M
from nova import clock
from nova import views as viewmod
from nova.web import charts
from nova.workflows import DefinitionError
from test_web import call, server, token  # noqa: F401 - server is a fixture

SHIPMENT = '''id = "Shipment"
extends = "Subject"
key = "SHX"
scheme = "workshop-service"
[[field]]
name = "name"
[[field]]
name = "starts"
type = "date"
[[field]]
name = "ends"
type = "date"
'''
PARCEL = '''id = "Parcel"
key = "PCX"
scheme = "workshop-service"
[[field]]
name = "name"
[[field]]
name = "shipment"
type = "reference"
target = ["Shipment"]
rel = "subject"
[[field]]
name = "weight"
type = "number"
[[field]]
name = "cost"
type = "decimal"
scale = 2
unit = "CAD"
[[field]]
name = "status"
type = "choice"
choices = ["waiting", "moving", "delivered"]
[lifecycle]
field = "status"
initial = "waiting"
[[lifecycle.transition]]
from = ["waiting"]
to = "moving"
label = "Send it"
[[lifecycle.transition]]
from = ["moving"]
to = "delivered"
label = "Deliver it"
'''
TODAY = datetime(2026, 3, 4, 12, 0)


def _type(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _on(hub, ref, day):
    """The record's newest version, as written on that day (15:00 UTC: the same day in the organization's zone)."""
    v = hub.db.record_versions.max("version", {"type": ref.split("/")[0], "id": ref.split("/")[1]})
    hub.db.record_versions.update({"_id": f"{ref}@{v}"}, {"$set": {"at": f"2026-03-{day:02d}T15:00:00Z"}})


def _fixture(hub):
    """Two shipments; six parcels that change on known days (the 1st to the 3rd of March; today is the 4th)."""
    hub.engine._now = TODAY
    _type(hub, SHIPMENT, "Shipment")
    _type(hub, PARCEL, "Parcel")
    amara = M(hub, "amara")
    s = hub.create_record(amara, "Shipment", {"name": "S1", "starts": "2026-03-02", "ends": "2026-03-06"})
    s2 = hub.create_record(amara, "Shipment", {"name": "S2", "starts": "2026-03-09"})
    s, s2 = f"Shipment/{s['id']}", f"Shipment/{s2['id']}"
    for r in (s, s2):
        _on(hub, r, 1)

    def new(day, name, weight, ship, cost):
        ref = f"Parcel/{hub.create_record(amara, 'Parcel', {'name': name, 'weight': weight, 'cost': cost, 'shipment': {'reference': ship}})['id']}"
        _on(hub, ref, day)
        return ref

    def move(ref, to, day):
        hub.move_record(amara, ref, to)
        _on(hub, ref, day)
    p1 = new(1, "P1", 3, s, "30.00")
    p4 = new(1, "P4", 1, s, "10.50")
    p5 = new(1, "P5", 7, s2, "70.25")
    p2 = new(2, "P2", 2, s, "20.00")
    p6 = new(2, "P6", 9, s, "90.00")
    move(p4, "moving", 2)
    move(p4, "delivered", 2)
    move(p2, "moving", 2)
    p3 = new(3, "P3", 5, s, "50.00")
    move(p1, "moving", 3)
    move(p2, "delivered", 3)
    hub.update_record(amara, p6, {"shipment": {"reference": s2}})  # leaves the first shipment on the 3rd
    _on(hub, p6, 3)
    move(p1, "delivered", 4)
    return s, s2, (p1, p2, p3, p4, p5, p6)


def _widget(**kw):
    kw.setdefault("kind", "history")
    kw.setdefault("type", "Parcel")
    return viewmod.widget(kw, 0)


def _problems(hub, view_of=None, **kw):
    one, wrong = _widget(**kw)
    return wrong or hub.check_view(viewmod.View(id="t", title="T", widgets=[one], of=view_of))


def _show(hub, **kw):
    one, wrong = _widget(**kw)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])
    assert hub.check_view(view) == []
    return viewmod.compute(hub, M(hub, "amara"), view)[0]


OPEN = "record.status != 'delivered'"


# ---------------------------------------------------------------------------------------------- exact numbers
def test_a_history_chart_counts_what_stood_on_each_day_from_each_record_s_versions(hub):
    _fixture(hub)
    w = _show(hub, days=3, group_by="status", stack=True)
    h = w["history"]
    assert h["x"] == ["Mar 2", "Mar 3", "Mar 4"] and h["stack"] and h["guide"] is None and w["note"] is None
    by = {s["name"]: s["values"] for s in h["series"]}
    # a cumulative flow, the states in the lifecycle's order: what stood at the end of each day
    assert [s["name"] for s in h["series"]] == ["Waiting", "Moving", "Delivered"]
    assert by == {"Waiting": [3, 3, 3], "Moving": [1, 1, 0], "Delivered": [1, 2, 3]}
    assert w["total"] == 6  # the records that stood on the last day


def test_a_history_chart_adds_a_measure_exactly_and_under_a_condition(hub):
    _fixture(hub)
    n = _show(hub, days=3, where=OPEN)["history"]
    assert [s["values"] for s in n["series"]] == [[4, 4, 3]] and n["series"][0]["name"] == "How many"
    m = _show(hub, days=3, where=OPEN, measure="sum(weight)")["history"]
    assert m["series"][0]["values"] == [21, 24, 21] and m["series"][0]["name"] == "Total of weight"
    cost = _show(hub, days=3, where=OPEN, measure="sum(cost)")["history"]  # a decimal is exact, with its unit
    from decimal import Decimal
    assert cost["series"][0]["values"] == [Decimal("210.25"), Decimal("240.25"), Decimal("210.25")]
    assert cost["series"][0]["texts"][0] == "210.25 CAD"  # 30.00 + 20.00 + 70.25 + 90.00 on the 2nd
    # grouped, the measure is a total for each value
    g = _show(hub, days=3, measure="sum(weight)", group_by="status")["history"]
    assert {s["name"]: s["values"] for s in g["series"]} == {
        "Waiting": [19, 21, 21], "Moving": [2, 3, 0], "Delivered": [1, 3, 6]}


def test_a_day_after_today_is_left_empty_and_the_guide_runs_on_to_zero(hub):
    _fixture(hub)
    w = _show(hub, window={"from": "2026-03-02", "to": "2026-03-06"}, where=OPEN, guide=True)
    h = w["history"]
    assert h["x"][0] == "Mar 2" and h["x"][-1] == "Mar 6" and h["drawn"] == 3
    assert h["series"][0]["values"] == [4, 4, 3, None, None]
    assert h["series"][0]["texts"][-2:] == ["–", "–"]
    # from what stood as the window opened (three parcels: the 1st's), a straight line down to zero on the last day
    assert h["guide"]["values"] == [3, 2.25, 1.5, 0.75, 0] and h["guide"]["name"] == "Guide"
    wt = _show(hub, window={"from": "2026-03-02", "to": "2026-03-06"}, where=OPEN, measure="sum(weight)", guide=True)
    assert wt["history"]["guide"]["values"] == [11, 8.25, 5.5, 2.75, 0]  # 3 + 1 + 7 at the start


def test_the_badge_is_the_measure_on_the_last_day_and_the_guide_starts_from_what_first_stood(hub):
    _fixture(hub)
    assert _show(hub, days=3, where=OPEN)["measured"] is None  # how many, with no measure: the badge counts
    w = _show(hub, days=3, where=OPEN, measure="sum(weight)")
    assert w["measured"] == "21" and w["total"] == 3  # the total of the field is the badge, not the count
    assert _show(hub, days=3, where=OPEN, measure="sum(cost)")["measured"] == "210.25 CAD"
    # a window that opens before the records came (nothing stood as it opened): the guide runs from what stood on
    # the first day with anything, down to zero on the last, not flat at zero
    w = _show(hub, window={"from": "2026-02-26", "to": "2026-03-06"}, where=OPEN, measure="sum(weight)", guide=True)
    h = w["history"]
    assert h["series"][0]["values"][:4] == [0, 0, 0, 11]
    assert h["guide"]["values"][0] == 11 and h["guide"]["values"][-1] == 0
    assert h["guide"]["values"] == sorted(h["guide"]["values"], reverse=True) and h["guide"]["values"][0] > 0


def test_versions_and_the_track_are_dated_by_the_one_clock_and_the_track_verifies_once_a_late_clock_is_put_right(
        hub, monkeypatch):
    from datetime import datetime, timedelta
    _type(hub, SHIPMENT, "Shipment")
    amara, now = M(hub, "amara"), clock.real
    with monkeypatch.context() as late:   # a server whose clock is five days behind
        late.setattr(clock, "real", lambda: now() - timedelta(days=5))
        old = hub.create_record(amara, "Shipment", {"name": "Old"})
        hub.update_record(amara, f"Shipment/{old['id']}", {"name": "Older"})
    new = hub.create_record(amara, "Shipment", {"name": "New"})
    at = {r["version"]: r["at"] for r in hub.db.record_versions.find({"type": "Shipment", "id": old["id"]})}
    then = datetime.fromisoformat(at[1].replace("Z", "+00:00"))
    assert timedelta(days=4) < clock.real() - then < timedelta(days=6) and at[2] >= at[1]
    assert hub.db.record_versions.find_one({"type": "Shipment", "id": new["id"]})["at"] > at[2]  # the clock is right again
    assert any(e["at"] == at[1] for e in hub.db.events.find({}))  # the track's events are dated then too
    assert hub.track.verify()["ok"]


def test_a_view_of_one_record_takes_its_window_from_its_dates_and_counts_what_is_about_it(hub):
    s, s2, _ = _fixture(hub)
    amara = M(hub, "amara")
    src = '''id = "shipment-flow"
title = "Flow"
of = "Shipment"

[[widget]]
kind = "history"
type = "Parcel"
where = "record.status != 'delivered'"
measure = "sum(weight)"
window = { from = "of.starts", to = "of.ends" }
guide = true
'''
    v = viewmod.parse(src, hub)
    assert v.widgets[0]["window"] == {"from": "of.starts", "to": "of.ends"}
    h = viewmod.compute(hub, amara, v, viewmod.context(hub, amara, v, s))[0]["history"]
    # the parcels about this shipment as each day left them: the sixth is in it on the 2nd only, the fifth never
    assert h["days"] == ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06"]
    assert h["series"][0]["values"] == [14, 8, 5, None, None]
    assert h["guide"]["values"] == [4, 3, 2, 1, 0]  # 3 + 1: what stood when it opened, down to zero on its last day
    other = viewmod.compute(hub, amara, v, viewmod.context(hub, amara, v, s2))[0]
    assert other["note"] == "the window needs this shipment's ends, and it has none"
    # `record.<field>` says the same as `of.<field>`
    alias = viewmod.parse(src.replace("of.starts", "record.starts").replace("of.ends", "record.ends"), hub)
    assert viewmod.compute(hub, amara, alias, viewmod.context(hub, amara, alias, s))[0]["history"] == h


def test_a_version_on_the_edge_of_a_day_belongs_to_the_day_it_falls_in_by_the_organization_s_clock(hub):
    _, _, (p1, *_rest) = _fixture(hub)
    zone = hub.engine.zone()
    midnight = clock.stamp(datetime(2026, 3, 4), zone)  # the 4th begins here: that day's, not the 3rd's
    hub.db.record_versions.update({"_id": f"{p1}@{hub.db.record_versions.max('version', {'type': 'Parcel', 'id': p1.split('/')[1]})}"},
                                  {"$set": {"at": midnight}})
    h = _show(hub, days=3, where=OPEN)["history"]
    assert h["series"][0]["values"] == [4, 4, 3]  # P1 delivered at the start of the 4th: still moving on the 3rd


# ---------------------------------------------------------------------------------------------- refusals
def test_a_window_past_a_year_or_a_count_past_the_limits_is_refused_in_words(hub):
    _fixture(hub)
    for kw, says in [({"days": 400}, "days is a whole number of days, 1 to 366"),
                     ({"days": 0}, "days is a whole number of days, 1 to 366"),
                     ({"days": 3, "window": {"from": "2026-03-01", "to": "2026-03-02"}}, "give days or a window"),
                     ({}, "a history chart needs a window: days = 30"),
                     ({"window": {"from": "2026-03-01", "to": "2027-03-02"}},
                      "a history chart covers at most 366 days; this window is 367"),
                     ({"window": {"from": "2026-03-05", "to": "2026-03-01"}}, "the window ends before it starts"),
                     ({"window": {"from": "soon", "to": "today"}}, "window.from is a day (2026-03-01), today"),
                     ({"window": {"from": "of.starts", "to": "of.ends"}, "days": None},
                      "of.<field> is a date of the record a view is of, and this view is of none"),
                     ({"days": 3, "stack": True}, "stack = true stacks the values group_by names"),
                     ({"days": 3, "measure": "avg(weight)"}, "a history chart adds up one field: sum(weight)"),
                     ({"days": 3, "group_by": "starts:month"}, "a history chart groups by a field's value"),
                     ({"days": 3, "x": "name"}, "x is for a line chart"),
                     ({"kind": "chart", "group_by": "status", "days": 3}, "days is for a history chart")]:
        widget = {k: v for k, v in {"kind": "history", "type": "Parcel", **kw}.items() if v is not None}
        with pytest.raises(DefinitionError) as exc:
            viewmod.parse(viewmod.to_text({"id": "x", "title": "X", "widget": [widget]}), hub)
        assert any(says in p for p in exc.value.problems), (kw, exc.value.problems)
    # the hub checks the fields it reads
    assert any("no field 'nope'" in p for p in _problems(hub, days=3, group_by="nope"))
    assert any("reads a number or decimal field" in p for p in _problems(hub, days=3, measure="sum(name)"))
    of_bad = _problems(hub, view_of="Shipment", window={"from": "of.name", "to": "of.ends"})
    assert any("window: Name is string; the window reads a date or time" in p for p in of_bad)


def test_a_window_the_record_cannot_give_or_too_many_records_say_so_and_draw_nothing(hub, monkeypatch):
    s, s2, _ = _fixture(hub)
    amara = M(hub, "amara")
    mk = lambda window: viewmod.View(id="t", title="T", of="Shipment", widgets=[_widget(window=window)[0]])  # noqa: E731
    long = mk({"from": "of.starts", "to": "2030-01-01"})
    note = viewmod.compute(hub, amara, long, viewmod.context(hub, amara, long, s))[0]["note"]
    assert note == "a history chart covers at most 366 days; this window is 1402"
    late = mk({"from": "of.starts", "to": "2026-03-01"})
    assert viewmod.compute(hub, amara, late, viewmod.context(hub, amara, late, s))[0]["note"] == \
        "the window ends before it starts (2026-03-02 is after 2026-03-01)"
    future = _show(hub, window={"from": "2026-03-10", "to": "2026-03-12"})
    assert future["note"] == "the window has not begun: it starts on 2026-03-10"
    from nova import views_history
    monkeypatch.setattr(views_history, "MAX_RECORDS", 5)
    assert _show(hub, days=3)["note"] == "a history chart reads at most 5 records, and there are 6 of these"
    monkeypatch.setattr(views_history, "MAX_RECORDS", 5000)
    monkeypatch.setattr(views_history, "MAX_CHANGES", 4)
    assert _show(hub, days=3)["note"] == "a history chart reads at most 4 changes, and this window holds more"
    one = viewmod.View(id="t", title="T", of="Shipment", widgets=[_widget(days=3)[0]])
    monkeypatch.setattr(views_history, "MAX_CHANGES", 50000)
    monkeypatch.setattr(views_history, "MAX_RECORDS", 2)
    said = viewmod.compute(hub, amara, one, viewmod.context(hub, amara, one, s))[0]["note"]
    assert said == "a history chart reads at most 2 records, and 5 are about this one"


def test_a_reader_who_may_not_read_a_field_is_told_what_they_need_and_given_no_number(hub):
    _fixture(hub)
    _type(hub, PARCEL.replace('name = "cost"\ntype = "decimal"', 'name = "cost"\ntype = "decimal"\nscheme = "workshop-billing"'),
          "Parcel")
    view = viewmod.View(id="t", title="T", widgets=[_widget(days=3, measure="sum(cost)")[0]])
    assert viewmod.compute(hub, M(hub, "noor"), view)[0]["note"] == "needs access to workshop-billing records"
    assert viewmod.compute(hub, M(hub, "rana"), view)[0]["note"] == "needs access to workshop-service records"
    view = viewmod.View(id="t", title="T", widgets=[_widget(days=3, where="record.cost > 1")[0]])
    assert viewmod.compute(hub, M(hub, "noor"), view)[0]["note"] == "needs access to workshop-billing records"


SAMPLE = '''id = "Sample"
key = "SMX"
scheme = "workshop-service"
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
[[field]]
name = "weight"
type = "number"
'''


def test_a_record_withheld_at_its_subject_s_request_is_not_counted_and_the_widget_says_so(hub):
    hub.engine._now = TODAY
    _type(hub, SAMPLE, "Sample")
    named = {(c.get("customer") or {}).get("reference") for c in hub.records.search("Consent", limit=None)}
    p1, p2 = [f"Customer/{p['id']}" for p in hub.records.search("Customer", limit=None)
              if f"Customer/{p['id']}" not in named][:2]
    amara = M(hub, "amara")
    for who, weight in ((p1, 4), (p2, 6)):
        ref = f"Sample/{hub.create_record(amara, 'Sample', {'customer': {'reference': who}, 'weight': weight})['id']}"
        _on(hub, ref, 2)
    hub.create_record(M(hub, "rana"), "Consent", {
        "customer": {"reference": p1}, "status": "active", "received": "2026-11-01",
        "request": "Please keep these from everyone but my own doctor.", "withhold_classes": ["workshop-service"],
        "allow_members": [{"reference": "Practitioner/amara"}]})
    view = viewmod.View(id="t", title="T", widgets=[_widget(type="Sample", days=3, measure="sum(weight)")[0]])
    mine = viewmod.compute(hub, amara, view)[0]
    assert mine["history"]["series"][0]["values"] == [10, 10, 10] and mine["aside"] is None
    theirs = viewmod.compute(hub, M(hub, "liam"), view)[0]
    assert theirs["history"]["series"][0]["values"] == [6, 6, 6]
    assert theirs["aside"] == "1 record withheld from you at its subject's request is not counted"


# ---------------------------------------------------------------------------------------------- the picture
def test_the_chart_is_drawn_stacked_with_a_guide_and_the_numbers_beside_it(hub):
    _fixture(hub)
    h = _show(hub, window={"from": "2026-03-02", "to": "2026-03-06"}, group_by="status", stack=True,
               guide=True)["history"]
    page = charts.history_chart(h, "Flow")
    assert page.count("<polygon") == 3 and 'class="vl-guide"' in page and "<details class='vl-data'>" in page
    assert "Guide" in page and "Waiting" in page and "Mar 2" in page and "–" in page
    lines = charts.history_chart(_show(hub, days=3, where=OPEN, measure="sum(weight)", guide=True)["history"], "Open")
    assert "<polygon" not in lines and 'class="vl-line vl-s1"' in lines and 'class="vl-guide"' in lines
    assert charts.history_chart({}, "x") == "<p class='muted'>Nothing yet.</p>"


def test_the_page_shows_the_chart_and_says_why_it_cannot(hub, server):
    s, s2, _ = _fixture(hub)
    src = '''id = "shipment-flow"
title = "Flow"
of = "Shipment"

[[widget]]
kind = "history"
title = "Left to deliver"
type = "Parcel"
where = "record.status != 'delivered'"
window = { from = "of.starts", to = "of.ends" }
guide = true

[[widget]]
kind = "history"
title = "By state"
type = "Parcel"
group_by = "status"
stack = true
days = 4
'''
    hub.approve(M(hub, "amara"), "view", "shipment-flow", hub.propose("view", M(hub, "rana"), src)["version"])
    amara = token(hub, "amara")
    code, page = call(server, "GET", f"/views/shipment-flow?of={s}", amara)
    assert code == 200 and page.count('<svg class="line-chart"') == 2 and "Left to deliver" in page
    assert 'class="vl-guide"' in page and page.count("<polygon") == 3 and "The numbers" in page
    code, page = call(server, "GET", f"/views/shipment-flow?of={s2}", amara)
    assert code == 200 and "Not shown: the window needs this shipment&#x27;s ends, and it has none." in page
    assert page.count('<svg class="line-chart"') == 1  # the other widget still draws


# ---------------------------------------------------------------------------------------------------- via
WAVE = '''id = "Wave"
key = "WVX"
scheme = "workshop-service"
[[field]]
name = "name"
[[field]]
name = "starts"
type = "date"
[[field]]
name = "ends"
type = "date"
'''


def _waves(hub):
    """Parcels that name a wave, which is no subject: they move between two waves on known days."""
    hub.engine._now = TODAY
    _type(hub, SHIPMENT, "Shipment")
    _type(hub, WAVE, "Wave")
    _type(hub, PARCEL.replace('[[field]]\nname = "weight"', '[[field]]\nname = "wave"\ntype = "reference"\n'
                              'target = ["Wave"]\n[[field]]\nname = "weight"'), "Parcel")
    amara = M(hub, "amara")
    w1 = f"Wave/{hub.create_record(amara, 'Wave', {'name': 'W1', 'starts': '2026-03-02', 'ends': '2026-03-04'})['id']}"
    w2 = f"Wave/{hub.create_record(amara, 'Wave', {'name': 'W2', 'starts': '2026-03-02', 'ends': '2026-03-04'})['id']}"

    def new(day, name, weight, wave):
        ref = f"Parcel/{hub.create_record(amara, 'Parcel', {'name': name, 'weight': weight, 'wave': {'reference': wave}})['id']}"
        _on(hub, ref, day)
        return ref
    a = new(1, "A", 3, w1)
    b = new(2, "B", 5, w1)
    c = new(2, "C", 7, w2)
    hub.update_record(amara, a, {"wave": {"reference": w2}})  # A leaves the first wave on the 3rd, for the second
    _on(hub, a, 3)
    hub.update_record(amara, b, {"wave": None})  # B is in none from the 4th
    _on(hub, b, 4)
    return w1, w2


def _flow(hub, who, wave, **kw):
    src = ('id = "wave-flow"\ntitle = "Flow"\nof = "Wave"\n\n[[widget]]\nkind = "history"\ntype = "Parcel"\nvia = "wave"\n'
           'window = { from = "of.starts", to = "of.ends" }\n' + "".join(f"{k} = {v}\n" for k, v in kw.items()))
    v = viewmod.parse(src, hub)
    assert hub.check_view(v) == []
    return viewmod.compute(hub, M(hub, who), v, viewmod.context(hub, M(hub, who), v, wave))[0]


def test_a_history_chart_with_via_counts_a_record_on_the_days_its_field_named_the_viewed_record(hub):
    w1, w2 = _waves(hub)
    one, two = _flow(hub, "amara", w1), _flow(hub, "amara", w2)
    assert one["history"]["days"] == ["2026-03-02", "2026-03-03", "2026-03-04"]
    # A is in the first wave on the 2nd only (it left on the 3rd), B on the 2nd and 3rd (in none from the 4th)
    assert one["history"]["series"][0]["values"] == [2, 1, 0] and one["total"] == 0
    # C is in the second from the 2nd, and A joins it on the 3rd
    assert two["history"]["series"][0]["values"] == [1, 2, 2] and two["total"] == 2
    weight = _flow(hub, "amara", w1, measure='"sum(weight)"')
    assert weight["history"]["series"][0]["values"] == [8, 5, 0]  # 3 + 5, then B's 5, then none


def test_a_history_chart_with_via_is_refused_for_a_field_that_is_no_reference_to_the_viewed_type(hub):
    _waves(hub)
    src = ('id = "wave-flow"\ntitle = "Flow"\nof = "Wave"\n\n[[widget]]\nkind = "history"\ntype = "Parcel"\n'
           'window = { from = "of.starts", to = "of.ends" }\nvia = ')
    with pytest.raises(DefinitionError) as exc:
        viewmod.parse(src + '"weight"\n', hub)
    assert exc.value.problems == ["widget 1: via: Parcel's weight is a number field, not a reference to a record "
                                  "(its references: shipment, wave)"]
    with pytest.raises(DefinitionError) as exc:
        viewmod.parse(src + '"shipment"\n', hub)
    assert any("points at Shipment, not at a wave" in p for p in exc.value.problems), exc.value.problems


def test_a_window_end_may_be_several_dates_and_kept_records_go_on_counting_as_they_stood_when_they_left(hub):
    """A window's end that lists dates reads the first the record has set; with ``kept``, a record the viewed one lists
    as having left it counts on, as it stood when it left, for the rest of the window (not as it changes after)."""
    w1, w2 = _waves(hub)
    amara = M(hub, "amara")
    a = next(f"Parcel/{p['id']}" for p in hub.search_records(amara, "Parcel", limit=None) if p["name"] == "A")
    _type(hub, WAVE + '[[field]]\nname = "began"\ntype = "date"\n[[field]]\nname = "left"\ntype = "reference"\n'
                      'target = ["Parcel"]\nlist = true\nrel = "left"\n', "Wave")
    src = ('id = "wave-flow"\ntitle = "Flow"\nof = "Wave"\n\n[[widget]]\nkind = "history"\ntype = "Parcel"\nvia = "wave"\n'
           'measure = "sum(weight)"\nwindow = { from = ["of.began", "of.starts"], to = "of.ends" }\n')

    def show(extra=""):
        v = viewmod.parse(src + extra, hub)
        assert hub.check_view(v) == []
        return viewmod.compute(hub, amara, v, viewmod.context(hub, amara, v, w1))[0]
    # no day recorded as the start: the planned one; the parcels as the plain chart has them
    assert show()["history"]["days"] == ["2026-03-02", "2026-03-03", "2026-03-04"]
    assert show()["history"]["series"][0]["values"] == [8, 5, 0]
    hub.update_record(amara, w1, {"began": "2026-03-03"})  # it really began a day later: the window opens then
    assert show()["history"]["days"] == ["2026-03-03", "2026-03-04"]
    # A left for the second wave on the 3rd; the first wave lists it as left, so it counts on as it stood (3)
    hub.update_record(amara, w1, {"left": [{"reference": a}]})
    hub.update_record(amara, a, {"weight": 100})  # changed after it left: the first wave's chart does not move
    _on(hub, a, 4)
    assert show()["history"]["series"][0]["values"] == [5, 0]  # without kept: B's 5, then none
    assert show('kept = "left"\n')["history"]["series"][0]["values"] == [8, 3]
    assert show('kept = "left"\n')["measured"] == "3"


def test_kept_is_refused_without_via_and_for_a_field_that_is_no_list_of_references(hub):
    _waves(hub)
    base = {"kind": "history", "type": "Parcel", "window": {"from": "of.starts", "to": "of.ends"}}
    assert _problems(hub, view_of="Wave", kept="left", **base) == [
        "widget 1: kept goes with via: it keeps counting the records that left the one the view is of"]
    assert _problems(hub, view_of="Wave", kept="starts", via="wave", **base) == [
        "widget 1: kept: Starts is date; it is a list of references on the record the view is of"]
    assert _widget(kind="table", type="Parcel", kept="left")[1] == ["widget 1: kept is for a history chart"]
    assert _problems(hub, view_of="Wave", window={"from": ["of.starts", 7], "to": "of.ends"}, kind="history",
                     type="Parcel")[0].startswith("widget 1: window.from is a day")
