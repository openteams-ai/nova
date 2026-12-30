"""Scores and suggestions on a document package (dms 85, ``modules/dms/lib/scores.py``): a passage counts only when the document says it, a
suggestion only at a place that is there, an agent may act only on what an agent wrote, the total is worked out from the weights, at most
ten suggestions are kept with the wrong statements first, and the package's page shows it as an estimate. Everything is invented."""
import json
import re

import pytest

from conftest import M, tree_org
from nova import reach as reachmod
from dmslib import filecomments
from dmstree import NOVA, decide, doc, in_force, read, ref, release, release_contents, space, template
from test_dms_fill_comments import attach
from test_dms_required_fields import dlib, docs_of, file_of
from test_dms_templates import document_xml, dotx, para, sdt
from test_dms_xlsx_fill import book
from test_web import call, server, token  # noqa: F401 - server is a fixture

BOT = "Scribe agent"
THEME = "The depot moves by rail, so no truck enters the harbour before dawn."
TEAM = "Kim Roy has led nine depot moves since the harbour was rebuilt."
RAIL = "| The depot moves by rail, so no truck"


def heading(words: str) -> str:
    return f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{words}</w:t></w:r></w:p>'


@pytest.fixture
def dms(hub):
    tree_org(hub)
    hub.db.members.insert({"_id": "scribe", "id": "scribe", "kind": "agent", "name": BOT, "status": "active", "sponsor": "rana"})
    return hub


@pytest.fixture
def pkg(dms):
    """A package of a Word document with two headings and a workbook: an agent wrote the theme, Sam the team, nobody the plan."""
    h = dms
    t = template(h, "sam", "Bid pack", space(h, "Templates"))
    doc(h, "sam", "Proposal", t, ("Proposal.dotx", dotx(
        para("For the invented port."), heading("1. The Approach"), para(sdt(1, "theme", "Theme")), para("A fixed line under the approach."),
        heading("2. The Team"), para(sdt(2, "team", "Team lead")), heading("3. The Plan"), para(sdt(3, "plan", "Plan")))))
    doc(h, "sam", "Costs", t, ("Costs.xltx", book([("fill_client", "Inputs!$B$2")], template=True)))
    release(h, ref(t))
    where, run = ref(space(h, "Work")), {"id": "run-made", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": ref(t), "started_by": "sam"}
    made = dlib(h).folders.act_use_template(h.engine, run, None, {"template": ref(t), "where": where, "keeper": "sam", "title": "Harbour bid (invented)"},
                                            h.engine.automation_actor(run))["package"]
    at = docs_of(h, made)["Proposal"][0]
    pf = dlib(h).package_fields
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"theme": THEME}, source={"theme": ["DOC-900"]}, by=BOT)
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"team": TEAM}, said="Filled by Sam")
    return made


def key(h, pkg, title="Proposal"):
    return h.key_of(docs_of(h, pkg)[title][0])


def crit(*rows):
    return [{"name": n, "asks": f"Is the {n.lower()} good?", "weight": w} for n, w in rows]


def start(h, pkg, *rows, checks=(), title="First score", **kw):
    return dlib(h).scores.start_round(h, NOVA, pkg, title=title, criteria=crit(*rows), checks=[{"id": c.lower(), "title": c} for c in checks], **kw)


def save(h, pkg, score=None, **kw):
    return dlib(h).scores.save_answer(h, NOVA, pkg, score=score, **kw)


def close(h, pkg, **kw):
    return dlib(h).scores.close_round(h, NOVA, pkg, **kw)


def held(h, pkg):
    return dlib(h).scores.assessment_of(read(h, pkg))


def panel(h, pkg, name, who="sam"):
    """A card, as the page of a package has it until the type in force says the same in fields: the record without them."""
    return h.pack.panels[name]["show"](h, M(h, who), pkg, {k: v for k, v in read(h, pkg).items() if k not in dlib(h).scores.SAID})


def idea(k, place="The Approach", kind="better", gain="some", who="person", change="Say how many trains a day."):
    return f"{k} | {place} | {kind} | {gain} | {who} | {change}"


# ------------------------------------------------------------------------------------------------ what a reviewer reads
def test_the_documents_are_read_by_heading_with_their_fields_and_no_comment_in_them(dms, pkg):
    h, S = dms, dlib(dms).scores
    at = docs_of(h, pkg)["Proposal"][0]
    dlib(h).package_fields.fill_document(h, M(h, "sam"), at, read(h, at), {}, by=BOT, notes=[{"keys": ["theme"], "text": "A REMARK of the writer"}])
    got = {d["title"]: d for d in S.read_package(h, pkg)}
    one = got["Proposal"]
    assert [s["heading"] for s in one["sections"]] == ["", "1. The Approach", "2. The Team", "3. The Plan"] and THEME in one["sections"][1]["text"]
    assert {f["key"]: f["state"] for f in one["fields"]} == {"theme": "filled", "team": "filled", "plan": "guidance"}
    assert "REMARK" in str(filecomments.comments_in(file_of(h, at), "docx")) and "REMARK" not in str(got)


def test_what_does_not_fit_is_cut_from_the_longest_and_said_never_in_silence(dms):
    S = dlib(dms).scores
    docs = [{"ref": f"D/{n}", "key": f"DOC-{n}", "title": f"T{n}", "fields": [], "sections": [{"heading": "", "text": "x" * size}]} for n, size in ((1, 50), (2, 900), (3, 400))]
    whole, cut = S.shown_package(docs, 1350)
    assert cut == [] and [len(d["words"]) for d in whole] == [50, 900, 400]
    some, cut = S.shown_package(docs, 1000)
    assert some[0]["words"] == "x" * 50 and some[2]["words"] == "x" * 400                             # an even share of what is left holds these two
    assert some[1]["words"] == "x" * 550 + "\n(cut: the first 550 of 900 characters)" and cut == ["Only the first 550 of the 900 characters of DOC-2 (T2) were read."]


# ------------------------------------------------------------------------------------------------ quotes and places
def test_a_passage_counts_only_when_the_document_says_it(dms, pkg):
    h, S = dms, dlib(dms).scores
    docs, k = S.read_package(h, pkg), key(h, pkg)
    good, _, bad = S.sort_answer(docs, [f"{k} | The Approach {RAIL}", f"Proposal | The Plan | “KIM ROY has led   nine depot moves”"], [])
    assert bad == [] and [(p["heading"], p["quote"]) for p in good] == [("1. The Approach", "The depot moves by rail, so no truck"),
                                                                          ("2. The Team", "KIM ROY has led nine depot moves")]     # kept under the heading it is really under
    for line, why in ((f"{k} | The Approach | The depot moves by road, so no truck", "is not in"), (f"DOC-999 | The Approach {RAIL}", "not a document"),
                      (f"{key(h, pkg, 'Costs')} | Inputs {RAIL}", "is not in"), (f"{k} | The Approach | The depot", "too short"), ("The depot moves by rail", "is a line")):
        good, _, bad = S.sort_answer(docs, line, [])
        assert good == [] and len(bad) == 1 and why in bad[0], line
    assert len(S.sort_answer(docs, [f"{k} | The Approach {RAIL}"] * 6, [])[0]) == 4


def test_a_suggestions_place_must_be_a_heading_or_a_field_that_is_there(dms, pkg):
    h, S = dms, dlib(dms).scores
    docs, k = S.read_package(h, pkg), key(h, pkg)
    _, got, bad = S.sort_answer(docs, [], [idea(k, "The approach"), idea(k, "team lead", "WRONG", "Level", "Agent"), idea(k, "plan", change="Say when | and where")])
    assert bad == [] and [(s.get("heading"), s.get("field"), s["wrong"], s["gain"], s["who"]) for s in got] == [
        ("1. The Approach", None, False, "some", "person"), (None, "team", True, "level", "agent"), (None, "plan", False, "some", "person")]
    assert got[2]["change"] == "Say when | and where"
    for line, why in ((idea(k, "The Budget"), "no heading or field"), (idea("DOC-999"), "not a document"), (idea(k, kind="bad"), "say wrong or better"),
                      (idea(k, gain="lots"), "say wrong or better"), (idea(k, who="boss"), "say wrong or better"), (f"{k} | The Approach | better", "is a line")):
        _, got, bad = S.sort_answer(docs, [], line)
        assert got == [] and len(bad) == 1 and why in bad[0], line


@pytest.mark.parametrize("bad", [0, 6, 3.5, True, "4", None])
def test_a_score_is_a_whole_number_from_one_to_five(dms, bad):
    S = dlib(dms).scores
    assert "whole number from 1 to 5" in S.score_problem(bad)
    assert [S.score_problem(n) for n in (1, 5, 4.0)] == ["", "", ""] and sorted(S.LEVELS) == [1, 2, 3, 4, 5]


# ------------------------------------------------------------------------------------------------ a round
def test_a_round_is_worked_through_one_at_a_time_and_the_total_is_worked_out_from_the_weights(dms, pkg):
    h, S, k = dms, dlib(dms).scores, key(dms, pkg)
    start(h, pkg, ("Merit", 3), ("Team", 1), checks=["Limits"], said="The weights are invented.")
    assert S.next_of(read(h, pkg))["criterion"]["name"] == "Merit"
    got = save(h, pkg, 4, why="No numbers yet.", passages=[f"{k} | The Approach {RAIL}", f"{k} | The Approach | words it never says"], suggestions=[idea(k)], by=BOT)
    assert got == {"about": "Merit", "score": 4, "suggestions": 1, "dropped": 1}
    row = held(h, pkg)["rounds"][0]["criteria"][0]
    assert (row["score"], row["dropped"], len(row["passages"]), row["why"]) == (4, 1, 1, "No numbers yet.")
    with pytest.raises(ValueError, match="Team: the score is a whole number"):
        save(h, pkg, 9)
    save(h, pkg, 1)
    assert S.next_of(read(h, pkg))["check"]["title"] == "Limits"
    save(h, pkg)
    assert S.next_of(read(h, pkg)) is None
    with pytest.raises(ValueError, match="nothing left"):
        save(h, pkg, 3)
    assert close(h, pkg) == {"total": "3.3", "scored": 2, "of": 2, "suggestions": 1, "went_down": []}        # (3 x 4 + 1 x 1) / 4 = 3.25
    assert S.open_round(read(h, pkg)) is None and held(h, pkg)["rounds"][0]["note"] == ""


def test_what_the_reviewer_was_not_shown_is_said_with_its_score(dms, pkg):
    h, S, k, at = dms, dlib(dms).scores, key(dms, pkg), docs_of(dms, pkg)["Proposal"][0]
    cut, rules = f"Only the first 10 of the 900 characters of {k} (Proposal (draft)) were read.", "Only the first part of the rules was read."
    start(h, pkg, ("Merit", 1), ("Team", 1))
    save(h, pkg, 3, cut=[cut, rules])
    save(h, pkg, 3, cut=[cut, rules])
    close(h, pkg)
    assert held(h, pkg)["rounds"][0]["cut"] == [{"document": at, "said": "Only the first 10 of the 900 characters were read."}, rules]
    said, now = f"{k}: Only the first 10 of the 900 characters were read.", read(h, pkg)
    assert {said, rules} <= set(panel(h, pkg, "dms.score")["note"]) and {said, rules} <= set(S.summary_lines(held(h, pkg), h, M(h, "sam")))
    assert now["score_not_read"] == [{"document": at, "read": "Only the first 10 of the 900 characters were read."}] and rules in now["score_about"] and k not in now["score_about"]


def test_what_was_not_read_of_a_document_is_said_without_its_name_to_who_may_not_open_it(dms, pkg, server, monkeypatch):  # noqa: F811
    """Undo: keep the line as it was given (``tidy`` out of ``_write``): the text names the document to every reader."""
    h, S, k, at = dms, dlib(dms).scores, key(dms, pkg), docs_of(dms, pkg)["Proposal"][0]
    start(h, pkg, ("Merit", 1), ("Team", 1))
    save(h, pkg, 3, passages=[f"{k} | The Approach {RAIL}"], cut=[f"Only the first 10 of the 900 characters of {k} (Zephyr plan) were read."])
    S.no_score(h, NOVA, pkg, f"The scoring stopped ({k} (Zephyr plan): it is not a file; see PKG-9 ({at})).")
    assert read(h, pkg)["assessment"]["note"] == "The scoring stopped (a document: it is not a file; see PKG-9 (a document))."
    real = reachmod.Reach.kept_by
    named = lambda rec: rec if isinstance(rec, str) else f"{(rec or {}).get('resourceType')}/{(rec or {}).get('id')}"   # noqa: E731
    monkeypatch.setattr(reachmod.Reach, "kept_by", lambda self, rec: "unlisted" if (self.member or {}).get("id") == "sam" and named(rec) == at else real(self, rec))
    seen = h.read_record(M(h, "sam"), pkg)
    html = call(server, "GET", f"/records/{pkg}", token(h, "sam"))[1]
    history = str([(r["before"], r["after"], r.get("full_after"), r.get("note")) for r in h.history_rows(M(h, "sam"), pkg)])
    for words in (str(seen), html, history):
        assert "Zephyr" not in words and k not in words and "a document: it is not a file" in words, words[:300]
    lines = S.summary_lines(held(h, pkg), h, M(h, "sam"))
    assert "A document you may not open was not read in full." in lines and k not in str(lines) and at not in str(lines)
    assert k in str(S.summary_lines(held(h, pkg), h, M(h, "rana"))) and k not in str(S.summary_lines(held(h, pkg)))
    monkeypatch.setattr(S, "_on_page", lambda *a: False)
    card = str(panel(h, pkg, "dms.score"))
    assert "A document you may not open was not read in full." in card and k not in card


def test_a_line_kept_before_is_put_with_its_document_by_the_upgrade(dms, pkg):
    """Undo: the assessment out of what ``upgrade_fields`` writes."""
    h, S, k, at = dms, dlib(dms).scores, key(dms, pkg), docs_of(dms, pkg)["Proposal"][0]
    start(h, pkg, ("Merit", 1))
    save(h, pkg, 3)
    close(h, pkg)
    old = {n: v for n, v in read(h, pkg).items() if n not in S.SAID}
    old["assessment"]["rounds"][0]["cut"] = [f"Only the first 10 of the 900 characters of {k} (Proposal) were read."]
    h.records.place(*pkg.split("/", 1), old)
    h.upgrade_state = {}
    assert S.upgrade_fields(h, NOVA) == {"packages": 1, "not_the_same": 0, "more": False}
    now = read(h, pkg)
    assert now["assessment"]["rounds"][0]["cut"][0]["document"] == at == now["score_not_read"][0]["document"] and k not in now["score_about"]


def test_a_document_marked_as_left_blank_is_read_as_that_and_not_as_its_template(dms, pkg, monkeypatch):
    h, S = dms, dlib(dms).scores
    docs = dlib(h).package_fields.package_documents(h, pkg)
    monkeypatch.setattr(dlib(h).package_fields, "package_documents", lambda *a: [(r, {**d, "left_blank": "intentionally left blank", "blank_because": "No partner takes part."}) for r, d in docs])
    got = S.read_package(h, pkg)
    assert got and all(d["blank"] and d["fields"] == [] and d["sections"] == [{"heading": "Left blank", "text": "This document is intentionally left blank: No partner takes part."}] for d in got)
    assert S.place_of(got[0], "left blank") == {"heading": "Left blank", "place": "Left blank"}                # a suggestion that it is needed after all has a place


def test_only_what_an_agent_wrote_and_nobody_changed_since_is_for_an_agent(dms, pkg):
    h, k = dms, key(dms, pkg)
    at = docs_of(h, pkg)["Proposal"][0]
    start(h, pkg, checks=["Claims"])
    save(h, pkg, suggestions=[idea(k, p, who="agent", change=f"Change {p}") for p in ("theme", "The Approach", "team", "The Team", "plan", "The Plan")])
    who = {s["change"]: s["who"] for s in held(h, pkg)["suggestions"]}
    assert who == {"Change theme": "agent", "Change The Approach": "agent", "Change team": "person", "Change The Team": "person", "Change plan": "person", "Change The Plan": "person"}
    assert all(s.get("because") for s in held(h, pkg)["suggestions"] if s["who"] == "person")
    S, pf = dlib(h).scores, dlib(h).package_fields
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"plan": "Two trains a day."}, source={"plan": ["DOC-900"]}, by=M(h, "sam")["name"])             # a person who did the agent's step
    assert "plan" in pf.still_filled(h, at, read(h, at)) and set(S.agent_fields(h, at, read(h, at))) == {"theme"}
    flat = dlib(h).office_flip
    by_hand = flat.rewrite(file_of(h, at), {"word/document.xml": document_xml(file_of(h, at)).replace("before dawn", "before noon").encode()})
    attach(h, at, by_hand, "Proposal.docx")
    start(h, pkg, checks=["Claims"])
    save(h, pkg, suggestions=[idea(k, "theme", who="agent")])
    assert [s["who"] for s in held(h, pkg)["suggestions"]] == ["person"]


def test_at_most_ten_are_kept_wrong_ones_first_then_by_what_they_are_worth(dms, pkg):
    h, k = dms, key(dms, pkg)
    start(h, pkg, ("Light", 1), ("Heavy", 5), checks=["Claims"])
    save(h, pkg, 3, suggestions=[idea(k, gain="level", change="light level"), idea(k, gain="none", change="light none")] + [idea(k, change=f"light {n}") for n in range(5)])
    save(h, pkg, 3, suggestions=[idea(k, gain="level", change="heavy level"), idea(k, change="heavy some"), idea(k, change="light 0")])
    save(h, pkg, suggestions=[idea(k, kind="wrong", gain="none", change="wrong, small"), idea(k, kind="wrong", gain="level", change="wrong, large")])
    assert panel(h, pkg, "dms.suggestions") is None                                     # not shown until they are in order
    close(h, pkg)
    got = held(h, pkg)
    assert [s["change"] for s in got["suggestions"]] == ["wrong, large", "wrong, small", "heavy level", "light level", "heavy some", *(f"light {n}" for n in range(5))]
    assert [s["n"] for s in got["suggestions"]] == list(range(1, 11)) and got["left_out"] == 1


def test_a_second_round_keeps_the_first_and_its_suggestions_and_says_what_went_down(dms, pkg):
    h, S, k = dms, dlib(dms).scores, key(dms, pkg)
    start(h, pkg, ("Merit", 1), ("Team", 1), checks=["Claims"])
    save(h, pkg, 3, suggestions=[idea(k, who="agent"), idea(k, change="Name the crane.")])
    save(h, pkg, 4)
    save(h, pkg)
    close(h, pkg)
    assert S.set_done(h, NOVA, pkg, {1: (True, "Said six trains."), 2: (False, "No crane is named anywhere."), 9: (True, "x")}) == 2
    start(h, pkg, ("Merit", 1), ("Team", 1), title="After the changes")
    save(h, pkg, 5, passages=[f"{k} | The Approach {RAIL}"])
    save(h, pkg, 3)
    assert close(h, pkg)["went_down"] == ["Team went down, from 4 to 3."]
    got = held(h, pkg)
    assert [[c["score"] for c in r["criteria"]] for r in got["rounds"]] == [[3, 4], [5, 3]]
    assert [(s["n"], s["state"], s["done"]) for s in got["suggestions"]] == [(1, "done", "Said six trains."), (2, "open", "No crane is named anywhere.")]
    card = panel(h, pkg, "dms.score")
    assert card["tags"][0]["text"] == "3.5 of 5 → 4.0 of 5" and "Team went down, from 4 to 3." in card["lines"]
    assert [r["tags"][0] for r in card["rows"]] == [{"text": "3 → 5 of 5", "tone": "done"}, {"text": "4 → 3 of 5", "tone": "attention"}]
    lines = h.pack.providers["dms-package-score"](h.engine, {"record": pkg}, None, M(h, "sam"))
    assert lines[0].startswith("Score: 4.0 of 5; before that, 3.5 of 5. An agent's estimate, not a prediction") and lines[1:] == ["Team went down, from 4 to 3.", "1 suggestion open."]


def test_a_round_that_was_not_finished_says_so_and_a_package_with_no_score_says_why(dms, pkg):
    h, S = dms, dlib(dms).scores
    assert panel(h, pkg, "dms.score") is None and S.summary_lines(held(h, pkg)) == []
    start(h, pkg, ("Merit", 1), ("Team", 1), checks=["Claims"])
    assert panel(h, pkg, "dms.score")["lines"] == ["It is being scored."]
    save(h, pkg, 4)
    S.no_score(h, NOVA, pkg, "The reviewer agent did not finish.")
    got = held(h, pkg)
    assert got["rounds"][0]["closed"] and "Not finished: Team, Claims." in got["rounds"][0]["note"] and got["note"] == "The reviewer agent did not finish."
    assert any("4.0 of 5 (1 of 2 criteria scored)" in x for x in S.summary_lines(got))
    with pytest.raises(ValueError, match="No round is open"):
        close(h, pkg)
    start(h, pkg, checks=["Claims"], note="No criteria are named, so there is no score.")
    assert S.next_of(read(h, pkg))["check"] and held(h, pkg)["note"] == "No criteria are named, so there is no score."


def test_only_the_first_and_the_latest_rounds_stay_on_the_package(dms, pkg):
    for n in range(1, 10):
        start(dms, pkg, ("Merit", 1), title=f"Round {n}")
        save(dms, pkg, 3)
        close(dms, pkg)
    assert [r["n"] for r in held(dms, pkg)["rounds"]] == [1, 5, 6, 7, 8, 9]


def test_an_agents_words_are_replaced_only_where_an_agent_wrote_and_nobody_changed_them(dms, pkg):
    h, S, pf = dms, dlib(dms).scores, dlib(dms).package_fields
    at = docs_of(h, pkg)["Proposal"][0]
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {}, by=BOT, notes=[{"keys": ["theme"], "text": "Is it so?"}])
    new = "Six trains a day carry the whole depot before dawn."
    was = pf.held_words(file_of(h, at), "docx")["theme"]
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"theme": new}, by=BOT, source={"theme": []})
    assert was and pf.held_words(file_of(h, at), "docx")["theme"] == was != new                                 # a fill never writes over words
    got = S.change_fields(h, NOVA, at, {"theme": new, "team": "Somebody else led them.", "plan": "A plan."}, by=BOT, source={"theme": ["DOC-901"]})
    assert got == {"changed": ["theme"], "refused": ["team", "plan"]}
    held_now = pf.held_words(file_of(h, at), "docx")
    assert held_now["theme"] == new and held_now["team"] == TEAM and "plan" not in held_now
    assert pf.still_filled(h, at, read(h, at))["theme"] == {"from": "DOC-901", "by": BOT}                       # the form says who wrote it, and from what
    assert [c["text"] for c in filecomments.comments_in(file_of(h, at), "docx")] == ["Is it so?"]
    assert S.change_fields(h, NOVA, at, {"theme": new}, by=BOT) == {"changed": [], "refused": []}
    by_hand = dlib(h).office_flip.rewrite(file_of(h, at), {"word/document.xml": document_xml(file_of(h, at)).replace("Six trains", "Nine trains").encode()})
    attach(h, at, by_hand, "Proposal.docx")
    assert S.change_fields(h, NOVA, at, {"theme": "Mine again."}, by=BOT) == {"changed": [], "refused": ["theme"]}
    assert pf.held_words(file_of(h, at), "docx")["theme"].startswith("Nine trains")


def test_a_workbook_cell_an_agent_wrote_is_written_again_and_one_a_fill_left_alone_is_not(dms, pkg):
    h, S, pf = dms, dlib(dms).scores, dlib(dms).package_fields
    at = docs_of(h, pkg)["Costs"][0]
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"client": "Port of Nowhere"}, source={"client": []}, by=BOT)
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"client": "Port of Elsewhere"}, source={"client": []}, by=BOT)
    assert pf.held_words(file_of(h, at), "xlsx")["client"] == "Port of Nowhere"                                 # a fill never writes over words
    assert S.change_fields(h, NOVA, at, {"client": "Port of Elsewhere"}, by=BOT)["changed"] == ["client"]
    assert pf.held_words(file_of(h, at), "xlsx")["client"] == "Port of Elsewhere"


def test_a_shape_on_a_slide_an_agent_wrote_is_written_again_and_one_a_person_wrote_is_not(dms):
    from test_dms_pptx_fill import good, words
    h, S, pf = dms, dlib(dms).scores, dlib(dms).package_fields
    at = ref(doc(h, "sam", "Deck", space(h, "Work"), ("Deck.pptx", good())))
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"title": "Depot move", "owner": "Kim"}, source={"title": [], "owner": []}, by=BOT)
    pf.fill_document(h, M(h, "sam"), at, read(h, at), {"title": "Depot move by rail"}, source={"title": []}, by=BOT)
    assert pf.held_words(file_of(h, at), "pptx")["title"] == "Depot move"                                        # a fill never writes over words
    got = S.change_fields(h, NOVA, at, {"title": "Depot move by rail", "summary": "Mine now.", "Budget": "Mine."}, by=BOT)
    assert got == {"changed": ["title"], "refused": ["summary", "Budget"]}
    assert pf.held_words(file_of(h, at), "pptx") == {"title": "Depot move by rail", "owner": "Kim", "summary": "Already written"}
    assert "Invented footer" in words(file_of(h, at))
    assert pf.fill_file(file_of(h, at), "pptx", {"title": ""}, over={"title"}, mark=True)[2] == ["Budget"]        # filled and given nothing: it stays, unmarked


def test_a_place_may_be_named_with_the_word_field_or_heading_before_it_and_a_whole_name_wins(dms):
    S = dlib(dms).scores
    doc = {"fields": [{"key": "team", "title": "The team"}, {"key": "work", "title": "Work"}],
           "sections": [{"heading": "", "text": ""}, {"heading": "2. Field work", "text": ""}, {"heading": "3. Budget", "text": ""}]}
    team = {"field": "team", "place": "The team"}
    assert [S.place_of(doc, n) for n in ("team", "field team", "Field The team", "[field team]")] == [team] * 4
    assert S.place_of(doc, "heading Budget") == S.place_of(doc, "Heading 3. Budget") == {"heading": "3. Budget", "place": "3. Budget"}
    assert S.place_of(doc, "field work") == {"heading": "2. Field work", "place": "2. Field work"}              # not the field "work"
    assert [S.place_of(doc, n) for n in ("field", "field nowhere", "heading", "the field team", "fieldteam")] == [None] * 5


# ------------------------------------------------------------------------------------------------ comments and the page
def test_each_open_suggestion_becomes_one_comment_at_its_place_and_only_once(dms, pkg):
    h, S, k = dms, dlib(dms).scores, key(dms, pkg)
    at = docs_of(h, pkg)["Proposal"][0]
    start(h, pkg, checks=["Claims"])
    save(h, pkg, suggestions=[idea(k, "team", "wrong", change="Name who led them."), idea(k, change="Say how many trains."), idea(k, "The Plan", change="Write a plan.")])
    close(h, pkg)
    got = S.place_comments(h, NOVA, pkg, by="Reader agent")
    assert got["placed"] == 2 and [s["change"] for s in got["unplaced"]] == ["Write a plan."]                 # nothing is written under that heading yet
    said = [c for c in filecomments.comments_in(file_of(h, at), "docx") if c["author"] == "Reader agent"]
    assert len(said) == 2 and any("Name who led them. (This may be wrong as it stands." in c["text"] for c in said)
    assert S.place_comments(h, NOVA, pkg, by="Reader agent")["placed"] == 0
    assert len([c for c in filecomments.comments_in(file_of(h, at), "docx") if c["author"] == "Reader agent"]) == 2
    assert dlib(h).package_fields.held_words(file_of(h, at), "docx")["team"] == TEAM                         # no word of the document changed


def test_the_packages_page_shows_the_score_as_an_estimate_and_links_each_suggestion_to_its_document(dms, pkg, server):  # noqa: F811
    h, k = dms, key(dms, pkg)
    at = docs_of(h, pkg)["Proposal"][0]
    start(h, pkg, ("Merit", 1), checks=["Claims"])
    save(h, pkg, 3, why="No <b>numbers</b>.", passages=[f"{k} | The Approach {RAIL}"], suggestions=[idea(k)])
    save(h, pkg)
    close(h, pkg)
    status, html = call(server, "GET", f"/records/{pkg}", token(h, "sam"))[:2]
    assert status == 200 and "An agent&#x27;s estimate, not a prediction" in html and '3.0 <span class="unit">of 5</span>' in html and "No &lt;b&gt;numbers" in html
    assert "<h2>Score</h2>" not in html and "<h2>Suggestions</h2>" not in html                              # its fields say it: no card does
    row = html.split("scope=colgroup>Suggestions</th>", 1)[1].split("</table>", 1)[0]
    assert re.search(rf'href="[^"]*(?:{re.escape(at)}|{re.escape(k)})', row) and "Say how many trains a day." in row and "A person" in row
    form = call(server, "GET", f"/records/{pkg}?edit=1", token(h, "sam"))[1]
    assert not any(f'name="{n}"' in form for n in ("assessment", *dlib(h).scores.SAID))


# ------------------------------------------------------------------------------------------------ the fields that take the cards' place
def two_rounds(h, pkg):
    """A full review, what was done about it, and the score after the changes: the second criterion went down."""
    k, S = key(h, pkg), dlib(h).scores
    start(h, pkg, ("Merit", 3), ("Team", 1), checks=["Claims"], said="The weights are invented.")
    save(h, pkg, 3, why="No numbers.", passages=[f"{k} | The Approach {RAIL}"], suggestions=[idea(k, "theme", who="agent"), idea(k, "The Team", "wrong", "level", change="Name the crane.")])
    save(h, pkg, 4)
    save(h, pkg)
    close(h, pkg)
    first = same_as_the_cards(h, pkg)
    S.set_done(h, NOVA, pkg, {2: (True, "Said six trains."), 1: (False, "No crane is named anywhere.")})
    start(h, pkg, ("Merit", 3), ("Team", 1), title="After the changes")
    save(h, pkg, 5, passages=[f"{k} | The Approach {RAIL}"], cut=["Only the first 10 characters were read."])
    save(h, pkg, 3)
    close(h, pkg)
    return first


def same_as_the_cards(h, pkg):
    """What the fields of a package say, each checked against its two cards."""
    rec, score, ideas = read(h, pkg), panel(h, pkg, "dms.score"), panel(h, pkg, "dms.suggestions")
    of = lambda r: f"{r['before']} \u2192 {r['score']} of 5" if "before" in r else f"{r['score']} of 5" if "score" in r else "not scored"   # noqa: E731
    assert score["tags"][0]["text"].endswith(f"{rec['score']} of 5")
    assert [(f"{r['criterion']} (weight {r['weight']})", of(r)) for r in rec["score_by_criterion"]] == [(r["text"], r["tags"][0]["text"]) for r in score["rows"]]
    said = " ".join(rec["score_about"].split("\n") + [r.get("why", "") for r in rec["score_by_criterion"]] + [r["quote"] for r in rec.get("score_passages") or []])
    for words in [*score["lines"], *score["note"], *ideas["note"]]:
        assert words in said, words
    for row, r in zip(score["rows"], rec["score_by_criterion"], strict=True):
        assert row["detail"].startswith(r.get("why", ""))
    assert len(ideas["rows"]) == len(rec["suggestions"])
    for row, r in zip(ideas["rows"], rec["suggestions"], strict=True):
        assert row["ref"] == r["document"] and row["text"] == f"{r['n']}. {h.key_of(r['document'])}, {r['place']}" and f"{r['about']}: {r['change']}" in row["detail"]
        assert ("Done" in str(row["tags"])) == r["state"].startswith("Done") and ("May be wrong" in str(row["tags"]) or r["state"].startswith("Done") or "wrong" not in r["worth"])
        assert not (did := r["state"].partition(": ")[2]) or did in row["detail"]
    return rec


def test_the_fields_say_what_the_cards_said_before_and_after_a_second_round(dms, pkg):
    first, now = two_rounds(dms, pkg), None
    assert (str(first["score"]), len(first["suggestions"]), "before" in str(first["score_by_criterion"])) == ("3.3", 2, False)
    assert [s["worth"] for s in first["suggestions"]] == ["May be wrong as it stands; could raise it by a level", "Would help some"]
    assert [(p["criterion"], p["heading"]) for p in first["score_passages"]] == [("Merit", "1. The Approach")]
    now = same_as_the_cards(dms, pkg)
    assert str(now["score"]) == "4.5" and [(r["before"], r["score"]) for r in now["score_by_criterion"]] == [(3, 5), (4, 3)]
    assert [s["state"] for s in now["suggestions"]] == ["Open: No crane is named anywhere.", "Done: Said six trains."]
    assert "Team went down, from 4 to 3." in now["score_about"] and "Before that, 3.3 of 5." in now["score_about"]


def test_the_cards_stay_until_the_type_in_force_has_the_fields_and_an_older_score_is_written_into_them_once(dms, pkg, server):  # noqa: F811
    """Undo: draw no card (``_on_page`` always true): the old type's page says no score at all."""
    h, S = dms, dlib(dms).scores
    new = json.loads(h._active_row("type", "DocumentPackage")["source"])
    in_force(h, {**new, "field": [f for f in new["field"] if f["name"] not in S.SAID]})                    # the type before this version, whose code runs already
    shown = lambda: call(server, "GET", f"/records/{pkg}", token(h, "sam"))[1]   # noqa: E731
    start(h, pkg, ("Merit", 1), ("Team", 1), checks=["Claims"])
    save(h, pkg, 3, passages=[f"{key(h, pkg)} | The Approach {RAIL}"], suggestions=[idea(key(h, pkg))])
    save(h, pkg, 4)
    save(h, pkg)
    close(h, pkg)
    assert not set(S.SAID) & set(read(h, pkg))
    html = shown()
    assert "<h2>Score</h2>" in html and "<h2>Suggestions</h2>" in html
    h.upgrade_state = {}
    assert S.upgrade_fields(h, NOVA) is None                                                              # it waits for the type
    release_contents(h, pkg)                                                                              # its approval waits for each document in it (#76)
    h.update_record(M(h, "sam"), pkg, {"status": "review"})
    decide(h, pkg, "approve", workflow="dms-package")
    h.records.rank({pkg: {"in": read(h, pkg)["owned_by"]["reference"], "at": "m"}})                       # somebody put it in order where it is
    signed, was = h.signatures(M(h, "amara"), pkg), read(h, pkg)
    assert was["status"] == "released" and signed and all(x["current"] for x in signed)
    in_force(h, new)
    html = shown()
    assert "<h2>Score</h2>" in html and "<th>Score</th>" not in html                                      # the fields are there, and hold nothing yet
    last = h.db.events.find_one({}, sort=[("seq", -1)])["seq"]
    h.upgrade_state = {}
    assert S.upgrade_fields(h, NOVA) == {"packages": 1, "not_the_same": 0, "more": False}
    assert h.db.events.find_one({}, sort=[("seq", -1)])["seq"] == last                                    # nobody is told, and nothing is set going
    same_as_the_cards(h, pkg)
    now = read(h, pkg)
    assert now["meta"] == was["meta"] and {k: v for k, v in now.items() if k not in S.SAID} == was
    assert h.signatures(M(h, "amara"), pkg) == signed
    html = shown()
    assert "<h2>Score</h2>" not in html and "<h2>Suggestions</h2>" not in html and "<th>Score</th>" in html and "scope=colgroup>Suggestions</th>" in html
    h.upgrade_state = {}
    assert S.upgrade_fields(h, NOVA)["packages"] == 0


def test_a_view_screen_with_no_place_for_the_fields_keeps_the_cards(dms, pkg, server):  # noqa: F811
    h = dms
    two_rounds(h, pkg)
    new = json.loads(h._active_row("type", "DocumentPackage")["source"])
    in_force(h, {**new, "screen": [{"id": "view", "tab": [{"label": "Package", "fields": ["title", "score"]}]}]})
    html = call(server, "GET", f"/records/{pkg}", token(h, "sam"))[1]
    assert "<h2>Score</h2>" in html and "<h2>Suggestions</h2>" in html


def test_a_document_the_reader_may_not_open_has_no_row_on_the_page(dms, pkg, server, monkeypatch):  # noqa: F811
    h, k = dms, key(dms, pkg)
    start(h, pkg, ("Merit", 1), checks=["Claims"])
    save(h, pkg, 3, passages=[f"{k} | The Approach {RAIL}"], suggestions=[idea(k, change="SECRET words"), idea(key(h, pkg, "Costs"), "client", change="Name the client.")])
    save(h, pkg)
    close(h, pkg)
    at, real = docs_of(h, pkg)["Proposal"][0], reachmod.Reach.kept_by

    def kept_by(self, rec):
        named = rec if isinstance(rec, str) else f"{(rec or {}).get('resourceType')}/{(rec or {}).get('id')}"
        return "unlisted" if (self.member or {}).get("id") == "sam" and named == at else real(self, rec)
    html = lambda: call(server, "GET", f"/records/{pkg}", token(h, "sam"))[1]   # noqa: E731
    assert "SECRET words" in html() and "so no truck" in html()
    monkeypatch.setattr(reachmod.Reach, "kept_by", kept_by)
    page = html()
    assert "SECRET" not in page and "so no truck" not in page and k not in page and "Name the client." in page
    assert page.count("Rows about records you may not open are not shown.") == 2                 # of the suggestions, and of the passages
    assert "<h2>Score</h2>" not in page and "<h2>Suggestions</h2>" not in page                             # the fields say it: no card beside them
    read_ = h.read_record(M(h, "sam"), pkg)
    assert read_["meta"]["rows_left_out"] == ["assessment", "score_passages", "suggestions"]
    assert "SECRET" not in str(read_) and "so no truck" not in str(read_)
    found = lambda who, text: ([r["id"] for r in h.search_records(M(h, who), "DocumentPackage", text=text)],   # noqa: E731
                               h.count_records(M(h, who), "DocumentPackage", text=text))
    assert found("rana", "secret words")[1] == 1 and found("sam", "secret words") == ([], 0) and found("sam", "name client")[1] == 1
    monkeypatch.setattr(dlib(h).scores, "_on_page", lambda *a: False)                                    # where the cards are still drawn, they count it
    score, ideas = (h.pack.panels[name]["show"](h, M(h, "sam"), pkg, read_) for name in ("dms.score", "dms.suggestions"))
    assert "in a document you may not read" in str(score) and "There are some on documents you may not read." in ideas["note"] and "SECRET" not in str(ideas)
    assert "SECRET" not in str([(r["before"], r["after"], r.get("full_after")) for r in h.history_rows(M(h, "sam"), pkg)])


def test_of_a_suggestion_on_a_document_the_reader_may_not_read_it_is_only_said_that_there_are_some(dms, pkg, monkeypatch):
    h, k = dms, key(dms, pkg)
    start(h, pkg, ("Merit", 1), checks=["Claims"])
    save(h, pkg, 3, passages=[f"{k} | The Approach {RAIL}"])
    save(h, pkg, suggestions=[idea(k, change="SECRET words")])
    close(h, pkg)
    assert "SECRET" in str(panel(h, pkg, "dms.suggestions")) and "so no truck" in str(panel(h, pkg, "dms.score"))
    monkeypatch.setattr(dlib(h).folders, "may_read_record", lambda *a: False)
    got = panel(h, pkg, "dms.suggestions")
    card = str(panel(h, pkg, "dms.score"))
    assert "so no truck" not in card and k not in card and "3 of 5" in card and "in a document you may not read" in card
    assert "SECRET" not in str(got) and got["rows"] == [] and "There are some on documents you may not read." in got["note"]


def test_no_person_writes_a_score_by_hand_and_no_signature_covers_it(dms, pkg):
    h = dms
    from nova.hub import HubError
    with pytest.raises(HubError):
        h.update_record(M(h, "sam"), pkg, {"assessment": {"rounds": []}})
    with pytest.raises(HubError):
        h.update_record(M(h, "sam"), pkg, {"score": "5.0"})
    assert {"assessment", *dlib(h).scores.SAID} <= {f["name"] for f in h.record_type("DocumentPackage").fields if f.get("note")}
