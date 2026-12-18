"""A template's field definitions (dms 64): one workbook on the template, one row per fill-in field tag, read by its header row
(``modules/dms/lib/field_definitions.py``). A package reads the definitions of the revision it was made from, an answer is
checked against its kind, limit and choices, and the workbook is locked once the template is sent for review. Everything here is
invented; the workbooks are generated in the tests."""
from pathlib import Path

import pytest

from conftest import M, tree_org
from dmstree import decide, package, proposal_template, read, ref, release, use
from nova import pack as packmod
from nova.hub import Invalid

ROOT = Path(__file__).resolve().parents[1]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HEAD = ["Tag", "Title", "What goes in it", "Example", "Kind", "Limit", "Choices", "Required", "Answered by", "Source", "Used in", "Remark"]


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(ROOT / "modules" / "dms", "dms").lib


def book(lib, rows: list[list], headers: list[str] | None = None) -> bytes:
    """A definitions workbook: ``rows`` under ``headers`` (the usual twelve columns when none are given)."""
    return lib.xlsx_write.workbook([{"header": h} for h in (headers or HEAD)], rows)


GOOD = [
    ["intro__goal", "Goal", "What the work is for, in two sentences.", "To cut the wait.", "narrative", "120 words", None, "yes",
     "agent", "the brief", "Cover letter; Plan", ""],
    ["intro__code", "Reference code", "The brief's number.", "B-12", "short text", 12, None, "Yes", "person", "the brief", None, ""],
    ["cost__total", "Total", "The price in dollars.", "1500", "number", "0 to 5000", None, "no", "person", None, None, "a note"],
    ["intro__start", "Start date", "The day work starts.", "2027-01-15", "date", None, None, None, None, None, None, None],
    ["intro__tier", "Tier", "The service tier.", "", "Choice", None, "basic; plus | full", "yes", "agent", None, None, None],
]


# ------------------------------------------------------------------------------------------------ reading the rows
def test_rows_are_read_by_tag_from_the_header_row_in_any_order(lib):
    rows, problems = lib.field_definitions.read(book(lib, GOOD))
    assert problems == [] and list(rows) == ["intro__goal", "intro__code", "cost__total", "intro__start", "intro__tier"]
    goal = rows["intro__goal"]
    assert (goal["title"], goal["kind"], goal["limit"], goal["required"], goal["by"], goal["source"]) == (
        "Goal", "narrative", {"words": 120}, True, "agent", "the brief")
    assert goal["used_in"] == ["Cover letter", "Plan"] and goal["what"].startswith("What the work is for") and goal["row"] == 2
    code = rows["intro__code"]   # a limit typed as a number is characters; a kind in other letters is read
    assert (code["kind"], code["limit"], code["by"]) == ("text", {"characters": 12}, "person")
    total = rows["cost__total"]
    assert (total["limit"], total["required"], total["by"], total["remark"]) == ({"min": 0.0, "max": 5000.0}, False, "person", "a note")
    start = rows["intro__start"]   # blank cells take the defaults: required, answered by the agent, no limit
    assert (start["kind"], start["limit"], start["required"], start["by"], start["choices"]) == ("date", None, True, "agent", [])
    assert rows["intro__tier"]["kind"] == "choice" and rows["intro__tier"]["choices"] == ["basic", "plus", "full"]
    # the columns in another order, one left out and one that is not a definition's: found by their header
    shuffled = book(lib, [["short text", "Reason", "a_tag", "extra"]], ["Kind", "What goes in it", "tag", "Notes to self"])
    got, why = lib.field_definitions.read(shuffled)
    assert why == [] and got["a_tag"]["kind"] == "text" and got["a_tag"]["what"] == "Reason" and got["a_tag"]["title"] == ""


def test_the_header_may_be_below_a_title_and_a_sheet_without_one_is_a_problem(lib):
    plain = lib.xlsx_write.workbook([{"header": "Name"}, {"header": "Age"}], [["Ada", 36]])   # no Tag column
    assert lib.field_definitions.read(plain)[1][0].startswith("The definitions workbook has no header row")
    titled = lib.xlsx_write.workbook([{"header": "Definitions of the template"}, {"header": "x"}],
                                     [[None, None], ["Tag", "Title"], ["name", "Name"], [None, None], ["date", "Date"]])
    got, why = lib.field_definitions.read(titled)
    assert why == [] and list(got) == ["name", "date"] and got["date"]["row"] == 6


def test_bad_rows_are_named_in_words_and_the_good_rows_are_kept(lib):
    rows = [
        ["ok", "Fine", None, None, "date"],
        ["wrong_kind", "x", None, None, "paragraph"],
        ["long_limit", "x", None, None, "narrative", "plenty"],
        ["zero_limit", "x", None, None, "narrative", "0 words"],
        ["number_limit", "x", None, None, "number", "100"],
        ["backwards", "x", None, None, "number", "9 to 3"],
        ["date_limit", "x", None, None, "date", "10"],
        ["ok", "again", None, None, "date"],
        ["no_choices", "x", None, None, "choice"],
        ["stray_choices", "x", None, None, "date", None, "a; b"],
        ["odd_required", "x", None, None, None, None, None, "maybe"],
        ["odd_by", "x", None, None, None, None, None, None, "robot"],
        [None, "no tag here"],
    ]
    cols = ["Tag", "Title", "What goes in it", "Example", "Kind", "Limit", "Choices", "Required", "Answered by"]
    got, problems = lib.field_definitions.read(book(lib, rows, cols))
    assert list(got) == ["ok"] and got["ok"]["title"] == "Fine"   # the first of a tag given twice is the one kept
    assert problems == [
        "Row 3 (wrong_kind): the kind 'paragraph' is not one of short text, narrative, number, date or choice.",
        "Row 4 (long_limit): its limit 'plenty' is not a number of characters or words (write 500, 500 characters or 300 words).",
        "Row 5 (zero_limit): its limit '0 words' is not a number of characters or words (write 500, 500 characters or 300 words).",
        "Row 6 (number_limit): its limit '100' is not a range of numbers (write 0 to 100, at least 0 or at most 100).",
        "Row 7 (backwards): its limit '9 to 3' starts above where it ends.",
        "Row 8 (date_limit): a date takes no limit.",
        "Row 9 (ok): the tag is defined again, as it is in row 2: each tag is defined once, so this row is left out.",
        "Row 10 (no_choices): a choice lists its choices, and this lists none.",
        "Row 11 (stray_choices): it lists choices but its kind is not choice.",
        "Row 12 (odd_required): Required is 'maybe', which is not yes or no.",
        "Row 13 (odd_by): Answered by is 'robot', which is not agent or person.",
        "Row 14: it has no tag, so it defines no field.",
    ]


def test_a_file_that_is_no_workbook_is_a_problem_and_not_an_error(lib):
    got, problems = lib.field_definitions.read(b"this is not a workbook")
    assert got == {} and problems[0].startswith("The definitions file could not be read as a workbook")


# ------------------------------------------------------------------------------------------------ an answer, checked
@pytest.mark.parametrize("kind, limit, choices, good, bad, why", [
    ("text", {"characters": 10}, [], "ten chars!", "eleven char", "t takes at most 10 characters, and this is 11."),
    ("text", None, [], "one line", "two\nlines", "t is short text, which is one line, and this runs over several."),
    ("narrative", {"words": 3}, [], "two\nlines here", "one two three four", "t takes at most 3 words, and this is 4."),
    ("narrative", {"characters": 5}, [], "short", "too long", "t takes at most 5 characters, and this is 8."),
    ("number", {"min": 0.0, "max": 100.0}, [], "42.5", "-1", "t takes a number of at least 0, not -1."),
    ("number", {"min": 0.0, "max": 100.0}, [], "100", "100.5", "t takes a number of at most 100, not 100.5."),
    ("number", {"min": None, "max": None}, [], "1,500", "about ten", "t takes a number, not 'about ten'."),
    ("date", None, [], "2027-01-15", "15 January", "t takes a date written like 2026-12-31, not '15 January'."),
    ("choice", None, ["basic", "plus"], "Plus", "gold", "t takes one of basic; plus, not 'gold'."),
    ("", {"characters": 3}, [], "abc", "abcd", "t takes at most 3 characters, and this is 4."),
])
def test_each_kind_limit_and_choices_rule_refuses_a_wrong_answer_and_takes_a_right_one(lib, kind, limit, choices, good, bad, why):
    d = {"tag": "t", "kind": kind, "limit": limit, "choices": choices}
    assert lib.field_definitions.value_problems(d, good) == []
    assert lib.field_definitions.value_problems(d, bad) == [why]
    assert lib.field_definitions.value_problems(d, "  ") == [] and lib.field_definitions.value_problems(d, None) == []   # blank: left to fill


# ------------------------------------------------------------------------------------------------ a package's definitions
@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def fd(h):
    """The module's lib/field_definitions.py as it runs in this hub."""
    return next(m for m in h.pack.modules if m.id == "dms").module.lib.field_definitions


def file_defs(h, lib, rows, tref, who="sam"):
    att = h.add_file(M(h, who), "Template", book(lib, rows), "definitions.xlsx", XLSX)
    h.update_record(M(h, who), tref, {"field_definitions": att})
    return att


def revise(h, tref, who="sam"):
    h.update_record(M(h, who), tref, {"status": "draft"})


def test_a_package_reads_the_definitions_of_the_revision_it_was_made_from_not_a_later_one(dms, lib):
    h = dms
    t = proposal_template(h)
    file_defs(h, lib, [["alpha", "First answer", None, None, "narrative", "10 words"]], t["template"])
    release(h, t["template"])                                 # revision 1
    _, made = use(h, t["template"], "Made from one")
    first = made["package"]
    assert read(h, first)["made_from_revision"] == 1
    revise(h, t["template"])                                  # revision 2 is being drafted: its workbook is another
    file_defs(h, lib, [["alpha", "Second answer", None, None, "number", "0 to 9"], ["beta", "New", None, None, "date"]], t["template"])
    got, problems = fd(h).of_package(h, first)                # a draft of the next revision changes nothing for it
    assert problems == [] and list(got) == ["alpha"] and got["alpha"]["title"] == "First answer" and got["alpha"]["kind"] == "narrative"
    release(h, t["template"])                                 # revision 2 is released
    got, _ = fd(h).of_package(h, read(h, first))              # the package's record reads as its reference does
    assert list(got) == ["alpha"] and got["alpha"]["title"] == "First answer"
    _, made_two = use(h, t["template"], "Made from two")
    assert read(h, made_two["package"])["made_from_revision"] == 2
    got, _ = fd(h).of_package(h, made_two["package"])
    assert list(got) == ["alpha", "beta"] and got["alpha"]["kind"] == "number" and got["alpha"]["limit"] == {"min": 0.0, "max": 9.0}
    assert fd(h).of_package(h, first)[0]["alpha"]["title"] == "First answer"


def test_a_package_without_a_template_or_a_workbook_has_no_definitions(dms, lib):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])                                 # a template that holds no workbook
    _, made = use(h, t["template"], "No workbook")
    assert fd(h).of_package(h, made["package"]) == ({}, [])
    loose = package(h, "Made by hand", proposal_template(h)["where"])   # no template, no revision
    assert fd(h).of_package(h, ref(loose)) == ({}, [])


def test_a_workbook_is_read_once_for_all_the_fields_of_a_package(dms, lib, monkeypatch):
    h = dms
    t = proposal_template(h)
    file_defs(h, lib, [["only_in_this_test_9", "Read once", None, None, "date"]], t["template"])
    release(h, t["template"])
    _, made = use(h, t["template"], "Cached")
    mod = fd(h)
    mod._CACHE.clear()
    reads = []
    real = mod.read
    monkeypatch.setattr(mod, "read", lambda data: reads.append(1) or real(data))
    for _ in range(3):
        assert list(mod.of_package(h, made["package"])[0]) == ["only_in_this_test_9"]
    assert len(reads) == 1
    again = mod.of_package(h, made["package"])[0]
    again["only_in_this_test_9"]["title"] = "changed by a caller"   # what is handed out is a copy: the cache is not changed
    assert mod.of_package(h, made["package"])[0]["only_in_this_test_9"]["title"] == "Read once"


# ------------------------------------------------------------------------------------------------ on the template
def test_the_field_is_an_office_workbook_on_the_template(dms):
    f = dms.record_type("Template").field("field_definitions")
    assert f["type"] == "attachment" and f["office"] is True and f["accept"] == ["xlsx"]


def test_the_workbook_is_locked_once_the_template_is_sent_for_review(dms, lib):
    h = dms
    t = proposal_template(h)
    first = file_defs(h, lib, [["a", "A"]], t["template"])        # a draft takes it, and a new one
    second = file_defs(h, lib, [["a", "A"], ["b", "B"]], t["template"])
    assert read(h, t["template"])["field_definitions"]["blob"] == second["blob"] != first["blob"]
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    third = h.add_file(M(h, "sam"), "Template", book(lib, [["c", "C"]]), "definitions.xlsx", XLSX)
    with pytest.raises(Invalid, match="a template that is in review is not edited"):
        h.update_record(M(h, "sam"), t["template"], {"field_definitions": third})
    decide(h, t["template"], "approve")
    with pytest.raises(Invalid, match="a template that is released is not edited"):
        h.update_record(M(h, "sam"), t["template"], {"field_definitions": third})
    assert read(h, t["template"])["field_definitions"]["blob"] == second["blob"]
    revise(h, t["template"])                                       # revised, it is a draft again and takes a new one
    h.update_record(M(h, "sam"), t["template"], {"field_definitions": third})
    assert read(h, t["template"])["field_definitions"]["blob"] == third["blob"]
