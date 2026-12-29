"""A board's ``lanes = "<field>"``: a row of columns for each value of the field, none last; a card moves within its
own row as it does on a board without lanes."""
import re

import pytest

from nova import views as viewmod
from nova.web.server import App
from tests.conftest import M

JOB = '''id = "Job"
key = "JOB"
scheme = "workshop-service"
[[field]]
name = "title"
[[field]]
name = "owner"
type = "choice"
choices = ["ada", "bo"]
labels = { ada = "Ada Lovelace", bo = "Bo Peep" }
[[field]]
name = "area"
[[field]]
name = "due"
type = "date"
[[field]]
name = "status"
type = "choice"
choices = ["todo", "doing", "done"]
[lifecycle]
terminal = ["done"]
field = "status"
initial = "todo"
[[lifecycle.transition]]
from = ["todo"]
to = "doing"
[[lifecycle.transition]]
from = ["doing"]
to = "done"
[[lifecycle.transition]]
from = ["todo", "doing"]
to = "todo"
'''


@pytest.fixture
def jobs(hub):
    hub.approve(M(hub, "amara"), "type", "Job", hub.propose("type", M(hub, "rana"), JOB)["version"])
    amara = M(hub, "amara")
    made = {}
    for title, owner, status in (("one", "bo", "todo"), ("two", "ada", "doing"), ("three", "bo", "doing"),
                                 ("four", None, "todo"), ("five", "ada", "todo")):
        rec = hub.create_record(amara, "Job", {"title": title, **({"owner": owner} if owner else {}), "area": "x"})
        if status != "todo":
            rec = hub.move_record(amara, f"Job/{rec['id']}", status)
        made[title] = f"Job/{rec['id']}"
    return hub, made


def _board(**kw):
    one, wrong = viewmod.widget({"kind": "board", "type": "Job", "group_by": "status", "columns": ["title"], **kw}, 0)
    assert not wrong, wrong
    return one


def _page(hub, who, **kw):
    app = App(hub, dev=False)
    w = viewmod.compute(hub, who, viewmod.View(id="t", title="T", widgets=[_board(**kw)]))[0]
    return w, app.view_widget({"me": who, "query": {}, "path": "/views/t"}, who, w, "T")


def _lanes(page):
    """Each lane's name with the columns in it and the cards in each: {lane: {column: [titles]}}."""
    out = {}
    for lane in page.split("<section class='lane'")[1:]:
        name = re.search(r"<h3 class='lane-name'>([^<]*) <span class='badge'>", lane).group(1)
        cols = {}
        for col in lane.split('<section class="col"')[1:]:
            key = re.search(r'data-col="([^"]*)"', col).group(1)
            cols[key] = re.findall(r'<div class="t">(?:<span class="key">[^<]*</span> )?([^<]*)</div>', col)
        out[name] = cols
    return out


def test_a_board_with_lanes_has_a_row_of_columns_for_each_value_and_none_last(jobs):
    hub, made = jobs
    w, page = _page(hub, M(hub, "amara"), lanes="owner")
    assert list(w["lanes_of"]) == ["ada", "bo", "none"] and w["lane_counts"] == {"ada": 2, "bo": 2, "none": 1}
    lanes = _lanes(page)
    assert list(lanes) == ["Ada Lovelace", "Bo Peep", "Not set"]
    every = ["todo", "doing", "done"]  # a lifecycle's every state is a column, in each lane, so a card can go to one
    assert all(list(cols) == every for cols in lanes.values())
    assert lanes["Ada Lovelace"] == {"todo": ["five"], "doing": ["two"], "done": []}
    assert lanes["Bo Peep"] == {"todo": ["one"], "doing": ["three"], "done": []}
    assert lanes["Not set"] == {"todo": ["four"], "doing": [], "done": []}
    assert page.count("<div class='board'>") == 3  # a board a lane: a card is dragged to the columns of its own row
    assert "<h2>T <span class='badge'>5</span></h2>" in page


def test_a_card_in_a_lane_moves_as_it_does_on_a_board_without_lanes(jobs):
    hub, made = jobs
    amara = M(hub, "amara")
    _, page = _page(hub, amara, lanes="owner")
    card = page.split(f'data-card="{made["two"]}"')[1].split("</form>")[0]
    assert f'action="/records/{made["two"]}/move"' in card and '<option value="done">' in card
    moves = re.search(r'data-card="' + re.escape(made["two"]) + r'" data-moves="([^"]*)"', page).group(1)
    assert "done" in moves and "todo" in moves
    hub.move_record(amara, made["two"], "done")  # what the card's form posts
    w, page = _page(hub, amara, lanes="owner")
    assert _lanes(page)["Ada Lovelace"] == {"todo": ["five"], "doing": [], "done": ["two"]}  # still in Ada's row
    assert w["lane_counts"]["ada"] == 2


def test_lanes_leave_the_board_without_them_as_it_was(jobs):
    hub, _ = jobs
    w, page = _page(hub, M(hub, "amara"))
    assert "lanes_of" not in w and "class='lane'" not in page and page.count("<div class='board'>") == 1
    assert page.count("data-card=") == 5


def test_a_lane_is_a_field_as_it_is_that_is_not_the_columns(jobs):
    hub, _ = jobs

    def says(**kw):
        one, wrong = viewmod.widget({"kind": "board", "type": "Job", "group_by": "status", **kw}, 0)
        return wrong or hub.check_view(viewmod.View(id="t", title="T", widgets=[one]))

    assert says(lanes="owner") == [] and says(lanes="area") == []
    assert says(lanes="status") == ["widget 1: lanes: the rows and the columns are both 'status'; choose another "
                                    "field for the rows"]
    assert says(lanes="due:week") == ["widget 1: lanes: a board has a row for each value of a field as it is, not "
                                      "a date by week"]
    assert says(lanes="") == ["widget 1: lanes is the path of the field that makes a row of columns for each of its "
                              "values"]
    assert says(lanes=3) == ["widget 1: lanes is the path of the field that makes a row of columns for each of its "
                             "values"]
    assert any("Job has no field 'nope'" in p for p in says(lanes="nope"))
    one, wrong = viewmod.widget({"kind": "chart", "type": "Job", "group_by": "status", "lanes": "owner"}, 0)
    assert wrong == ["widget 1: lanes is for a board: a row of columns for each value of a field"]


def test_lanes_are_written_and_read_back_with_the_widget(jobs):
    doc = {"id": "t", "title": "T", "widget": [{"kind": "board", "type": "Job", "group_by": "status", "lanes": "owner"}]}
    src = viewmod.to_text(doc)
    assert '"lanes": "owner"' in src
    assert viewmod.doc_of(src) == doc
    assert viewmod.to_text(viewmod.doc_of(src)) == src
    assert "lanes" in viewmod.KINDS["board"]["options"] and "lanes" not in viewmod.KINDS["chart"]["options"]


COLUMNS = [{"label": "To do", "states": ["todo"], "wip": 2}, {"label": "Under way", "states": ["doing", "done"]}]


def test_a_boards_own_columns_are_in_every_lane(jobs):
    hub, made = jobs
    w, page = _page(hub, M(hub, "amara"), lanes="owner", column=COLUMNS)
    lanes = {}
    for lane in page.split("<section class='lane'")[1:]:
        name = re.search(r"<h3 class='lane-name'>([^<]*) <span", lane).group(1)
        lanes[name] = {re.search(r'aria-label="([^"]*)"', c).group(1): re.findall(r'<div class="t">(?:<span class="key">[^<]*</span> )?([^<]*)</div>', c)
                       for c in lane.split('<section class="col')[1:]}
    assert list(lanes) == ["Ada Lovelace", "Bo Peep", "Not set"]
    assert all(list(cols) == ["To do", "Under way"] for cols in lanes.values())  # the same columns in each row
    assert lanes["Ada Lovelace"] == {"To do": ["five"], "Under way": ["two"]}
    assert lanes["Bo Peep"] == {"To do": ["one"], "Under way": ["three"]}
    assert lanes["Not set"] == {"To do": ["four"], "Under way": []}


def test_a_columns_limit_counts_it_over_all_the_lanes_and_is_said_once(jobs):
    hub, made = jobs
    w, page = _page(hub, M(hub, "amara"), lanes="owner", column=COLUMNS)
    assert page.count('data-wip="2"') == 1 and page.count("3 of 2") == 1  # one, one, one in the three rows
    assert page.count("Over the limit") == 1 and page.count('class="over-note"') == 1
    head = page.split("class='board lane-head'")[1].split("<section class='lane'")[0]
    assert 'data-n="3">3 of 2' in head and 'class="over-note">Over the limit' in head
    assert "Under way" in head and "data-wip" not in head.split("Under way")[1]  # a column with no limit says none
    for lane in page.split("<section class='lane'")[1:]:  # a lane says only how many it holds
        assert "data-wip" not in lane and " of 2" not in lane and 'class="over-note"' not in lane
    # within the limit: no mark anywhere
    _, page = _page(hub, M(hub, "amara"), lanes="owner", column=[{**COLUMNS[0], "wip": 3}, COLUMNS[1]])
    assert "3 of 3" in page and 'class="over-note" hidden' in page and "Over the limit</span>" in page
    assert 'class="col over"' not in page
    # no limit named: no head, the board as before
    _, page = _page(hub, M(hub, "amara"), lanes="owner", column=[{**COLUMNS[0], "wip": None}, COLUMNS[1]])
    assert "lane-head" not in page and "data-wip" not in page
