"""A picture of data and its page (``nova/pictures.py``, ``nova/web/picture_pages.py``, issue #511). The type is a yard's own (invented): the
core ships only the base. What matters: it is worked out for whoever looks, it is drawn whole or not at all, and code nobody approved is
never sent to a second person's page."""
import json
import re
from decimal import Decimal

import pytest

from conftest import M
from nova import acting, drawings, schema
from nova.data_request import Answer, Column, parse
from nova.hub import Denied, Invalid
from nova.web.picture_pages import MAX_BARS, answer_html, chart_html, words_of
from nova.web.server import App
from yard_world import Yard, approved, at

PLAN = """id = "Plan"
label = "Plan"
plural = "Plans"
key = "PLN"
scheme = "workshop-visits"
extends = "Visualization"
owner = ["Site"]
title = "{title}"
"""
CODE = "function draw({rows, rowOf}) {\n  return {tag: 'svg', attrs: {width: 90, height: 30}, children: rows.map((r, i) => (\n    {tag: 'rect', attrs: {x: 30 * i, width: 30, height: 30}, row: rowOf(r)}))};\n}"
JOBS = {"query": "type = Job ORDER BY title", "columns": "record, points as size"}


# ------------------------------------------------------------------------------------------------ words and charts, from plain answers
def answer(columns: list[Column], rows: list[tuple], refs=None, **request) -> Answer:
    [req] = parse([request or {"columns": ", ".join(c.name for c in columns)}])
    return Answer(req, columns, [dict(zip([c.name for c in columns], r)) for r in rows], refs or [None] * len(rows), len(rows))


@pytest.mark.parametrize("column, value, words", [
    (Column("a", "A", "text"), None, "—"), (Column("a", "A", "text", many=True), ["red", "blue"], "red, blue"), (Column("a", "A", "text", many=True), [], "—"),
    (Column("a", "A", "yes or no"), False, "No"), (Column("a", "A", "number"), 1 / 3, "0.33"), (Column("a", "A", "number", unit="CAD"), Decimal("10.10"), "10.10"),
    (Column("a", "A", "time"), "2026-01-10T09:30:00Z", "2026-01-10 09:30"), (Column("a", "A", "date"), "2026-01-10", "2026-01-10"),
    (Column("a", "A", "date", period="quarter"), "2026-04-01", "Q2 2026"), (Column("a", "A", "date", period="year"), "2026-01-01", "2026")])
def test_a_value_reads_as_a_person_writes_it(column, value, words):
    assert words_of(column, value) == words


def test_the_table_numbers_its_rows_links_each_record_and_says_its_caps():
    got = answer([Column("size", "Size", "number"), Column("record", "Name", "text")], [(3, "<Roof>"), (None, "Door")], ["Job/1", "Job/2"])
    got.notes = ["Only the first 2 records are here, of 9."]
    page = answer_html(got, 40, lambda ref: f"/at/{ref}")
    assert re.findall(r'<tr data-row="(\d+)">', page) == ["40", "41"]
    assert '<a href="/at/Job/1">&lt;Roof&gt;</a>' in page and page.count("<a ") == 2 and "of 9." in page
    assert "Nothing here" in answer_html(answer([Column("size", "Size", "number")], []), 0, str)


def test_bars_are_as_long_as_their_number_and_say_how_many_are_left_out():
    columns = [Column("who", "Who", "text"), Column("size", "Size", "number", unit="h")]
    page = chart_html(answer(columns, [("Ada", 10), ("Ben", 5), (None, 0)], by="who", totals="sum(points) as size"), "bars", "Load")
    assert re.findall(r"scope='row'>([^<]+)<.*?width:(\d+)%.*?bar-n'>([^<]+)<", page) == [("Ada", "100", "10 h"), ("Ben", "50", "5 h"), ("—", "0", "0 h")]
    many = chart_html(answer(columns, [(f"p{n}", 1) for n in range(MAX_BARS + 5)], by="who", totals="sum(points) as size"), "bars", "Load")
    assert many.count("bar-row") == MAX_BARS and f"Only the first {MAX_BARS} of {MAX_BARS + 5} are drawn" in many


def test_a_line_runs_along_the_date_with_one_for_each_of_the_rest():
    columns = [Column("who", "Who", "text"), Column("month", "Due", "date", period="month"), Column("count", "How many", "number")]
    page = chart_html(answer(columns, [("Ada", "2026-03-01", 4), ("Ben", "2026-02-01", 2), ("Ben", "2026-03-01", 1)], by="who, due:month as month", totals="count"), "lines", "Load")
    assert re.findall(r"<th scope='row'>([^<]+)</th>(.*?)</tr>", page) == [("Feb 2026", "<td class='num'>—</td><td class='num'>2</td>"), ("Mar 2026", "<td class='num'>4</td><td class='num'>1</td>")]
    assert page.count('class="vl-line') + page.count('class="vl-dot') == 2


def test_a_text_field_may_say_it_holds_code_and_no_other_field():
    field = lambda **f: schema.parse(json.dumps({"id": "Thing", "scheme": "x", "field": [{"name": "body", **f}]}))
    assert field(type="text", language="javascript").field("body")["language"] == "javascript"
    assert [schema.in_place_fields(field(type="text", **more)) == [] for more in ({}, {"language": "javascript"})] == [False, True]   # not in a list's cell
    for wrong in ({"type": "text", "language": "cobol"}, {"type": "string", "language": "javascript"}):
        with pytest.raises(schema.DefinitionError, match="language is for a text field that holds code: javascript"):
            field(**wrong)


# ------------------------------------------------------------------------------------------------ a picture in an organization
class Plans(Yard):
    def __init__(self, hub):
        super().__init__(hub)
        approved(hub, PLAN)
        self.fill()

    def plan(self, *, by: str = "liam", under: str | None = None, data=(JOBS,), **more) -> str:
        return self.make("Plan", by=by, title="Load", owned_by=at(under or self.open), data=list(data), **more)

    def drawing(self, code: str = CODE, *, by: str = "liam", approve: bool = True, **more) -> str:
        ref = self.make("Drawing", by=by, name="Boxes", code=code, **more)
        if approve:
            self.hub.move_record(M(self.hub, by), ref, "review")
            boss = M(self.hub, "amara")
            self.hub.move_record(boss, ref, "in-force", signature={"meaning": drawings.APPROVED, "seen": self.hub.record_digest(boss, ref)})
        return ref

    def page(self, who: str, ref: str) -> "Page":
        status, headers, body = App(self.hub, dev=True).handle("GET", f"/records/{ref}", {"cookie": f"nova_as={M(self.hub, who)['id']}"}, b"")
        assert status == 200
        return Page(headers, body.decode())


class Page:
    def __init__(self, headers, html):
        self.policy = headers.get("Content-Security-Policy", "")
        self.html = html[html.index('<section class="picture"'):html.index("</section>", html.index('<section class="picture"'))]
        self.panes = dict(re.findall(r'<div data-pane="(\w+)">(.*?)(?=<div data-pane=|<p class="muted small">)', self.html, re.S))
        given = re.search(r'<script type="application/json">(.*?)</script>', self.html, re.S)
        self.given = json.loads(given[1]) if given else None

    def names(self) -> list[str]:
        return re.findall(r'<a href="/records/Job/[^"]+">([^<]+)</a>', self.panes["data"])


@pytest.fixture
def plans(hub):
    return Plans(hub)


def refused(plans, **more) -> str:
    with pytest.raises(Invalid) as exc:
        plans.plan(**more)
    return " | ".join(exc.value.problems)


@pytest.mark.parametrize("more, why", [
    ({"data": [{"query": "type = Job"}]}, "Plan: the request: say its columns, or its totals"),
    ({"data": [{**JOBS, "columns": "record, weight"}]}, "weight"),
    ({"data": [{**JOBS, "query": "type = Nothing"}]}, "Nothing"),
    ({"data": [{**JOBS, "place": "SIT-99"}]}, "the place it is about is not there, or is not one you may open"),
    ({"data": [JOBS, {**JOBS, "columns": "weight"}]}, "Plan: data2: "),
    ({"data": [{**JOBS, "columns": "record"}], "chart": "bars"}, "a chart needs a number"),
    ({"chart": "lines"}, "say what its totals are by")], ids=["no-columns", "no-field", "no-type", "no-place", "the-second", "no-number", "no-steps"])
def test_a_picture_that_could_not_be_drawn_is_not_kept(plans, more, why):
    assert why in refused(plans, **more)


def test_a_place_its_writer_may_not_open_is_said_as_one_that_is_not_there(plans):
    said = refused(plans, data=[{**JOBS, "place": plans.shut}])
    assert said == refused(plans, data=[{**JOBS, "place": "Site/none"}]) and "Shut" not in said


def test_a_drawing_says_which_column_the_data_lacks_when_the_picture_is_kept_and_when_it_is_shown(plans):
    ref = plans.drawing(needs=[{"column": "size", "kind": "number"}])
    assert "the drawing needs a column called 'size'" in refused(plans, drawing=at(ref), data=[{**JOBS, "columns": "record"}])
    plan = plans.plan(drawing=at(ref))
    assert plans.page("sam", plan).given
    plans.hub.move_record(M(plans.hub, "liam"), ref, "draft")
    plans.hub.update_record(M(plans.hub, "liam"), ref, {"needs": [{"column": "weight", "kind": "number"}]})
    plans.hub.move_record(M(plans.hub, "liam"), ref, "review")
    boss = M(plans.hub, "amara")
    dialog = App(plans.hub, dev=True).handle("GET", f"/records/{ref}/move?to=in-force", {"cookie": f"nova_as={boss['id']}"}, b"")[2].decode()
    assert "Load</a> <b>would not be drawn</b>: the drawing needs a column called &#x27;weight&#x27;" in dialog   # said before it is signed
    plans.hub.move_record(boss, ref, "in-force", signature={"meaning": drawings.APPROVED, "seen": plans.hub.record_digest(boss, ref)})
    page = plans.page("sam", plan)   # the drawing now asks for more than the picture gives
    assert page.given is None and "It cannot be drawn: the drawing needs a column called &#x27;weight&#x27;." in page.panes["picture"] and page.names()


def test_code_nobody_approved_is_on_its_writers_page_alone(plans):
    ref = plans.drawing(approve=False)
    plan = plans.plan(drawing=at(ref))
    writer, other = plans.page("liam", plan), plans.page("sam", plan)
    assert writer.given["code"] == CODE and "This is your draft" in writer.html
    assert other.given is None and "rowOf" not in other.html and "is not approved yet" in other.panes["picture"]
    assert other.names() == writer.names() == ["Door", "Gutter", "Roof", "Sign", "Tiles"]   # they have the table
    assert ['data-show="picture"' in p.html for p in (writer, other)] == [True, False] and 'data-show="data"' in other.html   # it opens on what there is to see
    assert "is not approved yet" in other.panes["data"] and "not approved" not in writer.panes["data"]
    done = plans.plan(drawing=at(plans.drawing()))
    assert plans.page("sam", done).given["code"] == CODE and "approved, in force" in plans.page("sam", done).panes["code"]


def test_a_writer_is_shown_the_way_to_ask_for_their_codes_approval_until_they_have_asked(plans):
    ref = plans.drawing(approve=False)
    plan = plans.plan(drawing=at(ref))
    way = f'<a href="{App(plans.hub, dev=True).record_href(ref)}">Send the code for review</a>'
    assert way in plans.page("liam", plan).html and way not in plans.page("sam", plan).html
    plans.hub.move_record(M(plans.hub, "liam"), ref, "review")
    waiting = plans.page("liam", plan).html
    assert "Send the code for review" not in waiting and "It is waiting for that." in waiting


def test_each_person_is_given_what_they_may_read(plans):
    plan = plans.plan(by="amara", data=[{**JOBS, "place": "everywhere"}], drawing=at(plans.drawing()))
    boss, other = plans.page("amara", plan), plans.page("liam", plan)
    assert {"Safe", "Lock"} <= set(boss.names()) and len(boss.given["rows"]) == 8
    assert not {"Safe", "Lock"} & set(other.names()) and len(other.given["rows"]) == 6
    assert "Safe" not in json.dumps(other.given) and all("Some records may not be shown." in p.html for p in (boss, other))


def test_a_picture_that_reads_a_field_closed_to_the_reader_is_not_drawn_for_them_and_they_may_still_name_it(plans):
    plan = plans.plan(by="amara", data=[{"query": "type = Job AND cost > 5", "columns": "record"}], drawing=at(plans.drawing()))
    assert plans.page("amara", plan).names()
    page = plans.page("jo", plan)
    assert page.given is None and not page.names() and "It cannot be drawn for you" in page.panes["picture"]
    jo = M(plans.hub, "jo")
    plans.hub.update_record(jo, plan, {"title": "Dear jobs"})
    with pytest.raises(Invalid) as exc:
        plans.hub.update_record(jo, plan, {"data": [{"query": "type = Job AND cost > 9", "columns": "record"}]})
    assert any("cost" in p for p in exc.value.problems)


def test_a_drawing_is_given_each_requests_rows_by_name_and_the_page_opens_any(plans):
    late = {"name": "late", "query": "type = Job AND due < 2026-02-01", "columns": "record"}
    page = plans.page("liam", plans.plan(data=[{"name": "all", **JOBS}, late], drawing=at(plans.drawing())))
    assert page.given["parts"] == [["all", 5], ["late", 1]] and len(page.given["rows"]) == 6
    assert re.findall(r'data-row="(\d+)"', page.html) == list("012345") and page.names()[5] == "Roof"


def test_novas_own_chart_needs_no_code_and_no_approval(plans):
    plan = plans.plan(chart="bars", data=[{"query": "type = Job", "by": "status", "totals": "sum(points) as size"}])
    page = plans.page("sam", plan)
    assert page.given is None and "bar-row" in page.panes["picture"] and "In hand" in page.panes["picture"] and "there is no code" in page.panes["code"]


def test_the_page_says_when_a_model_wrote_the_code(plans):
    liam = M(plans.hub, "liam")
    with acting.acting_for(plans.hub, liam, "a-chat") as held:
        ref = f"Drawing/{plans.hub.create_record(held, 'Drawing', {'name': 'Boxes', 'code': CODE})['id']}"
    said = "A model wrote the code that draws it."
    assert said in plans.page("liam", plans.plan(drawing=at(ref))).html and said not in plans.page("liam", plans.plan(drawing=at(plans.drawing()))).html


def test_only_a_page_that_draws_has_the_frames_policy_and_one_shown_again_draws_nothing(plans):
    plan = plans.plan(drawing=at(plans.drawing()))
    app, cookie = App(plans.hub, dev=True), {"cookie": f"nova_as={M(plans.hub, 'liam')['id']}", "sec-fetch-site": "same-origin"}
    assert "frame-src 'self'" in plans.page("liam", plan).policy
    status, headers, body = app.handle("POST", f"/records/{plan}/unlink", cookie, b"rel=none&to=Job/none")   # refused: the record's page again
    again = Page(headers, body.decode())
    assert status in (403, 422) and again.given is None and again.names() and "viewport.js" not in body.decode()
    assert "viewport.js" not in app.handle("GET", f"/records/{plans.open}", cookie, b"")[2].decode()


def test_a_script_in_the_data_or_the_code_ends_nothing_on_the_page(plans):
    plans.job("</script><b>x", plans.open)
    page = plans.page("liam", plans.plan(drawing=at(plans.drawing(CODE + "\n// </script><i>"))))
    assert page.given["code"].endswith("</script><i>") and any(r["record"].startswith("</script>") for r in page.given["rows"])
    assert "<b>x" not in page.html and "<i>" not in page.html
