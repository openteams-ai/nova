"""What a record type may say that no shipped type does, read without a hub: the refusals a definition gets in words
(``schema.parse``, ``fields.check_spec``), the sentences a lifecycle's lock and a member field give, and the functions
that read a type as it is (``owner_chain_types``, ``exact``, ``row_words``). The ones that need the hub's types in force
are in the second half."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from conftest import M
from nova import expr, fields, schema
from nova.hub import Invalid
from nova.schema import DefinitionError

HEAD = 'id = "Part"\nscheme = "workshop-service"\n'
NAME = '[[field]]\nname = "name"\n'


def problems(src: str) -> list[str]:
    with pytest.raises(DefinitionError) as e:
        schema.parse(src)
    return e.value.problems


# ------------------------------------------------------------------------------------------------ a field's words
def test_a_field_spec_says_its_labels_are_a_choice_s_words_each_a_text():
    one = {"name": "kind", "type": "choice", "choices": ["a", "b"]}
    assert fields.check_spec({**one, "labels": {"a": "Ay", "b": "Bee"}}) == []
    for bad in ({"a": 3}, {"a": "Ay", "b": None}, ["Ay"], "Ay"):
        got = fields.check_spec({**one, "labels": bad})
        assert got == ["field 'kind': labels are a choice's words, e.g. { soon = \"This week\" }"], (bad, got)


def test_a_field_s_empty_words_are_a_few_words_and_a_default_is_one_of_three_kinds():
    got = problems(HEAD + '[[field]]\nname = "x"\nempty = ""\n')
    assert got == ['field x: empty is a few words for what leaving it empty means (at most 60), e.g. "As its level sets"']
    assert problems(HEAD + '[[field]]\nname = "x"\nempty = "' + "w" * 61 + '"\n') == got
    schema.parse(HEAD + '[[field]]\nname = "x"\nempty = "' + "w" * 60 + '"\n')
    flag = HEAD + '[[field]]\nname = "{n}"\ntype = "{t}"\ndefault = {d}\n'
    for t, d in (("boolean", "true"), ("boolean", "false"), ("date", '"today"'), ("member", '"me"')):
        schema.parse(flag.format(n="x", t=t, d=d))
    for t, d in (("boolean", '"yes"'), ("boolean", "1"), ("string", "true"), ("date", '"tomorrow"')):
        (said,) = problems(flag.format(n="x", t=t, d=d))
        assert said.startswith("field x: default is for a date field (today) or a member field ")
        assert said.endswith("or a choice field (one of its choices): what a new record's form starts with")


# ------------------------------------------------------------------------------------------- what a page adds
def test_the_kinds_a_page_offers_to_add_are_a_list_of_types_under_a_condition_over_the_record():
    fields_ = NAME + '[[field]]\nname = "status"\ntype = "choice"\nchoices = ["open", "done"]\n'
    rt = schema.parse(HEAD + 'adds = ["Page", "Procedure"]\nadds_when = "record.status != \'done\'"\n' + fields_)
    assert rt.doc["adds"] == ["Page", "Procedure"] and rt.doc["adds_when"] == "record.status != 'done'"
    for bad in ('adds = "Page"\n', 'adds = ["Page", ""]\n', "adds = [3]\n"):
        assert problems(HEAD + bad + fields_) == [
            'adds: a list of record type ids, as in "adds": ["Page", "Procedure"]: the kinds its page offers to add under '
            'a record first, in this order']
    said = ("adds_when: a condition over the record, as in adds_when = \"record.status != 'done'\": its page offers to "
            "add under it only while it holds")
    for bad in ('""', '" "', "3", '"status != \'done\'"', '"me.status == 1"', '"record.status =="'):
        assert problems(HEAD + f"adds_when = {bad}\n" + fields_) == [said], bad
    schema.parse(HEAD + 'adds_when = "record.status != \'done\' and record.name != today"\n' + fields_)  # today too


def test_two_modules_each_put_kinds_of_their_own_first_unless_the_type_says_which_come_first():
    also, said = {"shop": {"adds": ["Job", "Quote"]}, "yard": {"adds": ["Quote", "Fault"]}}, []
    assert schema._with_also({"id": "Berth", "also": also}, said) == {"id": "Berth", "adds": ["Job", "Quote", "Fault"]} and said == []
    assert schema._with_also({"id": "Berth", "adds": ["Note"], "also": also}, said)["adds"] == ["Note"]
    assert len(said) == 2 and all("adds is the type's own" in x for x in said), said


# ------------------------------------------------------------------------------------------------ how it reads
def test_a_condition_that_cannot_be_read_says_where_it_stopped():
    with pytest.raises(expr.ExprError, match=r"cannot read the condition near '@ 3 and more'"):
        expr.tokenize("record.a @ 3 and more")
    with pytest.raises(expr.ExprError, match=r"cannot read the condition near '#'"):
        expr.Parser("record.a == #")
    assert [t for _, t in expr.tokenize("record.a == 3")] == ["record.a", "==", "3"]


def test_a_module_s_also_that_is_not_a_table_of_tables_is_refused_and_the_type_is_kept_as_it_is():
    problems_found: list[str] = []
    doc = {"id": "Part", "label": "Part"}
    assert schema._with_also({**doc, "also": "active"}, problems_found) == doc
    assert schema._with_also({**doc, "also": {"shop": "active"}}, problems_found) == doc
    assert problems_found == ["also: a module's additions to the type's own keys: [also] active = ..., "
                              "[also.lifecycle] ..."] * 2
    assert schema._with_also(dict(doc), problems_found) == doc and len(problems_found) == 2


def test_the_owners_of_a_type_are_walked_up_the_chain_once_each_and_anywhere_is_no_type_to_walk():
    types = {"Task": SimpleNamespace(owner={"target": ["Epic", "Task"]}),
             "Epic": SimpleNamespace(owner={"target": ["Project", "*", "Epic"]}),
             "Project": SimpleNamespace(owner=None)}
    start = SimpleNamespace(owner={"target": ["Task", "Project"]})
    assert schema.owner_chain_types(start, types.get) == ["Task", "Project", "Epic"]
    assert schema.owner_chain_types(SimpleNamespace(owner=None), types.get) == []


def test_a_type_under_another_may_say_the_owner_field_again_to_narrow_it_without_changing_the_parent_s():
    parent = ('id = "A"\nabstract = true\nscheme = "x"\nowner = ["P", "Q"]\n[[field]]\nname = "t"\n')
    child = 'id = "B"\nextends = "A"\nowner = "Q"\n[[field]]\nname = "owned_by"\nlabel = "Belongs to"\n'
    got = schema.parse_all({"A": parent, "B": child})["B"]
    assert got.owner["target"] == ["Q"] and got.field("owned_by")["target"] == ["Q"]


# --------------------------------------------------------------------------------------------- sentences it says
LOCKED = HEAD + NAME + '''[[field]]
name = "status"
type = "choice"
choices = ["draft", "approved", "retired"]
[lifecycle]
field = "status"
initial = "draft"
locked = ["approved"]
final = ["retired"]
[[lifecycle.transition]]
from = ["draft"]
to = "approved"
label = "Approve"
[[lifecycle.transition]]
from = ["approved"]
to = "retired"
label = "Retire"
'''


def test_a_locked_record_that_only_moves_on_says_it_is_not_reopened_and_names_the_moves():
    rt = schema.parse(LOCKED)
    assert schema.reopened_words(rt, "approved") == "It is not reopened: it only moves on (Retire)."
    both = schema.parse(LOCKED.replace('[[lifecycle.transition]]\nfrom = ["approved"]\nto = "retired"\nlabel = "Retire"\n',
                                       '[[lifecycle.transition]]\nfrom = ["approved"]\nto = "retired"\nlabel = "Retire"\n'
                                       '[[lifecycle.transition]]\nfrom = ["approved"]\nto = "retired"\nlabel = "Withdraw"\n'))
    assert schema.reopened_words(both, "approved") == "It is not reopened: it only moves on (Retire or Withdraw)."
    assert schema.reopened_words(rt, "retired") == "It is kept as it is."
    back = LOCKED.replace('from = ["approved"]\nto = "retired"', 'from = ["approved"]\nto = "draft"')
    assert schema.reopened_words(schema.parse(back), "approved") == "Retire to change it."
    named = schema.parse(back.replace('label = "Retire"', 'label = "Change it"'))
    assert schema.reopened_words(named, "approved") == "Select Change it first."


def test_a_member_field_is_said_to_the_member_it_names_as_they_would_say_it_of_themselves():
    f = lambda label, **kw: {"name": label.lower().replace(" ", "_"), "label": label, "type": "member", **kw}  # noqa: E731
    assert schema.member_fact(f("Reported by")) == "you reported it"
    assert schema.member_fact(f("Written by")) == "you wrote it"
    assert schema.member_fact(f("Lead auditor")) == "you are its lead auditor"
    assert schema.member_fact(f("Attendees", list=True)) == "you are one of its attendees"
    assert schema.member_whoever(f("Lead auditor")) == "whoever is its lead auditor"


def test_a_decimal_more_than_a_bound_says_the_bound_as_the_field_writes_it():
    rt = schema.parse(HEAD + '[[field]]\nname = "price"\ntype = "decimal"\nscale = 2\nabove = 0\n'
                      '[[field]]\nname = "count"\ntype = "number"\nabove = 1\n')
    assert schema.validate(rt, {"price": Decimal("0.01")}) == []
    assert schema.validate(rt, {"price": Decimal("0.00")}) == ["Part: Price must be more than 0"]
    assert schema.validate(rt, {"price": Decimal("-3.00")}) == ["Part: Price must be more than 0"]
    assert schema.validate(rt, {"count": 1}) == ["Part: Count must be more than 1"]


def test_a_value_left_empty_is_not_made_exact_and_a_number_is_rounded_half_up_to_its_places():
    rt = schema.parse(HEAD + '[[field]]\nname = "price"\ntype = "decimal"\nscale = 2\n'
                      '[[field]]\nname = "prices"\ntype = "decimal"\nscale = 2\nlist = true\n')
    got = schema.exact(rt, {"price": "12.345", "prices": ["1,234.5", "", None, True, "x"]})
    assert got["price"] == Decimal("12.35")
    assert got["prices"] == [Decimal("1234.50"), "", None, True, "x"]
    for empty in ("", None, False):
        assert schema.exact(rt, {"price": empty})["price"] == empty


def test_what_a_graph_column_s_row_says_beside_the_record_it_points_at_is_read_as_words():
    rt = schema.parse(HEAD + '''[[field]]
name = "bom"
type = "table"
[[field.column]]
name = "part"
type = "reference"
target = ["Part"]
rel = "made-of"
graph = { down = "Bill of materials", up = "Used in" }
[[field.column]]
name = "quantity"
type = "decimal"
scale = 3
[[field.column]]
name = "price"
type = "decimal"
scale = 2
[[field.column]]
name = "count"
type = "number"
[[field.column]]
name = "note"
''')
    (cell,) = rt.graphs
    holder = {"bom": [{"part": "Part/b", "quantity": Decimal("2.500"), "price": Decimal("4.10"), "count": 3.0,
                       "note": "R1, R2"},
                      {"part": "Part/b", "quantity": Decimal("1.250"), "count": 2.5},
                      {"part": "Part/c", "quantity": Decimal("9.000")}]}
    assert schema.row_words(rt, cell, holder, "Part/b") == [  # a decimal keeps the places its column chose; a whole float drops its .0
        "Quantity 2.500", "Price 4.10", "Count 3", "Note R1, R2", "Quantity 1.250", "Count 2.5"]
    assert schema.row_words(rt, cell, holder, "Part/c") == ["Quantity 9.000"]
    assert schema.row_words(rt, {**cell, "table": "nothing"}, holder, "Part/b") == []


# ----------------------------------------------------------------------------------- with the hub's types in force
def _type(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _refused(hub, src):
    with pytest.raises(Invalid) as e:
        hub.propose("type", M(hub, "rana"), src)
    return e.value.problems


TICKET = '''id = "Ticket"
key = "TKT"
scheme = "workshop-service"
[[field]]
name = "title"
[[field]]
name = "lead"
label = "Lead auditor"
type = "member"
[[field]]
name = "kind"
type = "choice"
choices = ["a", "b"]
list = true
labels = { a = "Ay", b = "Bee" }
[[field]]
name = "secret"
scheme = "workshop-billing"
fact = true
[[field]]
name = "pinned"
fact = true
'''


def test_a_member_named_by_a_not_by_is_told_what_they_are_to_the_record_in_the_words_of_its_field(hub):
    _type(hub, TICKET, "Ticket")
    amara = M(hub, "amara")
    ref = f"Ticket/{hub.create_record(amara, 'Ticket', {'title': 't', 'lead': 'amara'})['id']}"
    assert hub.not_by_refusal(["record.lead"], amara, ref, you=True) == \
        "you are its lead auditor: whoever is its lead auditor does not also do this"
    assert hub.not_by_refusal(["record.lead"], amara, ref) == "whoever is its lead auditor does not also do this"
    assert hub.not_by_refusal(["record.lead"], M(hub, "liam"), ref, you=True) is None


def test_a_record_s_short_title_and_facts_are_made_without_the_fields_its_reader_may_not_see_and_say_a_list_by_its_words(
        hub, monkeypatch):
    monkeypatch.setattr(hub.pack, "facts", lambda *a, **k: None)  # the organization's own code answers for none
    _type(hub, TICKET.replace('key = "TKT"\n', 'key = "TKT"\nshort_title = "{title}: {kind} {secret}"\n'), "Ticket")
    rec = {"resourceType": "Ticket", "id": "t1", "title": "Pump", "kind": ["a", "b"], "secret": "gold", "pinned": "p"}
    assert hub.short_title(rec) == "Pump: Ay, Bee"  # the billing field is left out of the words
    assert hub.facts(rec) == {"Secret": None, "Pinned": "p"}
    assert hub.labelled(None) == "" and hub.labelled({}) == ""


# ------------------------------------------------------------------------------------- the parts a type covers
def test_a_type_a_packet_covers_stays_part_of_it_when_it_is_changed_and_is_refused_when_it_is_not(hub):
    from test_rules import ENTRY, _packet
    _packet(hub)  # Packet covers Entry, which is part of it
    amara = M(hub, "amara")
    _type(hub, ENTRY.replace('[[field]]\nname = "amount"', '[[field]]\nname = "note"\n[[field]]\nname = "amount"'), "Entry")
    assert hub.record_type("Entry").field("note") is not None  # changed, and still part of the packet
    loose = ENTRY.replace('part_of = "packet"\n', "").replace("required = true\n", "")
    assert _refused(hub, loose) == ['part_of: Packet covers it ("covers": ["Entry"]): it stays part of a packet']
    assert hub.record_type("Entry").part_of["target"] == ["Packet"] and amara
