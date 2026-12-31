"""What a view's widgets draw on a page, for made-up types on the workshop organization: a bar chart split into its
groups (stacked), the "Add" link a widget of one record offers, the words of a choice in a board's columns and a
formatted-text column, the share of a timeline's bars that is done, and the view that leads a record's page."""

import html
import re
from datetime import date

import pytest

from conftest import M
from nova import views as viewmod
from nova.web import timeline
from nova.web.server import App
from test_board_columns import _jobs_in
from test_rules import _jobs, _type
from test_view_via import (CLIENT, CLIENT_WORK, ENGAGEMENT, FOLDER, OFFICE, _folders, _page, _type as _kind, _types, _view,
                           _work)
from test_web import call, server, token  # noqa: F401 - server is a fixture


def _drawn(hub, widget: dict, who="amara", of=None) -> str:
    """One widget of a view, computed for ``who`` and drawn as the page draws it (``of``: the record the view is of)."""
    one, wrong = viewmod.widget(widget, 0)
    assert not wrong, wrong
    me = M(hub, who)
    view = viewmod.View(id="t", title="T", widgets=[one], of="Client" if of else None)
    ctx = viewmod.context(hub, me, view, of) if of else None
    got = viewmod.compute(hub, me, view, ctx)[0]
    return App(hub, dev=False).view_widget({"me": me, "query": {}, "path": "/views/t"}, me, got, "T")


def _parts(shown: str) -> list[tuple[str, str]]:
    """Each part of a stacked bar: (its classes, its width)."""
    return re.findall(r"<span class='stack-part ([^']*)' style='width:([\d.]+)%'", shown)


def _legend(shown: str) -> list[tuple[str, str]]:
    return re.findall(r"<li><span class='stack-key [^']*'></span>(.*?) <b>(.*?)</b></li>", shown)


STACK = {"kind": "chart", "type": "Job", "group_by": "status", "stack": True}


# ------------------------------------------------------------------------------------------------ a stacked bar
def test_a_stacked_bar_is_one_bar_split_into_the_states_each_as_wide_as_its_share_with_its_words_and_number(hub):
    _jobs(hub)
    _jobs_in(hub, open=1, doing=2, done=1)
    shown = _drawn(hub, STACK)
    app = App(hub, dev=False)
    tone = lambda st: app._state_tone(st, hub.record_type("Job"))  # noqa: E731
    assert _parts(shown) == [(tone("open"), "25.00"), (tone("doing"), "50.00"), (tone("done"), "25.00")]  # in order
    assert _legend(shown) == [("Open", "1"), ("Doing", "2"), ("Done", "1")]
    assert "<div class='stackbar' role='img' aria-label='T: Open 1, Doing 2, Done 1'>" in shown
    assert "title='Doing: 2'" in shown and "<table class='chart'>" not in shown
    # unstacked, the same chart is a row of bars
    plain = _drawn(hub, {**STACK, "stack": False})
    assert "<table class='chart'>" in plain and "stackbar" not in plain


def test_a_stacked_bar_names_its_own_parts_and_the_states_none_names_are_other(hub):
    """A part holds the states it names: its label (else its states' words), a part of several states counts them
    together, a part with nothing in it is left out of the bar and its legend, and what no part names is Other."""
    _jobs(hub)
    _jobs_in(hub, open=1, doing=2, done=1)
    shown = _drawn(hub, {**STACK, "column": [{"label": "In hand", "states": ["doing", "done"]},
                                             {"states": ["cancelled"]}, {"states": ["approved"]}]})
    assert _legend(shown) == [("In hand", "3"), ("Other", "1")]  # three jobs together, one in no part, none cancelled
    assert [w for _, w in _parts(shown)] == ["75.00", "25.00"] and _parts(shown)[1][0] == "default"
    assert "aria-label='T: In hand 3, Other 1'" in shown
    only = _drawn(hub, {**STACK, "column": [{"states": ["open"]}, {"states": ["doing", "cancelled"]}]})
    assert _legend(only) == [("Open", "1"), ("Doing / Cancelled", "2"), ("Other", "1")]


def test_a_stacked_bar_with_nothing_to_split_says_so_in_its_own_words_or_nothing_yet(hub):
    _jobs(hub)
    assert "<p class='muted dash-empty'>Nothing yet.</p>" in _drawn(hub, STACK)
    said = _drawn(hub, {**STACK, "empty": "No jobs to count.", "column": [{"states": ["open"]}]})
    assert "<p class='muted dash-empty'>No jobs to count.</p>" in said and "stackbar" not in said


def test_a_stacked_bar_of_a_number_says_each_part_in_the_numbers_own_words(hub):
    """A chart of a measure (hours worked) is split by what the measure adds up to: a part that holds one group says
    that group's text, one that holds several says their sum."""
    _types(hub)
    _work(hub)
    shown = _drawn(hub, {"kind": "chart", "type": "Engagement", "group_by": "status", "measure": "sum(hours)",
                         "stack": True})
    legend = dict(_legend(shown))
    assert legend and sum(float(v) for v in legend.values()) == 19  # 3 + 4 + 5 + 7 hours
    together = _drawn(hub, {"kind": "chart", "type": "Engagement", "group_by": "status", "measure": "sum(hours)",
                            "stack": True, "column": [{"label": "Started", "states": list(legend)[:2]},
                                                      {"label": "Rest", "states": list(legend)[2:3]}]})
    got = dict(_legend(together))
    assert got["Started"] == str(int(sum(float(legend[k]) for k in list(legend)[:2])))
    assert got["Rest"] == legend[list(legend)[2]]
    assert [w for _, w in _parts(together)][0] == f"{100 * float(got['Started']) / 19:.2f}"


# ------------------------------------------------------------------------------------------------ add, on a record's view
ADDING = '''id = "client-add"
title = "Client work to add to"
of = "Client"

[[widget]]
kind = "table"
type = "Engagement"
via = "client"
columns = ["title"]
add = "Engagement"

[[widget]]
kind = "list"
type = "Engagement"
via = "client"
columns = ["title"]
add = "Engagement"

[[widget]]
kind = "board"
type = "Engagement"
via = "client"
group_by = "status"
add = "Engagement"
'''


def test_a_widget_of_one_record_offers_to_add_one_made_for_it_to_whoever_may_make_one(hub, server):
    """``add``: a link to the create screen of that type with its ``via`` field naming the record the view is of (the
    new one is made for it). Only a member who may create one is offered it."""
    _types(hub)
    ours, _ = _work(hub)
    _view(hub, ADDING)
    page = _page(server, hub, "amara", f"/records/{ours}?tab=view-client-add")
    link = f'<a class="btn secondary" href="/records/Engagement/new?client=Client%2F{ours.split("/")[1]}" data-modal>Add an engagement</a>'
    assert page.count(link) == 3 and page.count('<div class="filters child-add">') == 3  # table, list and board
    # one who reads engagements and may not make them has none
    scribe = _page(server, hub, "scribe-agent", f"/records/{ours}?tab=view-client-add")
    assert "Audit the Okafor books" in scribe and "Add an engagement" not in scribe
    # and none on a view of no record: there is no one for it to be made for
    none = _page(server, hub, "amara", "/views/client-add")
    assert "Add an engagement" not in none


# ------------------------------------------------------------------------------------------------ a choice's words
LABELLED = ENGAGEMENT.replace('choices = ["open", "doing", "done"]',
                              'choices = ["open", "doing", "done"]\nlabels = { doing = "In hand" }') + '''
[[field]]
name = "notes"
type = "markdown"
'''


def test_a_board_and_a_chart_grouped_by_a_choice_name_each_group_by_the_labels_the_field_gives(hub):
    _kind(hub, CLIENT, "Client")
    _kind(hub, OFFICE, "Office")
    _kind(hub, LABELLED, "Engagement")
    _work(hub)
    board = _drawn(hub, {"kind": "board", "type": "Engagement", "group_by": "status"})
    assert "In hand" in board and "doing</" not in board.replace("data-col=\"doing\"", "") and "Open" in board
    chart = _drawn(hub, {"kind": "chart", "type": "Engagement", "group_by": "status"})
    assert "<th scope='row'>In hand</th>" in chart and "<th scope='row'>Open</th>" in chart
    stacked = _drawn(hub, {"kind": "chart", "type": "Engagement", "group_by": "status", "stack": True})
    assert ("In hand", "1") in _legend(stacked) and ("Open", "2") in _legend(stacked)
    assert [c for c, _ in _parts(stacked)] == ["vl-s1", "vl-s2", "vl-s3"]  # no lifecycle: the chart's own colours


def test_a_table_column_of_formatted_text_shows_its_links_as_links_and_never_its_marks(hub):
    _kind(hub, CLIENT, "Client")
    _kind(hub, OFFICE, "Office")
    _kind(hub, LABELLED, "Engagement")
    amara = M(hub, "amara")
    hub.create_record(amara, "Engagement", {"title": "Read it", "notes": "See [the sheet](https://example.org/sheet) first"})
    shown = _drawn(hub, {"kind": "table", "type": "Engagement", "columns": ["title", "notes"]})
    assert 'href="https://example.org/sheet"' in shown and ">the sheet</a>" in shown
    assert "[the sheet]" not in shown and "](https://" not in shown


# ------------------------------------------------------------------------------------------------ what leads a page
def test_a_view_that_leads_a_record_is_above_the_tabs_and_asking_for_its_tab_opens_the_details(hub, server):
    _types(hub)
    ours, _ = _work(hub)
    _view(hub, CLIENT_WORK.replace('of = "Client"', 'of = "Client"\nlead = true'))
    assert hub.view("client-work").lead
    page = _page(server, hub, "amara", f"/records/{ours}?tab=view-client-work")
    lead = page.split('<section class="rec-lead" aria-label="Client work">', 1)[1].split("</section>", 1)[0]
    assert "Audit the Okafor books" in lead and "Review the Fraser lease" not in lead
    tabs = page.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
    assert "view-client-work" not in tabs  # it is the page's content: not a tab as well
    # the details are the tab shown, as when no tab was asked for
    other = _page(server, hub, "amara", f"/records/{ours}")
    unmarked = lambda text: re.sub(r'data-view-tag="[^>]*>', ">", text)  # noqa: E731 (the mark of what was written by then)
    assert unmarked(page) == unmarked(other)


# ------------------------------------------------------------------------------------------------ the timeline
def _bar(title, start, end, **more):
    return {"title": title, "ref": f"Phase/{title}", "start": date.fromisoformat(start),
            "end": date.fromisoformat(end), "group": "", **more}


def test_a_bar_with_work_under_it_is_drawn_faint_with_its_done_share_solid_and_says_how_much_is_done():
    today = date(2026, 3, 5)
    html_ = timeline.draw([_bar("Build", "2026-03-02", "2026-03-11", done=1, of=4),
                           _bar("Paint", "2026-03-04", "2026-03-20", done=0, of=3),
                           _bar("Plain", "2026-03-06", "2026-03-08")], today, title="Phases", href=lambda r: f"/records/{r}")
    build = html_.split('<a class="tl-bar', 1)[1].split("</a>", 1)[0]
    assert '<rect class="tl-mark tl-part"' in build and '<rect class="tl-done"' in build
    width = float(re.search(r'class="tl-mark tl-part" x="[\d.]+" y="[\d.]+" width="([\d.]+)"', build).group(1))
    share = float(re.search(r'class="tl-done" x="[\d.]+" y="[\d.]+" width="([\d.]+)"', build).group(1))
    assert share == pytest.approx(width / 4, abs=0.1)  # one of four
    paint = html_.split('<a class="tl-bar', 2)[2].split("</a>", 1)[0]
    assert "tl-part" in paint and "tl-done" not in paint  # none done: no solid share
    plain = html_.split('<a class="tl-bar', 3)[3].split("</a>", 1)[0]
    assert "tl-part" not in plain and '<rect class="tl-mark"' in plain
    assert "Build: 2026-03-02 to 2026-03-11, 1 of 4 done" in build  # said, for the reader who cannot see the share
    assert "<th scope='col'>Done</th>" in html_ and "<td>1 of 4 done</td>" in html_


def test_a_timeline_with_no_dated_record_says_nothing_is_drawn_and_counts_what_it_left_out():
    shown = timeline.draw([], date(2026, 3, 5), title="Phases", href=str, undated=2)
    assert shown == ("<p class='muted'>Nothing to draw: no record here has a date.</p>"
                     "<p class='muted tl-undated'>2 records have no dates and are not drawn.</p>")
    shown = timeline.draw([], date(2026, 3, 5), title="Phases", href=str, cut=1, limit=1)
    assert "1 more dated record is past the limit of 1 and not drawn." in shown and "<svg" not in shown


PHASE = '''id = "Phase"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "starts"
type = "date"
[[field]]
name = "due"
type = "date"
'''
STEP = '''id = "Step"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "phase"
type = "reference"
target = ["Phase"]
[[field]]
name = "status"
type = "choice"
choices = ["todo", "done"]
'''
PHASES = '''id = "phases"
title = "Phases"

[[widget]]
kind = "timeline"
type = "Phase"
start = "starts"
end = "due"
progress = { type = "Step", via = "phase", done = "record.status == 'done'" }
'''


def test_a_timeline_counts_what_is_done_under_each_bar_and_draws_the_share(hub, server):
    _kind(hub, PHASE, "Phase")
    _kind(hub, STEP, "Step")
    amara = M(hub, "amara")
    phase = hub.create_record(amara, "Phase", {"name": "Fit out", "starts": "2026-03-02", "due": "2026-03-20"})
    ref = f"Phase/{phase['id']}"
    for name, status in (("Floor", "done"), ("Walls", "done"), ("Roof", "todo"), ("Doors", "todo")):
        hub.create_record(amara, "Step", {"name": name, "phase": {"reference": ref}, "status": status})
    _view(hub, PHASES)
    page = _page(server, hub, "amara", "/views/phases")
    assert "2 of 4 done" in page and '<rect class="tl-done"' in page and 'class="tl-mark tl-part"' in page
    assert "<td>2 of 4 done</td>" in page


def test_a_record_that_says_when_it_takes_new_work_offers_to_add_under_it_only_then(hub, server):
    """``adds_when`` is a condition over the record: its page offers to add a record under it while it holds, and
    nothing once it does not (a closed binder takes nothing new)."""
    made = _folders(hub)
    _kind(hub, FOLDER.replace('parent = "up"\n', 'parent = "up"\nadds_when = "record.name != \'Closed\'"\n', 1), "Binder")
    closed = hub.create_record(M(hub, "amara"), "Binder", {"name": "Closed", "up": {"reference": made["Root"]}})
    def offer(ref):   # at the end of the list of what is under it, or while there is none in the page's "Add"
        page = _page(server, hub, "amara", f"/records/{ref}")
        return page.count('<option value="Binder">Binder<') + page.count('href="/records/Binder/new?parent=')
    assert offer(made["Alpha"]) == 1
    assert offer(f"Binder/{closed['id']}") == 0
    page = _page(server, hub, "amara", f"/records/Binder/{closed['id']}")
    assert "Under this binder" not in page  # nothing is under it: no empty list
    full = hub.create_record(M(hub, "amara"), "Binder", {"name": "Closing", "up": {"reference": made["Root"]}})
    hub.create_record(M(hub, "amara"), "Binder", {"name": "Kept in it", "up": {"reference": f"Binder/{full['id']}"}})
    hub.update_record(M(hub, "amara"), f"Binder/{full['id']}", {"name": "Closed"})
    assert offer(f"Binder/{full['id']}") == 0
    held = _page(server, hub, "amara", f"/records/Binder/{full['id']}").split("Under this binder", 1)[1].split("</section>", 1)[0]
    assert "Kept in it" in held  # what is under it is still listed
