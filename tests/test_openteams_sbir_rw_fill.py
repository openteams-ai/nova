"""Fixes of the re-walk of the SBIR submission, lane "fill": the analyst agent's skill (a missing fact is no reason to pass a chunk up),
the gaps comment of a person's hand-in, and the stand-in topic feed (a second month gets topics of its own)."""
import json
import re
from datetime import datetime

from test_dms_templates import document_xml, fake  # noqa: F401 - fake: a Collabora that reads and fills
from test_openteams_sbir import NOON, OVERLAY, batches, firm, history_comments  # noqa: F401  (the fixture and helpers shared with the batch tests)
from test_openteams_sbir_submission import (  # noqa: F401
    AGENT, PERSONS, _given_up, accepted, accepted_defined, analyst_leaving, chunks_of, comments_on, documents_of, fill_loop, left_of,
    package_docs, pf, read, running, states_of, word_field,
)


# ----------------------------------------------------------------------------------------------------------- the skill
def _instructions() -> str:
    skill = json.loads((OVERLAY / "skills" / "openteams-sbir-fill.json").read_text())
    return " ".join(skill["instructions"])


def test_the_fill_skill_says_missing_data_is_no_reason_to_escalate_and_a_field_carries_its_guidance():
    """The core prompt tells every agent to pass work up when data is missing; the skill must say that does not hold here, say what
    to do instead (leave the tag empty, list it in gaps), and name the guidance key of a field. Undo: take either
    "NOT A REASON TO ESCALATE" paragraph, or the word guidance, out of the skill and this fails."""
    text = _instructions()
    assert "MISSING DATA IS NOT A REASON TO ESCALATE" in text
    assert "TAG |" in text and "gaps" in text                                   # the empty value and where it is said
    assert "weak fit" in text                                                    # a topic that fits badly is no reason either
    assert "guidance key" in text and "template's own instructions" in text
    assert "A JUDGEMENT THE ORGANIZATION RESERVES TO ITS PEOPLE IS NOT A REASON TO ESCALATE EITHER" in text
    assert "a decision for the subject-matter expert" in text and "a price cap in the" in text   # left empty and named; a figure that is a fact is filled
    assert "only when the data contradicts itself or looks suspicious" in text                  # what a chunk is passed up for
    assert "only for these" not in text and "a price to quote, a claim about eligibility" in text.split("Escalate (set")[0]   # not in the escalate list


def test_the_fill_skill_says_to_cite_each_document_in_double_brackets_and_that_nova_takes_them_out():
    """The runner tells every agent with sources to cite in double brackets; the fill skill said the opposite. It now says the same, and
    that Nova takes the citations out of the words. Undo: put "Cite no document in a field's value" back and this fails."""
    text = _instructions()
    assert "After a value's words, name each document you used in double brackets, as TAG | The words. [[DOC-12]] [[DOC-31]]" in text
    assert "never make a citation part of a sentence" in text and "shows them beside the field" in text
    assert "nor anything in square brackets: the only square brackets a value may hold are its citations at its end" in text and "nor any brackets" not in text
    assert "Cite no document" not in text


# ------------------------------------------------------------------------------------------------- the gaps comment
def test_a_hand_in_s_gaps_comment_does_not_name_the_agent(firm):
    """The SME hands in an escalated chunk with a gap: the comment says what is still not known and names no agent. Undo: write the
    agent's heading for a person's hand-in too and this fails."""
    ref, iid = _given_up(firm)
    run = running(firm, ref)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member("chloe"))
    answers = firm.pack.standins["openteams-sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]["fields"]
    firm.engine.complete(firm.member("chloe"), iid, {"fields": answers, "gaps": "The second past project was not described."})
    handed = [n for n in comments_on(firm, ref) if "second past project" in n["body"]]
    assert len(handed) == 1 and "what is still not known" in handed[0]["body"]
    assert "agent" not in handed[0]["body"] and not handed[0].get("outside")                    # no agent's words: not marked as from outside
    assert handed[0]["by"].startswith("workflow:") and handed[0]["run"]                     # still written by the workflow


def test_the_analyst_agent_s_gaps_comment_still_names_the_agent_and_is_marked_as_from_outside(firm, monkeypatch):
    analyst_leaving(firm, monkeypatch, "pi_name", gaps="The principal investigator was not shown.")
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill_loop(firm, ref)
    said = [n for n in comments_on(firm, ref) if "principal investigator was not shown" in n["body"]]
    assert said and all("what the analyst agent could not establish" in n["body"] and n["outside"] for n in said)


# ------------------------------------------------------------------------------------------------- the stand-in feed
JANUARY = datetime(2027, 1, 1, 9, 0)


def collect_month(h, when):
    """The month's batch opened by the clock and collected from the stand-in; the batch's record."""
    h.engine._now = when
    h.engine.tick(when)
    h._lib.collect.collect(h, when)
    return [b for b in batches(h) if b["period"] == f"{when:%Y-%m}"][0]


def test_each_month_s_stand_in_topics_carry_their_own_numbers_so_a_second_month_is_not_empty(firm):
    """December keeps the bare numbers; January gets topics of its own, and the two the feed still offers from the month before are
    left out because December's batch holds them. Undo: give every month the same numbers and January comes out empty."""
    december = collect_month(firm, NOON)
    january = collect_month(firm, JANUARY)
    assert december["topic_count"] == 10 and december["left_out"] == 0
    assert january["topic_count"] == 8 and january["left_out"] == 2                    # this month's eight; the earlier two were held
    dec, jan = ({r["topic_number"] for r in b["topics"]} for b in (december, january))
    assert "DEMO-C01-01" in dec and not dec & jan                                         # no topic number is in both months
    assert all(n.startswith("DEMO-") for n in jan)
    sols = lambda b: {r["solicitation_number"] for r in b["topics"]}                      # noqa: E731
    assert not sols(december) & sols(january) - {"DEMO-DOE-2026-00"}


def test_a_feed_that_repeats_its_topics_from_month_to_month_still_leaves_out_what_an_earlier_batch_holds(firm, monkeypatch):
    """A real feed offers an open topic again every month: the second month's batch leaves it out, as it did before the stand-in
    numbered its months. Undo: stop leaving out what an earlier batch holds and the second batch is as full as the first."""
    same = firm._lib.standin.solicitations(NOON.date())
    monkeypatch.setattr(firm._lib.standin, "solicitations", lambda today: same)
    december = collect_month(firm, NOON)
    january = collect_month(firm, JANUARY)
    assert december["topic_count"] == 10 and january["topic_count"] == 0 and january["left_out"] == 10


# ----------------------------------------------------------------------------------------------- the documents a field came from
SHOWN = [{"doc": "d12", "ref": "Document/d12", "key": "DOC-12", "number": "", "title": "Past performance (invented)"},
         {"doc": "d31", "ref": "Document/d31", "key": "DOC-31", "number": "CAP-4", "title": "Capability statement (invented)"}]


def citing(firm, monkeypatch, cites: dict[int, str]) -> dict:
    """The stand-in analyst, except that it was shown two of the company's documents (DOC-12 and DOC-31, kept on its item as the hub
    does when a tool returns a passage) and that the tag at each position of ``cites`` ends its answer with that text. Returns what
    it saw of the first chunk of a Word document: ``{"tags": [...in the chunk's order], "document": ref}``."""
    real = firm.pack.standins["openteams-sbir-fill"]
    first: dict = {}

    def standin(ctx):
        item = ctx["item"]
        firm.db.items.update({"_id": item["id"]}, {"$set": {"sources_seen": {
            "since": item["step_started_at"], "step": item["step_id"], "calls": 2, "warmed": True, "docs": SHOWN}}})
        out = real(ctx)
        shown = ctx["context"]["provider:dms-next-to-fill"]
        name = ((firm.records.read(*shown["document"].split("/", 1)) or {}).get("file") or {}).get("name", "") if shown.get("document") else ""
        if not first and name.endswith(".docx"):
            first.update(tags=[str(t) for t in shown["tags"]], document=shown["document"])
        mine = bool(first) and shown["document"] == first["document"]
        lines = [f"{line} {cites[n]}" if mine and n in cites else line for n, line in enumerate(out["answer"]["fields"])]
        return {**out, "answer": {"fields": lines, "gaps": ""}}
    monkeypatch.setitem(firm.pack.standins, "openteams-sbir-fill", standin)
    return first


def submission_with(firm, monkeypatch, cites):
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    seen = citing(firm, monkeypatch, cites)
    fill_loop(firm, ref)
    return ref, seen


def words_of(firm, doc) -> str:
    """What each field of the Word document holds now, by tag."""
    lib = next(m for m in firm.pack.modules if m.id == "dms").module.lib
    return lib.templates._held_words(firm.db.get_file(read(firm, doc)["file"]["blob"])[0])


def form_helps(firm, doc) -> dict:
    """What the fill-in form of the draft says beside each field, by the field's tag."""
    lib = next(m for m in firm.pack.modules if m.id == "dms").module.lib
    got = lib.templates.act_document_fields(firm.engine, {"id": "run-form", "workflow_id": "an-edge", "record": doc, "started_by": "priya"},
                                            None, {"document": doc}, firm.member("priya"))
    names = {f["name"]: f["tag"] for f in got["fields"]}
    return {names[f["name"]]: f["help"] for f in got["form"]}


def test_an_answer_that_cites_two_documents_leaves_the_words_in_the_file_and_the_form_names_both(firm, monkeypatch, fake):
    """The analyst cites DOC-12 and, by its number, the capability statement (CAP-4, whose key is DOC-31): the Word file holds its
    words with no brackets, the fill-in form says "Filled by <the agent> from DOC-12 and DOC-31" beside the field and the history
    says so; a field that cited nothing says "no document named". Undo: leave the sources out of the call to fill_document in
    act_fill_document, or leave the citations in the words, and this fails."""
    fake()
    ref, seen = submission_with(firm, monkeypatch, {0: "[[DOC-12]] Moving the depot, and the yard [[CAP-4]].", 1: ""})
    cover, (first, second) = seen["document"], seen["tags"][:2]
    agent = firm.member("sbir-analyst")["name"]
    held = words_of(firm, cover)
    assert held[first].endswith("analyst. Moving the depot, and the yard.") and "[[" not in held[first]       # the stand-in's words, then the answer's
    helps = form_helps(firm, cover)
    assert helps[first].startswith(f"Filled by {agent} from DOC-12 and DOC-31: change it here if it is not right.")
    assert helps[second].startswith(f"Written by {agent}, no document named: change it here if it is not right.")
    said = history_comments(firm, cover, "priya")
    assert any(f"Filled by {agent} from DOC-12 and DOC-31:" in c for c in said)
    assert any(f"Written by {agent}, no document named:" in c for c in said)
    assert pf(firm).prefilled_of(read(firm, cover))[first] == "DOC-12 and DOC-31"


def test_a_key_the_analyst_was_not_shown_is_dropped_and_named_in_the_chunk_s_comment_not_refused(firm, monkeypatch):
    """The analyst cites DOC-12, which it was shown, and DOC-99 and SOP-77, which it was not: the answer is taken, only DOC-12 is kept as
    its source, and the comment on the submission names the two it dropped (and says nothing of DOC-12). Undo: keep every key that is
    cited, or leave the dropped ones out of the comment, and this fails."""
    ref, seen = submission_with(firm, monkeypatch, {0: "[[DOC-99]] Written from [[DOC-12]] and [[SOP-77]].", 1: "[[DOC-99]]"})
    cover, (first, second) = seen["document"], seen["tags"][:2]
    assert words_of(firm, cover)[first].endswith("analyst. Written from and.") and words_of(firm, cover)[second]   # taken, not refused
    sources = pf(firm).prefilled_of(read(firm, cover))
    assert sources[first] == "DOC-12" and sources[second] == ""
    said = [c["body"] for c in comments_on(firm, ref) if "not shown" in c["body"]]
    assert len(said) == 1 and "DOC-99" in said[0] and "SOP-77" in said[0] and "DOC-12" not in said[0]
    assert "[[" not in said[0]                                                                             # not a link to a document it never saw
    assert all(c["outside"] for c in comments_on(firm, ref) if "not shown" in c["body"])                   # the agent's words: marked as from outside


def test_a_long_list_of_keys_that_were_not_shown_is_named_up_to_twelve_and_then_counted(firm, monkeypatch):
    """A model citing twenty invented keys makes a note that names twelve and says how many more, not one as long as it likes. Undo:
    name every key (take the cut at MAX_LEFT_OUT out) and this fails."""
    ref, seen = submission_with(firm, monkeypatch, {0: " ".join(f"[[X-{n}]]" for n in range(20))})
    said = [c["body"] for c in comments_on(firm, ref) if "not shown" in c["body"]]
    assert len(said) == 1 and "X-0, X-1" in said[0] and "X-11" in said[0] and "X-12" not in said[0] and "and 8 more." in said[0]
    assert len(said[0]) < 600


def test_a_person_s_hand_in_keeps_its_old_words_in_the_history_and_never_says_no_document_was_named(firm):
    """The SME who takes the escalated step cites a document in their answers: the file holds the words with no brackets, the history
    says "Filled by <the person>", never "no document named", and no note about documents left out is written for them (a person's
    visit read none). Undo: pass the sources and the name for a person too and this fails."""
    ref, iid = _given_up(firm)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, running(firm, ref), None, firm.member("chloe"))
    answers = firm.pack.standins["openteams-sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]["fields"]
    firm.engine.complete(firm.member("chloe"), iid, {"fields": [f"{a} [[DOC-12]]" for a in answers], "gaps": ""})
    doc, name = shown["document"], firm.member("chloe")["name"]
    said = history_comments(firm, doc, "priya")
    assert any(f"Filled by {name}:" in c for c in said) and not any("no document named" in c for c in said)
    assert not [c for c in comments_on(firm, ref) if "not shown" in c["body"]]
    assert pf(firm).prefilled_by(read(firm, doc)) == {}
    from io import BytesIO
    from zipfile import ZipFile
    with ZipFile(BytesIO(firm.db.get_file(read(firm, doc)["file"]["blob"])[0])) as z:
        assert not any(b"[[" in z.read(n) for n in z.namelist() if n.endswith(".xml"))


def test_no_double_bracket_ever_reaches_a_file_whatever_the_answer_cites(firm, monkeypatch):
    """An answer may cite many ways: shown, not shown, with an alias bar, with a bracket left open or shut. Every Word file and
    workbook of the submission holds none of it. Undo: leave the stray-bracket sweep out of lift and this fails."""
    ref, seen = submission_with(firm, monkeypatch, {0: "Open [[DOC-12 stray", 1: "shut DOC-31]] stray", 2: "[[DOC-12|its words]] alias",
                                                    3: "[[ ]] empty [[[DOC-31]]] deep"})
    from io import BytesIO
    from zipfile import ZipFile
    for doc in documents_of(firm, ref):
        with ZipFile(BytesIO(firm.db.get_file(read(firm, doc)["file"]["blob"])[0])) as z:
            body = " ".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml"))
        assert "[[" not in body and "]]" not in body, doc
    assert all("[[" not in v for v in words_of(firm, seen["document"]).values())


def test_answers_of_lifts_the_citations_out_of_each_value_and_keeps_what_they_named_in_order():
    """``answers_of`` is pure text: the words come back on one line with no brackets and no space before the punctuation a citation
    followed; what was cited comes with it, once each. Undo: stop lifting and the brackets stay in the words."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sbir_fill_for_test", OVERLAY / "scripts" / "sbir_fill.py")
    mod = importlib.util.module_from_spec(spec)
    guards = importlib.util.spec_from_file_location("sbir_guards_for_test", OVERLAY / "scripts" / "sbir_guards.py")
    gmod = importlib.util.module_from_spec(guards)
    guards.loader.exec_module(gmod)
    import types
    mod.scripts = types.SimpleNamespace(sbir_guards=gmod)
    spec.loader.exec_module(mod)
    got, bad = mod.answers_of(["- a | Moves the depot [[DOC-12]], and later [[DOC-31]] [[DOC-12]].", "b |", "c | plain words", "no bar"])
    assert got == [("a", "Moves the depot, and later.", ["DOC-12", "DOC-31"]), ("b", "", []), ("c", "plain words", [])] and bad == ["no bar"]


# ------------------------------------------------------------------------------------- a template that defines its fields (dms 66)
GUARD = "openteams-sbir-fill"


def test_the_analyst_s_chunk_has_each_field_s_definition_and_leaves_out_the_fields_a_person_answers(firm):
    """Each field of each chunk is shown with what goes in it, its example, kind, limit and source, before its guidance; the fields the
    template says a person answers are in no chunk, and the form says how many there are. Undo: leave the definition off the field's
    line (or the person's fields in the chunk) and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    forms, tags = [], []
    for shown, _, _ in chunks_of(firm, ref):
        forms.append(shown["form"])
        tags += shown["tags"]
    assert tags == ["budget_note", "rate", "start", "abstract"] and not PERSONS & set(tags)
    form = "\n".join(forms)
    assert ('- rate: Rate (empty) — near: "Rate" — what goes in it: "The hourly rate in dollars." — example: "120" — kind: number — limit: 0 to 500'
            ' — source: "company documents" — guidance: "Rate: The hourly rate in dollars, numbers only."') in form
    assert 'what goes in it: "What the money is for, in a sentence." — example: "Mostly staff time." — kind: narrative — limit: 10 words' in form
    assert '— what goes in it: "What the work is and why it matters, in plain words." — example: "A short plain paragraph." — kind: narrative — limit: 12 words' in form
    assert "4 more fields of" in forms[0] and "for a person to answer: they are not listed here, and you leave them alone." in forms[0]


def test_an_answer_to_a_field_a_person_answers_is_refused_by_the_guard_and_never_written_by_the_action(firm):
    """An analyst that answers a person's field is told the template says a person answers it; if the answer still reaches the action, it is
    not written: the field is marked {REQUIRES INPUT} for the person. Undo: let the guard call it only "not shown", or have the action
    write what it is given for every tag, and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    guard = firm.pack.guards[GUARD]
    for shown, ctx, out in chunks_of(firm, ref):
        if "abstract" not in shown["tags"]:
            continue                                                                # the cover sheet's chunk: it holds the principal investigator
        asked = {**out, "fields": [*out["fields"], "pi_name | Dr. Invented Person"]}
        said = " ".join(guard(asked, ctx, firm))
        assert "the template says a person answers these fields" in said and "pi_name" in said and "were not shown" not in said
        run = running(firm, ref)
        firm.pack.actions["openteams.sbir-fill-document"](firm.engine, run, None, {"fields": asked["fields"], "gaps": ""},
                                                          firm.engine.automation_actor(run))
        assert states_of(firm, ref)[("Cover sheet", "pi_name")] == "marked"
        shown_in_red = word_field(firm, package_docs(firm, ref)["Cover sheet"], "pi_name")
        assert "Invented Person" not in shown_in_red and "{REQUIRES INPUT}" in shown_in_red
        break
    else:
        raise AssertionError("the cover sheet was never a chunk")


def test_an_answer_against_its_field_s_kind_or_limit_is_refused_naming_the_tag(firm):
    """An answer is held to the field's definition: a number within its range, a date, a text within its words; the refusal names the tag
    in words. What fits is let through. Undo: leave ``value_problems`` out of ``guard_fill`` and every refusal here is gone."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    guard = firm.pack.guards[GUARD]
    checked = set()
    for shown, ctx, out in chunks_of(firm, ref):
        answers = dict(line.split(" | ", 1) for line in out["fields"])

        def refused_for(tag, value):
            lines = [f"{t} | {value if t == tag else v}" for t, v in answers.items()]
            return " ".join(guard({"fields": lines, "gaps": ""}, ctx, firm))
        assert guard(out, ctx, firm) == []                                                  # what fits is let through
        if "rate" in answers:
            assert "rate takes a number, not '$150,000'" in refused_for("rate", "$150,000")
            assert "rate takes a number of at most 500, not 900" in refused_for("rate", "900")
            assert "start takes a date written like 2026-12-31, not 'next spring'" in refused_for("start", "next spring")
            assert refused_for("rate", "150") == "" or "rate takes" not in refused_for("rate", "150")
            checked.add("workbook")
        if "abstract" in answers:
            long = " ".join(["word"] * 13)
            assert "abstract takes at most 12 words, and this is 13" in refused_for("abstract", long)
            assert "abstract takes at most 12 words" not in refused_for("abstract", " ".join(["word"] * 12))
            checked.add("cover")
    assert checked == {"workbook", "cover"}


def test_a_person_s_fields_are_marked_and_named_in_the_gaps_comment_with_the_analyst_s_own_gaps(firm):
    """The first chunk's pass names the person's field of its own document ("for a person to answer: DOC-n: Approval") beside the analyst's
    gaps, and marks it; the documents the loop has not reached are left as they are until it ends. Undo: take ``person`` out of the
    comment, or mark the other documents' fields at every pass, and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    run = running(firm, ref)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member(AGENT))
    assert shown["document_key"] and shown["tags"] == ["budget_note"]                  # the budget note first: it has a person's field and more chunks follow
    ctx = {"context": {"provider:dms-next-to-fill": shown}}
    out = firm.pack.standins["openteams-sbir-fill"](ctx)["answer"]
    firm.pack.actions["openteams.sbir-fill-document"](firm.engine, run, None, {"fields": out["fields"], "gaps": "Nothing was shown of the note."},
                                                      firm.engine.automation_actor(run))
    key = shown["document_key"]
    said = [c["body"] for c in comments_on(firm, ref) if "Nothing was shown of the note." in c["body"]]
    assert len(said) == 1 and said[0].endswith(f"for a person to answer: {key}: Approval.")
    states = states_of(firm, ref)
    assert states[("Budget note", "approval")] == "marked"
    assert states[("Certifications", "signer")] == "guidance" and states[("Cover sheet", "pi_name")] == "guidance"      # not reached yet


def test_a_package_with_no_definitions_is_checked_and_filled_as_before(firm):
    """A template with no definitions workbook gives no definition and no person's count, the guard asks of an answer only what it always
    did (a sentence for a rate is no refusal), and the loop ends with no field marked for a person and nothing named. Undo: make the
    guard or the final pass act with no definitions and this fails."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    run = running(firm, ref)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member(AGENT))
    assert "person_left" not in shown and "what goes in it" not in shown["form"] and "for a person" not in shown["form"]
    ctx = {"context": {"provider:dms-next-to-fill": shown}}
    guard = firm.pack.guards[GUARD]
    assert guard({"fields": [f"{t} | $150,000 a year, in sentences." for t in shown["tags"]], "gaps": ""}, ctx, firm) == []
    fill_loop(firm, ref)
    assert left_of(firm, ref) == {} and not [c for c in comments_on(firm, ref) if "for a person to answer" in c["body"]]


def test_the_fill_skill_points_the_analyst_to_each_field_s_definition_and_keeps_the_prose_list_as_the_fallback():
    """The skill names what a definition holds (what goes in it, example, kind, limit, choices, source), says to leave alone the fields the
    template says a person answers, and still lists the judgements reserved to people for a template with no definitions. Undo: take the
    definition paragraph, or the fallback list, out of the skill and this fails."""
    text = _instructions()
    assert "each field's line says so after its title: what goes in it, an example, its kind" in text and "its limit" in text
    assert "its choices and its source" in text and "Nova refuses an answer that does not fit" in text
    assert "The fields the template says a person answers are not in your chunk: leave them alone" in text
    assert "When no definition is shown" in text and "a price to quote, a claim about eligibility, or a legal or security statement" in text


def test_the_overlay_names_the_group_that_starts_refreshing_a_template_s_field_list(firm):
    """The overlay's access settings give the Start of ``dms-template-definitions`` to document-author (who sends a template for review), so
    a person of that group can start it. Undo: take the Start list out of ``pack.json`` and this fails."""
    pack = json.loads((OVERLAY / "pack.json").read_text())
    assert pack["access"]["workflows"]["dms-template-definitions"] == {"start": ["document-author"]}
    assert pack["access"]["workflows"]["dms-template"]["exits"]["send"] == ["document-author"]
    assert firm.workflow("dms-template-definitions")[0].id == "dms-template-definitions"


# ------------------------------------------------------------------------------------------------ figures the analyst draws (dms 69)
PLAN = {"kind": "chart", "source": {"type": "gantt", "title": "Work plan (invented)", "tasks": [{"name": "Survey", "start": 1, "end": 3}]}}


def drawing(firm, monkeypatch, figures: dict, docref: str):
    """The stand-in analyst that also hands in ``figures`` when the chunk is of the document ``docref``."""
    real = firm.pack.standins["openteams-sbir-fill"]

    def standin(ctx):
        out = real(ctx)
        if ctx["context"]["provider:dms-next-to-fill"].get("document") == docref:
            out = {**out, "answer": {**out["answer"], "figures": json.dumps(figures)}}
        return out
    monkeypatch.setitem(firm.pack.standins, "openteams-sbir-fill", standin)


def picture_template(firm, ref):
    """Give the submission's first Word document a picture field (fig_plan) beside its fields; returns the document's ref."""
    from test_dms_templates import docx, para, sdt
    docref = next(r for r in documents_of(firm, ref) if (read(firm, r).get("file") or {}).get("name", "").endswith(".docx"))
    doc = read(firm, docref)
    old = firm.db.get_file(doc["file"]["blob"])[0]
    xml = document_xml(old)
    new = xml.replace("</w:body>", para(sdt(99, "fig_plan", "Plan", "picture", "Insert the plan")) + "</w:body>", 1) if "</w:body>" in xml else xml
    import io, zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(old)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in zin.namelist():
            z.writestr(n, new if n == "word/document.xml" else zin.read(n))
    att = firm.add_file(firm.member("priya"), "Document", out.getvalue(), doc["file"]["name"], doc["file"].get("type") or "application/octet-stream")
    firm.update_record(firm.member("priya"), docref, {"file": att})
    return docref


def test_a_figure_the_analyst_hands_in_is_drawn_into_the_documents_picture_field_beside_its_words(firm, monkeypatch, fake):
    """Undo: leave ``figures`` out of the write step's params, or out of act_fill_document, and the field stays empty and this fails."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = picture_template(firm, ref)
    drawing(firm, monkeypatch, {"fig_plan": PLAN}, docref)
    fill_loop(firm, ref)
    doc = read(firm, docref)
    assert [f["tag"] for f in json.loads(doc["figures"])] == ["fig_plan"]
    data = firm.db.get_file(doc["file"]["blob"])[0]
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(data))
    assert any("Work plan (invented)" in z.read(n).decode() for n in z.namelist() if n.endswith(".svg"))
    assert words_of(firm, docref)                                           # and the words were written too


def test_a_refused_figure_leaves_the_words_written_and_is_named_in_a_comment_for_a_person(firm, monkeypatch, fake):
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = picture_template(firm, ref)
    drawing(firm, monkeypatch, {"fig_plan": {"kind": "photo", "source": "x"}}, docref)
    fill_loop(firm, ref)
    doc = read(firm, docref)
    assert not doc.get("figures") and any(v for v in words_of(firm, docref).values())   # the words are there, no figure is
    assert any("Its figures were not drawn, for a person to make: Figure fig_plan:" in c.get("body", c.get("text", str(c))) for c in comments_on(firm, ref))
    # the step's summary says what the comment holds: the figures, not fields for a person (there are none here)
    said = json.dumps(list(firm.db.events.find({})), default=str)
    assert "The figures left for a person are a comment on the submission." in said
    assert "The fields for a person to answer are a comment" not in said


# ------------------------------------------------------------------------------------------- the company's bid workbook (#269)
# An invented workbook of the shape the real one has: one header row and one record a row, a verification status on each past
# performance row, and the rules in a Read Me. Every value is made up.
FACTS_TITLE = "Bid workbook (invented)"
PROFILE_ROWS = [["Legal name", "Acme Boats Ltd (invented)", "2026-11-01", ""], ["Registration number", "REG-0042 (invented)", "2026-11-01", ""]]
COMPLIANCE_ROWS = [["Insurance", "Yes", "certificate on file"], ["Export licence", "Unknown", "not looked up"], ["Facility clearance", "", "no word yet"]]
PAST_HEAD = ["ID", "Client", "Project", "Verification status", "Proposal-ready"]
PAST_ROWS = [["PP-1", "Harbour Authority (invented)", "Dock survey", "Verified", "Yes"],
             ["PP-2", "Gap Client (invented)", "Gap project", "Gap", "No"],
             ["PP-3", "Unverified Client (invented)", "Unverified project", "Unverified", "No"],
             ["PP-4", "Paper Client (invented)", "Paper project", "Verify paper", "Yes"],
             ["PP-5", "Blank Client (invented)", "Blank project", "", "No"]]
CAP_HEAD = ["Tag", "Proof", "Past performance rows", "Metrics"]
CAP_ROWS = [["survey", "We surveyed docks (invented).", "PP-1", "12 docks"], ["gapclaim", "We did the gap thing (invented).", "PP-2", ""],
            ["mixed", "We did two things (invented).", "PP-2, PP-4", ""], ["unbacked", "We did an unbacked thing (invented).", "", ""]]
README_ROWS = [["Citing", "Cite a past project only by its ID (invented rule)."], ["Never say", "Never say the company is the largest (invented rule)."]]


def facts_workbook(h, past=PAST_ROWS, past_head=PAST_HEAD, title=FACTS_TITLE, name_it=True):
    """The invented bid workbook as a released Document of the firm, named by the setting unless ``name_it`` is False."""
    from conftest import make_doc
    from test_dms_facts import tabs_book
    from test_openteams_sbir import release
    lib = next(m.module for m in h.pack.modules if m.id == "dms").lib
    data = tabs_book(lib, [("Company Profile", ["Field", "Value", "Last verified", "Notes"], PROFILE_ROWS),
                           ("Compliance", ["Item", "Status", "Detail"], COMPLIANCE_ROWS), ("Past Performance", past_head, past),
                           ("Capability Statements", CAP_HEAD, CAP_ROWS), ("Go No-Go Rules", ["Rule", "Weight"], [["Hard stop", "5"]]),
                           ("Read Me", ["Section", "Text"], README_ROWS)])
    who = h.member("priya")
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    space = next(s for s in h.records.search("DocumentSpace", limit=None) if s["name"] == "SBIR Documents")
    d = make_doc(h, who, {"title": title, "keeper": "priya", "owned_by": {"reference": f"DocumentSpace/{space['id']}"},
                          "file": h.add_file(who, "Document", data, "bid.xlsx", mime)})
    ref = f"Document/{d['id']}"
    release(h, ref, "priya", "ethan")
    if name_it:
        local = h.db.get_setting("organization_local", {}) or {}
        h.db.set_setting("organization_local", {**local, "dms": {"facts_workbook": title}})
    return ref


def given(h, ref):
    return h.pack.providers["openteams-sbir-facts"](h.engine, running(h, ref), None, h.member(AGENT))


def everything(got: dict) -> str:
    return "\n".join(str(got.get(k, "")) for k in ("profile", "compliance", "past_performance", "capability_statements", "rules"))


def test_a_chunk_is_given_the_two_short_tabs_whole_and_the_workbook_s_own_rules_and_what_is_not_established_is_unknown(firm):
    """Company Profile and Compliance reach the fill whole, a compliance item with no status as Unknown (never Yes), and the Read Me's
    rules come from the workbook. Undo: leave the Read Me out of the provider, or show an empty status as it is, and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    book = facts_workbook(firm)
    got = given(firm, ref)
    assert got["found"] and got["key"] == firm.key_of(book) and got["revision"] is not None
    assert "Legal name (Value: Acme Boats Ltd (invented)" in got["profile"] and "Registration number (Value: REG-0042 (invented)" in got["profile"]
    assert "Insurance (Status: Yes; Detail: certificate on file)" in got["compliance"]
    assert "Export licence (Status: Unknown" in got["compliance"] and "Facility clearance (Status: Unknown; Detail: no word yet)" in got["compliance"]
    assert "Never say the company is the largest (invented rule)" in got["rules"] and "Cite a past project only by its ID" in got["rules"]
    assert "Hard stop" not in everything(got)                                                  # a tab this fill has no use for is not given
    assert "never Yes" in got["note"]


def test_gap_and_unverified_past_performance_never_reach_a_chunk_nor_the_claims_that_rest_on_them(firm):
    """A past performance row marked Gap, Unverified or with no status is never given, and a capability claim is given only while a
    row that is given backs it (one with no backing is left out). Undo: let any other status through (give every row), and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    text = everything(given(firm, ref))
    for gone in ("PP-2", "Gap Client", "PP-3", "Unverified Client", "PP-5", "Blank Client", "gapclaim", "unbacked"):
        assert gone not in text, gone
    assert "PP-1" in text and "Harbour Authority (invented)" in text and "survey (Proof: We surveyed docks (invented).; Past performance rows: PP-1" in text


def test_a_verify_paper_row_reaches_the_chunk_marked_and_so_does_a_claim_it_backs(firm):
    """A row marked Verify paper is given with the mark that tells the analyst to flag it; a claim backed by it shows only the row that
    is given, also marked. Undo: drop the mark from the row (or the claim), and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    got = given(firm, ref)
    marks = [line for line in got["past_performance"].splitlines() if line.startswith("- [VERIFY PAPER")]
    assert len(marks) == 1 and "PP-4" in marks[0] and "Paper Client (invented)" in marks[0]
    assert got["past_performance"].count("VERIFY PAPER") == 1                                    # the verified row carries no mark
    mixed = next(line for line in got["capability_statements"].splitlines() if "mixed" in line)
    assert mixed.startswith("- [VERIFY PAPER") and "Past performance rows: PP-4" in mixed and "PP-2" not in mixed
    assert "VERIFY PAPER" not in next(line for line in got["capability_statements"].splitlines() if "survey" in line)


def test_a_past_performance_tab_with_no_verification_column_gives_nothing_of_it(firm):
    """Without a verification column no row can be shown to be verified, so none is given, and a claim has no row behind it either.
    Undo: give every row when the column is missing, and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm, past=[[r[0], r[1], r[2], r[4]] for r in PAST_ROWS], past_head=["ID", "Client", "Project", "Proposal-ready"])
    got = given(firm, ref)
    assert got["found"] and got["past_performance"] == "" and got["capability_statements"] == ""
    assert "Legal name" in got["profile"]


def test_nothing_is_given_when_no_workbook_is_named_or_none_is_released(firm):
    """With no workbook named, or one named that no document carries, the provider says it found none. Undo: take the
    "found is None" return out of the provider and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    book = facts_workbook(firm, name_it=False)
    assert given(firm, ref) == {"found": False}
    local = firm.db.get_setting("organization_local", {}) or {}
    firm.db.set_setting("organization_local", {**local, "dms": {"facts_workbook": "No such workbook"}})
    assert given(firm, ref) == {"found": False}
    assert book


def test_every_fill_chunk_s_context_holds_the_workbook_s_facts_and_the_skill_says_not_to_search_for_them_again(firm):
    """The fill step's context names the provider, so the analyst's own view of its item holds the facts; the skill says they are given.
    Undo: take the provider out of the step's context (or the sentence from the skill), and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    run = running(firm, ref)
    analyst = firm.member(AGENT)
    from test_openteams_sbir import item_for
    item = item_for(firm, run, "fill")
    firm.engine.claim(analyst, item)
    seen = firm.engine.context(analyst, item)["context"]["provider:openteams-sbir-facts"]
    assert seen["found"] and "REG-0042 (invented)" in seen["profile"] and "PP-4" in seen["past_performance"] and "PP-2" not in everything(seen)
    text = _instructions()
    assert "your context also holds its facts, the same at every chunk, so do not search for them again" in text.replace("  ", " ")
    assert "VERIFY PAPER" in text and "never Yes" in text
