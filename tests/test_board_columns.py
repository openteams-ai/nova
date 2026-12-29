"""A board's own columns (``[[widget.column]]``: label, states, wip): the states its cards can be in, a limit that is
said and never enforced, the cards in no column under "Other"; and the increment of a decimal."""

import json
import re
from decimal import Decimal

import pytest

from chrome_helper import chrome_json
from conftest import UNTIL_JS, M
from nova import engine as engmod
from nova import views as viewmod
from nova.web.server import App
from test_rules import JOB, _jobs


def _board(**more):
    return viewmod.widget({"kind": "board", "type": "Job", "group_by": "status", **more}, 0)


def _wrong(hub, **more):
    one, wrong = _board(**more)
    return wrong or hub.check_view(viewmod.View(id="t", title="T", widgets=[one]))


def _jobs_in(hub, **by_status):
    """Jobs written by a technician, each moved to its state by the hub (a state a move leads to, not an initial one)."""
    amara, out = M(hub, "amara"), {}
    for status, n in by_status.items():
        for i in range(n):
            rec = hub.create_record(amara, "Job", {"title": f"{status} {i + 1}"})
            for step in {"open": [], "doing": ["doing"], "done": ["doing", "done"], "cancelled": ["cancelled"]}[status]:
                hub.update_record(amara, f"Job/{rec['id']}", {"status": step, "outcome": "ok"})
            out.setdefault(status, []).append(f"Job/{rec['id']}")
    return out


def _page(hub, who="amara", **more):
    one, wrong = _board(**more)
    assert not wrong, wrong
    me = M(hub, who)
    got = viewmod.compute(hub, me, viewmod.View(id="t", title="T", widgets=[one]))[0]
    return App(hub, dev=False).view_widget({"me": me, "query": {}, "path": "/views/t"}, me, got)


def _column(page, state):
    """The HTML of the column a card in ``state`` may be dropped on."""
    return page.split(f'data-col="{state}"', 1)[1].split("</section>", 1)[0]


def _header(col):
    return col.split("<header>", 1)[1].split("</header>", 1)[0]


# ------------------------------------------------------------------------------------------ as written
def test_a_board_names_its_own_columns_with_label_states_and_a_limit(hub):
    v = viewmod.parse('id = "b"\ntitle = "B"\n[[widget]]\nkind = "board"\ntype = "Job"\ngroup_by = "status"\n'
                      '[[widget.column]]\nlabel = "To do"\nstates = ["open"]\n'
                      '[[widget.column]]\nlabel = "Doing"\nstates = ["doing", "done"]\nwip = 3\n')
    assert v.widgets[0]["board_columns"] == [{"label": "To do", "states": ["open"], "wip": None},
                                            {"label": "Doing", "states": ["doing", "done"], "wip": 3}]
    assert _board()[0]["board_columns"] == []
    assert viewmod.to_text(viewmod.doc_of(v.source)).count('"column": [') == 1  # the editor keeps them


def test_a_column_is_only_for_a_board_and_needs_states(hub):
    one, wrong = viewmod.widget({"kind": "table", "type": "Job", "column": [{"states": ["open"]}]}, 0)
    refused = ["widget 1: column is for a board (its columns, each holding some states) or a stacked bar chart "
               "(its parts)"]
    assert wrong == refused
    # a chart takes column only as a stacked bar chart's parts: an unstacked one, and any other kind, is refused
    chart = {"kind": "chart", "type": "Job", "group_by": "status", "column": [{"states": ["open"]}]}
    assert viewmod.widget(chart, 0)[1] == refused
    assert viewmod.widget({**chart, "stack": False}, 0)[1] == refused
    assert viewmod.widget({**chart, "stack": True}, 0)[1] == []
    for kind in ("count", "list", "line", "tree"):
        assert refused[0] in viewmod.widget({"kind": kind, "type": "Job", "column": [{"states": ["open"]}]}, 0)[1]
    assert _board(column=[{"label": "x"}])[1] == [
        'widget 1: column \'x\': states is a list of the states it holds, like ["in-progress"]']
    assert _board(column=[{"states": []}])[1] == [
        'widget 1: column 1: states is a list of the states it holds, like ["in-progress"]']
    assert _board(column=[{"states": ["open"], "size": 3}])[1] == [
        "widget 1: column 1: a column has no key 'size' (its keys: label, states, wip)"]
    assert _board(column="open")[1] == [
        "widget 1: column is a list of tables ([[widget.column]]), each with label, states and wip"]


def test_a_column_naming_a_state_the_type_does_not_have_is_refused_in_words(hub):
    _jobs(hub)
    assert _wrong(hub, column=[{"label": "Doing", "states": ["doing", "started"]}]) == [
        "widget 1: column 'Doing': Job has no state 'started' (its states: open, doing, done, approved, cancelled)"]
    assert _wrong(hub, column=[{"states": ["open"]}, {"states": ["doing", "done"]}]) == []


def test_a_state_in_two_columns_is_refused_in_words(hub):
    _jobs(hub)
    assert _wrong(hub, column=[{"label": "To do", "states": ["open", "doing"]},
                               {"label": "Doing", "states": ["doing", "done"]}]) == [
        "widget 1: column 'Doing': 'doing' is already in column 'To do': a state is in one column"]
    assert _wrong(hub, column=[{"states": ["open"]}, {"states": ["open"]}]) == [
        "widget 1: column 2: 'open' is already in column 1: a state is in one column"]


@pytest.mark.parametrize("wip", [0, -1, 2.5, "3", True])
def test_a_limit_that_is_not_a_positive_whole_number_is_refused_in_words(hub, wip):
    _jobs(hub)
    assert _wrong(hub, column=[{"label": "Doing", "states": ["doing"], "wip": wip}]) == [
        "widget 1: column 'Doing': wip is a positive whole number: the most cards the column should hold "
        "(it is said, not enforced)"]


def test_a_board_grouped_by_a_choice_names_its_values_and_one_grouped_by_text_names_any(hub):
    _jobs(hub)
    one, _ = viewmod.widget({"kind": "board", "type": "Job", "group_by": "title",
                             "column": [{"states": ["anything at all"]}]}, 0)
    assert hub.check_view(viewmod.View(id="t", title="T", widgets=[one])) == []  # a title is whatever it was written as


# ------------------------------------------------------------------------------------------ what it shows
def test_a_board_without_columns_has_a_column_for_each_state_cards_can_be_in(hub):
    _jobs(hub)
    page = _page(hub)
    assert [re.search(r'data-col="([^"]+)"', c).group(1) for c in page.split("<section")[1:]] == [
        "open", "doing", "done", "filed", "approved", "cancelled"]   # filed: where its work ends, the job still done
    assert 'class="n">0</span>' in _header(_column(page, "open")) and "over-note" not in page


def test_the_states_of_a_board_are_those_its_cards_follow_not_every_value_the_type_takes(hub):
    """The one helper a board reads them from: the workflow's states, those people move a record to by hand and
    those the cards are in; a value only the type lists is not a column."""
    amara, rana = M(hub, "amara"), M(hub, "rana")
    src = JOB.format(top="").replace('"cancelled"]', '"cancelled", "parked"]')
    p = hub.propose("type", rana, src, "parked")
    hub.approve(amara, "type", "Job", p["version"])
    rt = hub.record_type("Job")
    assert "parked" in rt.states() and viewmod.card_states(hub, rt, []) == rt.states()  # no workflow: all of them
    _jobs(hub)  # now the type follows its workflow (open, done, filed)
    rt = hub.record_type("Job")
    assert viewmod.card_states(hub, rt, []) == ["open", "doing", "done", "approved", "cancelled"]
    assert "parked" not in viewmod.card_states(hub, rt, [{"status": "open"}])


def test_a_card_in_a_state_no_column_names_is_under_other(hub):
    _jobs(hub)
    _jobs_in(hub, open=1, doing=2, cancelled=1)
    page = _page(hub, column=[{"label": "To do", "states": ["open"]}, {"label": "Doing", "states": ["doing"]}])
    names = re.findall(r'<span class="col-name">([^<]+)</span>', page)
    assert names == ["To do", "Doing", "Other"]
    other = page.split('aria-label="Other"', 1)[1].split("</section>", 1)[0]
    assert "cancelled 1" in other and "open 1" not in other and 'class="n">1</span>' in other
    assert "data-col" not in page.split('aria-label="Other"')[0].rsplit("<section", 1)[1]  # not a place to drop


def test_no_other_column_when_every_card_is_in_a_named_column(hub):
    _jobs(hub)
    _jobs_in(hub, open=1)
    page = _page(hub, column=[{"label": "To do", "states": ["open"]}])
    assert "Other" not in page


def test_a_column_holds_the_cards_of_each_of_its_states_and_counts_them(hub):
    _jobs(hub)
    jobs = _jobs_in(hub, open=1, doing=2, done=1)
    page = _page(hub, column=[{"label": "In hand", "states": ["doing", "done"]}, {"states": ["open"]}])
    col = _column(page, "doing")
    assert 'data-states="[&quot;doing&quot;, &quot;done&quot;]"' in page.split('data-col="doing"')[1].split(">")[0]
    assert "doing 1" in col and "doing 2" in col and "done 1" in col and 'class="n">3</span>' in col
    assert "open 1" not in col and 'aria-label="open"' not in page and "Open" in page  # its own, named by its state
    assert set(json.loads(__import__("html").unescape(re.search(
        rf'data-card="{jobs["open"][0]}" data-moves="([^"]*)"', page).group(1)))) >= {"doing"}


# ------------------------------------------------------------------------------------------ the limit
def test_a_column_over_its_limit_says_four_of_three_and_that_it_is_over(hub):
    _jobs(hub)
    _jobs_in(hub, doing=4)
    col = _column(_page(hub, column=[{"label": "Doing", "states": ["doing"], "wip": 3}]), "doing")
    head = _header(col)
    assert '<span class="n over" data-n="4">4 of 3</span>' in head
    assert '<span class="over-note">Over the limit</span>' in head


def test_a_column_within_its_limit_says_how_many_of_how_many_and_is_not_marked(hub):
    _jobs(hub)
    _jobs_in(hub, doing=3)
    page = _page(hub, column=[{"label": "Doing", "states": ["doing"], "wip": 3}])
    head = _header(_column(page, "doing"))
    assert '<span class="n" data-n="3">3 of 3</span>' in head and '<span class="over-note" hidden>' in head
    assert 'class="col over"' not in page


def test_a_limit_is_never_enforced_a_card_may_still_be_dragged_into_a_full_column(hub):
    _jobs(hub)
    amara = M(hub, "amara")
    jobs = _jobs_in(hub, doing=3, open=1)
    columns = [{"label": "Doing", "states": ["doing"], "wip": 3}, {"states": ["open"]}]
    page = _page(hub, column=columns)
    moves = json.loads(__import__("html").unescape(
        re.search(rf'data-card="{jobs["open"][0]}" data-moves="([^"]*)"', page).group(1)))
    assert "doing" in moves  # the card offers the full column as a place to go
    hub.update_record(amara, jobs["open"][0], {"status": "doing"})  # and the move is made
    assert hub.records.read(*jobs["open"][0].split("/"))["status"] == "doing"
    assert '4 of 3' in _page(hub, column=columns) and 'Over the limit</span>' in _page(hub, column=columns)


def _in_chrome(page, script):
    """Run ``script`` against ``page`` and the page's script in headless Chrome; what it puts in ``out`` (a list)."""
    from nova.web import assets
    doc = ("<!doctype html><meta charset=utf-8><body><main>" + page + "<pre id=out></pre></main><script>"
           + assets.JS.replace("</script", "<\\/script") + "</script><script>window.addEventListener('load', () => {" + script
           + "});</script></body>")
    return chrome_json(doc=doc, budget=300000, timeout=60)


# a fetch that is never answered, noting each call: [method, url, the "to" it posts]
_FETCHES = """
    // under load headless Chrome draws no frame for long, and its virtual time runs on without one: the frame runs now
    window.requestAnimationFrame = (f) => setTimeout(f, 0);
    const fetched = [];
    window.fetch = (url, opts) => {
      fetched.push([(opts && opts.method) || "GET", String(url), opts && opts.body ? new URLSearchParams(String(opts.body)).get("to") : null]);
      return new Promise(() => {});
    };
"""


@pytest.mark.integration   # a browser
def test_the_script_keeps_a_limit_in_step_while_a_card_moves_and_drops_on_a_column_of_several_states(hub):
    """In a browser: a card moved into a column at its limit makes it "4 of 3" and over, and out again, "3 of 3"; a
    card dropped on a column of several states posts the move to the first of them it may move to by hand."""
    _jobs(hub)
    jobs = _jobs_in(hub, doing=3, open=2)
    # "approved" is not a place a card in "open" may go; "cancelled" is (by hand): the drop posts that
    page = _page(hub, column=[{"label": "Doing", "states": ["doing"], "wip": 3}, {"label": "Gone", "states": ["approved", "cancelled"]},
                              {"states": ["open"]}])
    script = _FETCHES + UNTIL_JS + """
    const out = [], hdr = (s) => document.querySelector('.col[data-col="' + s + '"] header .n').textContent;
    const card = document.querySelector('[data-card="%s"]');
    out.push(hdr("doing"), document.querySelector(".col[data-col=doing]").classList.contains("over"));
    const form = card.querySelector("form.move-to");
    form.elements.to.value = "doing";
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    const col = document.querySelector(".col[data-col=doing]");
    out.push(hdr("doing"), col.classList.contains("over"), col.querySelector(".over-note").hidden,
             col.contains(card));
    // dragged onto the column of two states: it goes to the first of them it may move to
    const gone = document.querySelector(".col[data-col=approved]");
    out.push(JSON.stringify(JSON.parse(gone.dataset.states)));
    const other = document.querySelector('[data-card="%s"]');   // a card in "open": it may go to cancelled, not to approved
    const dt = new DataTransfer();
    other.dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer: dt }));
    // the script marks the columns a frame later: wait for that, not for a time
    until(() => gone.classList.contains("drop-ok"), "the column to be marked as one the card may be dropped on").then(() => {
      out.push(gone.classList.contains("drop-ok"));
      gone.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
      return until(() => fetched.some((f) => f[0] === "POST"), "the drop to post its move");
    }).then(() => {
      out.push(fetched.filter((f) => f[0] === "POST").map((f) => f[2]));
    }).catch((e) => { out.push("ERR " + e.message); }).then(() => {
      document.getElementById("out").textContent = JSON.stringify(out);
    });
    """ % (jobs["open"][0], jobs["open"][1])
    got = _in_chrome(page, script)
    assert got == ["3 of 3", False, "4 of 3", True, False, True, '["approved","cancelled"]', True, ["doing", "cancelled"]], got


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("states, opens_a_dialog", [(["done", "cancelled"], True), (["cancelled", "done"], False)])
def test_a_drop_on_a_column_of_several_states_goes_to_the_first_it_may_reach_an_edge_opening_its_dialog(hub, states, opens_a_dialog):
    """A card in "open" may reach "done" by an edge of its workflow's open step (dropping there opens that edge's
    dialog and posts no move) and "cancelled" by hand (dropping there posts the move). A column of both goes by its
    own order: the first state the card may reach decides which."""
    _jobs(hub)
    jobs = _jobs_in(hub, open=1)
    page = _page(hub, column=[{"label": "Rest", "states": states}, {"states": ["open"]}])
    script = _FETCHES + UNTIL_JS + """
    const out = [], rest = document.querySelector(".col[data-col=%s]");
    const dt = new DataTransfer();
    document.querySelector('[data-card="%s"]').dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer: dt }));
    // the script marks the columns a frame later: wait for that, not for a time
    until(() => rest.classList.contains("drop-ok"), "the column to be marked as one the card may be dropped on").then(() => {
      out.push(true);
      rest.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
      return until(() => fetched.length > 0, "the drop to ask for its dialog or post its move");  // either is a fetch
    }).then(() => {
      out.push(fetched);
    }).catch((e) => { out.push("ERR " + e.message, []); }).then(() => {
      document.getElementById("out").textContent = JSON.stringify(out);
    });
    """ % (states[0], jobs["open"][0])
    drop_ok, fetched = _in_chrome(page, script)
    assert drop_ok is True, drop_ok
    posted = [f for f in fetched if f[0] == "POST"]
    if opens_a_dialog:
        assert posted == [] and len(fetched) == 1 and re.fullmatch(r"/items/[^/?]+/answer(\?.*)?", fetched[0][1]), fetched
    else:
        assert [f[2] for f in posted] == ["cancelled"] and not any("/items/" in f[1] for f in fetched), fetched


# ------------------------------------------------------------------------------------------ increment by a decimal
HOURS = '''id = "Sheet"
scheme = "workshop-visits"
[[field]]
name = "title"
[[field]]
name = "hours"
type = "decimal"
scale = 2
[[field]]
name = "count"
type = "number"
'''


def _bump(hub, ref, **params):
    run = {"record": ref, "id": "r"}
    step = type("S", (), {"params": {"ref": ref}})
    engmod.act_record_update(hub.engine, run, step, {"ref": ref, **params},
                             {"id": "engine", "kind": "automation", "name": "Engine", "status": "active"})
    return hub.records.read(*ref.split("/"))


@pytest.fixture
def sheet(hub):
    p = hub.propose("type", M(hub, "rana"), HOURS, "sheet")
    hub.approve(M(hub, "amara"), "type", "Sheet", p["version"])
    rec = hub.create_record(M(hub, "amara"), "Sheet", {"title": "T", "hours": "2.25", "count": 4})
    return hub, f"Sheet/{rec['id']}"


def test_an_increment_adds_a_decimal_exactly(sheet):
    hub, ref = sheet
    assert _bump(hub, ref, increment={"hours": 1.5})["hours"] == Decimal("3.75")
    assert _bump(hub, ref, increment={"hours": "0.30"})["hours"] == Decimal("4.05")  # exact text, as a decimal field says it
    assert _bump(hub, ref, increment={"hours": Decimal("0.1")})["hours"] == Decimal("4.15")
    assert _bump(hub, ref, increment={"hours": "{{x}}".replace("{{x}}", "0.05")})["hours"] == Decimal("4.20")
    assert _bump(hub, ref, decrement={"hours": 1.5})["hours"] == Decimal("2.70")


def test_an_increment_still_adds_whole_numbers_as_it_did(sheet):
    hub, ref = sheet
    assert _bump(hub, ref, increment={"count": 2})["count"] == 6
    assert _bump(hub, ref, decrement={"count": 5})["count"] == 1
    assert _bump(hub, ref, increment=["count"])["count"] == 2
    assert _bump(hub, ref, increment={"hours": 2})["hours"] == Decimal("4.25")
    assert _bump(hub, ref, increment=["hours"])["hours"] == Decimal("5.25")


def test_an_increment_from_nothing_starts_at_the_amount(sheet):
    hub, ref = sheet
    empty = hub.create_record(M(hub, "amara"), "Sheet", {"title": "Blank"})
    got = _bump(hub, f"Sheet/{empty['id']}", increment={"hours": 1.5})
    assert got["hours"] == Decimal("1.50")


def test_an_amount_that_is_not_a_number_still_fails_the_step_in_words(sheet):
    hub, ref = sheet
    for bad in ("two", True, None, "1,5,5"):
        with pytest.raises(ValueError, match="the amount for hours is not a number"):
            _bump(hub, ref, increment={"hours": bad})
    assert hub.records.read(*ref.split("/"))["hours"] == Decimal("2.25")
