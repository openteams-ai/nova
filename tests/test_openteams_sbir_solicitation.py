"""The SBIR solicitation profile (``SbirSolicitation``, workflow ``openteams-sbir-solicitation``): made with the solicitation's file, drafted by the
analyst agent (the stand-in: no model), approved by the SBIR lead (signed) or sent back (a comment), in force, superseded by a newer one with the
same number; the guard on the agent's answer; and what the overlay reads back (``profile_for``, ``limits_for``, ``portal_for``, ``heading_problems``)."""
import json

import pytest

from conftest import item_for, quiet
from nova.agents.runner import run_all_local
from nova.hub import Invalid
from test_openteams_sbir import AGENT, firm, read, run_of  # noqa: F401

WF = "openteams-sbir-solicitation"


@pytest.fixture
def sol(firm):
    firm.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["openteams-sbir-solicitation"]}})
    return firm


def make(h, number="DEMO-2027-01"):
    att = h.add_file(h.member("priya"), "SbirSolicitation", b"Solicitation text. Section I Identification and Significance.", "solicitation.txt", "text/plain")
    rec = h.create_record(h.member("priya"), "SbirSolicitation", {"solicitation_number": number, "keeper": "priya", "file": att})
    return f"SbirSolicitation/{rec['id']}"


def drafted(h, number="DEMO-2027-01"):
    ref = make(h, number)
    run_all_local(h, log=quiet)
    return ref


def approve(h, ref):
    run = run_of(h, ref, WF, status="running")
    return h.engine.decide(h.member("priya"), item_for(h, run, "check"), "approve", "Checked against the file.")


def lib(h):
    return h.pack.scripts.sbir_solicitation


def test_made_drafted_approved_in_force(sol):
    h = sol
    ref = drafted(h)
    rec = read(h, ref)
    assert rec["status"] == "drafting"
    assert [s["heading"] for s in rec["sections"]][:2] == ["Identification and Significance", "Technical Objectives"]
    assert rec["max_proposals"] == 2 and len(rec["page_limits"]) == 2
    approve(h, ref)
    assert read(h, ref)["status"] == "in-force"
    assert lib(h).profile_for(h, "demo-2027-01")["id"] == rec["id"]


def test_send_back_is_a_comment_and_drafts_again(sol):
    h = sol
    ref = drafted(h)
    run = run_of(h, ref, WF, status="running")
    h.engine.decide(h.member("priya"), item_for(h, run, "check"), "send-back", "The page limits are missing.")
    assert read(h, ref)["status"] == "drafting"
    assert any("The page limits are missing." in c["body"] for c in h.db.live_comments.find({"ref": ref}))
    assert lib(h).profile_for(h, "DEMO-2027-01") is None
    run_all_local(h, log=quiet)
    assert read(h, ref)["status"] == "drafting"


def test_newer_profile_supersedes_older(sol):
    h = sol
    old = drafted(h)
    approve(h, old)
    new = drafted(h)
    other = drafted(h, "DEMO-OTHER")
    approve(h, other)
    approve(h, new)
    assert read(h, old)["status"] == "superseded"
    assert read(h, other)["status"] == "in-force"
    assert lib(h).profile_for(h, "DEMO-2027-01")["id"] == new.split("/")[1]
    assert any("Superseded by" in c["body"] for c in h.db.live_comments.find({"ref": old}))


GOOD = {"sections": [{"phase": "Phase I", "order": 1, "heading": "A", "max_words": 10}]}


@pytest.mark.parametrize("bad,word", [
    ("not json", "JSON"),
    ({"nope": 1}, "not a key"),
    ({"sections": [{"phase": "III", "order": 1, "heading": "A"}]}, "phase is I or II"),
    ({"sections": [{"phase": "I", "order": 1, "heading": "A"}, {"phase": "I", "order": 1, "heading": "B"}]}, "used twice"),
    ({"page_limits": [{"phase": "I", "document": "T", "max_pages": 0}]}, "positive"),
    ({"page_limits": [{"phase": "I", "document": "T", "max_pages": -3}]}, "positive"),
    ({"header": "<b>x</b>"}, "HTML"),
    ({"header": "see https://x.example"}, "web address"),
    ({"title": "x" * 400}, "characters"),
    ({"sections": [{"phase": "I", "heading": "A"}]}, "order"),
    ({"max_proposals": 1.5}, "whole"),
    ({"sections": [{"phase": "I", "order": n, "heading": "H"} for n in range(1, 70)]}, "at most"),
])
def test_guard_refuses_in_words(sol, bad, word):
    g = lib(sol).guard
    got = g({"profile": bad if isinstance(bad, str) else json.dumps(bad)}, {}, sol)
    assert got and any(word in p for p in got), got
    assert g({"profile": json.dumps(GOOD)}, {}, sol) == []
    assert g({"profile": "x", "outcome": "done"}, {}, sol) == []


def test_unwritable_profile_is_refused_at_the_task(sol):
    h = sol
    ref = make(h)
    run = run_of(h, ref, WF, status="running")
    with pytest.raises(Invalid):
        h.engine.complete(h.member(AGENT), item_for(h, run, "draft"), {"profile": '{"sections": [{"phase": "IV"}]}'})


PROFILE = {"font": "Arial", "font_size": 11, "margins_in": 1,
           "sections": [{"phase": "I", "order": 2, "heading": "Technical Objectives", "max_words": 600},
                        {"phase": "I", "order": 1, "heading": "Identification and Significance", "guidance": "g", "max_words": 800},
                        {"phase": "II", "order": 1, "heading": "Commercialization Plan", "max_words": 900}],
           "page_limits": [{"phase": "I", "document": "Technical Proposal", "max_pages": 15}, {"phase": "II", "document": "Technical Proposal", "max_pages": 35}],
           "portal_parts": [{"phase": "I", "name": "Technical Abstract", "what": "Summary", "limit": "250 words"}]}


def test_limits_portal_and_headings():
    m = __import__("importlib").util.spec_from_file_location  # noqa: F841
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("sol_lib", Path(__file__).parent.parent / "overlays/openteams/scripts/sbir_solicitation.py")
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    assert L.limits_for(PROFILE, "Phase I") == {"fields": {}, "pages": {"Technical Proposal": 15}, "format": {"font": "Arial", "size": 11, "size_max": None, "margins_in": 1},
                                                 "sections": {"Identification and Significance": 800, "Technical Objectives": 600}}
    assert L.limits_for(PROFILE, "2")["pages"] == {"Technical Proposal": 35}
    assert L.portal_for(PROFILE, "I") == [{"heading": "Technical Abstract", "guidance": "Summary Limit: 250 words."}]
    assert L.portal_for(PROFILE, "II") == []
    ok = ["I. Identification", "II. Technical Objectives", "Other"]
    assert L.heading_problems(PROFILE, "I", ok) == []
    assert L.heading_problems(PROFILE, "I", ["Technical Objectives"]) == ["The solicitation asks for the section “Identification and Significance”, which the template does not have."]
    out = L.heading_problems(PROFILE, "I", ["2 Technical Objectives", "1 Identification"])
    assert len(out) == 1 and "comes before" in out[0]
