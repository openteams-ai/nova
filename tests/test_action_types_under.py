"""An action on a type works on the types under it, and is checked for each of them by its own lines: as it and a workflow that uses it are
approved, and as it writes (#595)."""
import json

import pytest
from conftest import M, set_access

from nova import specifications
from nova.hub import Invalid
from nova.workflows import DefinitionError
from dmstree import in_force, link, ref
from test_action_asks import CLOCK
from test_by_space import DESK, NOVA, space
from test_field_flows import BIG, TEXT
from test_field_lines import all_of, approved, lines
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

SAID = {"view": DESK}
WIDE = [*DESK, "workshop-billing"]


@pytest.fixture
def open_hub(places):  # noqa: F811
    """Quotes with a price, and a kind of quote. No specification keeps either closer than the other."""
    h = places[0]
    in_force(h, TEXT)
    in_force(h, BIG)
    return h


def narrow(h, **own) -> str:
    """A space whose specification says what Standard says, but of quotes what ``own`` does."""
    rest = [{k: v for k, v in x.items() if k != "lists"} for x in specifications.says(h, lines.STANDARD)["lines"]]
    rest = [{**x, "types": [t for t in x["types"] if t not in ("Quote", "BigQuote")]} for x in rest]
    said = [{"types": [t], **all_of(line["may"]), "comment": "view", "limit": [], **({"fields": line["fields"]} if "fields" in line else {})}
            for t, line in own.items()]
    r, = approved.put(h, [(lines.TYPE, "annex", {"name": "Annex", "lines": [*(x for x in rest if x["types"]), *said]})])
    with h._definitions_change():
        pass
    return space(h, "The annex", r)


def closer_price(h) -> str:
    """Only the desk reads the price of a big quote."""
    return narrow(h, Quote={"may": WIDE, "fields": {"BigQuote": {"price": SAID}}})


def closer_kind(h) -> str:
    """Only the desk reads a big quote at all."""
    return narrow(h, Quote={"may": WIDE}, BigQuote={"may": DESK})


def code(body: str) -> str:
    return f"def run(input{', nova' if 'nova.' in body else ''}):\n    {body}\n"


def says_price(record="Quote"):
    return json.dumps({"id": "say-price", "title": "Say the price", "record": record, "summary": "Says it.", "reads": ["price"],
                       "params": [{"name": "by", "type": "member", "required": True}], "writes": {"comment": True},
                       "code": code("return {'comment': input['record']['fields']['price']}")})


WHERE = "'owned_by': input['record']['fields']['owned_by']"


def copies_title(record="Quote"):
    """Makes a quote where the one it works on is kept, with its title."""
    return json.dumps({"id": "copy-title", "title": "Copy the title", "record": record, "summary": "Copies it.", "reads": ["title", "owned_by"],
                       "writes": {"create": ["Quote"]}, "params": [],
                       "code": code(f"return {{'create': [{{'type': 'Quote', 'data': {{'title': input['record']['fields']['title'], {WHERE}}}}}]}}")})


def copies_words(record="Quote"):
    """Given the words by the step that runs it: of its record it reads only where it is kept."""
    return json.dumps({"id": "copy-words", "title": "Copy words", "record": record, "summary": "Copies them.", "reads": [],
                       "params": [{"name": "words", "type": "string"}, {"name": "into", "type": "string"}],
                       "writes": {"create": ["Quote"]},
                       "code": code("return {'create': [{'type': 'Quote', 'data': {'title': input['params']['words'], "
                                    "'owned_by': {'reference': input['params']['into']}}}]}")})


def says_other(record="Quote"):
    """Says the title of another record on its own."""
    return json.dumps({"id": "say-other", "title": "Say another", "record": record, "summary": "Says it.", "reads": [],
                       "asks": {"BigQuote": ["title"]}, "writes": {"comment": True},
                       "params": [{"name": "by", "type": "member", "required": True}],
                       "code": code("return {'comment': nova.records.find('BigQuote')[0]['fields']['title']}")})


def flow(action: str, params: dict, record="Quote", wid="go"):
    return json.dumps({
        "id": wid, "title": "Go", "record": record, "trigger": {},
        "start": {"to": "doing", "do": [{"id": "do", "title": "Do", "action": f"own.{action}", "params": params, "on_fail": "failed"}]},
        "state": [{"id": "doing", "label": "Doing", "work": [{"id": "read", "title": "Read", "kind": "task",
                                                             "fields": [{"name": "found", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}],
        "edge": [{"id": "ok", "from": "doing", "to": "done", "label": "Go on"}]})


WORDS = {"words": "{{record.title}}", "into": "{{record.owned_by.reference}}"}


def act(h, source) -> None:
    out = h.propose_action(M(h, "jo"), source, "x")
    h.approve_action(M(h, "rana"), out["action_id"], out["version"])


def put_flow(h, source) -> str:
    out = h.propose_workflow(M(h, "jo"), source, "x")
    h.approve_workflow(M(h, "amara"), out["workflow_id"], out["version"])
    set_access(h, out["workflow_id"], start=M(h, "jo")["roles"])
    return out["workflow_id"]


def quote(h, at: str, type_="BigQuote") -> str:
    return ref(h.create_record(NOVA, type_, {"title": "Zephyr", "price": "Walnut", "owned_by": link(at)}))


def run(h, wid: str, at: str) -> dict:
    made = h.engine.start(CLOCK, wid, record=at, via_automation=True)
    h.engine.run_jobs()
    return h.engine.run(made["id"])["steps"]["do"]


def said_on(h, at: str) -> list[str]:
    return [c["body"] for c in h.db.live_comments.find({"ref": at})]


def titled(h, title: str) -> int:
    return sum(1 for t in ("Quote", "BigQuote") for r in h.records.search(t, limit=None) if r.get("title") == title)


def problems(call) -> str:
    with pytest.raises((Invalid, DefinitionError)) as e:
        call()
    return "\n".join(e.value.problems)


# ------------------------------------------------------------------------------------------- as it and its workflow are approved
def test_a_field_kept_closer_on_a_type_under_it_refuses_the_action(open_hub):
    h = open_hub
    assert h.check_action(says_price())
    closer_price(h)
    assert "on big quotes, it reads price (scheme Price of big quotes) and would comment" in problems(lambda: h.check_action(says_price()))


def test_a_type_under_it_with_a_line_of_its_own_refuses_the_action(open_hub):
    h = open_hub
    assert h.check_action(copies_title())
    closer_kind(h)
    said = problems(lambda: h.check_action(copies_title()))
    assert "on big quotes, what it is given of a big quote would go into a quote, which more people may read" in said
    assert "big quote would go into a quote" in problems(lambda: h.check_action(copies_title("BigQuote")))
    assert h.check_action(says_price())   # what stays on the record it was read of goes nowhere


def test_what_it_asks_for_is_compared_by_its_own_type_too(open_hub):
    h = open_hub
    assert h.check_action(says_other())
    closer_kind(h)
    assert "what it is given of a big quote would go into a quote" in problems(lambda: h.check_action(says_other()))


def test_a_workflow_that_uses_it_is_refused_by_the_name_of_the_type(open_hub):
    h = open_hub
    act(h, copies_title())
    good = flow("copy-title", {})
    assert h.check_workflow(good)
    closer_kind(h)
    assert "on big quotes, what it is given of a big quote" in problems(lambda: h.check_workflow(good))
    assert "what it is given of a big quote" in problems(lambda: h.check_workflow(flow("copy-title", {}, "BigQuote")))


def test_a_workflow_that_gives_the_words_as_a_parameter_is_refused(open_hub):
    h = open_hub
    act(h, copies_words())
    good = flow("copy-words", WORDS)
    assert h.check_workflow(good)
    closer_kind(h)
    assert "on big quotes, it is given words from {{record.title}} and would put it into a quote" in problems(lambda: h.check_workflow(good))


# ------------------------------------------------------------------------------- approved first, narrowed after: asked at the write
def test_a_field_narrowed_after_stops_the_comment_on_the_kind_and_not_on_the_type(open_hub):
    h = open_hub
    act(h, says_price())
    wid = put_flow(h, flow("say-price", {"by": M(h, "jo")["id"]}))
    annex = closer_price(h)
    big, small = quote(h, annex), quote(h, annex, "Quote")
    st = run(h, wid, big)
    assert st["state"] == "failed" and said_on(h, big) == [], st
    assert "not everybody who may read a big quote may read all that the action was given of a big quote" in st["error"]
    assert run(h, wid, small)["state"] == "done" and said_on(h, small) == ["Walnut"]


@pytest.mark.parametrize("on", ["Quote", "BigQuote"])
def test_a_line_narrowed_after_stops_the_record_it_would_make(open_hub, on):
    h = open_hub
    act(h, copies_title(on))
    wid = put_flow(h, flow("copy-title", {}, on))
    big = quote(h, closer_kind(h))
    st = run(h, wid, big)
    assert st["state"] == "failed" and titled(h, "Zephyr") == 1, st
    assert "not everybody who may read a quote may read all that the action was given of a big quote: nothing was written" in st["error"]


def test_the_words_a_step_gives_it_are_asked_at_the_write_too(open_hub):
    h = open_hub
    act(h, copies_words())
    wid = put_flow(h, flow("copy-words", WORDS))
    annex = closer_kind(h)
    big, small = quote(h, annex), quote(h, annex, "Quote")
    st = run(h, wid, big)
    assert st["state"] == "failed" and titled(h, "Zephyr") == 2, st
    assert run(h, wid, small)["state"] == "done" and titled(h, "Zephyr") == 3


def test_a_record_it_asks_for_is_asked_at_the_write_too(open_hub):
    h = open_hub
    act(h, says_other())
    flowed = json.loads(flow("say-other", {"by": M(h, "jo")["id"]}))
    flowed["start"]["do"][0]["reads"] = ["BigQuote"]
    wid = put_flow(h, json.dumps(flowed))
    annex = closer_kind(h)
    big, small = quote(h, annex), quote(h, annex, "Quote")
    st = run(h, wid, small)
    assert st["state"] == "failed" and said_on(h, small) == [], (st, big)
    assert "not everybody who may read a quote may read all that the action was given of a big quote" in st["error"]
