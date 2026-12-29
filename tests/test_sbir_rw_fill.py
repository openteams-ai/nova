"""Fixes of the re-walk of the SBIR submission, lane "fill": the analyst agent's skill (a missing fact is no reason to pass a chunk up),
the gaps comment of a person's hand-in, and the stand-in topic feed (a second month gets topics of its own). And the fill rule
(#363, #360): a field is left empty only when what the analyst was shown does not give the answer, every field left empty says why in
the document itself, and one closing comment counts what is left for a person."""
import importlib.util
import json
import re
import types
from datetime import datetime

from conftest import prepared
from test_dms_templates import document_xml, fake  # noqa: F401 - fake: a Collabora that reads and fills
from test_sbir import NOON, MODULE, batches, firm, history_comments  # noqa: F401  (the fixture and helpers shared with the batch tests)
from test_sbir_submission import (  # noqa: F401
    AGENT, PERSONS, _given_up, accepted, accepted_defined, analyst_leaving, chunks_of, comments_on, documents_of, fill_loop, left_of,
    package_docs, pf, read, running, states_of, word_field,
)
from dmslib import filecomments
from nova.fields import ONCE


# ----------------------------------------------------------------------------------------------------------- the skill
def _instructions() -> str:
    skill = json.loads((MODULE / "skills" / "sbir-fill.json").read_text())
    return " ".join(skill["instructions"])


def test_the_fill_skill_says_missing_data_is_no_reason_to_escalate_and_a_field_carries_its_guidance():
    """The core prompt tells every agent to pass work up when data is missing; the skill must say that does not hold here, say what
    to do instead (leave the tag empty and say why in a note), and name the guidance key of a field. Undo: take either
    "NOT A REASON TO ESCALATE" paragraph, or the word guidance, out of the skill and this fails."""
    text = _instructions()
    assert "MISSING DATA IS NOT A REASON TO ESCALATE" in text
    assert "TAG |" in text and "say in a note what is missing and where you looked" in text   # the empty value and where it is said
    assert "weak fit" in text                                                    # a topic that fits badly is no reason either
    assert "guidance key" in text and "template's own instructions" in text
    assert "neither is a field that needs a person's decision" in text
    assert "only when the data contradicts itself or looks suspicious" in text                  # what a chunk is passed up for


def test_the_fill_skill_keeps_no_kind_of_field_from_an_answer_the_documents_give_and_says_that_over_the_general_rule():
    """The core prompt tells every agent not to make the judgements reserved to people. The skill no longer keeps a commitment, an
    eligibility claim or a choice of person for a person: it says a field is left empty only when what was shown does not give the
    answer, names those kinds, says it holds over that general rule, and asks for one note for each question and no remark in a
    value. Undo: put the "A JUDGEMENT THE ORGANIZATION RESERVES TO ITS PEOPLE" paragraph back, or take the new one out, and
    this fails."""
    text = _instructions()
    assert "A JUDGEMENT THE ORGANIZATION RESERVES" not in text and "judgements the organization reserves" not in text
    assert "a decision for the subject-matter expert" not in text
    assert "A FIELD IS LEFT EMPTY ONLY WHEN WHAT YOU WERE SHOWN DOES NOT GIVE THE ANSWER. When it does give the answer, write it" in text
    assert ("whatever kind of field it is: a commitment, a certification, an eligibility, legal or security statement, or a choice "
            "of person included.") in text
    assert "This holds here over any general rule you were given about judgements reserved to people: you sign nothing" in text
    assert "one answer is supported and no other" in text and "name the candidates in its note" in text
    assert "Never guess" in text and "Never fill a number the documents do not give" in text
    assert "TAG, TAG | kind | the words" in text and all(f" {k}: " in text for k in ("missing", "decision", "check"))
    assert "Every tag you left empty is in exactly one missing or decision line" in text
    assert "it never mentions the topic's text, the template, the documents, the draft, or its own length" in text
    assert "Remarks go in notes, never in a value" in text
    assert "gaps is only for what concerns the chunk as a whole" in text
    assert not [p for p in ("name it in gaps", "name the missing fact in gaps", "facts listed in gaps", "In gaps, say what you could not")
                if p in text]
    out = {o["name"]: o for o in json.loads((MODULE / "skills" / "sbir-fill.json").read_text())["output"]}
    assert out["notes"]["type"] == "list" and not out["notes"].get("required")


def test_the_fill_skill_asks_each_note_to_be_where_a_reader_can_start_from():
    """A person takes up each blank from its note: a "missing" one ends with what would settle it, a "decision" one with one
    question answerable in a sentence, with the candidates; one note covers the blanks that wait on the same question and only
    those. The skill promises nothing about what happens after an answer. Undo: take any of these out of the notes paragraph."""
    text = _instructions()
    assert "where you looked, and end with what would settle it." in text
    assert ("end with one clear question the reader can answer in a sentence, with the candidates when there are some.") in text
    assert "The fields that wait on the same question share one line" in text
    assert "and only those: fields that wait on different questions get separate lines." in text
    assert "DOC-12 shows two CVs that fit: Ana Roy and Ben Cole. Which of them?" in text
    assert "A current rate sheet would settle it." in text
    assert not re.search(r"\b(you|the agent|Nova) will (reply|answer|fill)\b", text)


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
    answers = firm.pack.standins["sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]["fields"]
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


@prepared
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
    real = firm.pack.standins["sbir-fill"]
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
        return {**out, "answer": {**out["answer"], "fields": lines}}
    monkeypatch.setitem(firm.pack.standins, "sbir-fill", standin)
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
    return {names[f["name"]]: f["help"] for f in got["form"] if not f.get("hidden")}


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
    assert pf(firm).still_filled(firm, cover, read(firm, cover))[first]["from"] == "DOC-12 and DOC-31"


def test_a_key_the_analyst_was_not_shown_is_dropped_and_named_in_the_chunk_s_comment_not_refused(firm, monkeypatch):
    """The analyst cites DOC-12, which it was shown, and DOC-99 and SOP-77, which it was not: the answer is taken, only DOC-12 is kept as
    its source, and the comment on the submission names the two it dropped (and says nothing of DOC-12). Undo: keep every key that is
    cited, or leave the dropped ones out of the comment, and this fails."""
    ref, seen = submission_with(firm, monkeypatch, {0: "[[DOC-99]] Written from [[DOC-12]] and [[SOP-77]].", 1: "[[DOC-99]]"})
    cover, (first, second) = seen["document"], seen["tags"][:2]
    assert words_of(firm, cover)[first].endswith("analyst. Written from and.") and words_of(firm, cover)[second]   # taken, not refused
    sources = pf(firm).still_filled(firm, cover, read(firm, cover))
    assert sources[first]["from"] == "DOC-12" and sources[second]["from"] == ""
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
    answers = firm.pack.standins["sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]["fields"]
    firm.engine.complete(firm.member("chloe"), iid, {"fields": [f"{a} [[DOC-12]]" for a in answers], "gaps": ""})
    doc, name = shown["document"], firm.member("chloe")["name"]
    said = history_comments(firm, doc, "priya")
    assert any(f"Filled by {name}:" in c for c in said) and not any("no document named" in c for c in said)
    assert not [c for c in comments_on(firm, ref) if "not shown" in c["body"]]
    assert not any(v["by"] for v in pf(firm).still_filled(firm, doc, read(firm, doc)).values())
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
    spec = importlib.util.spec_from_file_location("sbir_fill_for_test", MODULE / "lib" / "fill.py")
    mod = importlib.util.module_from_spec(spec)
    guards = importlib.util.spec_from_file_location("sbir_guards_for_test", MODULE / "lib" / "guards.py")
    gmod = importlib.util.module_from_spec(guards)
    guards.loader.exec_module(gmod)
    import types
    mod.lib = types.SimpleNamespace(guards=gmod)
    spec.loader.exec_module(mod)
    got, bad = mod.answers_of(["- a | Moves the depot [[DOC-12]], and later [[DOC-31]] [[DOC-12]].", "b |", "c | plain words", "no bar"])
    assert got == [("a", "Moves the depot, and later.", ["DOC-12", "DOC-31"]), ("b", "", []), ("c", "plain words", [])] and bad == ["no bar"]


# ------------------------------------------------------------------------------------- a template that defines its fields (dms 66)
GUARD = "sbir-fill"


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
        firm.pack.actions["sbir.fill-document"](firm.engine, run, None, {"fields": asked["fields"], "gaps": ""},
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


def test_a_person_s_fields_are_marked_with_a_comment_in_the_document_and_not_listed_on_the_submission(firm):
    """The first chunk's pass marks the person's field of its own document and the document holds a comment at it; the submission's
    comment says the analyst's own gaps and lists no field, and the documents the loop has not reached are left as they are. Undo:
    fill without ``notes`` in ``act_fill_document``, put the list back into the comment, or mark the other documents' fields at
    every pass, and this fails."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    run = running(firm, ref)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member(AGENT))
    assert shown["document_key"] and shown["tags"] == ["budget_note"]                  # the budget note first: it has a person's field and more chunks follow
    ctx = {"context": {"provider:dms-next-to-fill": shown}}
    out = firm.pack.standins["sbir-fill"](ctx)["answer"]
    firm.pack.actions["sbir.fill-document"](firm.engine, run, None, {"fields": out["fields"], "notes": [],
                                                      "gaps": "Nothing was shown of the note."}, firm.engine.automation_actor(run))
    said = [c["body"] for c in comments_on(firm, ref) if "Nothing was shown of the note." in c["body"]]
    assert len(said) == 1 and said[0].endswith("Nothing was shown of the note.")
    assert not [c for c in comments_on(firm, ref) if "for a person to answer" in c["body"] or c["body"].startswith("Filling is done")]
    assert len(file_comments(firm, shown["document"])) == 1                            # at the person's field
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


def test_the_fill_skill_points_the_analyst_to_each_field_s_definition_and_keeps_no_field_back_without_one():
    """The skill names what a definition holds (what goes in it, example, kind, limit, choices, source) and says to leave alone the
    fields the template says a person answers; with no definition shown, no kind of field is kept for a person. Undo: take the
    definition paragraph out of the skill, or list the judgements reserved to people again, and this fails."""
    text = _instructions()
    assert "each field's line says so after its title: what goes in it, an example, its kind" in text and "its limit" in text
    assert "its choices and its source" in text and "Nova refuses an answer that does not fit" in text
    assert "The fields the template says a person answers are not in your chunk: leave them alone" in text
    assert "give no line and no note for them" in text
    assert "When no definition is shown, no kind of field is kept for a person" in text


# ------------------------------------------------------------------------------------- why a field is left, in the document (#360)
def _module():
    """``lib/fill.py`` on its own, for what it does with text and a form alone."""
    def load(name, as_name):
        spec = importlib.util.spec_from_file_location(as_name, MODULE / "lib" / f"{name}.py")
        return spec, importlib.util.module_from_spec(spec)
    guards_spec, guards = load("guards", "sbir_guards_alone")
    guards_spec.loader.exec_module(guards)
    spec, mod = load("fill", "sbir_fill_alone")
    mod.lib = types.SimpleNamespace(guards=guards)
    spec.loader.exec_module(mod)
    return mod


def _form(*tags, by="agent"):
    ctx = {"context": {"provider:dms-next-to-fill": {"tags": list(tags), "form": "Document S-1 (invented)."}}}
    return {**ctx, "by": {"id": "someone", "kind": by}}


def test_notes_of_reads_the_tags_the_kind_and_the_words_and_is_tolerant_of_a_missing_kind():
    """Tags by comma or semicolon, the kind in any case; with no kind (or another word) the rest is the words, "missing" when a tag
    of the line is empty and "check" when none is; a citation stays as its key and no "@" is left. Undo: require the kind, or keep
    the words' brackets or "@", and this fails."""
    got, bad = _module().notes_of(["- pi_name, pi_title | Decision | Who leads it? [[DOC-12]] shows two, ask @dana.",
                                   "rate; start | The rate card | and the calendar do not say.",
                                   "abstract | Claims a first; verify it.",
                                   "`eligibility` | **check** | The statement commits the firm.",
                                   "signer | missing", "no bar here", "two words | missing | x"], empty={"rate"})
    assert got == [{"keys": ["pi_name", "pi_title"], "kind": "decision", "words": "Who leads it? DOC-12 shows two, ask dana."},
                   {"keys": ["rate", "start"], "kind": "missing", "words": "The rate card | and the calendar do not say."},
                   {"keys": ["abstract"], "kind": "check", "words": "Claims a first; verify it."},
                   {"keys": ["eligibility"], "kind": "check", "words": "The statement commits the firm."},
                   {"keys": ["signer"], "kind": "missing", "words": ""}]
    assert bad == ["no bar here", "two words | missing | x"]
    assert [n["kind"] for n in _module().notes_of(["rate | check | a", "start, city | check | b", "city | decision | c"],
                                                  empty={"rate", "start"})[0]] == ["missing", "missing", "decision"]


def test_a_blank_with_no_note_is_refused_naming_the_tag_and_a_person_s_hand_in_needs_none():
    """An agent's empty field that no note covers is refused in words that name the tag; a note with no words covers nothing; one note
    over several tags covers each; a person who hands the chunk in owes none; a chunk with no field needs none. Undo: leave the
    coverage rule out of ``_note_problems``, or ask it of a person, and this fails."""
    guard = _module().guard_fill
    values = {"fields": ["lead |", "hours |", "city | Halifax"], "gaps": ""}
    said = " ".join(guard(values, _form("lead", "hours", "city")))
    assert "say why each field you left empty is empty" in said and said.endswith("no note for: lead, hours")
    one = guard({**values, "notes": ["lead | decision | Who leads it is not recorded."]}, _form("lead", "hours", "city"))
    assert len(one) == 1 and one[0].endswith("no note for: hours")
    hollow = " ".join(guard({**values, "notes": ["lead, hours | decision |"]}, _form("lead", "hours", "city")))
    assert "have no words" in hollow and "no note for: lead, hours" in hollow
    assert guard({**values, "notes": ["lead, hours | decision | Who leads it, and for how long, is not recorded."]},
                 _form("lead", "hours", "city")) == []
    assert guard(values, _form("lead", "hours", "city", by="person")) == []
    assert guard({"fields": [], "gaps": ""}, _form()) == []


def test_the_notes_are_held_to_plain_short_words_about_fields_that_were_shown():
    """A line that does not read, a note for no field shown, one over 800 characters, an address and HTML are each refused naming
    the tag; a note that names one shown tag among others is taken. Undo: take any of these out of ``_note_problems``."""
    guard = _module().guard_fill

    def said(note):
        return " ".join(guard({"fields": ["city | Halifax"], "notes": [note], "gaps": ""}, _form("city")))
    assert "these do not read: city is wrong" in said("city is wrong")
    assert "for no field you were shown" in said("county | check | Look again.") and "county" in said("county | check | Look again.")
    assert "a note is at most 800 characters: shorten the note for city" in said("city | check | " + "x" * 801)
    assert said("city | check | " + "x" * 800) == ""
    assert "only the address of a page you opened" in said("city | check | See www.example.invalid.") and "city" in said("city | check | See www.example.invalid.")
    assert "leave HTML" in said("city | check | <b>Look</b> again.")
    assert said("county, city | check | Look again.") == ""


def test_the_words_that_show_a_value_talking_about_the_draft_are_few_and_plain():
    """What ``SELF_TALK`` finds, and the ordinary proposal words it leaves alone. Undo: loosen a pattern to "about N" or "limit N"
    anywhere and the second list fails; drop one and the first does."""
    found = _module()._self_talk
    for value, words in (("Our plan (about 400 characters).", "(about 400 characters)"),
                         ("Short form (kept to about 1,200 words here).", "(kept to about 1,200 words here)"),
                         ("Summary (limit 3000).", "(limit 3000)"),
                         ("Held to the limit of 500 words.", "limit of 500 words"),
                         ("Character limit: 2000 was kept.", "Character limit: 2000"),
                         ("As the topic states, sensing matters.", "the topic states"),
                         ("The Topic requires a prototype.", "The Topic requires"),
                         ("The solicitation says Phase I is six months.", "The solicitation says"),
                         ("This abstract holds no proprietary information.", "no proprietary information")):
        assert found(value) == words, value
    for value in ("The sensor draws about 400 milliwatts (about 2 hours of flight).",
                  "A rate limit of 100 requests a second keeps the link stable.",
                  "Payload is held under the weight limit 25 kg for small aircraft.",
                  "The topic of this study is corrosion, and the solicitation closes in March.",
                  "Our team wrote 3 reports of 400 words each."):
        assert found(value) == "", value


def file_comments(firm, doc) -> list[dict]:
    """The comments in a document's own file: ``[{"author", "text", ...}]``."""
    held = read(firm, doc)["file"]
    return filecomments.comments_in(firm.db.get_file(held["blob"])[0], held["name"].rsplit(".", 1)[-1].lower())


def closing_of(firm, ref) -> list[dict]:
    return [c for c in comments_on(firm, ref) if c["body"].startswith("Filling is done")]


def answering(firm, monkeypatch, values: dict, notes: list, gaps: str = ""):
    """The stand-in analyst, except that each tag of ``values`` is answered with its words (``""``: left empty) and each chunk hands in
    the lines of ``notes`` whose first tag it was shown."""
    real = firm.pack.standins["sbir-fill"]

    def standin(ctx):
        out = real(ctx)
        shown = [str(t) for t in ctx["context"]["provider:dms-next-to-fill"]["tags"]]
        lines = [f"{t} | {values[t]}" if t in values else line for t, line in zip(shown, out["answer"]["fields"])]
        mine = [n for n in notes if re.split(r"[,|]", n)[0].strip() in shown]
        return {**out, "answer": {"fields": lines, "notes": mine, "gaps": gaps}}
    monkeypatch.setitem(firm.pack.standins, "sbir-fill", standin)


NOTES = ["abstract | check | The claim of a first is not in any document: verify it.",
         "pi_name | decision | Who leads the project? Two people have led similar work: Ana Roy or Ben Cole?",
         "rate, start | missing | No rate card or calendar was shown. A current rate sheet would settle it."]
ABSTRACT = "We survey sites with small aircraft."


def filled_with_notes(firm, monkeypatch) -> tuple[str, dict]:
    """A submission of the fielded template filled with ``NOTES``: ``(its ref, {document title: ref})``."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    answering(firm, monkeypatch, {"abstract": ABSTRACT, "pi_name": "", "rate": "", "start": ""}, NOTES)
    fill_loop(firm, ref)
    return ref, package_docs(firm, ref)


def test_a_missing_a_decision_and_a_check_note_are_each_a_comment_in_the_file_by_the_agent(firm, monkeypatch):
    """Each note is read back from its document with the lead of its kind and the agent's name; the note over two tags is one comment;
    the value holds none of the remark. Undo: leave ``notes`` out of the edge's params or out of the call to ``fill_document``, or
    write a note's words into the value, and this fails."""
    ref, docs = filled_with_notes(firm, monkeypatch)
    agent = firm.member(AGENT)["name"]
    cover, cost = file_comments(firm, docs["Cover sheet"]), file_comments(firm, docs["Cost workbook"])
    assert sorted(c["text"] for c in cover) == [
        "Decision needed: Who leads the project? Two people have led similar work: Ana Roy or Ben Cole?",
        "Please check: The claim of a first is not in any document: verify it."]
    rate, start = sorted(cost, key=lambda c: c["text"])   # each cell of the workbook left empty has its mark in its own note
    assert rate["text"].startswith("{REQUIRES INPUT} Rate: The hourly rate in dollars, numbers only.\nInformation missing: No rate card or calendar was shown.")
    assert "Also:" in rate["text"] and (start["text"], start["author"]) == ("{REQUIRES INPUT} Start", "Nova")
    assert {c["author"] for c in [*cover, rate]} == {agent}
    held = words_of(firm, docs["Cover sheet"])["abstract"]
    assert held == ABSTRACT and "verify" not in word_field(firm, docs["Cover sheet"], "abstract")
    assert not [c for c in comments_on(firm, ref) if "rate card" in c["body"] or "Who leads" in c["body"]]   # in the files, not repeated


def test_one_closing_comment_counts_by_document_what_is_left_for_a_person_and_is_written_once(firm, monkeypatch):
    """When nothing is left to fill, one comment of Nova's own counts, for each document, the fields left and why, and what to check;
    it names nobody and is not marked as from outside; a pass that finds nothing to fill adds no second one. Undo: write it at
    every chunk, or again in the no-chunk path, and this fails."""
    ref, docs = filled_with_notes(firm, monkeypatch)
    closing = closing_of(firm, ref)
    cover, cost = firm.key_of(docs["Cover sheet"]), firm.key_of(docs["Cost workbook"])
    assert len(closing) == 1
    body = closing[0]["body"]
    assert f"{cover}: 1 field left for a person (1 decision needed), 1 to check." in body
    assert f"{cost}: 2 fields left for a person (1 question with information missing)." in body
    assert not closing[0].get("outside") and "@" not in body and closing[0]["by"].startswith("workflow:")
    run = {"id": "run-late", "workflow_id": "sbir-submission", "record": ref, "started_by": "priya"}
    firm.pack.actions["sbir.fill-document"](firm.engine, run, None, {"fields": [], "gaps": ""}, firm.member(AGENT))
    assert len(closing_of(firm, ref)) == 1


def test_a_check_note_on_a_field_left_empty_is_taken_as_missing_information_and_counted(firm, monkeypatch):
    """A blank has nothing to check: an analyst that says "check" of one is not refused, its comment begins "Information
    missing:" and the closing comment counts it. Undo: leave the kind as given in ``notes_of``."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    answering(firm, monkeypatch, {"pi_name": ""}, ["pi_name | check | Nobody is named to lead it."])
    fill_loop(firm, ref)                                                    # through the guard: taken at the first asking
    cover = package_docs(firm, ref)["Cover sheet"]
    assert [c["text"] for c in file_comments(firm, cover)] == ["Information missing: Nobody is named to lead it."]
    assert f"{firm.key_of(cover)}: 1 field left for a person (1 question with information missing)." in closing_of(firm, ref)[0]["body"]


def resolve_comments(firm, doc, starting: str):
    """A person settles the comment of a Word document that begins with ``starting``, as the office editor saves it."""
    import io
    import zipfile
    held = read(firm, doc)["file"]
    data = firm.db.get_file(held["blob"])[0]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    comment = next(m for m in re.findall(r"<w:comment\b.*?</w:comment>", parts["word/comments.xml"].decode(), re.S)
                   if starting in re.sub(r"<[^>]+>", "", m))
    para = re.findall(r'w14:paraId="([0-9A-F]+)"', comment)[-1]
    ext = parts["word/commentsExtended.xml"].decode()
    done, n = re.subn(rf'(w15:paraId="{para}"[^>]*?w15:done=")0"', r'\g<1>1"', ext)
    assert n == 1, ext
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in parts.items():
            z.writestr(name, done if name == "word/commentsExtended.xml" else body)
    att = firm.add_file(firm.member("priya"), "Document", out.getvalue(), held["name"], held.get("type") or "application/octet-stream")
    firm.update_record(firm.member("priya"), doc, {"file": att})


def test_the_closing_count_leaves_out_a_comment_a_person_has_resolved(firm, monkeypatch):
    """A person may settle a comment before the last chunk is filled: a resolved one is counted neither as a reason nor as
    something to check, while its field, still empty, is counted as left. Undo: count every comment in ``_closing``."""
    ref, docs = filled_with_notes(firm, monkeypatch)
    cover = docs["Cover sheet"]
    key = firm.key_of(cover)
    assert f"{key}: 1 field left for a person (1 decision needed), 1 to check." in firm._lib.fill._closing(firm, ref)
    resolve_comments(firm, cover, "Please check:")
    assert f"{key}: 1 field left for a person (1 decision needed). " in firm._lib.fill._closing(firm, ref) + " "
    resolve_comments(firm, cover, "Decision needed:")
    assert [c["resolved"] for c in file_comments(firm, cover)] == [True, True]
    assert f"{key}: 1 field left for a person. " in firm._lib.fill._closing(firm, ref) + " "


def test_a_submission_with_nothing_left_says_so_in_one_sentence(firm):
    """Every field filled and nothing to check: one plain sentence. Undo: list the documents with none left, or write nothing."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill_loop(firm, ref)
    assert [c["body"] for c in closing_of(firm, ref)] == ["Filling is done: every field is filled, and there is nothing to check."]


def chunk_answers(firm, ref, rounds=10):
    """Each chunk of the submission in turn with the stand-in's answers, for a caller that hands them to the action itself."""
    for _ in range(rounds):
        shown = firm.pack.providers["dms-next-to-fill"](firm.engine, running(firm, ref), None, firm.member(AGENT))
        if not shown["found"]:
            return
        yield firm.pack.standins["sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]


def test_a_refused_answer_and_a_blank_nobody_explained_get_nova_s_own_words_in_the_file(firm):
    """A sentence for a rate is refused by the workbook: the field is marked and its comment quotes the answer, cut to 200
    characters; a field left empty that no note covers says so. Given to the action itself, past the guard. Undo: leave either
    out of ``_notes``."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    given = {"rate": "Ask the finance lead @dana " + "x" * 300, "start": ""}
    for out in chunk_answers(firm, ref):
        lines = [f"{t} | {given.get(t, v)}" for t, v in (line.split(" | ", 1) for line in out["fields"])]
        run = running(firm, ref)
        firm.pack.actions["sbir.fill-document"](firm.engine, run, None, {"fields": lines, "notes": [], "gaps": ""},
                                                          firm.engine.automation_actor(run))
    docs = package_docs(firm, ref)
    marked = sorted(c["text"].split("\n") for c in file_comments(firm, docs["Cost workbook"]))   # the mark, then Nova's own words
    assert [m[0] for m in marked] == ["{REQUIRES INPUT} Rate: The hourly rate in dollars, numbers only.", "{REQUIRES INPUT} Start"]
    said = sorted(words for _, words in marked)
    assert len(said) == 2 and said[0] == "Left empty, and no reason was given."
    assert said[1].startswith("The answer given does not fit this field: Ask the finance lead dana xxx") and said[1].endswith("x\u2026")
    assert len(said[1]) == len("The answer given does not fit this field: ") + 201
    key = firm.key_of(docs["Cost workbook"])
    assert f"{key}: 2 fields left for a person (1 answer that did not fit, 1 with no reason given)." in closing_of(firm, ref)[0]["body"]


def test_a_value_that_talks_about_its_own_length_is_written_and_flagged(firm, monkeypatch):
    """The value goes into the field as it was given, and a note asks to check it, quoting the words found. Undo: leave the
    ``SELF_TALK`` check out of ``_notes``."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    answering(firm, monkeypatch, {"abstract": "We survey sites (about 40 characters)."}, [])
    fill_loop(firm, ref)
    cover = package_docs(firm, ref)["Cover sheet"]
    assert words_of(firm, cover)["abstract"] == "We survey sites (about 40 characters)."
    said = [c["text"] for c in file_comments(firm, cover)]
    assert len(said) == 1 and said[0].startswith("Please check: this value talks about the draft or its own length")
    assert '"(about 40 characters)"' in said[0]


def test_a_note_that_could_not_be_placed_is_said_on_the_submission(firm, monkeypatch):
    """A note ``fill_document`` hands back as unplaced goes into the submission's comment with its field, marked as from outside, so no
    reason is lost. Undo: leave ``unplaced`` out of the comment."""
    lib = pf(firm)
    real = lib.fill_document

    def unplacing(*args, notes=None, **kwargs):
        got = real(*args, notes=[], **kwargs)
        return {**got, "unplaced": list(notes or [])} if got else got
    monkeypatch.setattr(lib, "fill_document", unplacing)
    ref, _ = filled_with_notes(firm, monkeypatch)
    said = [c for c in comments_on(firm, ref) if "could not be placed" in c["body"]]
    assert len(said) == 2 and all(c["outside"] for c in said)
    together = " ".join(c["body"] for c in said)
    assert "pi_name: Decision needed: Who leads the project?" in together and "rate, start: Information missing: No rate card" in together


def test_a_person_s_hand_in_needs_no_note_and_nova_puts_none_in_their_name(firm):
    """The SME hands in an escalated chunk with a field left empty and no notes: it is taken, the field is marked (in Nova's name) and no
    comment says "no reason was given" under theirs. Undo: ask a person for notes, or add the unexplained note for one."""
    ref, iid = _given_up(firm)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, running(firm, ref), None, firm.member("chloe"))
    answers = firm.pack.standins["sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]["fields"]
    first = shown["tags"][0]
    firm.engine.complete(firm.member("chloe"), iid, {"fields": [f"{first} |", *answers[1:]], "gaps": ""})
    doc = shown["document"]
    states = {f["key"]: f["state"] for f in pf(firm).document_fields(firm, read(firm, doc))}
    assert states[first] == "marked" and {(c["author"], c["text"].split(" ")[0], c["text"].count("\n")) for c in file_comments(firm, doc)} == {("Nova", "{REQUIRES", 0)}


# ------------------------------------------------------------------------------------------------ figures the analyst draws (dms 69)
PLAN = {"kind": "chart", "source": {"type": "gantt", "title": "Work plan (invented)", "tasks": [{"name": "Survey", "start": 1, "end": 3}]}}


def drawing(firm, monkeypatch, figures: dict, docref: str):
    """The stand-in analyst that also hands in ``figures`` when the chunk is of the document ``docref``."""
    real = firm.pack.standins["sbir-fill"]

    def standin(ctx):
        out = real(ctx)
        if ctx["context"]["provider:dms-next-to-fill"].get("document") == docref:
            out = {**out, "answer": {**out["answer"], "figures": json.dumps(figures)}}
        return out
    monkeypatch.setitem(firm.pack.standins, "sbir-fill", standin)


@prepared
def figure_template(firm, ref):
    """Give the submission's first Word document a rich-text field on lines of its own (work_plan) beside its fields; returns the
    document's ref."""
    import io, zipfile
    docref = next(r for r, d in pf(firm).package_documents(firm, ref) if (d.get("file") or {}).get("name", "").endswith(".docx"))
    doc = read(firm, docref)
    old = firm.db.get_file(doc["file"]["blob"])[0]
    field = ('<w:sdt><w:sdtPr><w:alias w:val="Work plan"/><w:tag w:val="work_plan"/><w:showingPlcHdr/></w:sdtPr>'
             '<w:sdtContent><w:p><w:r><w:t>Describe the plan</w:t></w:r></w:p></w:sdtContent></w:sdt>')
    xml = document_xml(old)
    at = xml.index("<w:sectPr") if "<w:sectPr" in xml else xml.index("</w:body>")
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(old)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in zin.namelist():
            z.writestr(n, xml[:at] + field + xml[at:] if n == "word/document.xml" else zin.read(n))
    att = firm.add_file(firm.member("priya"), "Document", out.getvalue(), doc["file"]["name"], doc["file"].get("type") or "application/octet-stream")
    firm.update_record(firm.member("priya"), docref, {"file": att})
    return docref


def kept_sources(firm, docref) -> list:
    wf = next(m for m in firm.pack.modules if m.id == "dms").module.lib.word_figures
    return wf.sources(firm.db.get_file(read(firm, docref)["file"]["blob"])[0])


def test_the_chunk_marks_the_fields_that_can_take_a_figure(firm):
    """Undo: leave the mark off the form's line (dms-next-to-fill) or off the chunk (next_to_fill) and this fails."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    got = pf(firm).next_to_fill(firm, ref, limit=1000, max_chars=10**7)
    while got["document"] != docref:   # what comes before it in the package (the cost workbook) is marked, so the chunk moves on
        pf(firm).fill_document(firm, firm.member("priya"), got["document"], read(firm, got["document"]), {},
                               mark={f["key"] for f in got["fields"]})
        got = pf(firm).next_to_fill(firm, ref, limit=1000, max_chars=10**7)
    assert {f["key"] for f in got["fields"] if f.get("figure")} == {"abstract", "work_plan"}   # the template's own rich field too
    form = firm.pack.providers["dms-next-to-fill"](firm.engine, running(firm, ref), None, firm.member(AGENT))["form"]
    marked = [line for line in form.splitlines() if "figure: allowed" in line]
    assert sorted(line.split(":")[0] for line in marked) == ["- abstract", "- work_plan"]


def test_a_figure_the_analyst_hands_in_is_drawn_under_the_words_of_its_field(firm, monkeypatch, fake):
    """Undo: leave ``figures`` out of the write step's params, or out of act_fill_document, and no figure is drawn and this fails."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    drawing(firm, monkeypatch, {"work_plan": PLAN}, docref)
    fill_loop(firm, ref)
    assert [e["tag"] for e in kept_sources(firm, docref)] == ["work_plan"]
    assert "figures" not in read(firm, docref)
    data = firm.db.get_file(read(firm, docref)["file"]["blob"])[0]
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(data))
    assert any("Work plan (invented)" in z.read(n).decode() for n in z.namelist() if n.endswith(".svg"))
    xml = document_xml(data)
    wc = next(m for m in firm.pack.modules if m.id == "dms").module.lib.word_controls
    held = next(c for c in wc.scan(xml) if c.tag == "work_plan")
    said = words_of(firm, docref)["work_plan"]      # the words alone: no caption among them
    assert said and "Figure" not in said and "<w:drawing" not in xml[held.start:held.end]
    at = held.start
    assert xml.index(said[:20], at) < held.end <= xml.index("<w:drawing", at) < xml.index("SEQ Figure", at)
    # whoever approves the submission is told of it beside the decision (issue #210)
    step = firm.workflow("sbir-submission")[0].step("manage")
    told = firm.pack.providers[step.warn](firm.engine, running(firm, ref), step, firm.member("daniel"))
    drew = told[next(i for i, x in enumerate(told) if x.startswith("Nova drew 1 figure in its documents")):]
    assert drew[1:] == [f"{firm.key_of(docref)} {read(firm, docref)['title']}: Figure 1. (a chart under Work plan)"]


def test_a_refused_figure_leaves_the_words_written_and_is_named_in_a_comment_for_a_person(firm, monkeypatch, fake):
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    drawing(firm, monkeypatch, {"work_plan": {"kind": "photo", "source": "x"}}, docref)
    fill_loop(firm, ref)
    assert not kept_sources(firm, docref) and any(v for v in words_of(firm, docref).values())   # the words are there, no figure is
    (said,) = [c["text"] for c in file_comments(firm, docref) if "a figure for this field was left out" in c["text"]]
    assert said.startswith("Please check: ") and "kind must be one of" in said and len(field_marks(firm, docref)) == 1
    assert "1 to check" in closing_of(firm, ref)[0]["body"]
    assert not [c for c in comments_on(firm, ref) if "Figures left out" in c["body"]]       # said once, where it belongs


def test_a_figure_for_a_field_that_is_not_of_the_chunk_is_left_out_and_the_others_are_drawn(firm, monkeypatch, fake):
    """Undo: hand every figure to the fill whatever the chunk showed, or give up on them all over one, and this fails."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    drawing(firm, monkeypatch, {"work_plan": PLAN, "elsewhere": PLAN}, docref)
    fill_loop(firm, ref)
    assert [e["tag"] for e in kept_sources(firm, docref)] == ["work_plan"]
    (said,) = [c for c in comments_on(firm, ref) if "Figures left out, for a person to make. Figure elsewhere: not a field of this chunk" in c["body"]]
    assert said["outside"]                                                                # it quotes what the analyst wrote
    # the step's summary says what the comment holds: the figures, not fields for a person (there are none here)
    said = json.dumps(list(firm.db.events.find({})), default=str)
    assert "The figures left for a person are a comment on the submission." in said
    assert "The fields for a person to answer are a comment" not in said


def field_marks(firm, docref) -> list[str]:
    """The comment ids marked in the field work_plan, each once: a start, an end after it and then its reference."""
    xml = document_xml(firm.db.get_file(read(firm, docref)["file"]["blob"])[0])
    body = xml[:xml.index("</w:body>")]
    wc = next(m for m in firm.pack.modules if m.id == "dms").module.lib.word_controls
    held = next(c for c in wc.scan(xml) if c.tag == "work_plan")
    ids = re.findall(r'<w:commentRangeStart w:id="(\d+)"', body[held.inner[0]:held.inner[1]])
    for cid in ids:
        marks = [re.findall(rf'<w:comment{kind} w:id="{cid}"', body) for kind in ("RangeStart", "RangeEnd", "Reference")]
        assert [len(m) for m in marks] == [1, 1, 1], marks
        assert held.inner[0] < body.index(marks[0][0]) < body.index(marks[1][0]) < body.index(marks[2][0]) < held.inner[1]
    return ids


def test_a_field_given_a_note_and_a_figure_holds_both_and_still_says_who_wrote_it(firm, monkeypatch, fake):
    """The notes are written with the words, the figure after the field. Undo: put the figure inside its field, and its caption
    counts as the field's words, so the form stops saying who wrote them."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    answering(firm, monkeypatch, {"work_plan": "Two surveys, then a report."}, ["work_plan | check | The months are assumed."])
    drawing(firm, monkeypatch, {"work_plan": PLAN}, docref)
    fill_loop(firm, ref)
    assert [e["tag"] for e in kept_sources(firm, docref)] == ["work_plan"]
    assert len(field_marks(firm, docref)) == 1
    assert ["The months are assumed." in c["text"] for c in file_comments(firm, docref)].count(True) == 1
    assert words_of(firm, docref)["work_plan"] == "Two surveys, then a report."
    assert "Written by " in form_helps(firm, docref)["work_plan"]
    assert "1 to check" in closing_of(firm, ref)[0]["body"]


def test_a_field_left_empty_with_a_figure_is_still_counted_as_left_for_a_person(firm, monkeypatch, fake):
    """A figure is no answer: the field is marked, the figure drawn after it, the note anchored, and the closing count has the
    field as left. Undo: draw figures only for fields that were given words, and this fails."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    answering(firm, monkeypatch, {"work_plan": ""}, ["work_plan | missing | No plan was shown."])
    drawing(firm, monkeypatch, {"work_plan": PLAN}, docref)
    fill_loop(firm, ref)
    assert [e["tag"] for e in kept_sources(firm, docref)] == ["work_plan"]
    assert len(field_marks(firm, docref)) == 1
    assert [s for (title, tag), s in states_of(firm, ref).items() if tag == "work_plan"] == ["marked"]
    assert "1 field left for a person (1 question with information missing)" in closing_of(firm, ref)[0]["body"]


def test_the_comment_on_figures_not_drawn_names_nobody(firm, monkeypatch, fake):
    """What the analyst calls a figure is its own text, and an @ in a comment tells that person. Undo: write the tag as it was
    given and this fails."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    drawing(firm, monkeypatch, {"@priya": PLAN}, docref)
    fill_loop(firm, ref)
    said = [c["body"] for c in comments_on(firm, ref) if "not a field of this chunk" in c["body"]]
    assert said and "Figure priya:" in said[0] and "@" not in said[0]


# --------------------------------------------------------------------- a bad figure is told once and costs no other (#436)
SQUARE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 120" width="680" height="120"><rect width="680" height="120" fill="#eef3fb"/><text x="20" y="60" font-size="15">{}</text></svg>'
GOOD_SVG = {"kind": "svg", "source": SQUARE.format("Intake desk"), "caption": "The intake"}
BAD_SVG = {"kind": "svg", "source": SQUARE.format("Intake desk").replace('font-size="15"', 'font-size="5"'), "caption": "The desk"}


def refusals(firm) -> list[list[str]]:
    """Each refusal of an agent's answer for something in its figures, as the track has it."""
    rows = firm.db.events.find({"action": "item.answer_refused"}, sort=[("seq", 1)])
    return [r["data"]["problems"] for r in rows if any(p.startswith("figure") for p in r["data"]["problems"])]


def redraws(firm, docref) -> list[str]:
    """The document's history entries of figures drawn into it on their own."""
    return [c for c in history_comments(firm, docref, "priya") if c.startswith("Drew its figures")]


def test_the_guard_tells_an_agent_once_what_is_wrong_with_each_figure_and_a_person_nothing(firm):
    """Undo: leave the figures out of guard_fill, leave the ONCE mark off, or check a person's too, and this fails."""
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    got = pf(firm).next_to_fill(firm, ref, limit=1000, max_chars=10**7)
    while got["document"] != docref:
        pf(firm).fill_document(firm, firm.member("priya"), got["document"], read(firm, got["document"]), {},
                               mark={f["key"] for f in got["fields"]})
        got = pf(firm).next_to_fill(firm, ref, limit=1000, max_chars=10**7)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, running(firm, ref), None, firm.member(AGENT))
    assert shown["figure_tags"] == ["abstract", "work_plan"] and shown["figure_guide"].startswith("Drawing a figure")
    guard = firm.pack.guards["sbir-fill"]
    ctx = {"context": {"provider:dms-next-to-fill": shown}, "by": {"id": AGENT, "kind": "agent"}}
    answer = {"fields": [f"{t} | A plain answer for {t}." for t in shown["tags"]], "gaps": ""}
    found = lambda figures, **more: guard({**answer, "figures": figures, **more}, ctx, firm)   # noqa: E731
    assert found("") == found("{}") == found(None) == found(json.dumps({"work_plan": GOOD_SVG, "abstract": PLAN})) == []
    other = next(t for t in shown["tags"] if t not in shown["figure_tags"])
    said = found(json.dumps({"work_plan": BAD_SVG, other: PLAN, "@elsewhere": PLAN, "abstract": GOOD_SVG}))
    assert all(p.startswith(ONCE) for p in said) and len(said) == 3
    assert said[0].startswith(ONCE + "figure work_plan: ") and "too small to read" in said[0] and "font size of at least" in said[0]
    assert said[1].startswith(ONCE + f"figure {other}: that field cannot take a figure") and "work_plan" in said[1]
    assert said[2].startswith(ONCE + "figure elsewhere: not a field of this chunk") and "@" not in said[2]
    for odd in ("not JSON", "[1, 2]", "[" * 50_000, 7):
        (one,) = found(odd)
        assert one.startswith(ONCE + "figures: ") and "JSON object" in one
    many = found(json.dumps({f"made_up_{i}": PLAN for i in range(30)}))       # a few are said with why, the rest by name
    assert len(many) == 5 and many[-1].startswith(ONCE + "these figures are wrong too: made_up_4, ")
    assert all(len(p) < 340 for p in many[:4])
    assert guard({**answer, "figures": json.dumps({"work_plan": BAD_SVG})}, {**ctx, "by": {"id": "chloe", "kind": "person"}}, firm) == []
    both = guard({**answer, "fields": answer["fields"][1:], "figures": "not JSON"}, ctx, firm)   # beside what always refuses
    assert [p.startswith(ONCE) for p in both] == [False, True]


def test_an_agent_told_what_is_wrong_with_a_figure_may_put_it_right(firm, monkeypatch, fake):
    """Its first answer is refused for the figure alone, in words that reach the model; the second is taken and drawn. Undo:
    leave the figures out of the guard and the bad one is never told."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    real, told = firm.pack.standins["sbir-fill"], []

    def standin(ctx):
        out = real(ctx)
        if ctx["context"]["provider:dms-next-to-fill"].get("document") != docref:
            return out
        told.append(ctx["step"].get("instructions") or "")
        figure = GOOD_SVG if "figure work_plan:" in told[-1] else BAD_SVG
        return {**out, "answer": {**out["answer"], "figures": json.dumps({"work_plan": figure})}}
    monkeypatch.setitem(firm.pack.standins, "sbir-fill", standin)
    fill_loop(firm, ref)
    assert len(told) == 2 and "too small to read" in told[1] and ONCE not in told[1]
    assert len(refusals(firm)) == 1 and [e["caption"] for e in kept_sources(firm, docref)] == ["The intake"]
    assert not [c for c in comments_on(firm, ref) if "Figures left out" in c["body"]]


def test_a_figure_still_wrong_is_left_out_and_named_and_the_others_and_the_words_go_in(firm, monkeypatch, fake):
    """Refused once, taken the second time: the good figure is drawn by one write, the one that reads badly is left out with why,
    and no word waits on either. The answer is longer than a text field takes unless the step says so. Undo: draw them all or
    none, draw one that fails the check, or take the field's max_length off."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    long = {**GOOD_SVG, "source": GOOD_SVG["source"].replace("</svg>", f"<desc>{'long ' * 6000}</desc></svg>")}
    answering(firm, monkeypatch, {"work_plan": "Two surveys, then a report."}, [])
    drawing(firm, monkeypatch, {"abstract": BAD_SVG, "work_plan": long}, docref)
    fill_loop(firm, ref)
    assert [e["tag"] for e in kept_sources(firm, docref)] == ["work_plan"] and len(redraws(firm, docref)) == 1
    assert words_of(firm, docref)["work_plan"] == "Two surveys, then a report." and words_of(firm, docref)["abstract"]
    (first,) = refusals(firm)
    assert first[0].startswith("figure abstract: ")
    (said,) = [c["text"] for c in file_comments(firm, docref) if "a figure for this field was left out" in c["text"]]
    assert "too small to read" in said and not [c for c in comments_on(firm, ref) if "Figures left out" in c["body"]]


def test_why_a_figure_was_left_out_names_nobody_and_gives_no_address(firm, monkeypatch, fake):
    """The words of a label are the analyst's, and it reads the web. Undo: write why as document control said it."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    drawing(firm, monkeypatch, {"work_plan": {"kind": "svg", "source": SQUARE.format("@priya see https://example.org/x now").replace(
        'font-size="15"', 'font-size="5"')}}, docref)
    fill_loop(firm, ref)
    (said,) = [c["text"] for c in file_comments(firm, docref) if "a figure for this field was left out" in c["text"]]
    assert "priya see (an address) now" in said and "@" not in said and "example.org" not in said


def test_a_figure_only_the_drawing_finds_wrong_costs_no_other(firm, monkeypatch, fake, tmp_path):
    """With no Graphviz the check passes a DOT figure over (its writer cannot install it) and the one write of them all is
    refused: they are then drawn one at a time. Undo: stop at the refused write and the chart is lost with the graph."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    drawing(firm, monkeypatch, {"abstract": {"kind": "dot", "source": "digraph { a -> b }"}, "work_plan": PLAN}, docref)
    monkeypatch.setenv("PATH", str(tmp_path))
    fill_loop(firm, ref)
    assert not refusals(firm) and [e["tag"] for e in kept_sources(firm, docref)] == ["work_plan"]
    (said,) = [c["body"] for c in comments_on(firm, ref) if "Figures left out" in c["body"]]
    assert "Figure abstract: Graphviz is not installed" in said and "Figure abstract: Figure" not in said
    assert words_of(firm, docref)["abstract"]


def test_a_long_comment_about_a_chunk_is_cut_and_not_lost(firm, monkeypatch, fake):
    """Undo: hand Nova the whole of a comment past its 5,000 characters and nothing of it is kept."""
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    answering(firm, monkeypatch, {}, [], gaps="Not shown. " * 360)        # within what gaps may be
    drawing(firm, monkeypatch, {f"made_up_{i}" * 10: PLAN for i in range(12)}, docref)
    fill_loop(firm, ref)
    (said,) = [c["body"] for c in comments_on(firm, ref) if "Figures left out" in c["body"]]
    assert len(said) == 5000 and said.endswith("\u2026")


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


@prepared
def facts_workbook(h, past=PAST_ROWS, past_head=PAST_HEAD, title=FACTS_TITLE, name_it=True):
    """The invented bid workbook as a released Document of the firm, named by the setting unless ``name_it`` is False."""
    from conftest import make_doc
    from test_dms_facts import tabs_book
    from test_sbir import release
    lib = next(m.module for m in h.pack.modules if m.id == "dms").lib
    data = tabs_book(lib, [("Company Profile", ["Field", "Value", "Last verified", "Notes"], PROFILE_ROWS),
                           ("Compliance", ["Item", "Status", "Detail"], COMPLIANCE_ROWS), ("Past Performance", past_head, past),
                           ("Capability Statements", CAP_HEAD, CAP_ROWS), ("Go No-Go Rules", ["Rule", "Weight"], [["Hard stop", "5"]]),
                           ("Read Me", ["Section", "Text"], README_ROWS)])
    who = h.member("priya")
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    space = next(s for s in h.records.search("Space", limit=None) if s["name"] == "SBIR Documents")
    d = make_doc(h, who, {"title": title, "keeper": "priya", "owned_by": {"reference": f"Space/{space['id']}"},
                          "file": h.add_file(who, "Document", data, "bid.xlsx", mime)})
    ref = f"Document/{d['id']}"
    release(h, ref, "priya", "ethan")
    if name_it:
        local = h.db.get_setting("organization_local", {}) or {}
        h.db.set_setting("organization_local", {**local, "dms": {"facts_workbook": title}})
    return ref


def given(h, ref):
    return h.pack.providers["sbir-facts"](h.engine, running(h, ref), None, h.member(AGENT))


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
    from test_sbir import item_for
    item = item_for(firm, run, "fill")
    firm.engine.claim(analyst, item)
    seen = firm.engine.context(analyst, item)["context"]["provider:sbir-facts"]
    assert seen["found"] and "REG-0042 (invented)" in seen["profile"] and "PP-4" in seen["past_performance"] and "PP-2" not in everything(seen)
    text = _instructions()
    assert "your context also holds its facts, the same at every chunk, so do not search for them again" in text.replace("  ", " ")
    assert "VERIFY PAPER" in text and "never Yes" in text
