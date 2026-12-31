"""A solicitation's profile written and superseded by an organization's own actions (#770): the module's tests of the profile, run with its
two automations replaced by ``modules/sbir/own/write-profile`` and ``supersede-profile``, and what differs, said."""
import json
import re

import pytest

import test_sbir_solicitation as theirs
from builders.sbir_own import APPROVER, own_solicitation
from conftest import item_for, quiet
from nova import acting, agent_writes
from nova.agents.runner import run_all_local
from test_sbir import AGENT, firm, run_of  # noqa: F401
from test_sbir_limits import Firm
from test_sbir_setup_own import ALONE, OWN, own_action
from test_sbir_submission import comments_on
from test_sbir_solicitation import (  # noqa: F401
    WF,
    make_pdf,
    words,
    approve,
    drafted,
    lib,
    make,
    read,
    test_made_drafted_approved_in_force,
    test_newer_profile_supersedes_older,
    test_send_back_is_a_comment_and_drafts_again,
    test_the_criteria_are_drafted_with_the_profile_and_kept_by_phase,
)


def own_workflow():
    """The module's workflow of a profile with its two actions replaced by the organization's own, and the step that writes the older ones."""
    wf = json.loads((OWN.parent / "workflows" / "sbir-solicitation.json").read_text(encoding="utf-8"))
    for edge in wf["edge"]:
        for step in edge.get("do", []):
            if step["action"] == "sbir.write-profile":
                step["params"].pop("outside")
                step.update(action="own.write-profile", writes=["SbirSolicitation"], **{"as": "workflow"})
            if step["action"] == "sbir.supersede-profile":
                step.update(action="own.supersede-profile", reads=["SbirSolicitation"], writes=["SbirSolicitation"])
                edge["do"].append({"id": "older", "title": "Supersede each", "action": "record.update", "after": ["supersede"],
                                   "for_each": "{{supersede.older}}",
                                   "params": {"ref": "{{each}}", "set": {"status": "superseded", "superseded_by": {"reference": "{{run.record}}"}}}})
                break
    return wf


@pytest.fixture
def sol(firm):
    h = theirs.sol.__wrapped__(firm)
    boss = h.member(APPROVER)
    own_action(h, "write-profile")
    own_action(h, "supersede-profile")
    try:
        got = h.propose_workflow(boss, json.dumps(own_workflow()))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, theirs.WF, got["version"], alone=ALONE)
    return h


def said(h, ref):
    return sorted((c["body"], c["by"].split(":")[0], bool(c.get("outside"))) for c in comments_on(h, ref))


def test_the_older_one_is_told_and_names_the_newer(sol):
    h = sol
    old = drafted(h)
    approve(h, old)
    new = drafted(h)
    approve(h, new)
    assert read(h, old)["superseded_by"]["reference"] == new
    assert [b for b, _, _ in said(h, old)] == [f"Superseded by {h.key_of(new)}."]


def with_gaps(h, gaps="the page limits (invented)"):
    """A profile drafted with something the analyst could not establish, which the action writes as a comment."""
    ref = make(h)
    run = run_of(h, ref, theirs.WF, status="running")
    h.engine.complete(h.member(AGENT), item_for(h, run, "draft"), {"profile": json.dumps(theirs.GOOD), "gaps": gaps})
    run_all_local(h, log=quiet)
    return ref


def test_what_could_not_be_established_is_the_workflows_comment(sol):
    h = sol
    ref = with_gaps(h)
    assert said(h, ref) == [("what the analyst agent could not establish. the page limits (invented)", "workflow", True)]


def test_signed_on_a_page_the_approval_says_it_was_read(sol):
    h = sol
    old = with_gaps(h)
    with acting.at_a_page(h.member("priya")):
        approve(h, old)
    assert not read(h, old)["meta"].get("unread")
    new = with_gaps(h)
    with acting.at_a_page(h.member("priya")):
        approve(h, new)
    assert read(h, old)["status"] == "superseded" and read(h, new)["status"] == "in-force"


def test_approved_from_no_page_the_mark_stays(sol):
    """It differs: the module puts no mark. While it is there with a comment under it, a newer profile cannot supersede an older one."""
    h = sol
    old = with_gaps(h)
    approve(h, old)
    assert read(h, old)["meta"]["unread"]["words"]
    new = with_gaps(h)
    approve(h, new)
    run = run_of(h, new, theirs.WF)
    assert run["steps"]["supersede"]["state"] == "failed" and "nobody has read" in run["steps"]["supersede"]["error"]
    assert read(h, old)["status"] == read(h, new)["status"] == "in-force"


def test_read_first_it_supersedes(sol):
    h = sol
    old = with_gaps(h)
    agent_writes.read(h, h.member("priya"), old)
    approve(h, old)
    new = with_gaps(h)
    agent_writes.read(h, h.member("priya"), new)
    approve(h, new)
    assert read(h, old)["status"] == "superseded" and read(h, old)["superseded_by"]["reference"] == new


def test_a_limited_newer_profile_does_not_supersede(sol):
    """It differs: the module supersedes and says "a newer profile". An action writes nothing of a limited record where more may read."""
    h = sol
    old = drafted(h)
    approve(h, old)
    new = drafted(h)
    with acting.at_a_page(h.member("priya")):
        Firm(h).keep("new", new)
    approve(h, new)
    step = run_of(h, new, theirs.WF)["steps"]["supersede"]
    assert step["state"] == "failed" and "limited" in step["error"]
    assert read(h, old)["status"] == "in-force" and not said(h, old)


def test_the_parser_is_the_modules(sol):
    h = sol
    code = {}
    exec(compile((OWN / "write-profile.py").read_text(encoding="utf-8"), "write-profile", "exec"), code)  # noqa: S102 - this repository's file
    cases = [bad for bad, _ in theirs.test_guard_refuses_in_words.pytestmark[0].args[1]] + [theirs.GOOD, theirs.PROFILE, "", "[1]", "x" * 70000]
    for case in cases:
        raw = case if isinstance(case, str) else json.dumps(case)
        assert code["parse"](raw) == lib(h).parse(raw), raw[:80]


def test_the_check_answers_as_the_modules_guard_does(sol):
    """``own/check-profile``, asked as a skill's ``check: check-profile`` asks it: it takes what the module's guard takes, and
    refuses the rest in the guard's words."""
    h = sol
    own_action(h, "check-profile")
    by = {"id": h.member(AGENT)["id"], "kind": "agent"}
    bad = [b for b, _ in theirs.test_guard_refuses_in_words.pytestmark[0].args[1]]
    for case in [theirs.GOOD, theirs.PROFILE, "", "[1]", *bad]:
        raw = case if isinstance(case, str) else json.dumps(case)
        for values in ({"profile": raw, "gaps": ""}, {"profile": raw, "gaps": "g" * 10000}):
            want = lib(h).guard(values, None)
            refused = h.answer_refusal("check-profile", by=by, answer=values, inputs={})
            assert (refused is None) == (not want), (raw[:80], refused, want)
            assert refused is None or "; ".join(want)[:300] in refused
    assert h.answer_refusal("check-profile", by=by, answer={"outcome": "approve"}, inputs={}) is None


OWN_TEXT = "action:own.solicitation-text"


@pytest.fixture
def cut_sol(sol):
    """As ``sol``, and the analyst agent is shown the file by the organization's own action."""
    h = sol
    own_action(h, "solicitation-text")
    wf = json.loads((OWN.parent / "workflows" / "sbir-solicitation.json").read_text(encoding="utf-8"))
    boss = h.member(APPROVER)
    try:
        got = h.propose_workflow(boss, json.dumps(own_solicitation(wf)))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, theirs.WF, got["version"], alone=ALONE)
    return h


def own_shown(h, data, who=None, name="solicitation.txt", content_type="text/plain"):
    """What the own action shows ``who`` (the analyst agent) of a profile whose file is ``data``: its words joined, what it says was left out,
    and the draft item."""
    who = who or AGENT
    att = h.add_file(h.member("priya"), "SbirSolicitation", data, name, content_type)
    rec = h.create_record(h.member("priya"), "SbirSolicitation", {"solicitation_number": "DEMO-2027-02", "keeper": "priya", "file": att})
    item = item_for(h, run_of(h, f"SbirSolicitation/{rec['id']}", WF, status="running"), "draft")
    h.engine.claim(h.member(who), item)   # it is given as the workflow only to whoever has taken the work
    sections = h.engine.context(h.member(who), item)["context"][OWN_TEXT]["sections"]
    text = "".join(x["text"].split("]\n", 1)[1].split("\n", 1)[1] for x in sections)   # past each frame and its title
    text = text.split("\n[END UNTRUSTED")[0] if len(sections) == 1 else text.replace("\n[END UNTRUSTED CONTENT FROM THE WEB]", "")
    left = re.search(r"Left out, for the model holds no more: (.*?)\.(?:\n|$)", text)
    return text, left.group(1) if left else "", item


def test_a_small_window_cuts_the_own_text_and_says_what_is_left_out(cut_sol, monkeypatch):
    h = cut_sol
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    text = words(40000).strip()
    got, left_out, item = own_shown(h, text.encode())
    start = int(left_out.split("characters ")[1].split("–")[0])
    assert f"–{len(text)} of {len(text)}" in left_out and 1000 < start < 20000
    assert text[:start - 1] in got and text[:start] not in got
    size, room = h.models.prompt_size(h.member(AGENT), h.engine.context(h.member(AGENT), item))
    assert size <= room


def test_a_pdf_is_cut_by_characters_and_a_large_window_takes_all(cut_sol, monkeypatch):
    h = cut_sol
    pdf = make_pdf([[f"page {n} " + "invented words " * 5] * 4 for n in range(1, 51)])
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    got, left_out, _ = own_shown(h, pdf, name="solicitation.pdf", content_type="application/pdf")
    assert left_out.startswith("characters ") and "page 1 " in got and "page 50 " not in got   # by characters: an action is given no page breaks
    monkeypatch.setenv("OLLAMA_NUM_CTX", "200000")
    got, left_out, _ = own_shown(h, pdf, name="solicitation.pdf", content_type="application/pdf")
    assert not left_out and "page 50 " in got
