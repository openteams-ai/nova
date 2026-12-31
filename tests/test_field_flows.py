"""A field whose readers a permission specification limits is checked in a workflow, an action and a block as a field with a scheme of its
own is (#782), whoever approves the limit is told what takes it elsewhere, and what a step answers is read by those who read the fields it
was given."""
import dataclasses
import json
from types import SimpleNamespace

import pytest
from conftest import M, set_access
from dmstree import in_force, link, ref

from nova import field_lines, schema, visibility
from nova.hub import Invalid
from nova.web.server import App
from nova.workflows import DefinitionError
from test_by_space import NOVA, DESK, space, two  # noqa: F401 - two is a fixture
from test_field_lines import narrowed
from test_kept_in_a_place import QUOTE, places  # noqa: F401 - places is a fixture

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

PRICE = "field:Quote.price"
TEXT = {**QUOTE, "field": [*QUOTE["field"], {"name": "price", "label": "Price", "type": "string"},
                           {"name": "cost", "label": "Cost", "type": "string", "scheme": "workshop-service"}]}
BIG = {"id": "BigQuote", "extends": "Quote", "key": "BGQ", "label": "Big quote", "plural": "Big quotes"}
SAID = {"view": DESK}
LIMIT = [{"types": ["Quote"], "view": DESK, "fields": {"Quote": {"price": SAID}}}]


def action(record="Quote"):
    return json.dumps({"id": "say-price", "title": "Say the price", "record": record, "summary": "Says it.", "reads": ["price"],
                       "params": [{"name": "by", "type": "member", "required": True}], "writes": {"comment": True},
                       "code": "def run(input):\n    return {'comment': input['record']['price']}\n"})


def block():
    return json.dumps({"id": "price-line", "title": "Price line", "runtime": "python",
                       "code": "class Record(Protocol):\n    price: str | None\n\ndef run(record: Record, input):\n    return {}\n",
                       "output": [{"name": "message", "type": "string"}]})


def by_block(record="Quote"):
    return json.dumps({"id": f"line-{record.lower()}", "title": f"Line {record}", "record": record,
                       "start": {"label": "Go", "do": [{"id": "say", "block": "price-line"}]}})


def asking(record="Quote", context=("record:workshop-billing",), **work):
    step = {"id": "say", "title": "Say", "kind": "task", "context": list(context), **({} if "block" in work else {"fields": [{"name": "note", "type": "string"}]}), **work}
    return json.dumps({
        "id": "ask", "title": "Ask", "record": record, "trigger": {}, "start": {"to": "asking"},
        "state": [{"id": "asking", "label": "Asking", "work": [step]}, {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "ok", "from": "asking", "to": "done", "label": "Go on"}]})


@pytest.fixture
def open_hub(two):  # noqa: F811
    """``(hub, the yard)``: quotes with a price that no specification limits, and a kind of quote."""
    h, yard, _ = two
    in_force(h, TEXT)
    in_force(h, BIG)
    return h, yard


def limit(h):
    return space(h, "The annex", narrowed(h, "Annex", {"price": SAID}))


def problems(call):
    with pytest.raises((Invalid, DefinitionError)) as e:
        call()
    return "\n".join(e.value.problems)


def put_action(h, record="Quote"):
    out = h.propose_action(M(h, "jo"), action(record), "x")
    h.approve_action(M(h, "rana"), out["action_id"], out["version"])


def put_block(h):
    out = h.propose_block(M(h, "jo"), block(), "x")
    h.approve_block(M(h, "amara"), out["block_id"], out["version"])


def put_flow(h, source):
    out = h.propose_workflow(M(h, "jo"), source, "x")
    h.approve_workflow(M(h, "amara"), out["workflow_id"], out["version"])
    return out["workflow_id"]


@pytest.mark.parametrize("record", ["Quote", "BigQuote"])
def test_an_action_that_takes_it_elsewhere_is_refused(open_hub, record):
    h = open_hub[0]
    assert h.check_action(action(record))
    limit(h)
    label = field_lines.label(h, f"field:{record}.price")
    assert f"(scheme {label}) and would comment" in problems(lambda: h.check_action(action(record)))


@pytest.mark.parametrize("record", ["Quote", "BigQuote"])
def test_a_block_that_takes_it_is_refused_when_published_and_when_it_runs(open_hub, record):
    h = open_hub[0]
    put_block(h)
    b, rt = h.block("price-line")[0], h.record_type(record)
    assert h.block_carries(b, rt) == []
    limit(h)
    label = field_lines.label(h, f"field:{record}.price")
    assert f"keeps 'price' in scheme {label}" in problems(lambda: h.propose_workflow(M(h, "jo"), by_block(record), "x"))
    rec = h.records.create(record, {"title": "Zephyr", "price": "Walnut"})
    with pytest.raises(ValueError, match="keeps 'price' in scheme"):
        h.engine._block_record({"record": f"{record}/{rec['id']}"}, b)


@pytest.mark.parametrize("record", ["Quote", "BigQuote"])
def test_a_step_whose_words_read_it_says_so_in_its_context(open_hub, record):
    h = open_hub[0]
    h_block = {"id": "price-line", "title": "Price line", "runtime": "prompt", "prompt": "Say it again: {{record.price}}",
               "record": [{"name": "price", "type": "string"}], "output": [{"name": "message", "type": "string"}]}
    out = h.propose_block(M(h, "jo"), json.dumps(h_block), "x")
    h.approve_block(M(h, "amara"), out["block_id"], out["version"])
    source = asking(record, block="price-line")
    assert h.check_workflow(source)
    limit(h)
    cls = f"field:{record}.price"
    assert f"add 'record:{cls}' to the step's context" in problems(lambda: h.check_workflow(source))
    every = [f"record:field:{t}.price" for t in h.of_base(record)]   # a workflow about a type runs on every kind of it
    assert h.check_workflow(asking(record, context=("record:workshop-billing", *every), block="price-line"))
    assert f"there is no scheme 'field:{record}.prize'" in problems(
        lambda: h.check_workflow(asking(record, context=("record:workshop-billing", f"record:field:{record}.prize"))))


def test_a_workflow_that_gives_it_to_an_action_that_writes_elsewhere_is_refused(open_hub):
    h = open_hub[0]
    src = json.dumps({**json.loads(action()), "id": "say-words", "reads": [],
                      "params": [{"name": "words", "type": "string"}, {"name": "by", "type": "member"}]})
    out = h.propose_action(M(h, "jo"), src, "x")
    h.approve_action(M(h, "rana"), out["action_id"], out["version"])
    flow = json.loads(asking())
    flow["edge"][0]["do"] = [{"id": "tell", "action": "own.say-words", "params": {"words": "{{record.price}}"}}]
    assert h.check_workflow(json.dumps(flow))
    limit(h)
    assert "is given words from {{record.price}}" in problems(lambda: h.check_workflow(json.dumps(flow)))


def test_a_limit_on_who_changes_it_refuses_no_copy(open_hub):
    h = open_hub[0]
    space(h, "The annex", narrowed(h, "Annex", {"price": {"change": DESK}}))
    assert h.check_action(action()) and field_lines.guards(h, h.record_type("Quote"), h.record_type("Quote").field("price")) == {
        h.record_type("Quote").scheme}


def test_whoever_approves_the_limit_is_told_what_in_force_takes_it_elsewhere(open_hub):
    h = open_hub[0]
    put_action(h)
    put_block(h)
    put_flow(h, by_block("BigQuote"))
    told = field_lines.copies(h, [], LIMIT)
    assert told == [("Price of quotes", ["the action Say the price", "the workflow Line BigQuote", "the block Price line"])]
    assert field_lines.copies(h, LIMIT, LIMIT) == []
    said = "".join(App(h, dev=True)._compared([], LIMIT))
    assert "Price of quotes is copied where other people read it" in said and "the action Say the price" in said


def steps(h, source):
    wf = h.check_workflow(source)
    return visibility.step_classes(wf, wf.step("say"), visibility.input_classes(h, wf))


COST = "workshop-service"   # the scheme of the type's own ``cost``


def test_what_a_step_answers_is_read_by_those_who_read_the_fields_it_was_given(open_hub):
    h = open_hub[0]
    assert COST in steps(h, asking()) and PRICE not in steps(h, asking())   # by its context
    assert not {COST, PRICE} & steps(h, asking(context=()))
    limit(h)
    assert {COST, PRICE} <= steps(h, asking())
    started = asking(context=(), fields=[{"name": "words", "type": "string", "default": "{{record.price}}"}])
    assert PRICE in steps(h, started) and COST not in steps(h, started)   # by what an answer starts with
    shown = json.loads(asking(context=()))
    shown["edge"][0]["screen"] = "figures"
    wf = h.check_workflow(asking(context=()))
    wf = dataclasses.replace(wf, shape={**wf.shape, "edges": shown["edge"]})
    assert {COST, PRICE} <= visibility.step_classes(wf, wf.step("say"), visibility.input_classes(h, wf))   # by a screen's fields
    then = json.loads(asking())
    then["state"].insert(1, {"id": "more", "label": "More", "work": [
        {"id": "again", "title": "Again", "kind": "task", "context": ["say"], "fields": [{"name": "more", "type": "string"}]}]})
    then["edge"] = [{"id": "ok", "from": "asking", "to": "more", "label": "Go on"}, {"id": "end", "from": "more", "to": "done", "label": "End"}]
    wf = h.check_workflow(json.dumps(then))
    again = visibility.step_classes(wf, wf.step("again"), visibility.input_classes(h, wf))
    assert PRICE in again and COST not in again   # by an earlier step: the field a specification limits


def test_an_answer_is_withheld_where_the_field_is_closed(open_hub):
    h, yard = open_hub
    annex = limit(h)
    a = ref(h.create_record(M(h, "sam"), "Quote", {"title": "Zephyr in the yard", "owned_by": link(yard)}))
    b = ref(h.create_record(NOVA, "Quote", {"title": "Zephyr in the annex", "owned_by": link(annex)}))
    wf = h.check_workflow(asking())
    for at, seen in ((a, True), (b, False)):
        placed = dataclasses.replace(wf, under=h.reach(None).follows(at))
        assert (PRICE not in visibility.Viewer(h, M(h, "sam")).step_visible(placed, "say")[1]) is seen
        assert PRICE not in visibility.Viewer(h, M(h, "sam")).step_visible(placed, "say", unanswered=True)[1]   # work still to do


def test_a_field_inside_a_limited_one_is_limited_the_same_way():
    rt = SimpleNamespace(fields=[{"name": "about", "path": "about"}, {"name": "sum", "path": "about.sum"}])
    assert schema._check_field_classes(rt, {"about": "g"}) == ["field sum: it is inside about, which is limited: give it the same limit"]
    assert schema._check_field_classes(rt, {"about": "g", "sum": "g"}) == []
    assert schema._check_field_classes(rt, {"sum": "g"}) == []


def passing(aid: str, **says) -> str:
    return json.dumps({"id": aid, "title": aid.title(), "record": "Quote", "summary": "Passes words on.", **says})


FETCH = passing("fetch-price", reads=["price"], output=[{"name": "words", "type": "string"}],
                code="def run(input):\n    return {'output': {'words': input['record']['fields']['price']}}\n")
PASS_ON = passing("pass-on", writes={"comment": True}, params=[{"name": "by", "type": "member", "required": True}, {"name": "words", "type": "string"}],
                  code="def run(input):\n    return {'comment': input['params']['words']}\n")


def passed_on(h, yard, meanwhile=None):
    """A run of two steps on a quote in the yard, the second quoting what the first read. ``meanwhile``: called once the steps are approved."""
    for source in (FETCH, PASS_ON):
        out = h.propose_action(M(h, "jo"), source, "x")
        h.approve_action(M(h, "rana"), out["action_id"], out["version"])
    put_flow(h, json.dumps({"id": "pass-price", "title": "Pass the price", "record": "Quote", "start": {"label": "Go", "do": [
        {"id": "fetch", "title": "Fetch", "action": "own.fetch-price"},
        {"id": "say", "title": "Say", "action": "own.pass-on", "params": {"by": "{{run.started_by}}", "words": "{{fetch.words}}"}}]}}))
    set_access(h, "pass-price", start=["everyone"])
    if meanwhile:
        meanwhile()
    at = ref(h.create_record(NOVA, "Quote", {"title": "Zephyr", "price": "seven pounds", "owned_by": link(yard)}))
    run = h.engine.start(M(h, "sam"), "pass-price", record=at)
    h.engine.tick()
    run = h.engine.run(run["id"])
    assert run["steps"]["fetch"]["state"] == "done", run["steps"]["fetch"]
    return run, at, [c for c in h.db.events.find({"action": "comment.added", "subject": at})]


def test_what_a_step_read_is_kept_for_the_steps_that_quote_it(open_hub):
    h, yard = open_hub
    run, at, said = passed_on(h, yard)
    assert "price" in run["ctx"]["run"]["read_by"]["fetch"][at]
    assert run["steps"]["say"]["state"] == "done" and len(said) == 1, run["steps"]["say"]


@pytest.mark.parametrize("gone", [False, True], ids=["read by the desk", "not there"])
def test_what_a_step_quotes_counts_as_read_by_it(open_hub, monkeypatch, gone):
    """The first step is said to have read another record too, as it would have where who reads that was narrowed since."""
    h, yard = open_hub
    other = []

    def narrower():
        annex = limit(h)
        other.append("Quote/gone" if gone else ref(h.create_record(NOVA, "Quote", {"title": "Aside", "price": "nine", "owned_by": link(annex)})))
    given = h.engine._own_given

    def read_more(run, step, *args):
        if step.id == "say":
            run["ctx"]["run"]["read_by"]["fetch"][other[0]] = ["price"]
        return given(run, step, *args)
    monkeypatch.setattr(h.engine, "_own_given", read_more)
    run, _, said = passed_on(h, yard, narrower)
    assert run["steps"]["say"]["state"] == "failed" and not said, run["steps"]["say"]
