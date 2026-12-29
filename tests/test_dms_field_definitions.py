"""A template's field definitions (dms 64): one workbook on the template, one row per fill-in field tag, read by its header row
(``modules/dms/lib/field_definitions.py``). A package reads the definitions of the revision it was made from, an answer is
checked against its kind, limit and choices, and the workbook is locked once the template is sent for review. Everything here is
invented; the workbooks are generated in the tests."""
import re
from pathlib import Path

import pytest

from conftest import M, item_for, tree_org
from dmstree import (decide, doc, office, output_of, package, proposal_template, read, ref, release, release_contents, revise_document, space,
                     template, use)
from test_dms_pptx_fill import deck, para as slide_para, shape
from test_dms_templates import dotx, para, sdt
from test_dms_xlsx_fill import book as costs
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
    h.update_record(M(h, who), tref, {"status": "draft"}, comment="A new edition")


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


def test_the_cache_keeps_at_most_its_size_and_lets_go_of_the_oldest(dms, lib):
    h = dms
    t = proposal_template(h)
    file_defs(h, lib, [["only_in_this_test_7", "Cache bound", None, None, "date"]], t["template"])
    release(h, t["template"])
    _, made = use(h, t["template"], "Bounded")
    mod = fd(h)
    mod._CACHE.clear()
    for i in range(mod.CACHE_SIZE):
        mod._CACHE[f"old-{i}"] = ({}, [])
    assert list(mod.of_package(h, made["package"])[0]) == ["only_in_this_test_7"]
    assert len(mod._CACHE) == mod.CACHE_SIZE and "old-0" not in mod._CACHE and "old-1" in mod._CACHE
    assert any(k for k in mod._CACHE if not k.startswith("old-"))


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
    release_contents(h, t["template"])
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


# ------------------------------------------------------------------------------------------------ refresh and check
def word(*controls: str) -> bytes:
    """A Word template whose paragraphs hold these controls."""
    return dotx(*[para(c) for c in controls])


def goal(i=1, shown="What the work is for"):
    return sdt(i, "intro__goal", "Goal", "rich", shown)


def name(i=2):
    return sdt(i, "intro__name", "Name", "text", "The project's name")


def when(i=3):
    return sdt(i, "intro__start", "Start", "date", "The day work starts")


def template_of(h, **files):
    """A draft template holding one Word template for each ``title=controls``: ``(its ref, {title: the document's ref})``."""
    t = template(h, "sam", "Fields template", space(h))
    docs = {title: ref(doc(h, "sam", title, t, (f"{title}.dotx", word(*controls)))) for title, controls in files.items()}
    return ref(t), docs


def mod(h):
    """The dms module's lib as it runs in this hub."""
    return next(m for m in h.pack.modules if m.id == "dms").module.lib


def refresh(h, tref, who="sam"):
    """Refresh the field list as ``who``: ``(what the action answered, the rows of the new list by tag)``."""
    run = h.engine.start(M(h, who), "dms-template-definitions", record=tref)
    return output_of(h, run, "refresh"), rows_of(h, tref)


def rows_of(h, tref):
    """The field list's rows as people read them: ``{tag: {header: text}}``."""
    att = read(h, tref).get("field_definitions")
    if not att:
        return {}
    _, rows = mod(h).xlsx_write.read_rows(h.db.get_file(att["blob"])[0])
    return {c["Tag"]: c for _, c in rows}


def edit_list(h, tref, edits, who="sam"):
    """A person edits cells of the field list (``{(row, header): value}``) and saves it as a new version."""
    att = read(h, tref)["field_definitions"]
    new = h.add_file(M(h, who), "Template", mod(h).xlsx_write.set_cells(h.db.get_file(att["blob"])[0], edits), att["name"], XLSX)
    h.update_record(M(h, who), tref, {"field_definitions": new})


def reword(h, dref, *controls):
    """Save a document of the template with other controls in it."""
    new = h.add_file(M(h, "sam"), "Document", word(*controls), "again.dotx",
                     "application/vnd.openxmlformats-officedocument.wordprocessingml.template")
    h.update_record(M(h, "sam"), dref, {"file": new})


def comments_of(h, tref):
    """The words of the comments on the template, oldest first."""
    from nova.live import live_of
    return [t["comments"][0]["body"] if "comments" in t else t.get("body", "") for t in live_of(h).comments(M(h, "sam"), tref)]


def test_refresh_adds_a_row_for_each_new_tag_and_keeps_edited_rows_as_they_are(dms):
    h = dms
    tref, docs = template_of(h, Cover=[goal(), name()], Plan=[name(4), when()])
    out, rows = refresh(h, tref)                     # no list yet: a new workbook, a row for each tag
    assert list(rows) == ["intro__goal", "intro__name", "intro__start"] and out["added"] == 3 and out["changed"] is True
    g = rows["intro__goal"]
    assert (g["Title"], g["Kind"], g["What goes in it"], g["Required"], g["Answered by"]) == (
        "Goal", "narrative", "What the work is for", "yes", "agent")
    assert (rows["intro__name"]["Kind"], rows["intro__start"]["Kind"]) == ("short text", "date")
    defined, problems = mod(h).field_definitions.read(h.db.get_file(read(h, tref)["field_definitions"]["blob"])[0])
    assert problems == [] and defined["intro__start"]["kind"] == "date"      # what it writes, it reads back
    # a person writes in it, then a document gains a field and loses none
    edit_list(h, tref, {(2, "Title"): "The goal", (2, "What goes in it"): "Two sentences.", (2, "Kind"): "narrative",
                        (2, "Required"): "no", (2, "Answered by"): "person", (2, "Source"): "the brief", (2, "Remark"): "keep me"})
    before = rows_of(h, tref)
    reword(h, docs["Plan"], name(4), when(), sdt(5, "plan__budget", "Budget", "text", "Dollars"))
    out, rows = refresh(h, tref)
    assert out["added"] == 1 and list(rows) == ["intro__goal", "intro__name", "intro__start", "plan__budget"]
    assert rows["intro__goal"] == before["intro__goal"] and rows["intro__goal"]["Remark"] == "keep me"   # every edited cell
    assert rows["plan__budget"]["Title"] == "Budget" and rows["plan__budget"]["What goes in it"] == "Dollars"
    assert comments_of(h, tref)[-1] == out["summary"] and "1 row added" in out["summary"]   # said as a comment on the template
    out, again = refresh(h, tref)                    # nothing changed: nothing is written
    assert out["changed"] is False and out["added"] == 0 and again == rows


def test_used_in_names_each_document_of_the_template(dms):
    h = dms
    tref, docs = template_of(h, Cover=[goal(), name()], Plan=[name(4)], Annex=[when()])
    _, rows = refresh(h, tref)
    key = lambda title: h.key_of(docs[title])  # noqa: E731
    assert set(rows["intro__name"]["Used in"].split("; ")) == {key("Cover"), key("Plan")}
    assert rows["intro__goal"]["Used in"] == key("Cover") and rows["intro__start"]["Used in"] == key("Annex")
    reword(h, docs["Plan"], when(5))                 # the Plan stops holding the name and holds the date
    _, rows = refresh(h, tref)
    assert rows["intro__name"]["Used in"] == key("Cover")
    assert set(rows["intro__start"]["Used in"].split("; ")) == {key("Annex"), key("Plan")}


def test_a_tag_no_document_holds_any_more_is_marked_unused_and_unmarked_when_it_comes_back(dms):
    h = dms
    tref, docs = template_of(h, Cover=[goal(), name()])
    refresh(h, tref)
    edit_list(h, tref, {(3, "Remark"): "asked by the brief"})
    reword(h, docs["Cover"], goal())                 # the name is gone
    out, rows = refresh(h, tref)
    gone = rows["intro__name"]
    assert out["unused"] == 1 and gone["Used in"] == "" and gone["Remark"] == f"{mod(h).field_definitions.UNUSED} asked by the brief"
    assert rows["intro__goal"]["Remark"] == ""       # a row still used is not marked
    out, rows = refresh(h, tref)                     # marked once, not twice
    assert rows["intro__name"]["Remark"] == gone["Remark"] and out["changed"] is False
    reword(h, docs["Cover"], goal(), name())         # it comes back: the mark goes, the person's words stay
    out, rows = refresh(h, tref)
    assert out["unused"] == 0 and rows["intro__name"]["Remark"] == "asked by the brief" and rows["intro__name"]["Used in"]


def test_a_tag_that_is_two_kinds_of_field_or_defined_as_a_kind_its_field_cannot_take_is_a_conflict(dms):
    h = dms
    tref, docs = template_of(h, Cover=[sdt(1, "intro__start", "Start", "text", "when")], Plan=[when()], Annex=[goal(4), name(5)])
    out, rows = refresh(h, tref)                     # a plain text field in one and a date field in another
    assert out["conflicts"] == 1 and re.search(
        r"intro__start is a plain text field in DOC-\d+ Cover and a date field in DOC-\d+ Plan", out["summary"])
    reword(h, docs["Plan"], sdt(1, "intro__start", "Start", "text", "when"))
    assert refresh(h, tref)[0]["conflicts"] == 0
    edit_list(h, tref, {(4, "Kind"): "choice", (4, "Choices"): "a; b"})   # a choice in a plain text field
    out, _ = refresh(h, tref)
    assert out["conflicts"] == 1 and re.search(
        r"intro__name is defined as choice, which a plain text field in DOC-\d+ Annex cannot take", out["summary"])


def slides(*shapes: str) -> bytes:
    """A PowerPoint template of one slide with these shapes."""
    return deck(list(shapes), template=True)


def test_a_presentations_fields_are_in_the_field_list(dms):
    """A PowerPoint template's fill_ shapes are fields of the template as a Word field and a workbook's name are (dms 70 fills them by
    their definitions). Undo: leave pptx out of ``_scan`` and none is listed, and the row a person wrote for one reads as unused."""
    h = dms
    tref, _ = template_of(h, Cover=[goal()])
    deck_ref = ref(doc(h, "sam", "Briefing", tref, ("Briefing.potx", slides(
        shape("fill_talk_title", slide_para("[Title]"), descr="The name of the talk"), shape("fill_points", slide_para("[Three points]"), ident=11),
        shape("Footer", slide_para("Invented footer"), ident=12)))))
    out, rows = refresh(h, tref)
    assert out["fields"] == 3 and set(rows) == {"intro__goal", "talk_title", "points"}
    title = rows["talk_title"]
    assert (title["Title"], title["What goes in it"], title["Used in"]) == ("Talk title", "The name of the talk", h.key_of(deck_ref))
    assert title["Kind"] == "narrative" and rows["points"]["What goes in it"] == "Three points"     # a shape takes several lines
    assert (out["undefined"], out["unused"], out["conflicts"]) == (0, 0, 0)
    n = 1 + list(rows).index("talk_title") + 1
    edit_list(h, tref, {(n, "Kind"): "short text", (n, "Limit"): "40 characters"})
    assert refresh(h, tref)[0]["conflicts"] == 0


def test_a_field_shared_by_a_document_a_workbook_and_a_presentation_is_one_field_and_no_conflict(dms):
    """One tag in a Word document, a workbook and a presentation is defined once: a cell and a shape are never the same kind of thing as a
    Word control, so they conflict only when no one kind of answer fits them all. The kind guessed for the row fits them all too: a number
    where the workbook's cell takes one. Undo: count the control names as before and client and rate are two conflicts."""
    h = dms
    tref, _ = template_of(h, Cover=[sdt(1, "client", "Client", "text", "Who it is for"), sdt(2, "rate", "Rate", "text", "The rate")])
    doc(h, "sam", "Costs", tref, ("Costs.xltx", costs([("fill_client", "Inputs!$B$2"), ("fill_rate", "Inputs!$B$3")], template=True)))
    doc(h, "sam", "Briefing", tref, ("Briefing.potx", slides(shape("fill_client", slide_para("[Client]")))))
    out, rows = refresh(h, tref)
    assert out["conflicts"] == 0, out["summary"]
    assert set(rows) == {"client", "rate"} and rows["client"]["Kind"] in ("short text", "narrative") and rows["rate"]["Kind"] == "number"
    assert len(rows["client"]["Used in"].split("; ")) == 3
    n = 1 + list(rows).index("rate") + 1
    edit_list(h, tref, {(n, "Kind"): "short text"})                # the document could take it, the workbook's cell cannot
    out, _ = refresh(h, tref)
    assert out["conflicts"] == 1 and re.search(r"rate is defined as short text, which a number cell in DOC-\d+ Costs cannot take", out["summary"])
    edit_list(h, tref, {(n, "Kind"): "choice", (n, "Choices"): "low; high"})
    assert re.search(r"which a plain text field in DOC-\d+ Cover and a number cell in DOC-\d+ Costs cannot take", refresh(h, tref)[0]["summary"])


def test_words_own_prompt_is_no_definition(dms):
    """A control nobody wrote guidance for shows Word's own prompt: its new row says nothing of what goes in it, and the check says it
    lacks a definition. Undo: take the prompt as guidance and the field list says that every field is defined."""
    h = dms
    stock = ["Click or tap here to enter text.", "Click here to enter text.", "Click or tap to enter a date."]
    tref, _ = template_of(h, Cover=[goal(9), *[sdt(i, f"stock_{i}", f"Stock {i}", "date" if "date" in w else "text", w) for i, w in enumerate(stock, 1)]])
    out, rows = refresh(h, tref)
    assert out["undefined"] == 3 and [rows[f"stock_{i}"]["What goes in it"] for i in (1, 2, 3)] == ["", "", ""]
    assert rows["intro__goal"]["What goes in it"] == "What the work is for"
    lines = mod(h).field_definitions.warning(h, tref)
    assert any(re.fullmatch(r"stock_1 has no definition \(in DOC-\d+ Cover\)\.", x) for x in lines) and not any(x.startswith("intro__goal") for x in lines)


def test_a_date_field_and_a_number_cell_of_one_tag_still_conflict(dms):
    h = dms
    tref, _ = template_of(h, Cover=[sdt(1, "rate", "Rate", "date", "When")])
    doc(h, "sam", "Costs", tref, ("Costs.xltx", costs([("fill_rate", "Inputs!$B$3")], template=True)))
    out, _ = refresh(h, tref)
    assert out["conflicts"] == 1 and re.search(r"rate is a (date field|number cell) in DOC-\d+ \w+ and a (date field|number cell)", out["summary"])


def test_a_row_that_gives_a_workbook_name_with_its_fill_is_that_fields_row(dms):
    """Filling finds a field's row whatever its case and with or without ``fill_`` (``package_fields.definition_of``), so the field list
    does too: refreshing adds no second row, which would say the agent answers a field the first says is a person's. Undo: compare the
    tags as they are written and a second row appears, the field is said to lack a definition and the person's row to be unused."""
    h = dms
    t = template(h, "sam", "Costs template", space(h))
    doc(h, "sam", "Costs", t, ("Costs.xltx", costs([("fill_rate", "Inputs!$B$3")], template=True)))
    tref = ref(t)
    row = ["Fill_Rate", "Rate", "The hourly rate.", "120", "number", "0 to 500", None, "no", "person", None, None, "ask the owner"]
    file_defs(h, mod(h), [row], tref)
    out, rows = refresh(h, tref)
    assert list(rows) == ["Fill_Rate"] and (out["added"], out["undefined"], out["unused"], out["conflicts"]) == (0, 0, 0, 0)
    assert rows["Fill_Rate"]["Used in"] and rows["Fill_Rate"]["Remark"] == "ask the owner"
    assert mod(h).field_definitions.warning(h, tref) == []


def test_a_new_row_goes_below_every_row_a_person_wrote_even_one_that_defines_nothing(dms):
    """The last rows of the list may be a note with no tag, or a tag given again: a new field's row is written below them. Undo: count
    only the rows that define a field and the new row is written over the first of them."""
    h = dms
    tref, _ = template_of(h, Cover=[goal(), name()])
    file_defs(h, mod(h), [["intro__goal", "Goal", "The aim."], ["Intro__Goal", "Goal again", "To be merged."], [None, "ask the owner of the cover"]], tref)
    out, _ = refresh(h, tref)
    assert out["added"] == 1
    _, rows = mod(h).xlsx_write.read_rows(h.db.get_file(read(h, tref)["field_definitions"]["blob"])[0])
    assert [(n, c["Tag"], c["Title"]) for n, c in rows] == [
        (2, "intro__goal", "Goal"), (3, "Intro__Goal", "Goal again"), (4, "", "ask the owner of the cover"), (5, "intro__name", "Name")]


def test_two_rows_that_name_one_field_are_a_tag_defined_twice_and_the_first_is_kept(lib):
    """``fill_rate`` and ``rate`` are one field's tag to filling. Undo: compare the tags as they are written and the last row wins."""
    rows, bad = lib.field_definitions.read(book(lib, [
        ["fill_rate", "Rate", "The rate.", None, "number", None, None, "yes", "person"], ["Rate", "Rate", None, None, None, None, None, "yes", "agent"]]))
    assert list(rows) == ["fill_rate"] and rows["fill_rate"]["by"] == "person"
    assert bad == ["Row 3 (Rate): the tag is defined again, as it is in row 2: each tag is defined once, so this row is left out."]


def test_a_presentations_fill_shapes_are_in_the_field_list_and_what_it_says_reaches_the_form_and_the_agent(dms):
    from test_dms_pptx_fill import deck, good, para as line, shape
    h, pf = dms, mod(dms).package_fields
    tref, docs = template_of(h, Cover=[goal()])
    docs["Deck"] = ref(doc(h, "sam", "Deck", tref, ("Deck.potx", good(template=True))))
    out, rows = refresh(h, tref)                     # a slide's shapes are fields as a Word document's are
    assert list(rows) == ["intro__goal", "title", "owner", "summary", "Budget"] and out["added"] == 5 and out["unused"] == 0
    assert (rows["title"]["Title"], rows["title"]["Kind"], rows["title"]["What goes in it"], rows["title"]["Used in"]) == (
        "Title", "narrative", "The name of the project", h.key_of(docs["Deck"]))   # a new line starts a new paragraph on a slide
    edit_list(h, tref, {(3, "Limit"): "40 characters", (4, "Kind"): "short text", (5, "What goes in it"): "Two sentences.", (6, "What goes in it"): "Dollars."})
    assert refresh(h, tref)[0]["conflicts"] == 0     # a text shape may be held to one line too
    release(h, tref)
    _, got = use(h, tref, "Move the workshop", where=space(h, "Work"), keeper="sam", who="sam")
    made = next(r for r in got["to_fill"] if read(h, r)["title"] == "Deck")
    pkg = h.package_of(read(h, made)).ref
    cover = next(r for r in got["to_fill"] if r != made)
    pf.fill_document(h, M(h, "sam"), cover, read(h, cover), {"intro__goal": "To move it"})
    chunk = pf.next_to_fill(h, pkg)                  # the agent is told what the list says of a shape
    assert chunk["document"] == made and chunk["fields"][0]["key"] == "title" and chunk["fields"][0]["definition"]["limit"] == "40 characters"
    pf.fill_document(h, M(h, "sam"), made, read(h, made), {"title": "Moving the workshop"})
    form = mod(h).templates.act_document_fields(h.engine, {"record": made}, None, {}, None)["form"]
    title = next(f for f in form if f["label"].startswith("Title"))
    assert "The name of the project" in title["help"] and "Now 19 of 40 characters." in title["help"]   # its count, as a Word field says it
    run = h.engine.start(M(h, "sam"), "dms-document-fill", record=made)
    i = item_for(h, run, "supply")
    h.engine.claim(M(h, "sam"), i)
    with pytest.raises(Invalid, match="does not pass") as no:      # held to what the list says of it: the owner is one line
        h.engine.complete(M(h, "sam"), i, {"owner": "Kim\nLee", "budget": "One.\nTwo."})
    assert no.value.problems == ["owner is short text, which is one line, and this runs over several."]
    h.engine.complete(M(h, "sam"), i, {"owner": "Kim", "budget": "One.\nTwo."})   # and a shape takes several lines unless the list says otherwise
    held = h.read_file(M(h, "sam"), made, read(h, made)["file"]["blob"])[0]
    assert mod(h).pptx_fill.field_words(held, lines=True) == {
        "title": "Moving the workshop", "owner": "Kim", "summary": "Already written", "Budget": "One.\nTwo."}
    new = h.add_file(M(h, "sam"), "Document", deck([shape("fill_title", line("[Project title]"))], template=True), "Deck.potx",
                     "application/vnd.openxmlformats-officedocument.presentationml.template")
    revise(h, tref)
    revise_document(h, docs["Deck"], file=new)
    out, rows = refresh(h, tref)                     # the shapes are gone from the deck: their rows are marked unused
    assert out["unused"] == 3 and rows["title"]["Remark"] == "" and rows["Budget"]["Remark"] == mod(h).field_definitions.UNUSED


def test_only_a_draft_templates_field_list_is_refreshed_and_a_row_with_nothing_in_it_lacks_a_definition(dms):
    h = dms
    tref, docs = template_of(h, Cover=[goal(), name()])
    refresh(h, tref)
    edit_list(h, tref, {(2, "What goes in it"): ""})           # a row that says nothing of what goes in it
    assert mod(h).field_definitions.report(h, tref)["undefined"] == ["intro__goal"]
    release(h, tref)
    with pytest.raises(Exception, match="The field list is refreshed while the template is a draft"):   # no run is started
        h.engine.start(M(h, "sam"), "dms-template-definitions", record=tref)
    with pytest.raises(ValueError, match="is not a draft, so its field list is not changed"):          # and the action says it too
        mod(h).field_definitions.act_refresh(h.engine, {"record": tref}, None, {}, M(h, "sam"))
    with pytest.raises(ValueError, match="Only a template has a field list"):
        mod(h).field_definitions.act_refresh(h.engine, {"record": docs["Cover"]}, None, {}, M(h, "sam"))


def test_a_date_may_be_given_with_its_time():
    check = packmod._load_module(Path(__file__).resolve().parents[1] / "modules" / "dms", "dms").lib.field_definitions.value_problems
    date = {"tag": "due", "kind": "date"}
    assert check(date, "2026-12-31T09:30") == [] and check(date, "2026-12-31") == []
    assert check(date, "2026-12-31 at noon") == ["due takes a date written like 2026-12-31, not '2026-12-31 at noon'."]
