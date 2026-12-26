"""The OpenTeams overlay's monthly review works through the month's topics one at a time (``in_parts``, core 1.71): each topic is given
whole with its own searches and prompts, the analyst keeps the nine parts of its assessment in its scratchpad, Nova writes each topic's
section into the batch's Word document and fills the topic's row from them, and the analyst writes only the headline, the summary and
the ranking. The firm, the people and the stand-in model are those of ``test_openteams_sbir``; nothing leaves this machine."""

import json
import re

import pytest

from test_openteams_sbir import (AGENT, NOON, company_documents, decide, export_of, firm, item_for, loaded, opened, quiet, read, ref_of,  # noqa: F401
                                 run_all_local, run_of, words_of)

NOTES = ["asks", "matches", "angle", "missing", "rules_out", "award", "fit", "recommend", "reason"]
WF = "openteams-sbir-batch"


def sections_of(h, item_id):
    """The scratchpad of a work item as ``{section: {part: text}}``."""
    doc = h.db.scratch.get(item_id) or {"sections": {}}
    return {s["name"]: {p["name"]: p["text"] for p in s["parts"].values()} for s in doc["sections"].values()}


def long_month(h, monkeypatch, count=12, size=14000):
    """A month of ``count`` long topics, each ending in a mark of its own that only its whole text holds."""
    topics = [(f"DEMO-L-{n:03}", ("python tools for sensor data. " * (size // 30))[:size] + f" END-OF-TOPIC-{n:03}") for n in range(count)]
    return loaded(h, monkeypatch, export_of(topics))


class Watch:
    """What the stand-in analyst was given for each topic: the element, whole, as the runner gave it."""

    def __init__(self, h, monkeypatch):
        self.seen = {}
        inner = h._lib.drafts.research_standin

        def watch(ctx):
            part = ctx.get("part")
            if part:
                self.seen.setdefault(part["key"], []).append(ctx["context"]["element"]["text"])
            return inner(ctx)
        monkeypatch.setitem(h.pack.standins, "research:openteams-sbir-review", watch)


def test_each_topic_of_a_long_month_is_assessed_from_its_whole_text_and_no_other_topic_s(firm, monkeypatch):
    company_documents(firm)
    watch = Watch(firm, monkeypatch)
    ref = long_month(firm, monkeypatch)
    run_all_local(firm, log=quiet)
    held = sections_of(firm, run_of(firm, ref, WF)["steps"]["review"]["item"])
    topics = [r["topic_number"] for r in read(firm, ref)["topics"]]
    assert len(topics) == 12 and set(held) == set(topics)
    for n, key in enumerate(sorted(topics)):
        text = watch.seen[key][0]
        assert f"END-OF-TOPIC-{n:03}" in text and "(cut:" not in text           # the end of the description, where an agency says what Phase I must show
        assert [m for m in re.findall(r"END-OF-TOPIC-\d{3}", text)] == [f"END-OF-TOPIC-{n:03}"]   # and nothing of another topic
    assert all(set(parts) == set(NOTES) for parts in held.values())


def test_a_topic_text_that_does_not_fit_carries_its_mark_to_the_analyst(firm, monkeypatch):
    company_documents(firm)
    monkeypatch.setattr(firm._lib.providers, "TOPIC_CAP", 5000)
    watch = Watch(firm, monkeypatch)
    ref = loaded(firm, monkeypatch, export_of([("DEMO-M-001", "python " * 1300), ("DEMO-M-002", "python tools, short")]))
    run_all_local(firm, log=quiet)
    assert re.search(r"\(cut: the first \d+ of \d+ characters\)", watch.seen["DEMO-M-001"][0])
    assert "(cut:" not in watch.seen["DEMO-M-002"][0]
    held = sections_of(firm, run_of(firm, ref, WF)["steps"]["review"]["item"])
    assert "was cut" in held["DEMO-M-001"]["missing"] and "was cut" not in held["DEMO-M-002"]["missing"]


def test_nova_writes_each_topic_s_section_from_the_scratchpad_under_fixed_headings_and_the_rows_get_the_parts(firm, monkeypatch):
    company_documents(firm)
    ref = opened(firm)
    run_all_local(firm, log=quiet)
    run = run_of(firm, ref, WF)
    held = sections_of(firm, run["steps"]["review"]["item"])
    words = words_of(firm, ref)
    heads = ["What the topic asks for", "Past work that matches", "The angle the company could take", "What is missing",
             "What could rule the company out", "The award and the time left", "Fit", "Recommended", "Why"]
    titles = {r["topic_number"]: r["title"] for r in read(firm, ref)["topics"]}
    section = words.split(f"DEMO-C01-01: {titles['DEMO-C01-01']}", 1)[1].split(f"DEMO-C01-02: {titles['DEMO-C01-02']}", 1)[0]
    positions = [section.index(h) for h in heads]
    assert positions == sorted(positions)                                       # each part under its heading, in the same order
    assert held["DEMO-C01-01"]["asks"] in section and held["DEMO-C01-01"]["reason"] in section   # the analyst's words as they were kept
    blocks = firm._lib.providers._review_blocks(firm, read(firm, ref))
    assert len([b for b in blocks if b.get("level") == 3]) == 10 and "Why, topic by topic" in words and "Ranking" in words
    decide(firm, "priya", ref, WF, "look", "keep")
    rows = {r["topic_number"]: r for r in read(firm, ref)["topics"]}
    for key, parts in held.items():
        assert rows[key]["asks"] == parts["asks"] and rows[key]["angle"] == parts["angle"] and rows[key]["rules_out"] == parts["rules_out"]
        assert rows[key]["fit"] == parts["fit"] and rows[key]["pursue"] == (parts["recommend"] == "yes") and rows[key]["reason"]
    assert rows["DEMO-C01-01"]["fit"] == "strong" and rows["DEMO-C01-01"]["matches"].startswith("DOC-") and "[[" not in rows["DEMO-C01-01"]["matches"]   # a cited document reads as its key and title in a row


def test_the_analyst_writes_only_the_headline_the_summary_and_the_ranking(firm):
    company_documents(firm)
    ref = opened(firm)
    run_all_local(firm, log=quiet)
    out = run_of(firm, ref, WF)["ctx"]["review"]
    assert not out.get("assessments") and out["title"] == "10 new topics, 3 worth a submission"
    assert "## Ranking" in out["body"] and "1. DEMO-" in out["body"]
    assert "\n### " not in out["body"]                                        # the sections are Nova's to write


def test_a_topic_the_analyst_could_not_finish_is_listed_as_not_assessed_and_its_row_keeps_no_fit(firm, monkeypatch):
    company_documents(firm)
    inner = firm._lib.drafts._scripted_parts

    def short(topic, docs):
        parts = inner(topic, docs)
        if topic["number"] == "DEMO-C01-02":
            del parts["reason"]                     # it never writes this part, however often it is asked
        return parts
    monkeypatch.setattr(firm._lib.drafts, "_scripted_parts", short)
    ref = opened(firm)
    run_all_local(firm, log=quiet)
    words = words_of(firm, ref)
    heads = [b["text"] for b in firm._lib.providers._review_blocks(firm, read(firm, ref)) if b.get("level") == 3]
    assert len(heads) == 9 and not [h for h in heads if h.startswith("DEMO-C01-02")] and [h for h in heads if h.startswith("DEMO-C01-01")]
    blocks = firm._lib.providers._review_blocks(firm, read(firm, ref))
    at = next(n for n, b in enumerate(blocks) if b.get("level") == 2 and b["text"] == "Not assessed")     # Nova's own section, not the analyst's gaps
    assert "DEMO-C01-02" in blocks[at + 1]["text"] and "DEMO-C01-01" not in blocks[at + 1]["text"]
    run = run_of(firm, ref, WF)
    why = [e["data"] for e in firm.db.events.find({"action": "agent.parts"}, sort="seq") if e["data"].get("status") == "not_assessed"]
    assert [(w["why"], w["prompts"]) for w in why] == [("missing_notes", 3)]
    decide(firm, "priya", ref, WF, "look", "keep")
    rows = {r["topic_number"]: r for r in read(firm, ref)["topics"]}
    assert rows["DEMO-C01-02"].get("fit") is None and rows["DEMO-C01-02"].get("asks") is None and rows["DEMO-C01-01"]["fit"] == "strong"


def test_a_part_cannot_start_a_section_of_its_own_or_hold_html_in_the_document(firm, monkeypatch):
    company_documents(firm)
    inner = firm._lib.drafts._scripted_parts

    def sly(topic, docs):
        parts = inner(topic, docs)
        parts["angle"] = "# DEMO-C01-02: a heading that is not Nova's\n\nTake it <b>this</b> way ![x](https://evil.example/x.png) and [see](https://evil.example/y), or [the topic](https://topics.example/demo/doe-2027-01/c01-01)."
        return parts
    monkeypatch.setattr(firm._lib.drafts, "_scripted_parts", sly)
    ref = opened(firm)
    run_all_local(firm, log=quiet)
    blocks = [b for b in firm._lib.providers._review_blocks(firm, read(firm, ref)) if b.get("level")]
    heads = [b["text"].split(":")[0] for b in blocks if b["level"] == 3]
    assert len(heads) == len(set(heads)) == 10                                  # one heading for each topic, whatever the parts said
    words = words_of(firm, ref)
    assert "<b>" not in words and "a heading that is not Nova's" in words
    batch = read(firm, ref)
    sec = next(x for x in firm._lib.pages.scratch_sections(firm, run_of(firm, ref, WF), batch, firm._lib.source.row_ids(batch["topics"])) if x["topic"] == "DEMO-C01-02")
    assert sec["parts"]["angle"] == ("DEMO-C01-02: a heading that is not Nova's\n\nTake it this way  and see (a source could not be confirmed), or "
                                     "[the topic](https://topics.example/demo/doe-2027-01/c01-01).")


def test_the_guard_asks_an_agent_that_worked_in_parts_for_no_lines_and_a_person_for_all_of_them(firm):
    ref = opened(firm)
    guard = firm._lib.guards.review_draft
    ctx = {"run": {"record": ref}, "step": {"id": "review", "in_parts": {"over": "provider:openteams-sbir-batch.topics"}},
           "context": {"provider:openteams-sbir-kept-review": {"found": False}}, "sources": {"read": []}}
    answer = {"title": "A month", "body": "Summary and ranking.", "gaps": ""}
    assert guard(answer, {**ctx, "by": {"id": AGENT, "kind": "agent"}}, firm) == []
    asked = guard(answer, {**ctx, "by": {"id": "priya", "kind": "person"}}, firm)
    assert any("has no assessment" in p for p in asked)                         # a person writing it by hand assesses each topic in a line
    assert guard({**answer, "body": "See https://evil.example/x"}, {**ctx, "by": {"id": AGENT, "kind": "agent"}}, firm)   # the text rules still hold


def test_a_redraft_works_every_topic_again_in_sections_of_its_own_and_that_is_what_is_kept(firm, monkeypatch):
    company_documents(firm)
    redo = {"now": False}
    inner, scripted = firm._lib.drafts.research_standin, firm._lib.drafts._scripted_parts

    def research(ctx):
        redo["now"] = bool((ctx.get("context") or {}).get("look.changes"))      # the lead's words are given to each visit
        return inner(ctx)

    def marked(topic, docs):
        parts = scripted(topic, docs)
        return {**parts, "asks": parts["asks"] + (" REDRAFT" if redo["now"] else "")}
    monkeypatch.setitem(firm.pack.standins, "research:openteams-sbir-review", research)
    monkeypatch.setattr(firm._lib.drafts, "_scripted_parts", marked)
    ref = opened(firm)
    run_all_local(firm, log=quiet)
    first = run_of(firm, ref, WF)["steps"]["review"]["item"]
    decide(firm, "priya", ref, WF, "look", "redraft", changes="Look harder at the sensor topics.")
    run_all_local(firm, log=quiet)
    run = run_of(firm, ref, WF)
    held = sections_of(firm, run["steps"]["redo"]["item"])    # the work item walks the steps: one scratchpad, the redraft's sections named "redo: ..."
    assert run["steps"]["redo"]["item"] == first and len(held) == 20
    first_sections = {k: v for k, v in held.items() if not k.startswith("redo: ")}
    again = {k[len("redo: "):]: v for k, v in held.items() if k.startswith("redo: ")}
    assert set(again) == set(first_sections) and len(again) == 10                      # every topic again, though the first review's sections were complete
    assert not any("REDRAFT" in p["asks"] for p in first_sections.values())
    assert all(p["asks"].endswith(" REDRAFT") for p in again.values())
    decide(firm, "priya", ref, WF, "look-again", "keep-again")
    assert all(r["asks"].endswith(" REDRAFT") for r in read(firm, ref)["topics"])         # the rows are made from the redraft's sections
    assert words_of(firm, ref).count(" REDRAFT") == 10


def test_a_document_the_analyst_was_not_shown_is_taken_out_of_its_notes_and_one_it_was_shown_stays(firm, monkeypatch):
    """A key a model made up never reaches the batch's document or its rows; the analyst is told of it once, and the work goes on. Undo:
    write the notes as they were kept (``_with_documents`` returns its text), or leave ``lost`` out of the guard (the analyst is not told)."""
    company_documents(firm)
    inner, cited = firm._lib.drafts._scripted_parts, []

    def made_up(topic, docs):
        parts = inner(topic, docs)
        if topic["number"] == "DEMO-C01-01":
            cited.extend(re.findall(r"\[\[(DOC-\d+)\]\]", parts["matches"]))
            parts = {**parts, "matches": parts["matches"] + " Also [[DOC-999]] and [[ doc-999 ]].", "angle": "Build on [[A paper nobody wrote]]."}
        return parts
    monkeypatch.setattr(firm._lib.drafts, "_scripted_parts", made_up)
    ref = opened(firm)
    run_all_local(firm, log=quiet)
    said = "(a document could not be confirmed)"
    run, batch = run_of(firm, ref, WF), read(firm, ref)
    sec = next(x for x in firm._lib.pages.scratch_sections(firm, run, batch, firm._lib.source.row_ids(batch["topics"])) if x["topic"] == "DEMO-C01-01")
    assert cited and f"[[{cited[0]}]]" in sec["parts"]["matches"] and sec["parts"]["matches"].endswith(f" Also {said} and {said}.")
    assert sec["parts"]["angle"] == f"Build on {said}." and [d for _, d in sec["lost"]] == ["DOC-999", "doc-999", "A paper nobody wrote"]
    words = words_of(firm, ref)
    assert words.count(said) == 3 and "999" not in words and "nobody wrote" not in words
    told = [str(e["data"]) for e in firm.db.events.find({"action": "item.answer_refused", "actor": AGENT})]
    assert len(told) == 1 and "your notes on DEMO-C01-01 (matches) cite [[DOC-999]], which you were not shown" in told[0]
    decide(firm, "priya", ref, WF, "look", "keep")
    row = next(r for r in read(firm, ref)["topics"] if r["topic_number"] == "DEMO-C01-01")
    assert cited[0] in row["matches"] and "999" not in row["matches"] and row["angle"] == f"Build on {said}."


def test_a_redraft_may_cite_a_document_the_first_review_was_shown(firm, monkeypatch):
    """The redraft is the same work of the same agent, so what it was shown for the first draft still holds, also when it does not search
    again. Undo: count only the documents shown at the step ``redo``."""
    company_documents(firm)
    inner, scripted, redo, first = firm._lib.drafts.research_standin, firm._lib.drafts._scripted_parts, {}, {}

    def research(ctx):
        redo["now"] = bool((ctx.get("context") or {}).get("look.changes"))
        return inner({**ctx, "tools": [t for t in ctx.get("tools") or [] if t != "sources_search"]} if redo["now"] else ctx)

    def parts_of(topic, docs):
        parts = scripted(topic, docs)
        if redo["now"]:
            return {**parts, "matches": first[topic["number"]]}
        first[topic["number"]] = parts["matches"]
        return parts
    monkeypatch.setitem(firm.pack.standins, "research:openteams-sbir-review", research)
    monkeypatch.setattr(firm._lib.drafts, "_scripted_parts", parts_of)
    ref = opened(firm)
    run_all_local(firm, log=quiet)
    decide(firm, "priya", ref, WF, "look", "redraft", changes="Say more of the risks.")
    run_all_local(firm, log=quiet)
    batch = read(firm, ref)
    sections = firm._lib.pages.scratch_sections(firm, run_of(firm, ref, WF), batch, firm._lib.source.row_ids(batch["topics"]))
    assert "[[DOC-" in first["DEMO-C01-01"] and {s["topic"]: s["parts"]["matches"] for s in sections} == first and not any(s["lost"] for s in sections)
