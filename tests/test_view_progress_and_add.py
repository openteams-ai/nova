"""A view widget's own options that no shipped module uses, but any overlay's views may: a timeline's ``progress`` (how
much of what is under each bar is done), ``add`` (the record a widget offers to make about the one the view is of),
``empty`` and a bar chart's ``stack``. What ``views.widget`` refuses as written, what ``catalog.check_view`` refuses
once it knows the types, and what ``views.compute`` reads for a reader."""


from conftest import M
from nova import views as viewmod

PLAN = '''id = "Plan"
key = "PLN"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
[[field]]
name = "starts"
type = "date"
[[field]]
name = "due"
type = "date"
'''
CHORE = '''id = "Chore"
key = "CHR"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
[[field]]
name = "plan"
type = "reference"
target = ["Plan"]
rel = "plan"
[[field]]
name = "status"
type = "choice"
choices = ["open", "done"]
[[field]]
name = "hours"
type = "number"
'''
CHORES = '''id = "Chores"
key = "CHS"
abstract = true
scheme = "workshop-service"
[[field]]
name = "name"
'''
GOOD = {"type": "Chore", "via": "plan", "done": "record.status == 'done'"}


def _type(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _plans(hub):
    for src, tid in ((PLAN, "Plan"), (CHORE, "Chore"), (CHORES, "Chores")):
        _type(hub, src, tid)
    amara = M(hub, "amara")
    made = {}
    for name, a, b in (("Launch", "2026-03-01", "2026-03-31"), ("Later", "2026-05-01", "2026-05-31")):
        made[name] = f"Plan/{hub.create_record(amara, 'Plan', {'name': name, 'starts': a, 'due': b})['id']}"
    for name, plan, status, hours in (("a", "Launch", "done", 2), ("b", "Launch", "done", 0), ("c", "Launch", "open", 5),
                                      ("d", "Launch", "open", 1), ("e", "Later", "open", 3)):
        hub.create_record(amara, "Chore", {"name": name, "plan": {"reference": made[plan]}, "status": status,
                                           "hours": hours})
    return made


def _widget(**kw):
    return viewmod.widget({"source": "records", **kw}, 0)


def _timeline(**kw):
    return _widget(kind="timeline", type="Plan", start="starts", end="due", **kw)


def _says(problems, *words):
    return any(all(w in p for w in words) for p in problems)


# ------------------------------------------------------------------------------------------------ as written
def test_a_timeline_progress_is_read_as_its_three_words_and_an_optional_condition():
    one, wrong = _timeline(progress={**GOOD, "type": " Chore ", "via": " plan "})
    assert wrong == [] and one["progress"] == {"type": "Chore", "via": "plan", "done": "record.status == 'done'",
                                               "where": None}
    one, wrong = _timeline(progress={**GOOD, "where": " record.hours > 0 "})
    assert wrong == [] and one["progress"]["where"] == "record.hours > 0"
    assert _timeline()[0]["progress"] is None


def test_a_progress_that_is_not_a_table_of_its_words_is_refused_in_words():
    for bad in ("done", {}, {**GOOD, "colour": "red"}, {**GOOD, "where": 5}, {**GOOD, "done": "record.status =="}):
        one, wrong = _timeline(progress=bad)
        assert wrong and one["progress"] is None, bad  # nothing is kept of a progress that was refused
    _, wrong = _timeline(progress="done")
    assert wrong == ["widget 1: progress is an object: type, via, done and where (\"progress\": { \"type\": \"Task\", "
                     "\"via\": \"project\", \"done\": \"record.status == 'done'\" })"]
    _, wrong = _timeline(progress={**GOOD, "colour": "red"})
    assert wrong == ["widget 1: progress: it has no key 'colour' (its keys: type, via, done, where)"]
    _, wrong = _timeline(progress={})
    assert wrong == ["widget 1: progress: it needs type: the record type counted under each bar",
                     "widget 1: progress: it needs via: that type's field that points at a bar's record",
                     "widget 1: progress: it needs done: the condition a counted record is done by"]
    _, wrong = _timeline(progress={**GOOD, "via": " ", "done": 3})
    assert wrong == ["widget 1: progress: it needs via: that type's field that points at a bar's record",
                     "widget 1: progress: it needs done: the condition a counted record is done by"]


def test_a_progress_condition_is_read_as_any_condition_is_and_a_progress_is_only_a_timelines():
    _, wrong = _timeline(progress={**GOOD, "done": "record.status =="})
    assert len(wrong) == 1 and wrong[0].startswith("widget 1: progress: done: ")
    _, wrong = _timeline(progress={**GOOD, "where": "record.hours >>"})
    assert len(wrong) == 1 and wrong[0].startswith("widget 1: progress: where: ")
    _, wrong = _timeline(progress={**GOOD, "where": 5})
    assert wrong == ["widget 1: progress: where is a condition, as text"]
    _, wrong = _widget(kind="table", type="Plan", progress=GOOD)
    assert wrong == ["widget 1: progress is for a timeline: how much of what is under each bar is done"]


def test_add_and_empty_are_words_a_widget_says_and_add_is_for_a_widget_that_lists_records():
    base = dict(kind="table", type="Chore", via="plan")
    one, wrong = _widget(**base, add="Chore", empty=" Nothing yet. ")
    assert wrong == [] and one["add"] == "Chore" and one["empty"] == " Nothing yet. "
    assert _widget(**base)[0]["add"] is None and _widget(**base)[0]["empty"] is None
    _, wrong = _widget(**base, add=3)
    assert wrong == ["widget 1: add is the record type it offers to add (\"add\": \"Task\")"]
    assert _widget(kind="table", type="Chore", add="Chore")[1] == []   # no via: it is kept in the record the view is of
    _, wrong = _widget(kind="count", type="Chore", via="plan", add="Chore")
    assert wrong == ["widget 1: add is for a table, a list, a board or a tree of records"]
    _, wrong = _widget(**base, empty="  ")
    assert wrong == ["widget 1: empty is the words it says when it has nothing to show"]
    _, wrong = _widget(kind="links", links=[{"label": "Home", "href": "/"}], empty="Nothing")
    assert wrong == ["widget 1: empty is for a widget that can have nothing to show (a links widget has its links)"]


def test_a_bar_chart_s_stack_is_true_or_false_and_only_a_chart_or_a_history_stacks():
    _, wrong = _widget(kind="chart", type="Chore", group_by="status", stack="yes")
    assert wrong == ["widget 1: stack is true or false: one bar split into the chart's groups"]
    one, wrong = _widget(kind="chart", type="Chore", group_by="status", stack=True)
    assert wrong == [] and one["stack"] is True
    _, wrong = _widget(kind="table", type="Chore", stack=True)
    assert wrong == ["widget 1: stack is for a history chart (or stack, a bar chart)"]


# ------------------------------------------------------------------------------------------ once the types are known
def _problems(hub, view_of=None, **kw):
    one, wrong = _widget(**kw)
    return wrong or hub.check_view(viewmod.View(id="t", title="T", widgets=[one], of=view_of))


def test_a_view_refuses_an_add_for_a_type_that_is_not_one_or_a_family_or_not_pointed_at_the_record_it_is_of(hub):
    _plans(hub)
    table = dict(kind="table", type="Chore", via="plan")
    assert _problems(hub, "Plan", **table, add="Chore", empty="None yet.") == []
    assert _problems(hub, "Plan", **table, add="Chorez") == ["widget 1: add: there is no record type 'Chorez'"]
    (said,) = _problems(hub, "Plan", **table, add="Chores")
    assert said == "widget 1: add: Chores is a family of types, and a record is one of them"
    assert "widget 1: add: a chore is not kept in a plan: say with via which of its fields names it" in \
        _problems(hub, "Plan", **dict(table, type="Plan", via=None), add="Chore")
    # the field the new record's via names must point at the type the view is of
    view = viewmod.View(id="t", title="T", widgets=[_widget(**table, add="Plan")[0]], of="Plan")
    (said,) = hub.check_view(view)
    assert said.startswith("widget 1: add: via: ") and "Plan" in said


def test_a_view_refuses_a_progress_that_counts_a_type_that_is_not_one_that_does_not_point_at_the_bars_or_reads_no_field(hub):
    _plans(hub)
    assert _problems(hub, **dict(kind="timeline", type="Plan", start="starts", end="due"), progress=GOOD) == []
    assert _problems(hub, **dict(kind="timeline", type="Plan", start="starts", end="due"),
                     progress={**GOOD, "where": "record.hours > 0 and row.name != ''"}) == []

    def bad(**progress):
        return _problems(hub, **dict(kind="timeline", type="Plan", start="starts", end="due"),
                         progress={**GOOD, **progress})
    assert bad(type="Nope") == ["widget 1: progress: there is no record type 'Nope'"]
    assert bad(via="name") == ["widget 1: progress: via: Chore's name is a string field, not a reference to a record "
                               "(its references: plan)"]
    assert bad(via="plan", type="Plan")[0] == "widget 1: progress: via: Plan has no field 'plan' (it has no reference field)"
    assert bad(done="record.colour == 'red'") == [
        "widget 1: progress: done: Chore has no field 'colour' (its fields: name, plan, status, hours)"]
    assert bad(where="row.size > 3") == [
        "widget 1: progress: where: Chore has no field 'size' (its fields: name, plan, status, hours)"]
    assert bad(done="record.status == 'done' and record.meta.key") == []  # the record's own top keys are read too
    assert bad(done="record.status ==") == ["widget 1: progress: done: the condition ends too early"]  # as written


# --------------------------------------------------------------------------------------------------- the records
def _show(hub, who, **kw):
    one, wrong = _widget(**kw)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])
    assert hub.check_view(view) == []
    return viewmod.compute(hub, M(hub, who), view)[0]


def _done(w):
    return {bar["title"]: (bar["done"], bar["of"]) for bar in w["bars"]}


def test_a_timeline_counts_under_each_bar_what_is_done_of_what_the_reader_may_read(hub):
    _plans(hub)
    line = dict(kind="timeline", type="Plan", start="starts", end="due")
    assert "done" not in _show(hub, "amara", **line)["bars"][0]  # no progress asked: no counts
    got = _show(hub, "amara", **line, progress=GOOD)
    assert _done(got) == {"Launch": (2, 4), "Later": (0, 1)}
    only = _show(hub, "amara", **line, progress={**GOOD, "where": "record.hours > 0"})
    assert _done(only) == {"Launch": (1, 3), "Later": (0, 1)}  # the condition picks what is counted, done and all
    # the front desk reads plans but no chore: each bar is there, and no count is said of what is under it
    jo = _show(hub, "jo", **line, progress=GOOD)
    assert {b["title"] for b in jo["bars"]} == {"Launch", "Later"} and not any("done" in b or "of" in b for b in jo["bars"])
    assert hub.may_read(M(hub, "jo"), "Plan") and not hub.may_read(M(hub, "jo"), "Chore")


# ---------------------------------------------------------------------------------------------- add on a page
def test_a_widget_that_offers_to_add_says_which_record_its_new_one_is_about_only_in_a_view_of_one(hub):
    made = _plans(hub)
    src = ('id = "plan-work"\ntitle = "Work"\nof = "Plan"\n\n[[widget]]\nkind = "table"\ntitle = "Chores"\n'
           'type = "Chore"\nvia = "plan"\nadd = "Chore"\nempty = "None yet."\ncolumns = ["name"]\n\n[[widget]]\n'
           'kind = "table"\ntitle = "Plain"\ntype = "Chore"\nvia = "plan"\ncolumns = ["name"]\n')
    view = viewmod.parse(src, hub)
    amara = M(hub, "amara")
    with_add, plain = viewmod.compute(hub, amara, view, viewmod.context(hub, amara, view, made["Launch"]))
    assert with_add["add"] == "Chore" and with_add["add_of"] == made["Launch"] and "add_of" not in plain
    assert sorted(r["name"] for r in with_add["rows"]) == ["a", "b", "c", "d"]
    again = viewmod.compute(hub, amara, view, viewmod.context(hub, amara, view, made["Later"]))[0]
    assert again["add_of"] == made["Later"] and [r["name"] for r in again["rows"]] == ["e"]
    chosen_none = viewmod.compute(hub, amara, view)[0]  # no record chosen: nothing to say the new one is about
    assert "add_of" not in chosen_none
