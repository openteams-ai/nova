"""The company's bid workbook in an SBIR submission (#269): the fields whose definitions name one of its facts are filled when the
submission's documents are made, from the revision in force then, and what the analyst is given of the workbook names the facts it holds
and the rows left out for room. The overlay is the one ``test_openteams_sbir`` builds and the workbook the invented one of
``test_openteams_sbir_rw_fill``: every value is made up and nothing here calls a model."""
import json

from conftest import M, item_for
from dmstree import decide as dms_decide, doc, release
from nova.agents.runner import CONTEXT_CHARS, fit_context, run_all_local
from test_dms_facts import tabs_book
from test_dms_templates import dotx, para, sdt
from test_openteams_sbir import AGENT, OVERLAY, REQUIRES, firm, quiet, space_page  # noqa: F401 - firm: the fixture
from test_openteams_sbir_agency_templates import A, B, navy  # noqa: F401 - navy: the fixture (the agencies the topics are given)
from test_openteams_sbir_rw_fill import FACTS_TITLE, PAST_ROWS, PROFILE_ROWS, facts_workbook, given
from test_openteams_sbir_submission import DEF_HEAD, WF, accepted_defined, comments_on, decide, fill_loop, package_docs, read, running, word_field
from test_openteams_sbir_template_missing import NASA, NAVY, accept_only, batch_of, ref_of_sub, stage

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORM = [("agency", "Agency", "Company Profile / Legal name"),              # Nova knows it from the topic: a fact never takes its place
        ("company", "Company", "Company Profile / Legal name"), ("reg_number", "Registration number", "company profile / registration  number"),
        ("office", "Head office", "Company Profile / Head office"),       # the workbook has no such row
        ("theme", "Theme", "the topic")]


def lib_of(h):
    return next(m.module for m in h.pack.modules if m.id == "dms").lib


def company_form(h, ref):
    """A template's documents: one form whose definitions name facts of the bid workbook (``FORM``)."""
    doc(h, "priya", "Company form", ref, ("Company form.dotx", dotx(*[para(f"{title}: ", sdt(i, tag, title))
                                                                      for i, (tag, title, _) in enumerate(FORM, start=1)])))
    rows = [[tag, title, f"The {title.lower()}.", None, "short text", None, None, "yes", "agent", source] for tag, title, source in FORM]
    sheet = lib_of(h).xlsx_write.workbook([{"header": c} for c in DEF_HEAD], rows)
    h.update_record(M(h, "priya"), ref, {"field_definitions": h.add_file(M(h, "priya"), "Template", sheet, "definitions.xlsx", XLSX)})


def form_template(h, agency, title):
    """The released Phase I template of an agency, made of the company form."""
    t = h.create_record(h.member("priya"), "SbirTemplate", {"title": title, "owned_by": {"reference": f"DocumentSpace/{space_page(h)['id']}"},
                                                              "keeper": "priya", "agency": {"reference": agency}, "phase": "I"})
    company_form(h, f"SbirTemplate/{t['id']}")
    release(h, f"SbirTemplate/{t['id']}", who="priya", controller="ethan")


def states(h, ref):
    return {f["key"]: f["state"] for f in lib_of(h).package_fields.document_fields(h, read(h, package_docs(h, ref)["Company form"]))}


def history(h, ref):
    return " ".join(str(e.get("data")) for e in h.db.events.find({"subject": ref}))


# ------------------------------------------------------------------------------------------------ filled when the documents are made
def test_a_submission_s_documents_are_made_with_the_facts_their_definitions_name_and_no_chunk_asks_for_them(firm, monkeypatch):
    """Before the analyst is asked anything, the two fields that name a fact hold it, each document saying which workbook and revision it
    came from. What Nova knows of the topic stays, though its definition names a fact too, and a fact that is not there is left. Undo:
    take ``facts.fill_package`` out of ``act_use_template`` (nothing is filled), or call it before ``known_values`` (the agency is the fact)."""
    asked, inner = [], firm.pack.standins["openteams-sbir-fill"]
    monkeypatch.setitem(firm.pack.standins, "openteams-sbir-fill", lambda ctx: asked.append(json.dumps(ctx["context"]["provider:dms-next-to-fill"])) or inner(ctx))
    book = facts_workbook(firm)
    ref = accepted_defined(firm, build=company_form)["DEMO-C01-01"]
    form = package_docs(firm, ref)["Company form"]
    assert stage(firm, ref) != "drafting" and not asked                                        # made, and nobody has filled anything yet
    assert "Acme Boats Ltd (invented)" in word_field(firm, form, "company") and "REG-0042 (invented)" in word_field(firm, form, "reg_number")
    assert "Energy" in word_field(firm, form, "agency") and "Acme" not in word_field(firm, form, "agency")
    assert states(firm, ref) == {"agency": "filled", "company": "filled", "reg_number": "filled", "office": "guidance", "theme": "guidance"}
    named = f"{firm.key_of(book)} revision {read(firm, book)['revision']}"
    assert f"Filled by Nova from {named}: Company, Registration number." in history(firm, form)
    held = lib_of(firm).package_fields.still_filled(firm, form, read(firm, form))              # what the fill-in form says beside each field
    assert held["company"] == held["reg_number"] == {"from": named, "by": "Nova"} and held["agency"]["from"] != named
    fill_loop(firm, ref)
    assert asked and '"office"' in asked[0] and not [a for a in asked if '"company"' in a or '"reg_number"' in a]
    assert REQUIRES not in word_field(firm, form, "company") and "Acme Boats Ltd (invented)" in word_field(firm, form, "company")


def test_with_no_bid_workbook_a_submission_is_made_as_before_and_says_nothing_of_one(firm):
    ref = accepted_defined(firm, build=company_form)["DEMO-C01-01"]
    assert states(firm, ref) == {"agency": "filled", "company": "guidance", "reg_number": "guidance", "office": "guidance", "theme": "guidance"}
    assert not [c for c in comments_on(firm, ref) if "workbook" in c["body"]]


def test_a_fact_changed_later_reaches_the_next_submission_and_not_one_already_made(navy):
    """The Navy topic's documents are made from the workbook's first revision; the NASA one waits for a template while the workbook is
    revised, and is made from the second. Undo: fill from the workbook as it is now at every chunk, or remember the first one read."""
    h, _, nav = navy
    book = facts_workbook(h)
    form_template(h, nav, "Navy Phase I")
    accept_only(h, batch_of(h, {A: NAVY, B: NASA}))
    first, second = ref_of_sub(h, A), ref_of_sub(h, B)
    assert stage(h, second) == "template-missing" and "REG-0042 (invented)" in word_field(h, package_docs(h, first)["Company form"], "reg_number")
    priya = M(h, "priya")
    rows = [["Legal name", "Acme Boats Ltd (invented)", "", ""], ["Registration number", "REG-0099 (invented)", "", ""]]
    was = read(h, book)["revision"]
    h.update_record(priya, book, {"status": "draft", "revision_reason": "A new registration"})
    data = tabs_book(lib_of(h), [("Company Profile", ["Field", "Value", "Last verified", "Notes"], rows)])
    h.update_record(priya, book, {"file": h.add_file(priya, "Document", data, "bid.xlsx", XLSX)})
    h.update_record(priya, book, {"status": "review"})
    dms_decide(h, book, "approve", "ethan", workflow="dms-document")
    now = read(h, book)["revision"]
    nasa = next(a for a in h.records.search("Agency", limit=None) if a["identifier"] == "NASA")
    form_template(h, f"Agency/{nasa['id']}", "NASA Phase I")
    decide(h, "priya", second, WF, "pick", "check-again")
    old, new = package_docs(h, first)["Company form"], package_docs(h, second)["Company form"]
    assert now != was and "REG-0099 (invented)" in word_field(h, new, "reg_number") and f"from {h.key_of(book)} revision {now}" in history(h, new)
    assert "REG-0042 (invented)" in word_field(h, old, "reg_number") and f"from {h.key_of(book)} revision {was}" in history(h, old)


def test_a_bid_workbook_that_cannot_be_read_is_said_on_the_submission_whose_documents_are_still_made(firm, monkeypatch):
    """Undo: leave the comment out of ``act_use_template`` and the SME is never told why the company's fields are empty."""
    book = facts_workbook(firm)

    def unreadable(data, **limits):
        raise ValueError("it is not a workbook")
    monkeypatch.setattr(lib_of(firm).xlsx_write, "read_tables", unreadable)
    ref = accepted_defined(firm, build=company_form)["DEMO-C01-01"]
    assert states(firm, ref)["company"] == "guidance" and states(firm, ref)["agency"] == "filled"
    (said,) = [c["body"] for c in comments_on(firm, ref) if "workbook" in c["body"]]
    assert said.startswith(f"Nova: The facts workbook {firm.key_of(book)} could not be read, so no field was filled from it")


def test_a_bid_workbook_the_sme_may_not_read_fills_nothing(firm, monkeypatch):
    """The documents are the SME's to work in, so only what they may read goes in them. Undo: hand ``facts.fill_package`` no reader."""
    book = facts_workbook(firm)
    folders = lib_of(firm).folders
    inner = folders.may_read_record
    monkeypatch.setattr(folders, "may_read_record", lambda hub, actor, r, rec: not (r == book and actor["id"] == "ethan") and inner(hub, actor, r, rec))
    ref = accepted_defined(firm, build=company_form)["DEMO-C01-01"]
    assert read(firm, ref)["sme"] == "ethan" and states(firm, ref)["company"] == "guidance" and states(firm, ref)["agency"] == "filled"


# ------------------------------------------------------------------------------------------------ what the analyst is given of it
def test_the_facts_it_holds_are_named_whole_where_the_analyst_searches_with_its_context_cut_to_fit(firm, monkeypatch):
    """The analyst searches before it answers, with its context cut to a size: the workbook's long texts lose their end there, and only a
    name tells it which facts it need not look for. A profile row with no value is not named. Undo: take ``names`` out of the provider."""
    import test_openteams_sbir_rw_fill as rw
    rows = [[f"Fact {n}", f"value {n} (invented)", "2026-11-01", "a note on where it was looked up " * 6] for n in range(30)] + [["Empty fact", "", "", ""]]
    monkeypatch.setattr(rw, "PROFILE_ROWS", rows)
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    analyst = firm.member(AGENT)
    if stage(firm, ref) != "filling":
        run_all_local(firm, log=quiet)
    item = item_for(firm, running(firm, ref), "fill")
    firm.engine.claim(analyst, item)
    context = firm.engine.context(analyst, item)["context"]
    whole = {**context, "provider:openteams-sbir-topic": {"topic": "the topic's text " * 1200}, "provider:openteams-sbir-kept-review": {"section": "words " * 3000}}
    got = fit_context(whole, CONTEXT_CHARS)["provider:openteams-sbir-facts"]
    assert "(cut: the first" in got["profile"] and "Fact 29" not in got["profile"]              # what is left of the tab says nothing of its end
    assert got["names"] == [f"Fact {n}" for n in range(30)] + ["Insurance", "Export licence", "Facility clearance"]
    text = " ".join(json.loads((OVERLAY / "skills" / "openteams-sbir-fill.json").read_text())["instructions"])
    assert "names lists them, also where their texts are cut" in text


def test_a_row_left_out_for_room_is_named_and_one_that_is_withheld_is_not(firm, monkeypatch):
    """A tab that does not fit says which of its rows may still be used, so a withheld one that a search finds is not taken for one of them.
    Undo: say only how many rows are left out."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm, past=[*PAST_ROWS, ["PP-6", "Late Client (invented)", "Late project", "Verified", "Yes"]])
    facts = firm._lib.facts
    monkeypatch.setattr(facts, "CAPS", {**facts.CAPS, facts.PAST: 130, facts.CAPABILITY: 10})
    got = given(firm, ref)
    assert got["past_performance"].startswith("- PP-1 (")
    assert got["past_performance"].endswith("(2 more rows may be used but do not fit here: PP-4 (VERIFY PAPER), PP-6. The search over the documents can find them)")
    assert "survey, mixed (VERIFY PAPER)" in got["capability_statements"] and "gapclaim" not in got["capability_statements"]
    assert not [gone for gone in ("PP-2", "PP-3", "PP-5") if gone in json.dumps(got)]
    assert "neither shown nor named here is not to be cited, also when a search finds it" in got["note"]
    monkeypatch.setattr(facts, "CAPS", {**facts.CAPS, facts.PROFILE: 90})
    assert given(firm, ref)["profile"].endswith("(1 more rows are not shown here: the search over the documents can find them)") and len(PROFILE_ROWS) == 2


def test_the_agent_that_improves_a_submission_rests_no_change_on_a_row_to_check_against_the_paper():
    """It is given the same facts and has no note to flag a row with. Undo: take the sentence out of its skill."""
    step = next(w for s in json.loads((OVERLAY / "workflows" / f"{WF}.json").read_text())["state"] for w in s.get("work") or [] if w["id"] == "improve")
    skill = json.loads((OVERLAY / "skills" / "openteams-sbir-improve.json").read_text())
    text = " ".join(skill["instructions"])
    assert "provider:openteams-sbir-facts" in step["context"] and "notes" not in {o["name"] for o in skill["output"]}
    assert "follow the rules and the note given with them. Rest no change on a row marked VERIFY PAPER" in text
    assert FACTS_TITLE not in text
