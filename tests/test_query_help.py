"""Help with writing a query (``nova/query_help.py``): what may come next at each place, only what the reader may read, the
place it goes, and a query as a form's rows and back."""
import pytest

from conftest import M
from nova import query, query_help as help_
from test_listing import _in_force, chores, firms  # noqa: F401 - fixtures


def put(hub, who, src, at=None) -> list[str]:
    """What is offered at the end of ``src`` (or at ``at``), as it would be written."""
    return [i.put.strip() for i in help_.suggest(hub, M(hub, who), src, len(src) if at is None else at).items]


def taken(hub, who, src, pick, at=None) -> str:
    """The query once ``pick`` is taken from what is offered."""
    got = help_.suggest(hub, M(hub, who), src, len(src) if at is None else at)
    item = next(i for i in got.items if i.put.strip() == pick)
    return src[:got.start] + item.put + src[got.end:]


def test_a_field_an_operator_and_a_value_are_offered_where_each_goes(chores):
    h = chores
    assert put(h, "amara", "")[:2] == ["type", "key"] and put(h, "amara", "ty") == ["type"]
    assert put(h, "amara", "type ") == ["=", "in ("] and "Chore" in put(h, "amara", "type = ") and put(h, "amara", "type = cho") == ["Chore"]
    fields = put(h, "amara", "type = Chore AND ")
    assert {"title", "status", "priority", "assignee", "due"} <= set(fields) and "type" not in fields
    assert put(h, "amara", "type = Chore AND du") == ["due"] and "due" in put(h, "amara", "du AND type = Chore", 2)
    assert put(h, "amara", "type = Chore AND due ")[:3] == [">=", "<=", "="] and "<" not in put(h, "amara", "type = Chore AND status ")
    assert put(h, "amara", "type = Chore AND status = ") == ["open", "review", "done"]
    assert put(h, "amara", "type = Chore AND status in (open, ") == ["open", "review", "done"]
    assert put(h, "amara", "type = Chore AND status in (open ") == [",", ")"]
    assert put(h, "amara", "type = Chore AND flag = ") == ["true", "false"]
    assert put(h, "amara", "type = Chore AND due >= ")[:2] == ["today", "today - 7d"] and put(h, "amara", "updated > startOfM") == ["startOfMonth()"]
    assert put(h, "amara", "type = Chore AND assignee = ")[0] == "me"
    sam = M(h, "sam")["name"]
    assert put(h, "amara", f"type = Chore AND assignee = {sam.split()[0]}") == [f'"{sam}"']
    assert put(h, "amara", f'type = Chore AND assignee = "{sam[:4]}') == [f'"{sam}"']          # a quote still open
    assert put(h, "amara", "type = Chore AND status = open ") == ["AND", "OR", "ORDER BY"]
    assert put(h, "amara", "type = Chore ORDER ") == ["BY"] and put(h, "amara", "type = Chore ORDER BY due ") == ["DESC", "ASC"]
    assert "due" in put(h, "amara", "type = Chore ORDER BY ") and "labels" not in put(h, "amara", "type = Chore ORDER BY ")
    assert put(h, "amara", "type = Chore AND memo is ") == ["empty", "not empty"] and put(h, "amara", "type = Chore AND memo not ") == ["in ("]
    assert put(h, "amara", "in ") == ["folder"]
    for src in ("state_ch", "type = Chore AND state_ch", "crea", "type = Chore ORDER BY state_ch"):    # not in the language yet
        assert not [x for x in put(h, "amara", src) if x in query.NOT_YET]
    for src in ("type = Chore AND title = x y ", "$ ", "type = Chore ) = ", 'text ~ "abc', "3 = ", "type = Chore AND memo = "):
        assert put(h, "amara", src) in ([], ["AND", "OR", "ORDER BY"]), src


def test_what_is_taken_goes_in_its_place_and_the_query_goes_on(chores):
    h = chores
    assert taken(h, "amara", "ty", "type") == "type " and taken(h, "amara", "type =", "Chore") == "type = Chore "
    assert taken(h, "amara", "type = Chore AND sta = open", "status", 20) == "type = Chore AND status = open"
    assert taken(h, "amara", "type = Chore AND pri", "priority", 18) == "type = Chore AND priority "   # the cursor inside the word
    assert taken(h, "amara", "type = Chore AND status in (op)", "open", 30) == "type = Chore AND status in (open)"
    assert taken(h, "amara", "type = Chore AND status in (open ", ")") == "type = Chore AND status in (open ) "
    assert taken(h, "amara", 'type = Chore AND assignee = "Sa', f'"{M(h, "sam")["name"]}"') == f'type = Chore AND assignee = "{M(h, "sam")["name"]}" '
    # taking one after another writes a query that can be run
    src = ""
    for pick in ("type", "=", "Chore", "AND", "status", "in (", "open", ):
        src = taken(h, "amara", src, pick)
    src += ") "
    for pick in ("ORDER BY", "due", "DESC"):
        src = taken(h, "amara", src, pick)
    assert src == "type = Chore AND status in (open) ORDER BY due DESC "
    assert [r["title"] for r in query.run(h, M(h, "amara"), src).rows] == ["D", "A", "F"]


def test_what_a_reader_may_not_read_is_never_offered_nor_hinted_at(chores):
    """Jo reads chores and not their cost, nor any dossier."""
    h = chores
    h.create_record(M(h, "amara"), "Dossier", {"title": "Sealed case"})
    assert put(h, "amara", "type = Dos") == ["Dossier"] and put(h, "amara", "type = Chore AND cos") == ["cost"]
    for src in ("type = Dos", "type = Chore AND cos", "type = Chore ORDER BY cos", "type = Chore AND cost ", "type = Chore AND cost > ",
                "type = Chore AND cost is "):
        invented = src.replace("Dos", "Dox").replace("cos", "cox")
        assert put(h, "jo", src) == put(h, "jo", invented), src
    assert "cost" not in put(h, "jo", "type = Chore AND ") and "Dossier" not in put(h, "jo", "type = ")
    # a type that is not theirs names no type: the same is offered as after one nothing is called
    assert put(h, "jo", "type = Dossier AND ") == put(h, "jo", "type = Dossiex AND ") and "title" in put(h, "amara", "type = Dossier AND ")
    key = h.key_of(f'Dossier/{h.search_records(M(h, "amara"), "Dossier")[0]["id"]}')
    assert put(h, "amara", f"key = {key}") == [key] and put(h, "jo", f"key = {key}") == []
    assert put(h, "amara", "under seal") == [] and put(h, "jo", "under seal") == []


def test_a_reference_offers_the_records_the_reader_may_read_by_key(firms):
    h = firms
    keys = {code: h.key_of(ref) for code, ref in h.ids.items()}
    assert put(h, "amara", "type = Audit AND client = webs") == [keys["WEB"]]
    assert set(put(h, "amara", "type = Audit AND client = ")) == set(keys.values())
    assert set(put(h, "amara", "type = Audit AND client.")) >= {"client.name", "client.code"}
    assert put(h, "amara", "type = Audit AND client.na") == ["client.name"] and put(h, "amara", "type = Audit AND client.name ")[0] == "="
    src = taken(h, "amara", "type = Audit AND client = webs", keys["WEB"])
    assert [r["title"] for r in query.run(h, M(h, "amara"), src).rows] == ["Web audit"]
    reads = {who for who in ("amara", "jo", "liam", "noor") if h.may_read(M(h, who), "Client")}
    for who in ("jo", "liam", "noor"):
        if who not in reads:
            assert put(h, who, "type = Audit AND client = ") == [] == put(h, who, "type = Audit AND client.")


@pytest.mark.parametrize("src", [
    "type = Chore AND status = open", "type = Chore AND (status = open OR points > 3) ORDER BY due DESC, key",
    'type in (Task, "Bug report") AND text ~ "two words" AND due <= today - 7d AND assignee = me',
    'type = Chore AND title = "me" AND title = "5" AND memo not in (a, "b, c", 3) AND memo is not empty', 'under "My folder" AND in folder Papers',
    'state = "In review" OR updated > startOfWeek()', "roles in myGroups()", "title = 'say \"hi\"'", ""])
def test_a_query_is_the_same_as_rows_and_back(src):
    rows = help_.rows_of(src)
    assert help_.compose(rows) == src and help_.rows_of(help_.compose(rows)) == rows


def test_what_a_form_cannot_show_is_said_and_what_it_shows_is_what_a_person_types(chores):
    for src in ("NOT status = open", "status = open AND points = 1 OR points = 2", "points = 1 AND (points = 2 AND (points = 3 OR points = 4))",
                " AND ".join(["points = 1"] * (help_.MAX_ROWS + 1))):
        assert help_.rows_of(src) is None, src
    got = help_.rows_of('(type = Chore AND assignee = "Sam Rivers" AND status in (open, "In review"))')
    assert got.types == ["Chore"] and [(r.field, r.op, r.value) for r in got.rows] == \
        [("assignee", "=", "Sam Rivers"), ("status", "in", "open, In review")]
    rows = help_.Rows(types=["Chore"], words=' say "hi" ', rows=[help_.Row("title", "=", "a) OR (key != 1"), help_.Row("", "=", "x"),
                                                               help_.Row("due", ">=", ""), help_.Row("x y = 1", "=", "z"), help_.Row("memo", "drop", "z")])
    said = help_.compose(rows)
    assert said == 'type = Chore AND text ~ "say hi" AND title = "a) OR (key != 1"'       # a value is only ever a value
    assert query.parse(said).types == [("Chore", 7)]
    with pytest.raises(query.QueryError):
        help_.compose(help_.Rows(rows=[help_.Row("title", "=", "a \"b\" it's")]))
