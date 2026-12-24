"""A submission's documents that are needed only at times (overlay 51, on document control's ``left_blank``): the analyst agent decides
whether such a document applies before it fills it, and leaves it blank with a reason or fills it as any other; whoever decides on
the submission sees which are left blank; and no agent's words are ever written in a field that signs or certifies in somebody's
name. The template, the topics and the company are invented; the model is the stand-in."""
import io
import zipfile

import pytest

from conftest import M, quiet
from nova.agents.runner import run_all_local
from test_openteams_sbir import AGENT, _fielded_documents, firm, package_docs, read, refused  # noqa: F401 - firm is a fixture
from test_openteams_sbir_accept_profile import profile
from test_openteams_sbir_submission import (WF, accepted_defined, approve, comments_on, fill_loop, open_item, release, running, stage, states_of,
                                            submitted, to_review)

WHEN = "a partner outside the company takes part"
WHY = "The company does all of the work itself, and no partner is named in its documents."
LETTER = "Backing letter"     # the first of the submission's documents by title, so it is the first chunk
SIGNED = "partner_signature"


def _with_letter(h, ref):
    """The fielded template's two documents and a letter needed only at times."""
    from dmstree import doc
    from test_dms_templates import dotx, para, sdt
    _fielded_documents(h, ref)
    doc(h, "priya", LETTER, ref, ("Letter.dotx", dotx(
        para("Topic: ", sdt(19, "topic_number", "Topic number")), para("Proposal: ", sdt(20, "proposal_key", "Proposal key")),   # what Nova fills
        para("Partner: ", sdt(21, "partner", "Partner")), para("Work: ", sdt(22, "partner_work", "What the partner does")),
        para("Signed: ", sdt(23, SIGNED, "Signature of the partner")))), needed_when=WHEN)


def shown(h, ref) -> dict:
    return h.pack.providers["dms-next-to-fill"](h.engine, running(h, ref), None, h.member(AGENT))


def guarded(h, ref, answer, by=None) -> list:
    ctx = {"context": {"provider:dms-next-to-fill": shown(h, ref)}, **({"by": by} if by else {})}
    return h.pack.guards["openteams-sbir-fill"]({"fields": [], "notes": [], "gaps": "", **answer}, ctx, h)


def write(h, ref, params):
    """The write that follows the analyst's step, with these answers."""
    run = running(h, ref)
    return h.pack.actions["openteams.sbir-fill-document"](h.engine, run, None, params, h.engine.automation_actor(run))


@pytest.fixture
def sub(firm):
    """One submission, made and waiting for the analyst agent, whose first chunk is the letter."""
    return firm, accepted_defined(firm, build=_with_letter)["DEMO-C01-01"]


def deciding(h, monkeypatch, why=WHY):
    """The stand-in analyst, except that a document the form says may be left blank is, with ``why``. The chunks it was shown."""
    real, seen = h.pack.standins["openteams-sbir-fill"], []

    def standin(ctx):
        chunk = ctx["context"]["provider:dms-next-to-fill"]
        seen.append(chunk)
        if chunk.get("needed_when"):
            return {**real(ctx), "answer": {"fields": [], "notes": [], "gaps": "", "left_blank": why}}
        return real(ctx)
    monkeypatch.setitem(h.pack.standins, "openteams-sbir-fill", standin)
    return seen


# ------------------------------------------------------------------------------------------------------------- the decision
def test_the_analyst_leaves_a_document_blank_that_does_not_apply_and_everyone_after_it_is_told(sub, monkeypatch):
    h, ref = sub
    seen = deciding(h, monkeypatch)
    fill_loop(h, ref)
    letter = package_docs(h, ref)[LETTER]
    rec = read(h, letter)
    assert rec["left_blank"] and rec["blank_because"] == WHY and rec["blank_by"] == AGENT
    assert [c.get("needed_when") for c in seen] == [WHEN, *[None] * (len(seen) - 1)]             # it is the first chunk, and the only such one
    assert len(seen) > 1 and all(c["document"] != letter for c in seen[1:])                      # the next chunk is another document's, and it is not asked again
    states = states_of(h, ref)
    assert {v for (t, _), v in states.items() if t.startswith(LETTER)} == {"guidance", "filled"}    # only what Nova filled when it was made
    assert {k for (t, k), v in states.items() if t.startswith(LETTER) and v == "filled"} == {"topic_number", "proposal_key"}
    assert all(v == "filled" for (t, _), v in states.items() if not t.startswith(LETTER))
    closing = " ".join(str(c.get("text") or c.get("body")) for c in comments_on(h, ref))
    assert f"{h.key_of(letter)}: intentionally left blank ({WHY.rstrip('.')})." in closing
    # the SME, the manager, the controller and the lead are each told, and none of them is held up by its fields
    steps = h.workflow(WF)[0]
    told = lambda who, step: " ".join(h.engine.warnings(M(h, who), running(h, ref), steps.step(step)))   # noqa: E731
    assert WHY in told("ethan", "finish")
    to_review(h, ref)
    assert WHY in told("daniel", "manage")
    approve(h, ref)
    assert WHY in told("priya", "control")
    release(h, ref)
    assert WHY in told("priya", "submit")
    submitted(h, ref)
    assert read(h, letter)["status"] == "released" and stage(h, ref) == "with-agency"


def test_a_document_that_may_apply_is_filled_as_any_other_when_the_analyst_says_nothing_of_leaving_it(sub):
    h, ref = sub
    fill_loop(h, ref)
    letter = package_docs(h, ref)[LETTER]
    assert not read(h, letter).get("left_blank")
    states = {k: v for (t, k), v in states_of(h, ref).items() if t.startswith(LETTER) and k.startswith("partner")}
    assert states == {"partner": "filled", "partner_work": "filled", SIGNED: "marked"}          # the signature waits for its person


def test_the_write_refuses_to_leave_blank_a_document_that_is_always_needed_and_the_submission_goes_to_its_expert(sub, monkeypatch):
    """The guard is passed by (as a fault would): the rule holds at the write too, and nothing is marked."""
    h, ref = sub
    monkeypatch.setitem(h.pack.guards, "openteams-sbir-fill", lambda values, ctx, hub=None: [])
    real = h.pack.standins["openteams-sbir-fill"]
    monkeypatch.setitem(h.pack.standins, "openteams-sbir-fill",
                        lambda ctx: {**real(ctx), "answer": {"fields": [], "notes": [], "gaps": "", "left_blank": WHY}})
    fill_loop(h, ref)
    docs = package_docs(h, ref)
    assert [t for t, r in docs.items() if read(h, r).get("left_blank")] == [t for t in docs if t.startswith(LETTER)]
    assert stage(h, ref) == "drafting" and open_item(h, running(h, ref), "finish")["assignee"] == "ethan"


# ------------------------------------------------------------------------------------------------------------- the hard rule
def test_the_rule_takes_a_document_left_blank_only_with_a_plain_reason_and_nothing_beside_it(sub):
    h, ref = sub
    assert shown(h, ref)["needed_when"] == WHEN
    assert guarded(h, ref, {"left_blank": WHY}) == []
    assert "either filled or left blank" in guarded(h, ref, {"left_blank": WHY, "fields": ["partner | Birch Lab (invented)"]})[0]
    assert "either filled or left blank" in guarded(h, ref, {"left_blank": WHY, "notes": ["partner | missing | Who is it?"]})[0]
    assert "either filled or left blank" in guarded(h, ref, {"left_blank": WHY, "figures": '{"partner": {}}'})[0]
    assert guarded(h, ref, {"left_blank": WHY, "fields": ["partner |", "partner_work |"]}) == []      # lines with no answer say nothing else
    assert "at most 400 characters" in guarded(h, ref, {"left_blank": "No partner. " * 40})[0]
    assert "web address" in guarded(h, ref, {"left_blank": "See https://example.org for why."})[0]
    write(h, ref, {"left_blank": WHY, "by": AGENT, "by_kind": "agent"})
    assert "needed_when" not in shown(h, ref) and shown(h, ref)["found"]                             # the next one is always needed
    assert "may not be left blank as a whole" in guarded(h, ref, {"left_blank": WHY})[0]
    assert guarded(h, ref, {"left_blank": WHY}, by=h.member("ethan")) == []                          # a person who does the step may


def test_a_person_who_does_the_step_may_leave_blank_a_document_that_is_always_needed(sub):
    h, ref = sub
    write(h, ref, {"left_blank": WHY, "by": AGENT, "by_kind": "agent"})
    here = shown(h, ref)["document"]
    assert "always needed" in refused(lambda: write(h, ref, {"left_blank": WHY, "by": AGENT, "by_kind": "agent"}), ValueError)[0]
    assert not read(h, here).get("left_blank")
    write(h, ref, {"left_blank": WHY, "gaps": "The topic is a weak fit (invented).", "by": "ethan", "by_kind": "person"})
    assert read(h, here)["blank_by"] == "ethan"
    assert any("weak fit (invented)" in str(c.get("text") or c.get("body")) for c in comments_on(h, ref))      # what was said of the chunk is kept


# ------------------------------------------------------------------------------------------------------ signing for somebody
def test_no_agent_s_words_are_written_in_a_field_that_signs_or_certifies_for_somebody(sub):
    h, ref = sub
    lines = ["partner | Birch Lab (invented)", "partner_work | Tests the parts.", f"{SIGNED} | Alex Roy"]
    said = guarded(h, ref, {"fields": lines})
    assert any("only a person signs or certifies" in p and SIGNED in p for p in said)
    assert not any("only a person signs" in p for p in guarded(h, ref, {"fields": lines}, by=h.member("ethan")))
    letter = shown(h, ref)["document"]
    write(h, ref, {"fields": lines, "notes": [], "gaps": "", "by": AGENT, "by_kind": "agent"})       # as if the rule had let it by
    states = {k: v for (t, k), v in states_of(h, ref).items() if t.startswith(LETTER) and k.startswith("partner")}
    assert states == {"partner": "filled", "partner_work": "filled", SIGNED: "marked"}
    assert b"Alex Roy" not in zipfile.ZipFile(io.BytesIO(h.db.get_file(read(h, letter)["file"]["blob"])[0])).read("word/document.xml")


@pytest.mark.parametrize("tag, title, does", [
    ("company_signature", "", True), ("x", "Signature of the partner", True), ("x", "Date signed", True), ("x", "I certify that", True),
    ("attest", "", True), ("x", "Signed by", True), ("signal_noise", "Signal to noise", False), ("certifications", "Certifications held", False),
    ("design", "Design of the part", False), ("x", "Authorized representative", False)])
def test_which_fields_sign_or_certify(firm, tag, title, does):
    assert firm._lib.fill.signs(tag, title) is does


def test_a_field_signs_by_its_tag_or_by_the_title_its_line_gives(firm):
    form = "\n".join(["- a_signature: Name (empty)", "- b: Signature (of the partner) (shows the template's guidance)", "- c: Name (empty)"])
    assert firm._lib.fill._signing({"tags": ["a_signature", "b", "c"], "form": form}) == ["a_signature", "b"]


# --------------------------------------------------------------------------------------------------------- what it decides from
def test_the_analyst_is_given_what_the_solicitation_asks_only_at_a_document_that_may_not_apply(sub):
    h, ref = sub
    ask = lambda: h.pack.providers["openteams-sbir-asks"](h.engine, running(h, ref), None, h.member(AGENT))   # noqa: E731
    assert ask() == {"found": False, "about": "No profile of this solicitation is in force, so nothing here says what it asks for."}
    profile(h, read(h, ref)["solicitation_number"], options=[{"phase": "I", "months": 6, "what": "A bridge"}])
    got = ask()
    assert got["found"] and got["sections"] == ["Technical Objectives:", "Identification and Significance:"]
    assert got["portal"] == ["Technical Abstract: Summary"] and got["options"] == ["6 months: A bridge"]     # the other phase's part is not said
    assert got["page_limits"] == ["Technical volume: at most 15 pages"]
    write(h, ref, {"left_blank": WHY, "by": AGENT, "by_kind": "agent"})
    assert ask() == {"found": False}


def test_the_deep_research_does_not_look_for_what_a_document_left_blank_asks(sub):
    h, ref = sub
    asked = lambda: " ".join(h._lib.dossier._asked(h, ref))   # noqa: E731
    assert "What the partner does" in asked()
    write(h, ref, {"left_blank": WHY, "by": AGENT, "by_kind": "agent"})
    assert "What the partner does" not in asked() and "Technical abstract" in asked()


def test_an_author_may_mark_and_undo_on_a_submission_s_document_and_the_agent_may_not_start_it(sub):
    from nova.hub import Denied
    h, ref = sub
    letter = package_docs(h, ref)[LETTER]
    with pytest.raises(Denied):
        h.engine.start(h.member(AGENT), "dms-leave-blank", record=letter, inputs={"reason": WHY})
    h.engine.start(h.member("ethan"), "dms-leave-blank", record=letter, inputs={"reason": WHY})
    run_all_local(h, log=quiet)
    assert read(h, letter)["blank_by"] == "ethan"
    h.engine.start(h.member("ethan"), "dms-needed-after-all", record=letter)
    run_all_local(h, log=quiet)
    assert not read(h, letter).get("left_blank")
