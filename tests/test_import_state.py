"""Records brought in from a file in the state they are in (``importer``, ``brought_in``): deals that are already quoted, won or
lost. The yard is invented."""
import copy

import pytest

from conftest import M
from nova import importer
from nova.hub import Denied, Invalid
from test_check_together import in_force
from test_views_of_workflow_states import DEAL, shop  # noqa: F401 - shop is a fixture

PEOPLE = {"Lead": "lead", "Quoted": "quoted", "Negotiating": "negotiating", "Won": "won", "Lost": "lost"}
OPEN = ("lead", "quoted", "negotiating")


def sales() -> dict:
    """Lead, quoted, negotiating, won: one step at a time; lost from any of the open ones."""
    ways = [("lead", "quoted"), ("quoted", "negotiating"), ("negotiating", "won"), *((s, "lost") for s in OPEN)]
    return {"id": "sales-flow", "title": "Sell", "record": "Deal", "summary": "A deal, followed to its end.", "start": {"to": "lead"},
            "state": [{"id": i, "label": label, **({"terminal": True} if i not in OPEN else {"work": [
                {"id": f"follow-{i}", "title": "Follow it up", "kind": "task", "default_to": ["mover"], "gates": [{"gate": "a-person"}]}]})}
                for label, i in PEOPLE.items()],
            "edge": [{"id": f"{a}-{b}", "from": a, "to": b, "label": f"To {b}"} for a, b in ways]}


@pytest.fixture
def yard(shop):  # noqa: F811
    hub, spaces = shop
    in_force(hub, ("type", {**DEAL, "unique": [["title"]]}), ("workflow", sales()))
    return hub, spaces["Yard"]


def changed(hub, change) -> None:
    doc = sales()
    change(doc, {e["id"]: e for e in doc["edge"]}, {s["id"]: s for s in doc["state"]})
    try:
        in_force(hub, ("workflow", doc))
    except Invalid as exc:
        raise AssertionError(exc.problems)


def bring(yard, rows: list[tuple], who: str = "rana", columns=None, **mapping) -> dict:
    """Each row: (title, state as the file says it, value)."""
    hub, where = yard
    spec = {"type": "Deal", "match": "title", "on_match": "skip", "set": {"owned_by": where},
            "columns": {"title": "Name", "customer": "Name", "status": columns or "Stage", "value": "Value"}, **mapping}
    text = "Name,Stage,Value\n" + "".join(f"{t},{s},{v}\n" for t, s, v in rows)
    try:
        return importer.run(hub, M(hub, who), spec, text.encode(), name="deals.csv", dry_run=spec.pop("dry_run", False))
    except Invalid as exc:
        raise AssertionError(exc.problems or str(exc))


def deals(hub) -> dict:
    return {r["title"]: r for r in hub.records.search("Deal", limit=None)}


def open_work(hub, rec) -> list[str]:
    ref = f"Deal/{rec['id']}"
    runs = hub.db.runs.find({"record": ref, "status": "running"})
    return [i["step_id"] for r in runs for i in hub.db.items.find({"run_id": r["id"], "status": {"$in": ["open", "claimed"]}})]


TWELVE = [(f"{name} {i}", label, 100 + i) for i, (label, name) in enumerate(
    [("Lead", "Roy"), ("Lead", "Gagnon"), ("Quoted", "Tremblay"), ("quoted", "Martin"), ("QUOTED", "Lee"), ("Negotiating", "Wilson"),
     ("Negotiating", "Cote"), ("Won", "Smith"), ("won", "Brown"), ("Lost", "Taylor"), ("Lost", "Bouchard"), ("", "Campbell")])]


def test_twelve_deals_in_five_states_come_in_where_they_are(yard):
    hub, _ = yard
    got = bring(yard, TWELVE)
    assert got["problems"] == [] and len(got["created"]) == 12
    want = {t: (PEOPLE[s.capitalize()] if s else "lead") for t, s, _ in TWELVE}
    there = deals(hub)
    assert {t: r["status"] for t, r in there.items()} == want
    for title, state in want.items():   # an open state has its work, a finished one none
        assert open_work(hub, there[title]) == ([f"follow-{state}"] if state in OPEN else []), title
    version = hub.db.record_versions.find_one({"type": "Deal", "id": there["Smith 7"]["id"], "version": 1})
    assert version["comment"] == "Brought in as Won from deals.csv" and version["actor"] == "rana"


def test_a_second_import_makes_nothing_twice(yard):
    hub, _ = yard
    bring(yard, TWELVE)
    again = bring(yard, TWELVE)
    assert again["problems"] == [] and again["created"] == [] and len(again["skipped"]) == 12 and len(deals(hub)) == 12


def test_a_word_of_the_file_stands_for_a_state(yard):
    hub, _ = yard
    got = bring(yard, [("Roy", "Closed WON", 5)], columns={"column": "Stage", "words": {"closed won": "Won"}})
    assert got["problems"] == [] and deals(hub)["Roy"]["status"] == "won"


def test_a_word_that_is_no_state_is_that_row_s_problem_with_the_states_there_are(yard):
    hub, _ = yard
    got = bring(yard, [("Roy", "Won", 5), ("Lee", "Pending", 5)])
    assert got["problems"] == ["row 3: status: 'Pending' is no state of a deal here; the states are Lead, Quoted, Negotiating, "
                               "Won, Lost"]
    assert deals(hub) == {} and not got["written"]


def test_a_check_says_what_the_import_would(yard):
    hub, _ = yard
    got = bring(yard, TWELVE, dry_run=True)
    assert got["problems"] == [] and len(got["created"]) == 12 and deals(hub) == {}


def signed(d, edge: str, says: str) -> None:
    """``edge`` signed, and the only way out of its state: a signature is no choice between ways."""
    way = next(e for e in d["edge"] if e["id"] == edge)
    d["edge"] = [e for e in d["edge"] if e["from"] != way["from"] or e is way]
    way["sign"] = says


def refused(yard, state: str, *words: str, who: str = "rana") -> None:
    hub, _ = yard
    got = bring(yard, [("Roy", state, 5)], who)
    assert got["problems"] and all(w in got["problems"][0] for w in words), got["problems"]
    assert deals(hub) == {} and hub.db.runs.count({"workflow_id": "sales-flow"}) == 0


def test_a_signed_way_is_not_come_by_through_a_file(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: signed(d, "negotiating-won", "I approve this deal"))
    refused(yard, "Won", "can't be brought in as won", "is signed 'I approve this deal'")
    assert bring(yard, [("Lee", "Negotiating", 5)])["problems"] == []


def test_nor_one_past_a_signed_way_earlier_on(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: signed(d, "lead-quoted", "I approve this quote"))
    refused(yard, "Won", "is signed 'I approve this quote'")


def test_another_way_that_asks_nothing_is_taken(yard):
    hub, _ = yard

    def two(d, e, s):
        signed(d, "negotiating-won", "I approve this deal")
        d["edge"].append({"id": "quoted-won", "from": "quoted", "to": "won", "label": "Accepted as quoted"})
    changed(hub, two)
    assert bring(yard, [("Roy", "Won", 5)])["problems"] == []


def test_a_way_that_asks_why_is_refused(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: [e[f"{a}-lost"].update(comment=True) for a in OPEN])
    refused(yard, "Lost", "asks why")


def test_a_gate_on_a_way_is_asked(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: e["quoted-negotiating"].update(gates=[{"gate": "field-value", "field": "value", "is": "filled"}]))
    got = bring(yard, [("Roy", "Won", "")])
    assert "Value has to be filled in" in got["problems"][0]
    assert bring(yard, [("Lee", "Won", 5)])["problems"] == []


def test_a_gate_that_wants_another_person_keeps_it_out(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: e["negotiating-won"].update(gates=[{"gate": "not-earlier", "work": ["follow-lead"]}]))
    refused(yard, "Won", "takes another person")


def test_a_way_s_condition_is_asked(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: e["negotiating-won"].update(when="record.value > 100"))
    refused(yard, "Won", "is not open for it")
    assert bring(yard, [("Lee", "Won", 500)])["problems"] == []


def test_a_decision_on_the_way_is_not_made_by_a_file(yard):
    hub, _ = yard

    def decide(d, e, s):
        s["quoted"]["work"] = [{"id": "agree", "title": "Agree the price", "kind": "gate", "meaning": "I agree the price"}]
    changed(hub, decide)
    refused(yard, "Won", "'Agree the price'", "a decision that is signed")
    assert bring(yard, [("Lee", "Quoted", 5)])["problems"] == []   # it waits there, to be decided


def test_an_answer_asked_on_the_way_is_not_given_by_a_file(yard):
    hub, _ = yard

    def ask(d, e, s):
        s["quoted"]["work"][0]["fields"] = [{"name": "note", "type": "text", "required": True}]
    changed(hub, ask)
    refused(yard, "Won", "asks for an answer")


def test_the_groups_of_a_way_are_asked(yard, monkeypatch):
    hub, _ = yard
    monkeypatch.setattr(hub, "exit_groups", lambda wid, edge: ["document-controller"] if edge == "negotiating-won" else [])
    refused(yard, "Won", "'To won' is for the")


def test_who_may_not_create_or_move_is_refused(yard):
    hub, _ = yard
    with pytest.raises(Denied):
        bring(yard, [("Roy", "Won", 5)], "noor")
    assert deals(hub) == {}


def test_a_way_that_is_not_the_importer_s_to_take_stops_the_whole_file(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: e["negotiating-won"].update(gates=[{"gate": "in-group", "groups": ["document-controller"]}]))
    got = bring(yard, [("Lee", "Lead", 5), ("Roy", "Won", 6)], "sam")
    assert not got["written"] and deals(hub) == {}   # all or none: the row that was in order is not brought in either
    assert len(got["problems"]) == 1 and got["problems"][0].startswith("row 3: a deal can't be brought in as won: ")
    assert bring(yard, [("Roy", "Won", 6)])["problems"] == []   # a controller takes that way


def test_nothing_on_the_way_runs_and_the_file_s_values_stay(yard):
    hub, _ = yard
    changed(hub, lambda d, e, s: e["lead-quoted"].update(do=[{"id": "mark", "action": "record.update", "params": {
        "ref": "{{run.record}}", "set": {"value": 999}}}]))
    assert bring(yard, [("Roy", "Negotiating", 5), ("Lee", "Won", 6)])["problems"] == []
    there = deals(hub)
    assert (there["Roy"]["value"], there["Lee"]["value"]) == (5, 6)
    assert open_work(hub, there["Roy"]) == ["follow-negotiating"]


def test_the_template_offers_the_state(yard):
    hub, _ = yard
    assert 'status = "Status"' in importer.template(hub.record_type("Deal"), hub)
