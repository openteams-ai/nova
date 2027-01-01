"""Advanced search (``nova/query.py``): a query parsed and compiled to the database for one reader. Each operator on a
fixed set of records, syntax errors with their place, what a reader may not read (the same error as a field that is not
there), counts that leave out what they may not read or reach, values that reach the database only as data, and the
built-in names (``me``, ``myGroups()`` and the dates) under a stopped clock."""

import re

import pytest

from conftest import M, limit_field
from nova import owners, query
from nova.query import QueryError
from test_listing import CHORE, DOSSIER, _in_force, _lockbox, _customers, chores, firms, sealed  # noqa: F401 - fixtures
from test_reach_reads import _set_up


def rows(hub, who, src, **kw):
    return query.run(hub, M(hub, who), src, limit=kw.pop("limit", 200), **kw)


def names(hub, who, src, **kw):
    """The titles (or names) of what a query finds, in the order found."""
    return [r.get("title") or r.get("name") for r in rows(hub, who, src, **kw).rows]


def found(hub, src, who="amara"):
    return sorted(names(hub, who, src))


def refused(hub, src, who="amara"):
    with pytest.raises(QueryError) as exc:
        rows(hub, who, src)
    return exc.value.message, exc.value.pos


# ------------------------------------------------------------------------------------------------- each operator
OPERATORS = [
    ("type = Chore AND status = open", ["A", "D", "F"]),
    ("type == Chore AND status == open", ["A", "D", "F"]),  # = and == are the same
    ("type = Chore AND status != open", ["B", "C", "E"]),
    ("type = Chore AND points < 3", ["D"]),
    ("type = Chore AND points <= 3", ["A", "D"]),
    ("type = Chore AND points > 5", ["B"]),
    ("type = Chore AND points >= 5", ["B", "C"]),
    ("type = Chore AND cost >= 99.99", ["B", "C"]),  # a decimal, by value
    ("type = Chore AND status in (open, done)", ["A", "C", "D", "F"]),
    ("type = Chore AND status IN ('Open', \"DONE\")", ["A", "C", "D", "F"]),  # quoted or bare, in any case
    ("type = Chore AND status NOT IN (open, done)", ["B", "E"]),
    ("type = Chore AND NOT status = open", ["B", "C", "E"]),
    ("type = Chore AND (status = open OR status = done)", ["A", "C", "D", "F"]),
    ("type = Chore AND (status = open OR status = done) AND points >= 3", ["A", "C"]),
    ("type = Chore AND status = review AND priority = urgent", ["B"]),
    ("type = Chore AND assignee = sam", ["A", "C"]),
    ("type = Chore AND assignee is empty", ["D", "F"]),
    ("type = Chore AND assignee IS NOT EMPTY", ["A", "B", "C", "E"]),
    ("type = Chore AND labels is empty", ["C", "D", "E", "F"]),  # a list: no items
    ("type = Chore AND labels = blue", ["A", "B"]),  # a list field: holds it
    ("type = Chore AND labels in (red, green)", ["A"]),
    ("type = Chore AND labels != blue", ["C", "D", "E", "F"]),
    ("type = Chore AND flag = true", ["A", "D"]),
    ("type = Chore AND flag = false", ["B"]),
    ("type = Chore AND due >= '2026-02-01'", ["B", "C"]),
    ("type = Chore AND due >= 2026-02-01", ["B", "C"]),  # a date needs no quotes
    ("type = Chore AND (due < '2026-01-31' OR due > '2026-03-01')", ["A", "C"]),
    ("type = Chore AND (due < '2026-01-31' OR due >= '2026-03-15')", ["A", "C"]),
    ("type = Chore AND seen = '2026-02-01'", ["B"]),  # a day, for a time: the whole of it
    ("type = Chore AND seen <= '2026-01-10'", ["A"]),
    ("type = Chore AND seen > '2026-01-10'", ["B"]),
    ("type = Chore AND memo = later", ["E"]),
    ("type = Chore AND memo ~ later", None),  # ~ is for text alone: an error
    ('text ~ "later"', ["E"]),
    ('type = Chore AND text ~ "later" AND status = review', ["E"]),
    ("type = Chore and Status = open", None),  # a field is its name as written: Status is not status
]


@pytest.mark.parametrize("src,expected", OPERATORS)
def test_each_operator_keeps_the_records_it_says(chores, src, expected):
    if expected is None:
        with pytest.raises(QueryError):
            rows(chores, "amara", src)
    else:
        assert found(chores, src) == expected
        assert rows(chores, "amara", src).total == len(expected)  # and the total counts the same records


def test_a_type_under_an_or_is_not_the_types_of_the_query(chores):
    """OR binds loosest, so ``type = Chore AND a OR b`` is two alternatives and only the first has a type."""
    assert refused(chores, "type = Chore AND status = open OR status = done")[0].startswith("`status` is a field of a type")


def test_a_query_with_nothing_but_a_type_lists_that_types_records(chores):
    assert found(chores, "type = Chore") == ["A", "B", "C", "D", "E", "F"]
    assert found(chores, "type = chores") == ["A", "B", "C", "D", "E", "F"]  # by its plural too
    assert found(chores, "TYPE IN (Chore)") == ["A", "B", "C", "D", "E", "F"]


def test_order_by_runs_in_the_database_with_records_lacking_a_value_last_either_way(chores):
    assert names(chores, "amara", "type = Chore ORDER BY due")[:4] == ["A", "D", "B", "C"]
    assert names(chores, "amara", "type = Chore order by due desc")[:4] == ["C", "B", "D", "A"]
    assert sorted(names(chores, "amara", "type = Chore ORDER BY due DESC")[-2:]) == ["E", "F"]
    # a choice sorts in the order its choices are listed; a second key breaks ties, in its own direction
    assert names(chores, "amara", "type = Chore ORDER BY status, points DESC") == ["A", "D", "F", "B", "E", "C"]
    assert names(chores, "amara", "type = Chore AND status = open ORDER BY points ASC, title DESC") == ["D", "A", "F"]


def test_order_by_the_built_in_names(chores):
    first = names(chores, "amara", "type = Chore ORDER BY updated DESC")
    assert first == ["F", "E", "D", "C", "B", "A"]  # newest first
    assert names(chores, "amara", "type = Chore ORDER BY updated") == ["A", "B", "C", "D", "E", "F"]
    keys = [r["meta"]["key"] for r in rows(chores, "amara", "type = Chore ORDER BY key").rows]
    assert names(chores, "amara", f"key = {keys[1]}") == names(chores, "amara", f"key in ('{keys[1].lower()}')") == ["B"]  # no quotes needed
    assert keys == sorted(keys, key=lambda k: (k.rsplit("-", 1)[0], int(k.rsplit("-", 1)[1])))


def test_state_is_the_lifecycle_state_by_its_name_or_its_label(firms):
    assert query.parse("state = x").ast is not None
    # a type with no lifecycle has no state: no state of that name anywhere
    message, pos = refused(firms, "type = Audit AND state = doing")
    assert message == "no state is called 'doing'" and pos == 25


def test_a_page_and_a_total_come_from_the_query_not_the_page(chores):
    first = rows(chores, "amara", "type = Chore ORDER BY title", limit=4)
    second = rows(chores, "amara", "type = Chore ORDER BY title", limit=4, offset=4)
    assert [r["title"] for r in first.rows] == ["A", "B", "C", "D"] and first.total == 6
    assert [r["title"] for r in second.rows] == ["E", "F"] and second.total == 6
    assert rows(chores, "amara", "type = Chore", limit=1000).limit == query.MAX_LIMIT  # a page is at most 200
    assert rows(chores, "amara", "type = Chore", limit=1000).notes == ["A page is at most 200 records."]


# ------------------------------------------------------------------------------------------------- syntax errors
ERRORS = [
    ("status = ", "a value is missing after =", 9),
    ("type = Chore AND status = ", "a value is missing after =", 26),
    ("type = Chore AND points >= ", "a value is missing after >=", 27),
    ("type = Chore AND (status = open", "expected ')' in the query", 31),
    ("type = Chore status = open", "unexpected 'status' in the query", 13),
    ('type = "Chore', "a quote is not closed", 7),
    ("type = Chore AND", "the query ends too early", 16),
    ("type = Chore AND status in (open,", "the list is not closed: a ) is missing", 33),
    ("type = Chore AND status in ", "a list is missing after in", 27),
    ("type = Chore AND status in (open done)", "the values of a list are separated by commas", 33),
    ("type = Chore ORDER BY", "a field is missing after ORDER BY", 21),
    ("type = Chore ORDER BY due,", "a field is missing in ORDER BY", 26),
    ("type = Chore ORDER BY due title", "unexpected 'title' in ORDER BY: fields are separated by commas", 26),
    ("type = Chore AND memo ~ x", '~ searches the words of a record: write text ~ "words"', 22),
    ("text ~ later", 'the words to search for are missing after ~: write text ~ "words"', 7),
    ('type = Chore OR text ~ "x"', "text ~ is used only at the top of the query, joined to the rest by AND", 21),
    ("type = Chore AND status = open?", "cannot read the query near '?'", 30),
    ("type = Chore AND assignee is full", "is is followed by empty or not empty", 29),
    ("type = Chore AND nonesuch = 1", "no field `nonesuch` on Chore", 17),
    ("type = Chore AND status = maybe",
     "Status: 'maybe' is not one of its choices (open, review, done)", 26),
    ("type = Nowhere", "no type 'Nowhere'", 7),
    ("type = Chore AND type = Chore", "give the type once: type in (A, B) for more than one", 24),
    ("status = open", "`status` is a field of a type: start with type = <Type> (without one, only type, key, state, "
                      "updated, due, finished, in_force, assignee, reporter and text can be used)", 0),
    ("type = Chore AND state_changed >= today", "`state_changed`: when a record entered its state is not in the "
                                                "language yet", 17),
    ("type = Chore AND created >= today", "`created`: when a record was first made is not in the language yet", 17),
    ("type = Chore AND due = nowhen", "Due: 'nowhen' is not a date (write it 2026-01-31)", 23),
    ("type = Chore AND sum(points) = 3", "sum() is not part of a query", 17),
]


@pytest.mark.parametrize("src,message,pos", ERRORS)
def test_a_syntax_error_says_what_is_wrong_and_where(chores, src, message, pos):
    assert refused(chores, src) == (message, pos)


def test_a_value_that_does_not_fit_its_field_is_an_error_at_its_place_not_an_empty_list(chores):
    dates = "a date (2026-01-31, today, today - 7d)"
    for src, message, pos in (
            ("updated <= 2026-13-45", "updated: '2026-13-45' is not a date (write it 2026-01-31)", 11),
            ("type = Chore AND due = me", f"`due` is compared with {dates}", 23),
            ("type = Chore AND due <= 7", "Due: '7' is not a date (write it 2026-01-31)", 24),
            ("type = Chore AND points < today - 7d", "`points` is compared with a number", 26),
            ("type = Chore AND flag = 7", "Flag: '7' is not yes or no", 24),
            ("type = Chore AND assignee = today", "`assignee` is compared with a person's name, or me", 28),
            ("type = Chore AND status in (open, today)", "`status` is compared with one of its choices", 34),
            ("state = me", "`state` is compared with the name of a state", 8),
            ("type = Chore AND 3 = points", "a condition starts with the name of a field: state = open", 17),
            ("type = Chore AND today", "a condition is a field, an operator and a value: state = open", 17),
            ("type = Chore AND status", "what `status` is compared with is missing: write status = a value, or status is not empty", 17)):
        assert refused(chores, src) == (message, pos), src
    # what does fit is read as it was: a number written for words, a yes or no field alone, a value worked out
    chores.create_record(M(chores, "amara"), "Chore", {"title": "5", "status": "done"})
    assert found(chores, "type = Chore AND title = 5") == ["5"]
    assert found(chores, "type = Chore AND flag") == ["A", "D"] and found(chores, "type = Chore AND flag = yes") == ["A", "D"]
    assert found(chores, "type = Chore AND points = 2 + 1") == ["A"] and found(chores, "type = Chore AND points > -1 AND points < 3") == ["D"]


def test_a_long_or_deep_query_is_refused_and_a_long_chain_is_not_too_deep_for_the_database(chores):
    assert refused(chores, "(" * 30 + "type = Chore")[0] == "brackets go at most 20 deep"
    assert refused(chores, " OR ".join(["key = x"] * 101))[0] == "a query holds at most 100 conditions"
    assert refused(chores, "x" * 5000) == ("a query is at most 4000 characters", 4000)
    many = " OR ".join(f"points = {i}" for i in range(4, 99))
    assert found(chores, f"type = Chore AND ({many})") == ["B", "C"]


def test_a_choice_is_named_as_it_is_kept_or_as_a_page_says_it(hub):
    _in_force(hub, CHORE.replace('choices = ["low", "medium", "high", "urgent"]',
                                 'choices = ["low", "not-now"]\nlabels = { "not-now" = "Some other day" }'), "Chore")
    hub.create_record(M(hub, "amara"), "Chore", {"title": "A", "priority": "not-now"})
    assert found(hub, "type = Chore AND priority = not-now") == found(hub, 'type = Chore AND priority = "some other day"') == ["A"]


def test_a_query_that_is_not_text_a_reader_can_use_is_an_error_not_a_crash(chores):
    for src in ("(", ")", "= =", "type = Chore AND AND", "~", "ORDER BY", "in folder", "type = Chore AND in folder",
                "type = (Chore", "[", "type = Chore ORDER BY ORDER BY due"):
        with pytest.raises(QueryError):
            rows(chores, "amara", src)


# ------------------------------------------------------------------------------------------------- what a reader may not read
def test_a_field_a_reader_may_not_read_cannot_be_filtered_or_ordered_by_and_is_said_as_one_that_is_not_there(chores):
    """Jo reads visits and not service: the cost is service. The error must not say the field exists."""
    for tail in ("{f} > 1", "{f} is empty", "{f} is not empty", "NOT {f} = 5", "(status = open OR {f} < 2)", "{f} in (1, 2)"):
        hidden = refused(chores, f"type = Chore AND {tail.format(f='cost')}", who="jo")
        missing = refused(chores, f"type = Chore AND {tail.format(f='nonesuch')}", who="jo")
        assert hidden[0] == "no field `cost` on Chore" and missing[0] == "no field `nonesuch` on Chore"
        assert hidden[1] == missing[1]
    hidden = refused(chores, "type = Chore ORDER BY cost DESC", who="jo")
    missing = refused(chores, "type = Chore ORDER BY nonesuch DESC", who="jo")
    assert hidden[0].replace("cost", "nonesuch") == missing[0] and hidden[1] == missing[1]
    assert found(chores, "type = Chore AND cost >= 200", who="noor") == ["B"]  # one who reads it uses it
    assert names(chores, "noor", "type = Chore AND cost > 0 ORDER BY cost DESC") == ["B", "C", "A"]


def test_a_type_a_reader_may_not_read_is_said_as_one_that_is_not_there(chores):
    amara = M(chores, "amara")
    chores.create_record(amara, "Dossier", {"title": "Sealed file"})
    assert found(chores, "type = Dossier") == ["Sealed file"]
    unreadable = refused(chores, "type = Dossier", who="jo")
    assert unreadable == ("no type 'Dossier'", 7) and refused(chores, "type = Nonesuch", who="jo")[0] == "no type 'Nonesuch'"
    assert refused(chores, "type in (Chore, Dossier)", who="jo")[0] == "no type 'Dossier'"


def test_what_a_restriction_withholds_is_not_matched_filtered_or_ordered(chores):
    amara = M(chores, "amara")
    p1, p2 = _customers(chores)
    chores.create_record(amara, "Chore", {"title": "P1", "memo": "hers", "customer": {"reference": p1}})
    chores.create_record(amara, "Chore", {"title": "P2", "memo": "his", "customer": {"reference": p2}})
    _lockbox(chores, p1, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    assert found(chores, "type = Chore AND memo = hers") == ["P1"]
    assert found(chores, "type = Chore AND memo = hers", who="liam") == []
    assert found(chores, "type = Chore AND memo = his", who="liam") == ["P2"]
    assert found(chores, "type = Chore AND memo is not empty", who="liam") == ["E", "P2"]
    assert rows(chores, "liam", "type = Chore AND memo is not empty").total == 2  # the count leaves it out too
    assert names(chores, "liam", "type = Chore AND memo is not empty ORDER BY memo") == ["P2", "E"]
    assert rows(chores, "amara", "type = Chore AND memo is not empty").total == 3


# ------------------------------------------------------------------------------------------------- counts, pages and reach
def test_a_query_over_every_type_pages_and_counts_only_what_the_reader_may_read(chores):
    amara = M(chores, "amara")
    for t in ("Sealed one", "Sealed two"):
        chores.create_record(amara, "Dossier", {"title": t})
    everything = rows(chores, "amara", "ORDER BY updated", limit=500)
    assert "Sealed one" in [r.get("title") for r in everything.rows]
    jo_all = rows(chores, "jo", "ORDER BY updated", limit=500)
    mine = [r.get("title") for r in jo_all.rows]
    assert "Sealed one" not in mine and jo_all.total == len(jo_all.rows) < everything.total
    # a page of what Jo reads is full, whatever sits between: the types are worked out before the page is cut
    seen, offset = [], 0
    while True:
        page = rows(chores, "jo", "ORDER BY updated", limit=3, offset=offset)
        assert page.total == jo_all.total
        seen += [r.get("title") for r in page.rows]
        if len(page.rows) < 3:
            break
        offset += 3
    assert seen == mine
    assert rows(chores, "jo", 'text ~ "sealed"').total == 0  # a words query leaves them out too
    assert rows(chores, "amara", 'text ~ "sealed"').total == 2


def test_a_total_leaves_out_what_is_out_of_the_readers_reach(hub):
    _set_up(hub)  # Acme (amara, jo) has three matters and Bolt (liam) four; each is closed to the other
    for who, titles in (("amara", ["Alpha one", "Alpha three", "Alpha two"]),
                        ("liam", ["Bravo four", "Bravo one", "Bravo three", "Bravo two"])):
        one = rows(hub, who, "type = Matter")
        assert sorted(r["title"] for r in one.rows) == titles and one.total == len(titles)
        whole = rows(hub, who, "", limit=200)
        assert whole.total == len(whole.rows)
        got = [r.get("title") for r in whole.rows if r.get("resourceType") == "Matter"]
        assert sorted(got) == titles  # in the same query over every type
        assert rows(hub, who, 'text ~ "alpha"').total == (3 if who == "amara" else 0)
        assert rows(hub, who, "type = Matter AND hours > 0").total == len(titles)


def test_a_reader_with_no_type_to_read_finds_nothing_and_is_told_nothing(hub):
    with pytest.raises(QueryError):
        rows(hub, "jo", "type = Nonesuch")


# ------------------------------------------------------------------------------------------------- values are data
EVIL = ['$where', '{"$gt": ""}', "'; db.dropDatabase(); //", '{"$where": "1"}', "$ne", '" OR 1=1 --', "}{", "$$ROOT"]


def _keys(n, out=None):
    out = set() if out is None else out
    if isinstance(n, dict):
        for k, v in n.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(n, (list, tuple)):
        for v in n:
            _keys(v, out)
    return out


def _literals(n, out=None):
    out = [] if out is None else out
    if isinstance(n, dict):
        for k, v in n.items():
            if k == "$literal":
                out.append(v)
            _literals(v, out)
    elif isinstance(n, (list, tuple)):
        for v in n:
            _literals(v, out)
    return out


def test_a_value_holding_operators_or_code_reaches_the_database_only_as_a_literal_value(chores):
    amara = M(chores, "amara")
    for i, t in enumerate(EVIL):
        chores.create_record(amara, "Chore", {"title": f"evil{i}", "memo": t})
    amara_member = M(chores, "amara")
    for i, t in enumerate(EVIL):
        quoted = f"'{t}'" if '"' in t else f'"{t}"'
        src = f"type = Chore AND memo = {quoted}"
        got = names(chores, "amara", src)
        assert got == [f"evil{i}"], t  # found as a value, and no other record
        c = query.compile(chores, amara_member, src)
        keys = _keys(c.match)
        assert "$where" not in keys and "$function" not in keys and "$accumulator" not in keys and "$out" not in keys
        assert "$ne" not in keys or t != "$ne"  # an operator only the language itself put there
        assert t in _literals(c.match)  # the text is a literal value in the compiled pipeline
        assert chores.count_records(amara_member, c.kin, match=c.match) == 1
    in_list = "type = Chore AND memo in (" + ", ".join(f"'{t}'" if '"' in t else f'"{t}"' for t in EVIL) + ")"
    assert len(names(chores, "amara", in_list)) == len(EVIL)
    c = query.compile(chores, amara_member, in_list)
    assert "$where" not in _keys(c.match) and set(EVIL) <= set(sum((x if isinstance(x, list) else [x] for x in _literals(c.match)), []))
    # in the words, an order, and a name, they are text as well
    assert rows(chores, "amara", 'text ~ "$where {"').total == 2  # the word "where", as any other word
    assert found(chores, 'type = Chore AND title = "$where"') == []


def test_text_that_is_not_a_value_of_the_language_is_a_syntax_error_not_an_operator(chores):
    for src in ("type = Chore AND $where = 1", "type = Chore AND memo = $where", "type = Chore AND {memo: 1}",
                "type = Chore; db.drop()"):
        with pytest.raises(QueryError):
            rows(chores, "amara", src)


# ------------------------------------------------------------------------------------------------- me, groups and dates
def test_me_is_the_reader_and_myGroups_are_the_groups_they_are_in(chores):
    assert found(chores, "type = Chore AND assignee = me", who="sam") == ["A", "C"]
    assert found(chores, "type = Chore AND assignee = me", who="jo") == ["B", "E"]
    assert found(chores, "type = Chore AND NOT assignee = me", who="jo") == ["A", "C", "D", "F"]
    assert found(chores, "type = Chore AND assignee in (me, sam)", who="jo") == ["A", "B", "C", "E"]
    amara = M(chores, "amara")
    sam_roles = M(chores, "sam")["roles"]
    assert sam_roles
    chores.create_record(amara, "Chore", {"title": "G", "labels": [sam_roles[0]]})
    chores.create_record(amara, "Chore", {"title": "H", "labels": ["not-a-group"]})
    assert found(chores, "type = Chore AND labels in myGroups()", who="sam") == ["G"]
    nobody = dict(M(chores, "sam"), roles=[])  # in no group: none
    assert query.run(chores, nobody, "type = Chore AND labels in myGroups()").rows == []


def test_the_date_functions_follow_the_organizations_date(chores, frozen_clock):
    """Stopped at Tuesday 8 December 2026 in the organization's own zone."""
    assert chores.engine.now().date().isoformat() == "2026-12-08"
    amara = M(chores, "amara")
    for title, due in (("d-nov29", "2026-11-29"), ("d-nov30", "2026-11-30"), ("d-dec01", "2026-12-01"),
                       ("d-dec06", "2026-12-06"), ("d-dec07", "2026-12-07"), ("d-dec08", "2026-12-08"),
                       ("d-dec31", "2026-12-31"), ("d-jan01", "2027-01-01")):
        chores.create_record(amara, "Chore", {"title": title, "due": due, "memo": "fz"})
    ours = "type = Chore AND memo = fz AND "
    assert found(chores, ours + "due = today") == ["d-dec08"]
    assert found(chores, ours + "due >= startOfWeek()") == ["d-dec07", "d-dec08", "d-dec31", "d-jan01"]  # a Monday
    assert found(chores, ours + "due < startOfWeek()") == ["d-dec01", "d-dec06", "d-nov29", "d-nov30"]
    assert found(chores, ours + "due >= startOfMonth()") == ["d-dec01", "d-dec06", "d-dec07", "d-dec08", "d-dec31", "d-jan01"]
    assert found(chores, ours + "due <= endOfMonth()") == ["d-dec01", "d-dec06", "d-dec07", "d-dec08", "d-dec31", "d-nov29", "d-nov30"]
    assert found(chores, ours + "due >= startOfMonth() AND due <= endOfMonth()") == \
        ["d-dec01", "d-dec06", "d-dec07", "d-dec08", "d-dec31"]
    assert found(chores, ours + "due >= startOfWeek() - 1w AND due < startOfWeek()") == ["d-dec01", "d-dec06", "d-nov30"]
    assert found(chores, ours + "due >= today - 7d AND due <= today + 3w") == ["d-dec01", "d-dec06", "d-dec07", "d-dec08"]
    assert found(chores, ours + "due > endOfMonth()") == ["d-jan01"]
    # the compiled values are the dates: nothing in the pipeline is left to read the clock
    c = query.compile(chores, amara, "type = Chore AND due >= startOfWeek() AND due <= endOfMonth()")
    assert "2026-12-07" in str(c.match) and "2026-12-31" in str(c.match)


def test_a_time_is_compared_with_a_whole_day_and_updated_is_a_time(chores, frozen_clock):
    amara = M(chores, "amara")
    chores.create_record(amara, "Chore", {"title": "now", "memo": "fz2"})
    ours = "type = Chore AND memo = fz2 AND "
    assert found(chores, ours + "updated = today") == ["now"]
    assert found(chores, ours + "updated <= today") == ["now"]
    assert found(chores, ours + "updated >= today - 1d") == ["now"]
    assert found(chores, ours + "updated > today") == []
    assert found(chores, ours + "updated < today") == []
    assert found(chores, ours + "updated >= today + 1d") == []
    assert found(chores, ours + "updated != today") == []
    assert found(chores, ours + "updated >= '2026-12-08' AND updated <= '2026-12-08'") == ["now"]
    assert refused(chores, ours + "updated >= yesterday")[0].startswith("updated is compared with a date or a time")


# ------------------------------------------------------------------------------------------------- following a reference
def test_a_reference_is_followed_once_for_a_field_of_the_record_it_names(firms):
    assert found(firms, 'type = Engagement AND client.name = "Website refresh"') == ["Web audit", "Web review"]
    assert found(firms, "type = Audit AND client.code = WEB") == ["Web audit"]
    assert names(firms, "amara", "type = Engagement AND client.code in (WEB, OPS) ORDER BY client.name DESC, title") == \
        ["Web audit", "Web review", "Ops audit"]
    assert names(firms, "amara", "type = Engagement AND client.code in (WEB, OPS) ORDER BY client.name, title") == \
        ["Ops audit", "Web audit", "Web review"]
    assert rows(firms, "amara", "type = Engagement AND client.code in (WEB, OPS)").total == 3
    assert found(firms, "type = Engagement AND client.code is empty") == []
    assert found(firms, "type = Engagement AND NOT client.code = WEB") == ["Ops audit", "Twin review"]
    # two fields of the one record are one hop
    assert found(firms, 'type = Audit AND client.name = "Website refresh" AND client.code = WEB') == ["Web audit"]


QUAD = """id = "Quad"
label = "Quad"
plural = "Quads"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "a"
type = "reference"
target = "Client"
[[field]]
name = "b"
type = "reference"
target = "Client"
[[field]]
name = "c"
type = "reference"
target = "Client"
[[field]]
name = "d"
type = "reference"
target = "Client"
"""


def test_a_query_follows_at_most_three_references_and_a_second_hop_is_not_followed(firms):
    _in_force(firms, QUAD, "Quad")
    ids = firms.ids
    firms.create_record(M(firms, "amara"), "Quad", {"title": "q1", "a": {"reference": ids["WEB"]},
                                                    "b": {"reference": ids["OPS"]}, "c": {"reference": ids["WEB"]},
                                                    "d": {"reference": ids["OPS"]}})
    three = "type = Quad AND a.code = WEB AND b.code = OPS AND c.code = WEB"
    assert found(firms, three) == ["q1"] and found(firms, three + " AND a.name = 'Website refresh'") == ["q1"]
    assert refused(firms, three + " AND d.code = OPS") == ("a query follows at most 3 references", len(three) + 5)
    assert refused(firms, "type = Engagement AND client.owner.code = WEB")[0] == "no field `client.owner.code` on Engagement"
    assert refused(firms, "type = Quad AND title.x = 1")[0] == "no field `title.x` on Quad"
    assert refused(firms, "type in (Audit, Review) AND client.code = WEB")[0] == \
        "`client.code` follows a reference: it needs one type, type = <Type>"


def test_a_followed_field_is_read_as_the_reader_reads_it(sealed):
    ids = sealed.ids
    # the vault is of a class Jo may not read: the same error as a field that is not there
    assert refused(sealed, "type = Brief AND vault.name = Strongroom", who="jo") == \
        ("no field `vault.name` on Brief", 17)
    assert refused(sealed, "type = Brief AND nonesuch.name = Strongroom", who="jo") == \
        ("no field `nonesuch.name` on Brief", 17)
    assert found(sealed, "type = Brief AND vault.name = Strongroom") == ["Open brief", "Sealed brief"]
    # a matter a directive withholds is nothing to follow
    assert found(sealed, 'type = Brief AND matter.name = "Sealed matter"') == ["Sealed brief"]
    assert found(sealed, 'type = Brief AND matter.name = "Sealed matter"', who="liam") == []
    assert found(sealed, 'type = Brief AND matter.name is not empty', who="liam") == ["Open brief"]
    assert rows(sealed, "liam", "type = Brief AND matter.name is not empty").total == 1


# ------------------------------------------------------------------------------------------------- in a folder
BINDER = """id = "Binder"
label = "Binder"
plural = "Binders"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
required = true
"""
SHEET = """id = "Sheet"
label = "Sheet"
plural = "Sheets"
scheme = "workshop-visits"
owner = ["Binder", "Sheet"]
title = "{title}"
[[field]]
name = "title"
required = true
"""


def test_in_folder_keeps_what_a_record_holds_and_under_what_is_below_it_at_any_depth(hub):
    for src in (BINDER, SHEET):
        _in_force(hub, src, re.search(r'id = "(\w+)"', src).group(1))
    amara = M(hub, "amara")
    one = hub.create_record(amara, "Binder", {"name": "Binder one"})
    two = hub.create_record(amara, "Binder", {"name": "Binder two"})

    def sheet(title, owner):
        return hub.create_record(amara, "Sheet", {"title": title, "owned_by": {"reference": owner}})
    s1, s2, s3 = (sheet("s1", f"Binder/{one['id']}"), sheet("s2", f"Binder/{one['id']}"), sheet("s3", f"Binder/{two['id']}"))
    sheet("s1a", f"Sheet/{s1['id']}")
    sheet("s1b", f"Sheet/{s1['id']}")
    assert found(hub, 'in folder "Binder one"') == ["s1", "s2"]
    assert found(hub, 'IN FOLDER "Binder one" AND type = Sheet') == ["s1", "s2"]
    assert found(hub, 'under "Binder one"') == ["s1", "s1a", "s1b", "s2"]
    assert found(hub, 'under "s1" AND type = Sheet') == ["s1a", "s1b"]
    assert found(hub, 'type = Sheet AND NOT under "Binder one"') == ["s3"]
    assert found(hub, f'in folder "Binder/{two["id"]}"') == ["s3"]
    assert found(hub, 'type = Sheet AND under "Binder one" AND title = s1a') == ["s1a"]
    assert rows(hub, "amara", 'under "Binder one"').total == 4
    message, pos = refused(hub, 'under "Nowhere"')
    assert message.startswith("folder: no record is called 'Nowhere'") and pos == 6
    assert refused(hub, 'under "Binder"')[0].startswith("folder: ")  # a name that more than one (or none) has


def test_a_place_may_hold_any_number_of_records_and_only_the_places_below_it_are_counted(hub, monkeypatch):
    leaf = SHEET.replace("Sheet", "Leaf").replace('["Binder", "Leaf"]', '["Binder"]')   # it holds nothing itself
    for src, tid in ((BINDER, "Binder"), (SHEET, "Sheet"), (leaf, "Leaf")):
        _in_force(hub, src, tid)
    amara = M(hub, "amara")
    one = f"Binder/{hub.create_record(amara, 'Binder', {'name': 'Binder one'})['id']}"
    for n in range(4):
        hub.create_record(amara, "Leaf", {"title": f"leaf {n}", "owned_by": {"reference": one}})
    monkeypatch.setattr(owners, "MAX_PLACES", 1)
    assert found(hub, 'under "Binder one"') == ["leaf 0", "leaf 1", "leaf 2", "leaf 3"]
    hub.create_record(amara, "Sheet", {"title": "s1", "owned_by": {"reference": one}})
    assert refused(hub, 'type = Leaf AND under "Binder one"') == ("'Binder one' has more than 1 places below it: say a folder further down", 22)
    assert len(found(hub, 'in folder "Binder one"')) == 5   # what it holds itself asks for no walk


def test_where_a_record_is_kept_finds_nothing_for_who_may_not_read_that_field(hub):
    apart = SHEET + '[[field]]\nname = "owned_by"\ntype = "reference"\ntarget = ["Binder", "Sheet"]\n'
    _in_force(hub, BINDER, "Binder")
    _in_force(hub, apart, "Sheet")
    limit_field(hub, "Sheet", "owned_by", "workshop-service")   # where a sheet is kept is not for jo
    one = f"Binder/{hub.create_record(M(hub, 'amara'), 'Binder', {'name': 'Binder one'})['id']}"
    hub.create_record(M(hub, "amara"), "Sheet", {"title": "s1", "owned_by": {"reference": one}})
    assert found(hub, "type = Sheet", who="jo") == ["s1"]   # the sheet itself they read
    for how in ("under", "in folder"):
        assert found(hub, f'{how} "Binder one"') == ["s1"] and found(hub, f'{how} "Binder one"', who="jo") == []


# ------------------------------------------------------------------------------------------------- cost and lists of types
def test_a_search_gets_a_time_limit_and_one_that_runs_past_it_is_too_costly(chores, monkeypatch):
    from pymongo.errors import ExecutionTimeout
    asked = []
    Cursor = type(chores.db.records.c.find())
    real = Cursor.max_time_ms
    monkeypatch.setattr(Cursor, "max_time_ms", lambda self, ms: (asked.append(ms), real(self, ms))[1])
    assert rows(chores, "amara", "type = Chore", max_ms=1234).total == 6
    assert 1234 in asked  # the limit reaches the database
    store = type(chores.db.records)

    was = store.find

    def slow(self, *a, **k):
        if k.get("max_ms"):
            raise ExecutionTimeout("operation exceeded time limit")
        return was(self, *a, **k)
    monkeypatch.setattr(store, "find", slow)
    with pytest.raises(query.TooCostly) as exc:
        rows(chores, "amara", "type = Chore", max_ms=5)
    assert exc.value.max_ms == 5 and "5 ms" in str(exc.value)


def test_a_list_of_types_is_searched_with_each_type_s_family_and_an_empty_list_finds_nothing(firms):
    amara = M(firms, "amara")
    both = firms.search_records(amara, ["Audit", "Client"], limit=None)
    assert sorted(r.get("title") or r["name"] for r in both) == \
        ["Operations", "Ops audit", "Twin", "Twin", "Web audit", "Website refresh"]
    assert firms.count_records(amara, ["Audit", "Client"]) == 6
    assert len(firms.search_records(amara, ["Engagement"], limit=None)) == 4  # a type takes in those under it
    assert firms.search_records(amara, [], limit=None) == [] and firms.count_records(amara, []) == 0
