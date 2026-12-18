"""Fixes of the re-walk of the SBIR submission, lane "fill": the analyst agent's skill (a missing fact is no reason to pass a chunk up),
the gaps comment of a person's hand-in, and the stand-in topic feed (a second month gets topics of its own)."""
import json
import re
from datetime import datetime

from test_dms_templates import document_xml, fake  # noqa: F401 - fake: a Collabora that reads and fills
from test_openteams_sbir import NOON, OVERLAY, batches, firm, history_comments  # noqa: F401  (the fixture and helpers shared with the batch tests)
from test_openteams_sbir_submission import (  # noqa: F401
    _given_up, accepted, analyst_leaving, comments_on, documents_of, fill_loop, pf, read, running,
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
