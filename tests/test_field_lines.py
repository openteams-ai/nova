"""A permission specification says, for a field of a type, which groups read it and which change it (#782, ``nova/field_lines.py``). It only
narrows, and holds in the spaces that follow it: here the price of a quote is open in the yard, which follows Standard, and in the shed it is
read and changed by the front desk alone (all invented)."""
import pytest

from conftest import M
from dmstree import in_force, link, ref
from nova import approved, field_lines, visibility
from nova import permission_lines as lines
from nova import specifications
from test_by_space import NOVA, DESK, all_of, space, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import QUOTE, places  # noqa: F401 - places is a fixture

PRICED = {**QUOTE, "field": [*QUOTE["field"], {"name": "price", "label": "Price", "type": "number"}]}
BILLING = "workshop-billing"   # Sam's and Rana's
SAID = {"view": DESK, "change": DESK}


def narrowed(h, name: str, fields: dict, groups=(*DESK, BILLING)) -> str:
    """A specification in force that says what Standard says, but for quotes: ``groups`` do everything with them, and ``fields`` is said
    of theirs."""
    rest = [{k: v for k, v in x.items() if k != "lists"} for x in specifications.says(h, lines.STANDARD)["lines"]]
    rest = [{**x, "types": [t for t in x["types"] if t != "Quote"]} for x in rest]
    own = {"types": ["Quote"], **all_of(list(groups)), "comment": "view", "limit": [], "fields": {"Quote": fields}}
    r, = approved.put(h, [(lines.TYPE, name.lower(), {"name": name, "lines": [*(x for x in rest if x["types"]), own]})])
    with h._definitions_change():   # (as an approval of one ends)
        pass
    return r


@pytest.fixture
def priced(two):  # noqa: F811
    """``(hub, a quote in the yard, one in the annex)``, each with a price."""
    h, yard, _ = two
    in_force(h, PRICED)
    annex = space(h, "The annex", narrowed(h, "Annex", {"price": SAID}))
    a = ref(h.create_record(M(h, "sam"), "Quote", {"title": "Zephyr in the yard", "owned_by": link(yard), "price": 4111}))
    b = ref(h.create_record(NOVA, "Quote", {"title": "Zephyr in the annex", "owned_by": link(annex), "price": 7222}))
    return h, a, b


WHO = [("sam", "a", True, True), ("sam", "b", False, False), ("jo", "a", False, False), ("jo", "b", True, True),
       ("rana", "a", True, False), ("rana", "b", False, False), ("billing-agent", "b", False, False)]


@pytest.mark.parametrize("who, where, reads, changes", WHO)
def test_who_reads_and_changes_a_field_goes_by_the_record(priced, who, where, reads, changes):
    h, a, b = priced
    at, me, rt = {"a": a, "b": b}[where], M(h, who), h.record_type("Quote")
    price = rt.field("price")
    assert field_lines.open_to(h, me, rt, "price", where=at) == (reads or (who == "jo" and where == "a") or (who != "jo" and where == "a"))
    assert (visibility.may_field(h, me, rt, price, where=at) and h.may_read(me, "Quote") and bool(h.may(me, "view", at))) == reads
    assert (visibility.may_field(h, me, rt, price, write=True, where=at) and bool(h.may(me, "edit", at))) == changes
    assert visibility.may_field(h, me, rt, rt.field("title"), where=at)   # a field nothing is said of is as the record


def test_the_limit_holds_where_the_definitions_are_read_anew(priced):
    h, _, b = priced
    h._defs_reset()   # as where another process takes the change up
    assert not visibility.may_field(h, M(h, "sam"), h.record_type("Quote"), h.record_type("Quote").field("price"), where=b)


def test_the_limit_holds_where_the_row_that_says_there_are_limits_is_gone(priced):
    h, _, b = priced
    h.db.data_classes.delete({"_id": lines.SCHEME})
    h._defs_reset()
    assert not visibility.may_field(h, M(h, "sam"), h.record_type("Quote"), h.record_type("Quote").field("price"), where=b)


def test_a_group_on_neither_list_reads_no_field(priced):
    h, _, b = priced
    jo = M(h, "jo")
    assert visibility.may_field(h, jo, h.record_type("Quote"), h.record_type("Quote").field("price"), where=b)
    assert not visibility.may_field(h, M(h, "sam"), h.record_type("Quote"), h.record_type("Quote").field("price"), where=b)


def test_with_no_record_a_field_closed_in_any_space_of_theirs_is_closed(priced):
    h, _, _ = priced
    rt = h.record_type("Quote")
    price = rt.field("price")
    sam, jo = M(h, "sam"), M(h, "jo")
    assert not visibility.may_field(h, sam, rt, price) and visibility.may_field(h, sam, rt, price, where=field_lines.SOMEWHERE)
    assert visibility.may_field(h, jo, rt, price)   # the shed and the annex are all they read quotes in, and both show it to them
    assert not h.allowed(sam, "view", ("scheme", field_lines.class_of("Quote", "price")))


def test_what_is_said_of_a_field_is_checked(priced):
    h = priced[0]
    line = lambda **f: [{"types": ["Quote"], "view": DESK, "fields": f}]   # noqa: E731
    for said, word in ((line(Quote={"prize": SAID}), "no field"), (line(Quote={"owned_by": SAID}), "which record"),
                       (line(Quote={"price": {"view": ["nobody-such"]}}), "no group"), (line(Quote={"price": {"see": DESK}}), "nothing a line says"),
                       (line(Document={"title": SAID}), "not on the line")):
        assert any(word in p for p in field_lines.problems(h, said)), (said, word)
    assert not field_lines.problems(h, line(Quote={"price": SAID}))
    wrong = {"id": "x", "lines": line(Quote={"prize": SAID})}
    assert any("no field" in p for p in lines.problems(h, wrong))   # the specification's own check asks it


def test_what_is_said_of_a_type_goes_with_it_to_another_line():
    was = [{"types": ["Quote", "Job"], "view": ["a"], "fields": {"Quote": {"price": SAID}}}]
    out = lines.with_line(was, None, {"types": ["Quote"], "view": ["b"]})
    assert out == [{"types": ["Job"], "view": ["a"]}, {"types": ["Quote"], "view": ["b"], "fields": {"Quote": {"price": SAID}}}]
    assert lines.with_line(out, 1, {"types": ["Quote"], "view": ["c"]})[1]["fields"] == {"Quote": {"price": SAID}}
