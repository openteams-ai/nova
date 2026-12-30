"""The Word template a batch is made from (an invented monthly summary template, built in code, released in the tests' set-up by two different
people) and the batch's own Word file made from its latest released revision: the fields Nova
knows filled, the analyst's words in the template's places, and the plain document written as before, said in words, when there is
no released template. The submission template (the package each accepted topic becomes) is loaded by a person, not made here."""
import io
import re
import zipfile

import pytest

from nova import filetext, schema
from builders import sbir as ob
from builders.sbir import sbir_code, sbir_org
from conftest import private_to
from test_dms_templates import fake  # noqa: F401  (a fake Collabora: dms's own check of a template reads its fields through it)
from test_sbir import (AGENT, FakeSbir, NOON, accept, assign_topics, batches, company_documents, decide, file_of, history_comments,
                                 kept, note_of, opened, read, ref_of, release, released_submission_template, reviewed, run_of, said_by,
                                 sbir_gov, signed_meanings, words_of, word)  # noqa: F401  (firm: the test organization)
from test_sbir import firm  # noqa: F401

SUMMARY = "SBIR monthly summary template"
NO_SUMMARY = f"No released {SUMMARY}, so the review was written as a plain document."


def dms(h):
    """The document control module's lib/ as it runs in this hub."""
    return next(m for m in h.pack.modules if m.id == "dms").module.lib


def tpl(h):
    return sbir_code(h).templates


def held(h, ref):
    """What each fill-in field of the record's Word file holds now (its words, by tag; a field still showing guidance is left out)."""
    return {k: v for k, v in dms(h).templates._held_words(file_of(h, ref)).items() if k != "nova_note" and ":" not in k}   # a table row's fields are no template field


def states(h, ref):
    return {f["key"]: f["state"] for f in dms(h).package_fields.file_fields(file_of(h, ref), "docx")}


def templates_of(h):
    return sorted((d for d in h.records.search("Document", limit=None) if d.get("template")), key=lambda d: d["title"])


def bytes_of(h, rec):
    return h.db.get_file(rec["file"]["blob"])[0]


@pytest.fixture
def org(monkeypatch, fake):
    fake()
    return sbir_org(monkeypatch)


@pytest.fixture
def templated(firm):
    """The firm with the summary template released, as the tests' set-up leaves it, the company's documents written first (released documents
    of the firm's stop ``company_documents`` writing them, and the analyst would find no fit) and the submission template loaded
    (accepting a batch makes a submission from it, and is refused with none)."""
    company_documents(firm)
    made = ob.make_released(firm, firm._lib.config.settings(firm))
    assert [m["released"] for m in made] == [True]
    released_submission_template(firm)
    return firm


def draft_review(h, ref, body="The month in short.\n\n## Fit\n\n| Topic | Recommended |\n|---|---|\n| DEMO-C01-01 | yes |\n\nLast words.", **more):
    """The analyst's review written into the batch's Word file again (a redraft), as the workflow's own action does."""
    params = {"body": body, "assessments": [], "agent": "SBIR analyst agent", **more}
    return h.pack.actions["sbir.write-draft"](h.engine, run_of(h, ref, "sbir-batch"), None, params, h.member("priya"))


# ------------------------------------------------------------------------------------------------------- the two templates
def test_the_test_organization_has_the_summary_template_released_by_someone_who_did_not_keep_it_and_it_passes_the_template_check(org):
    from dmstree import ref as ref_of_record
    got = templates_of(org)
    assert [d["title"] for d in got] == [SUMMARY]
    space = next(s for s in org.records.search("Space", limit=None) if s["name"] == "SBIR Templates")
    assert not [f for f in org.records.search("DocumentFolder", limit=None) if f["title"] == "Templates"]   # no folder: it sits in the space
    (d,) = got
    assert d["status"] == "released" and d["revision"] == 1 and d["owned_by"]["reference"] == f"Space/{space['id']}" and not d.get("parent")
    who = [by for by, _ in signed_meanings(org, ref_of_record(d))]
    assert len(who) == 1 and who[0] != d["keeper"]                          # nobody released what they kept
    lib = dms(org)
    data = bytes_of(org, d)
    assert d["file"]["name"].endswith(".docx") and zipfile.ZipFile(io.BytesIO(data)).testzip() is None
    assert lib.template_check.file_problems(data, "dotx") == []             # the upload check of a template
    assert lib.templates.template_problems(org, d) == []                   # it is one that can be filled
    found = lib.templates.read_fields(data, "docx")
    assert found["skipped"] == []
    assert [f["tag"] for f in found["fields"]] == ["month", "topic_count", "programs", "lead", "date", "topics", "summary", "review"]
    assert all(f["guidance"] for f in found["fields"])


def test_the_summary_template_is_never_a_document_another_template_holds(org):
    """What a set of documents to make others from (a Template) holds is released one by one (dms 108) and may carry the same title."""
    from dmstree import doc, ref as ref_of_record, release as release_whole, template
    (own,) = templates_of(org)
    holder = template(org, "priya", "Another pack", own["owned_by"]["reference"])
    inside = doc(org, "priya", SUMMARY, holder, ("Summary.docx", bytes_of(org, own)), template=True)
    release_whole(org, ref_of_record(holder), who="priya", controller="ethan")
    assert read(org, ref_of_record(inside))["status"] == "released"
    assert [d["id"] for d in tpl(org).candidates(org, SUMMARY)] == [own["id"]]


def test_the_title_of_the_template_is_a_setting_with_a_default_and_there_is_no_proposal_template_setting(firm):
    cfg = firm._lib.config.settings(firm)
    assert cfg["summary_template"] == SUMMARY and "proposal_template" not in cfg
    firm.db.set_setting("organization_local", {"sbir": {**firm.organization["sbir"], "summary_template": "Our monthly report"}})
    cfg = firm._lib.config.settings(firm)
    assert cfg["summary_template"] == "Our monthly report"
    assert tpl(firm).titles(firm) == {"summary": "Our monthly report"}


def test_a_place_takes_a_body_of_headings_paragraphs_and_a_table_and_a_field_alone_in_its_line_is_still_a_place(firm):
    """document control's fill_place, as a Word file Collabora saved the template leaves it (its place handed back as plain text)."""
    lib = dms(firm)
    data = ob.monthly_summary(firm)
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    plain = re.sub(r'(<w:sdt><w:sdtPr><w:alias w:val="Review"/><w:tag w:val="review"/><w:id w:val="\d+"/><w:showingPlcHdr/>)(</w:sdtPr><w:sdtContent>)<w:p>(.*?)</w:p>(</w:sdtContent></w:sdt>)',
                   r"<w:p>\1<w:text/>\2\3\4</w:p>", xml)
    assert plain != xml
    for name, file in (("block", data), ("plain text", lib.office_flip.rewrite(data, {"word/document.xml": plain.encode()}))):
        made = lib.word_write.fill_place(file, "review", "Intro.\n\n## Why\n\n- one\n- two\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\nEnd.")
        text = filetext.text_of(made, "x.docx", lib.word_write.DOCX)
        assert "Intro." in text and "Why" in text and "one" in text and "End." in text and "The analyst's review, once" not in text, name
        assert b"<w:tbl>" in zipfile.ZipFile(io.BytesIO(made)).read("word/document.xml")
        assert {f["key"]: f["state"] for f in lib.package_fields.file_fields(made, "docx")}["review"] == "filled"
    with pytest.raises(lib.office_flip.OfficeError, match="no place named"):
        lib.word_write.fill_place(data, "nothing", "x")


# --------------------------------------------------------------------------------------------------------- the batch
def test_a_batch_s_review_draft_is_made_from_the_monthly_template_with_its_fields_and_the_review_in_its_place(templated):
    ref = reviewed(templated)
    b = read(templated, ref)
    words = words_of(templated, ref)
    got = held(templated, ref)
    assert got["month"] == "December 2026" and got["topic_count"] == str(b["topic_count"]) and got["lead"] == "Priya Singh"
    assert got["programs"] == "SBIR, STTR"
    assert "Why, topic by topic" in got["review"] and "SBIR monthly summary" in words
    assert states(templated, ref)["summary"] == "guidance" and states(templated, ref)["date"] == "guidance"   # they wait for the close
    assert states(templated, ref)["review"] == "filled" and "nova_note" in states(templated, ref)
    assert note_of(templated, ref).startswith("Drafted by SBIR analyst agent on 2026-12-01 from the agencies' own words")
    assert words.index("Drafted by") < words.index("SBIR monthly summary")            # the note first
    assert "Made as a copy, of revision 1." in " ".join(history_comments(templated, ref))
    tpl = next(ref_of("Document", d) for d in templates_of(templated) if d["title"] == SUMMARY)
    assert schema.ref_of(b["made_from"]) == tpl and SUMMARY not in " ".join(history_comments(templated, ref))   # its page links to it, its history names none
    assert not b.get("programs")                                                           # the close's mark is not written by a draft
    assert read(templated, ref)["status"] == "draft"


def test_keeping_the_review_writes_the_topics_table_in_the_templates_topics_place_between_the_fields_and_the_summary(templated):
    """The monthly summary template's ``topics`` place takes the table (sbir.write-table): it reads after the date,
    before the summary and the review; its place stays, found by its tag, now holding words."""
    ref = reviewed(templated)
    assert states(templated, ref)["topics"] == "guidance"                           # a draft: the place still shows its guidance
    decide(templated, "priya", ref, "sbir-batch", "look", "keep")
    assert "topics" not in states(templated, ref) and "with a drop-down to choose" not in words_of(templated, ref)   # holds the table (so it is no field to fill)
    xml = zipfile.ZipFile(io.BytesIO(file_of(templated, ref))).read("word/document.xml").decode()
    at = lambda tag: xml.index(f'w:val="{tag}"')   # noqa: E731
    assert at("date") < at("topics") < xml.index("<w:tbl>") < at("summary") < at("review")
    assert xml.count("<w:tbl>") >= 1 and xml.index("<w:tbl>") < xml.index('w:val="assignee:DEMO-C01-01"')
    assert xml.count("<w:dropDownList") == len(read(templated, ref)["topics"])


def test_a_second_run_in_the_month_has_its_label_in_its_word_file_in_the_review_draft_and_at_the_close(templated):
    first = reviewed(templated)
    templated.engine.start(templated.member("priya"), "sbir-batch")          # by hand: the month's second run
    second = ref_of("SbirBatch", next(b for b in batches(templated) if b["run"] == 2))
    assert held(templated, first)["month"] == "December 2026"
    draft_review(templated, second)
    assert held(templated, second)["month"] == "December 2026-2"                         # the review draft
    b = read(templated, second)
    assert templated._lib.templates.batch_values(templated, b)["month"] == "December 2026-2"
    assert templated._lib.summary.values_for(templated, b, "accepted", {}, {})["month"] == "December 2026-2"   # the close's summary fields
    assert templated._lib.summary.values_for(templated, read(templated, first), "accepted", {}, {})["month"] == "December 2026"


def test_the_close_fills_the_summary_fields_and_the_counts_come_right(templated):
    ref = reviewed(templated)
    decide(templated, "priya", ref, "sbir-batch", "look", "keep", comment="Start with the DOE topics")
    assign_topics(templated, ref, {"DEMO-C01-01": "ethan", "DEMO-N02-01": "chloe"})
    accept(templated, ref)
    b = read(templated, ref)
    assert b["status"] == "released"
    words = words_of(templated, ref)
    got = held(templated, ref)
    assert "Monthly summary" not in words                                              # no section is put in: the fields are filled
    assert got["month"] == "December 2026" and got["topic_count"] == str(b["topic_count"]) and got["programs"] == b["programs"] == "SBIR, STTR"
    assert got["date"] == "2026-12-01" and got["lead"] == "Priya Singh"
    keys = {p["topic_number"]: templated.key_of(ref_of("SbirPackage", p)) for p in templated.records.search("SbirPackage", limit=None)}
    assert set(keys) == {"DEMO-C01-01", "DEMO-N02-01"}
    recommended = sum(1 for r in b["topics"] if r.get("pursue") is True)
    assert recommended == 3
    assert got["summary"] == (f"The analyst recommended {recommended} of the {b['topic_count']} topics it assessed, and Priya Singh kept the "
                              f"review, noting: “Start with the DOE topics”. Priya Singh accepted the batch and assigned 2 topics: "
                              f"{keys['DEMO-C01-01']} (DEMO-C01-01) to Ethan Bouchard; {keys['DEMO-N02-01']} (DEMO-N02-01) to Chloe Campbell.")
    assert not any(r["reason"] and r["reason"] in got["summary"] for r in b["topics"])   # never the analyst's own words
    assert "Why, topic by topic" in got["review"]                                       # the kept review is where it was
    assert all(s == "filled" for s in states(templated, ref).values())
    assert note_of(templated, ref).startswith("Drafted by SBIR analyst agent") and "kept by Priya Singh" in note_of(templated, ref)
    assert "The month's summary, written when the batch closed." in history_comments(templated, ref)
    blob = read(templated, ref)["file"]["blob"]
    write = templated.pack.actions["sbir.write-summary"]
    again = write(templated.engine, run_of(templated, ref, "sbir-batch"), None, {"how": "accepted"}, templated.member("priya"))
    assert again["written"] is False and read(templated, ref)["file"]["blob"] == blob   # written once


def test_a_person_s_words_in_a_summary_field_stay_when_the_batch_closes(templated):
    ref = kept(templated)
    data = dms(templated).package_fields.fill_file(file_of(templated, ref), "docx", {"summary": "The lead's own words."})[0]
    att = templated.add_file(templated.member("priya"), "SbirBatch", data, "edited.docx", word(templated).DOCX)
    templated.update_record(templated.member("priya"), ref, {"file": att})
    assign_topics(templated, ref, {"DEMO-C01-01": "ethan"})
    accept(templated, ref)
    got = held(templated, ref)
    assert got["summary"] == "The lead's own words." and got["date"] == "2026-12-01"


def test_a_batch_with_no_topics_gets_the_template_with_its_summary_fields_filled(templated, monkeypatch):
    sbir_gov(templated, monkeypatch, FakeSbir({}), agencies=["DOE"])
    templated.engine._now = NOON
    templated.engine.start(templated.member("priya"), "sbir-batch")
    for _ in range(2):
        templated._lib.collect.collect(templated, NOON)
    (b,) = batches(templated)
    ref = ref_of("SbirBatch", b)
    b = read(templated, ref)
    assert b["status"] == "released" and b["topic_count"] == 0 and b["programs"] == "None"
    got = held(templated, ref)
    assert got["month"] == "December 2026" and got["topic_count"] == "0" and got["programs"] == "None" and got["date"] == "2026-12-01"
    assert got["summary"] == "No new topics were found this month, so there was nothing to review or assign."
    assert got["review"] == "No topics were reviewed this month."
    assert note_of(templated, ref) == "Written by Nova on 2026-12-01 when the batch closed."
    assert "Made as a copy, of revision 1." in " ".join(history_comments(templated, ref))
    assert said_by(templated, ref, "none-summary").endswith("Made as a copy, of revision 1.")


def test_a_later_batch_of_a_month_with_nothing_new_does_not_say_the_month_had_no_topics(templated, monkeypatch):
    sbir_gov(templated, monkeypatch, FakeSbir({}), agencies=["DOE"])
    templated.engine._now = NOON
    for _ in range(2):
        templated.engine.start(templated.member("priya"), "sbir-batch")
    for _ in range(4):                                   # one batch at a time
        templated._lib.collect.collect(templated, NOON)
    first, second = (held(templated, ref_of("SbirBatch", b)) for b in sorted(batches(templated), key=lambda b: b["run"]))
    assert first["summary"].startswith("No new topics were found this month,") and first["review"] == "No topics were reviewed this month."
    assert second["summary"] == "No new topics were found since the month's batch before this one, so there was nothing to review or assign."
    assert second["review"] == "No topics were reviewed in this batch."


def test_a_new_released_revision_is_used_next_time_and_a_draft_revision_is_not(templated):
    ref = reviewed(templated)
    t = next(d for d in templates_of(templated) if d["title"] == SUMMARY)
    tref = ref_of("Document", t)
    keeper, controller = t["keeper"], "ethan" if t["keeper"] != "ethan" else "priya"
    lib = dms(templated)
    renamed = lib.office_flip.rewrite(bytes_of(templated, t), {"word/document.xml": zipfile.ZipFile(io.BytesIO(bytes_of(templated, t))).read(
        "word/document.xml").replace(b"SBIR monthly summary", b"Monthly report two")})
    templated.update_record(templated.member(keeper), tref, {"status": "draft", "revision_reason": "A new look"}, comment="A new look")   # Revise
    att = templated.add_file(templated.member(keeper), "Document", renamed, "SBIR monthly summary template.docx", word(templated).DOCX)
    templated.update_record(templated.member(keeper), tref, {"file": att})
    assert read(templated, tref)["status"] == "draft"
    draft_review(templated, ref)                                                       # the revision is still a draft: revision 1 is used
    assert "Monthly report two" not in words_of(templated, ref) and "SBIR monthly summary" in words_of(templated, ref)
    assert "Made as a copy, of revision 1." in " ".join(history_comments(templated, ref))
    release(templated, tref, keeper, controller)
    assert read(templated, tref)["revision"] == 2
    draft_review(templated, ref)                                                       # released: the next one is made from it
    words = words_of(templated, ref)
    assert "Monthly report two" in words and "Last words." in words
    assert "Made as a copy, of revision 2." in " ".join(history_comments(templated, ref))
    assert held(templated, ref)["month"] == "December 2026"


def test_with_no_released_template_the_plain_document_is_written_and_the_note_says_why(firm):
    ref = reviewed(firm)
    words = words_of(firm, ref)
    assert "Why, topic by topic" in words and "SBIR monthly summary" not in words and not held(firm, ref)   # a plain document, as before
    assert note_of(firm, ref).startswith("Drafted by SBIR analyst agent on 2026-12-01")
    assert NO_SUMMARY in " ".join(history_comments(firm, ref))
    got = draft_review(firm, ref)
    assert got["summary"].endswith(NO_SUMMARY) and read(firm, ref)["status"] == "draft"
    # a template that is only a draft is none either, and it is made once
    made = tpl(firm).make_drafts(firm, firm.member("priya"), firm._lib.config.settings(firm))
    assert [m["title"] for m in made] == [SUMMARY]
    assert draft_review(firm, ref)["summary"].endswith(NO_SUMMARY)


def test_closing_a_plain_batch_still_puts_the_summary_section_after_its_note_and_with_no_file_says_why(firm, monkeypatch):
    released_submission_template(firm)                                                  # (a batch is accepted only with a template for its submissions)
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    accept(firm, ref)
    words = words_of(firm, ref)
    assert words.count("Monthly summary") == 1 and "Month: December 2026" in words and not held(firm, ref)
    sbir_gov(firm, monkeypatch, FakeSbir({}), agencies=["DOE"])
    firm.engine._now = NOON.replace(month=2)
    firm.engine.start(firm.member("priya"), "sbir-batch")
    for _ in range(8):          # the stand-in's three Agency records are asked one after the other
        firm._lib.collect.collect(firm, NOON.replace(month=2))
    (b,) = [x for x in batches(firm) if x["period"] == "2027-01" or x["topic_count"] == 0]
    ref = ref_of("SbirBatch", b)
    assert "No topics were reviewed" not in words_of(firm, ref) and "Monthly summary" in words_of(firm, ref)
    assert "No released SBIR monthly summary template, so the summary was written as a plain document." in " ".join(history_comments(firm, ref))


# ------------------------------------------------------------------------------------------------------ the upgrade
def test_no_upgrade_makes_a_template_and_a_draft_is_no_template_yet(firm):
    """The upgrade that once made the summary template as a draft is gone: an install and an upgrade add no records, and a person
    loads the organization's own Word file."""
    uid = "sbir-4-templates"
    assert uid not in firm.pack.upgrades and not templates_of(firm)
    assert firm.run_pack_upgrades() == [] and not templates_of(firm)
    # a draft (made by hand) is no template yet: the review is written plain, saying so, until a person has it released
    made = tpl(firm).make_drafts(firm, firm.member("priya"), firm._lib.config.settings(firm))
    assert [m["title"] for m in made] == [SUMMARY]
    ref = reviewed(firm)
    assert NO_SUMMARY in " ".join(history_comments(firm, ref))


def sbir_space(h, name):
    return next((s for s in h.records.search("Space", limit=None) if s["name"] == name), None)


def test_the_test_organization_keeps_the_templates_in_their_own_private_space_and_each_month_s_batch_in_the_documents_space(org):
    roles = sorted(sbir_code(org).config.SBIR_ROLES)
    templates, documents = sbir_space(org, "SBIR Templates"), sbir_space(org, "SBIR Documents")
    assert templates and documents and templates["id"] != documents["id"]
    for space, more in ((templates, []), (documents, ["sbir-researcher", "sbir-reviewer"])):   # the work's space is reached by the researcher and the reviewer agents too
        assert private_to(org, space) == ([], sorted([*roles, *more]))   # the templates are read by no more people than the work
    assert [d["owned_by"]["reference"] for d in templates_of(org)] == [f"Space/{templates['id']}"]
    org.engine.start(org.member("priya"), "sbir-batch")
    (batch,) = [b for b in org.records.search("SbirBatch", limit=None)]
    assert org.owner_chain(batch)[-1] == f"Space/{documents['id']}"      # the month's batch is filed in SBIR Documents
    assert not [d for d in org.records.search("Document", limit=None) if d["id"] == batch["id"] and d.get("template")]
    assert org.owner_chain(templates_of(org)[0])[-1] == f"Space/{templates['id']}"


def test_making_the_templates_makes_the_private_templates_space_when_it_is_not_there(firm):
    assert sbir_space(firm, "SBIR Templates") is None and sbir_space(firm, "SBIR Documents")
    cfg = firm._lib.config.settings(firm)
    assert cfg["templates_space"] == "SBIR Templates" and cfg["space"] == "SBIR Documents"
    made = tpl(firm).make_drafts(firm, firm.member("priya"), cfg)
    assert [m["kind"] for m in made] == ["summary"]
    space = sbir_space(firm, "SBIR Templates")
    assert private_to(firm, space) == ([], sorted(sbir_code(firm).config.SBIR_ROLES))
    assert all(d["owned_by"]["reference"] == f"Space/{space['id']}" and not d.get("parent") for d in templates_of(firm))
    assert not firm.records.search("DocumentFolder", limit=None)                   # no Templates folder
    assert [s["name"] for s in firm.records.search("Space", limit=None)].count("SBIR Templates") == 1
    assert tpl(firm).make_drafts(firm, firm.member("priya"), cfg) == []              # and not made twice


def test_the_templates_space_takes_the_name_the_settings_give(firm):
    firm.db.set_setting("organization_local", {"sbir": {**firm.organization["sbir"], "templates_space": "Forms"}})
    tpl(firm).make_drafts(firm, firm.member("priya"), firm._lib.config.settings(firm))
    assert sbir_space(firm, "Forms") and not sbir_space(firm, "SBIR Templates")
    assert all(d["owned_by"]["reference"] == f"Space/{sbir_space(firm, 'Forms')['id']}" for d in templates_of(firm))


def test_a_template_kept_elsewhere_by_its_title_is_found_and_not_made_again(firm):
    """An organization whose template still sits in a Templates folder of the documents space keeps working: it is found by title."""
    priya, space = firm.member("priya"), sbir_space(firm, "SBIR Documents")
    folder = firm.create_record(priya, "DocumentFolder", {"title": "Templates", "owned_by": {"reference": f"Space/{space['id']}"}})
    where = {"reference": f"DocumentFolder/{folder['id']}"}
    old = firm.create_record(priya, "Document", {"title": SUMMARY, "owned_by": where, "parent": where, "template": True, "keeper": "priya"})
    assert [d["id"] for d in tpl(firm).candidates(firm, SUMMARY)] == [old["id"]]
    assert tpl(firm).make_drafts(firm, priya, firm._lib.config.settings(firm)) == []   # found by its title: nothing is made, no space either
    assert sbir_space(firm, "SBIR Templates") is None


def test_a_template_the_organization_already_has_is_not_made_again_by_the_upgrade(firm):
    cfg = firm._lib.config.settings(firm)
    first = tpl(firm).make_drafts(firm, firm.member("priya"), cfg, {"summary": firm.member("ethan")})
    assert [m["kind"] for m in first] == ["summary"] and [d["keeper"] for d in templates_of(firm)] == ["ethan"]
    assert tpl(firm).make_drafts(firm, firm.member("priya"), cfg) == []


def test_the_analyst_s_step_context_lists_neither_the_summary_template_nor_the_submission_template(templated):
    """The summary template and the submission template's documents are released and in force, but they are forms: the analyst's
    sources (for its review and for its fill) leave them out, and a search for a phrase only they hold finds nothing."""
    from nova import sources
    h = templated
    found = {t["title"]: f"Document/{t['id']}" for t in templates_of(h)}
    assert set(found) == {SUMMARY}
    forms = {d["title"]: f"Document/{d['id']}" for d in h.records.search("Document", limit=None) if d["title"] == "Technical volume"}
    assert forms                                                                  # the submission template's document is there to be left out
    for wid, step in (("sbir-batch", "review"), ("sbir-submission", "fill")):
        specs = h.workflow(wid)[0].step(step).sources
        docs = sources.resolve(h, specs)
        assert docs and not {d["ref"] for d in docs} & {*found.values(), *forms.values()}   # the company's documents are read, the forms are not
        assert not {d["title"] for d in docs} & {SUMMARY, "Technical volume", "SBIR monthly summary template.docx"}
        got = sources.search_specs(h, h.member("priya"), specs, "monthly summary template fill-in fields month topic_count")
        assert not {x.get("ref") for x in got["hits"]} & set(found.values())
        got = sources.search_specs(h, h.member("priya"), specs, "Technical objectives")
        assert not {x.get("ref") for x in got["hits"]} & set(forms.values())


def test_a_batch_kept_before_with_words_only_in_its_body_is_still_read_for_a_review(firm):
    """Documents lost their body (dms 57): an older batch with no Word file has its words in its stored record only."""
    review = firm._lib.providers._review_text
    assert "Old review words." in review(firm, {"resourceType": "SbirBatch", "id": "x", "body": "Old review words."})
    assert review(firm, {"resourceType": "SbirBatch", "id": "x"}) == ""


def test_a_submission_of_a_batch_made_from_the_summary_template_is_given_the_review_s_own_summary_and_its_topic_s_section_not_the_table(templated):
    h = templated
    ref = reviewed(h)
    draft_review(h, ref, title="Lanterns and kettles", body=(
        "A quiet month: lanterns, kettles and one barge.\n\n### DEMO-C01-01: Lantern tools\n\nThe lantern section says heron.\n\n"
        "### DEMO-C01-02: Kettle sensors\n\nThe kettle section says walrus.\n\n### DEMO-N02-01: Barge pipelines\n\nThe barge section says pelican."))
    decide(h, "priya", ref, "sbir-batch", "look", "keep")
    assign_topics(h, ref, {"DEMO-C01-01": "ethan", "DEMO-N02-01": "chloe"})
    accept(h, ref)
    words = words_of(h, ref)
    assert "SBIR monthly summary" in words and "Machine learning for noisy sensor data in energy systems" in words    # made from the template: the table of every topic is in it
    assert "assigned 2 topics" in words                                                                           # and the accept note names the topics assigned
    sub = next(p for p in h.records.search("SbirPackage", limit=None) if p["topic_number"] == "DEMO-C01-01")
    got = h.pack.providers["sbir-kept-review"](h.engine, run_of(h, f"SbirPackage/{sub['id']}", "sbir-submission", status="running"),
                                                         None, h.member(AGENT))
    assert got["found"] and "whole" not in got and "heron" in got["section"] and "walrus" not in got["section"] and "pelican" not in got["section"]
    assert "A quiet month: lanterns, kettles and one barge." in got["summary"] and "Lanterns and kettles" in got["summary"]   # the review's own words of the month
    for other in ("DEMO-C01-02", "DEMO-N02-01", "Machine learning for noisy sensor data", "Research data pipelines", "assigned 2 topics", "Chloe"):
        assert other not in got["summary"] and other not in got["section"]           # no other topic's number or title, no table row, no accept note
