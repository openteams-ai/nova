"""The SBIR solicitation profile (``SbirSolicitation``, workflow ``sbir-solicitation``): made with the solicitation's file, drafted by the
analyst agent (the stand-in: no model), approved by the SBIR lead (signed) or sent back (a comment), in force, superseded by a newer one with the
same number; the guard on the agent's answer; and what the rest of the module reads back (``profile_for``, ``limits_for``, ``portal_for``, ``heading_problems``)."""
import json

import pytest

from builders.sbir import sbir_code
from conftest import item_for, quiet
from nova import filetext
from nova.agents.runner import run_all_local
from nova.hub import Invalid
from pdfs import make_pdf
from test_sbir import AGENT, firm, read, run_of, settings_with  # noqa: F401

WF = "sbir-solicitation"


@pytest.fixture
def sol(firm):
    firm.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-solicitation"]}})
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
    return sbir_code(h).solicitation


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
    ({"criteria": [{"phase": "I", "order": 1}]}, "give its name"),
    ({"criteria": [{"phase": "I", "name": "Merit"}]}, "give its order"),
    ({"criteria": [{"phase": "I", "order": 1, "name": "Merit"}, {"phase": "I", "order": 2, "name": "MERIT"}]}, "there twice"),
    ({"criteria": [{"phase": "I", "order": 1, "name": "Merit", "weight": 60}, {"phase": "I", "order": 2, "name": "Team"}]}, "give each its weight, or none"),
    ({"criteria": [{"phase": "I", "order": 1, "name": "Merit", "weight": 0}]}, "positive"),
    ({"criteria": [{"phase": "I", "order": n, "name": f"C{n}"} for n in range(1, 14)]}, "at most 12"),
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


PROVIDER = "provider:sbir-solicitation"


def words(n):
    """``n`` characters of invented solicitation words on one line."""
    return ("Invented rule for a “proposal”. " * (n // 30 + 1))[:n]   # curly quotes are wider in a prompt than in the file


def shown(h, data, name="solicitation.txt", content_type="text/plain", who=AGENT):
    """What the provider gives ``who`` for a profile whose file is ``data``, and the draft item."""
    att = h.add_file(h.member("priya"), "SbirSolicitation", data, name, content_type)
    rec = h.create_record(h.member("priya"), "SbirSolicitation", {"solicitation_number": "DEMO-2027-01", "keeper": "priya", "file": att})
    item = item_for(h, run_of(h, f"SbirSolicitation/{rec['id']}", WF, status="running"), "draft")
    if who == AGENT:
        return h.engine.context(h.member(who), item)["context"][PROVIDER], item
    # the step is for agents, so a person has no view of it here: ask the provider as the engine would for one
    run = run_of(h, f"SbirSolicitation/{rec['id']}", WF, status="running")
    step = h.workflow(run["workflow_id"], run["version"])[0].step("draft")
    return lib(h).provide(h.engine, run, step, h.member(who)), item


def test_a_small_window_cuts_the_text_and_says_what_is_left_out(sol, monkeypatch):
    h = sol
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    text = words(40000).strip()
    got, item = shown(h, text.encode())
    first, total = got["left_out"].removeprefix("characters ").split(" of ")
    start = int(first.split("–")[0])
    assert total == str(len(text)) and first.endswith(f"–{len(text)}") and 1000 < start < 20000
    assert got["found"] and text[:start - 1] in got["solicitation"] and text[:start] not in got["solicitation"]
    size, room = h.models.prompt_size(h.member(AGENT), h.engine.context(h.member(AGENT), item))
    assert size <= room   # so the runner has nothing more to cut


def test_a_large_window_passes_the_whole_text(sol, monkeypatch):
    h = sol
    monkeypatch.setenv("OLLAMA_NUM_CTX", "200000")
    text = words(250000)   # past the file reader's usual limit
    got, _ = shown(h, text.encode())
    assert "left_out" not in got and text in got["solicitation"]


def test_a_cut_pdf_names_the_pages_and_a_whole_one_is_read_past_fifty(sol, monkeypatch):
    h = sol
    pdf = make_pdf([[f"page {n} " + "invented words " * 5] * 4 for n in range(1, 61)])
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    got, _ = shown(h, pdf, "solicitation.pdf", "application/pdf")
    first = int(got["left_out"].removeprefix("pages ").split("–")[0])
    assert got["left_out"] == f"pages {first}–60" and 1 < first < 60
    assert f"page {first - 1} " in got["solicitation"] and f"page {first + 1} " not in got["solicitation"]
    assert "\f" not in got["solicitation"]
    monkeypatch.setenv("OLLAMA_NUM_CTX", "200000")
    got, _ = shown(h, pdf, "solicitation.pdf", "application/pdf")
    assert "left_out" not in got and "page 60 " in got["solicitation"]


def test_a_person_reading_is_measured_by_the_agents_that_could(sol, monkeypatch):
    h = sol
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    text = words(250000)
    got, _ = shown(h, text.encode(), who="priya")
    assert got["left_out"].endswith(f"of {len(text)}") and len(got["solicitation"]) < 30000
    h.db.members.set(AGENT, {"status": "suspended"})
    text = "x" * 250000
    got, _ = shown(h, text.encode(), who="priya")   # no agent could: the file reader's usual limit
    assert got["left_out"] == f"characters {filetext.MAX_TEXT + 1}–{len(text)} of {len(text)}"


def test_the_profile_the_analyst_writes_is_still_capped(sol):
    L = lib(sol)
    assert L.parse(json.dumps(GOOD))[1] == []
    long = json.dumps(GOOD) + " " * L.MAX_PROFILE + "."
    assert L.parse(long) == ({}, [f"the profile is {len(long)} characters: keep it under 60000"])


def test_limits_portal_and_headings():
    m = __import__("importlib").util.spec_from_file_location  # noqa: F841
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("sol_lib", Path(__file__).parent.parent / "modules/sbir/lib/solicitation.py")
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    assert L.limits_for(PROFILE, "Phase I") == {"fields": {}, "pages": {"Technical Proposal": 15}, "format": {"font": "Arial", "size": 11, "size_max": None, "margins_in": 1},
                                                 "sections": {"Identification and Significance": 800, "Technical Objectives": 600}}
    assert L.limits_for(PROFILE, "2")["pages"] == {"Technical Proposal": 35}
    assert L.portal_for(PROFILE, "I") == [{"heading": "Technical Abstract", "guidance": "Summary Limit: 250 words."}]
    assert L.portal_for(PROFILE, "II") == []
    for said in ("BOTH", "Phase I and II", None):   # a topic open to both phases, or one that names none, is answered with a Phase I proposal
        assert L.limits_for(PROFILE, said) == L.limits_for(PROFILE, "I") and L.portal_for(PROFILE, said) == L.portal_for(PROFILE, "I"), said
    ok = ["I. Identification", "II. Technical Objectives", "Other"]
    assert L.heading_problems(PROFILE, "I", ok) == []
    assert L.heading_problems(PROFILE, "I", ["Technical Objectives"]) == ["The solicitation asks for the section “Identification and Significance”, which the template does not have."]
    out = L.heading_problems(PROFILE, "I", ["2 Technical Objectives", "1 Identification"])
    assert len(out) == 1 and "comes before" in out[0]


# ------------------------------------------------------------------------------------------------- what the agency scores by
def scored_by(h, *rows, phase="I"):
    return lib(h).criteria_for(h, {"criteria": [dict(zip(("phase", "order", "name", "weight"), r)) for r in rows]}, phase)


def test_the_criteria_are_drafted_with_the_profile_and_kept_by_phase(sol):
    h = sol
    ref = drafted(h)
    assert [(c["name"], c["order"]) for c in read(h, ref)["criteria"] if c["phase"] == "I"] == [("Technical merit", 1), ("The team", 2)]
    approve(h, ref)
    got = lib(h).criteria_for(h, lib(h).profile_for(h, "DEMO-2027-01"), "Phase II")
    assert [(c["name"], c["weight"]) for c in got["criteria"]] == [("Results of Phase I", 60), ("Commercial potential", 40)]
    assert got["weights"] == "solicitation" and "solicitation's own" in got["said"]
    both = lib(h).criteria_for(h, lib(h).profile_for(h, "DEMO-2027-01"), "BOTH")   # as SBIR.gov's file names the phase of most topics
    assert [c["name"] for c in both["criteria"]] == ["Technical merit", "The team"]


def test_two_criteria_that_count_the_same_share_an_order(sol):
    rows = [{"phase": "I", "order": 1, "name": "Merit"}, {"phase": "I", "order": 1, "name": "Team"}, {"phase": "II", "order": 1, "name": "Merit"}]
    assert lib(sol).parse({"criteria": rows})[1] == []


def test_an_order_alone_is_weighed_by_the_organization_and_says_so(sol):
    h = sol
    rows = [("I", 3, "Cost"), ("I", 1, "Merit"), ("I", 1, "Impact"), ("I", 2, "Team"), ("I", 9, "Plan"), ("II", 1, "Results")]
    got = scored_by(h, *rows)
    assert [(c["name"], c["weight"]) for c in got["criteria"]] == [("Merit", 3), ("Impact", 3), ("Team", 2), ("Cost", 1), ("Plan", 1)]
    assert got["weights"] == "organization" and "organization's own" in got["said"] and "not the agency's" in got["said"]
    settings_with(h, criteria_weights=[50, 10])
    assert [c["weight"] for c in scored_by(h, *rows)["criteria"]] == [50, 50, 10, 10, 10]
    for bad in ([], [0], ["5"], 5, [True]):
        settings_with(h, criteria_weights=bad)
        with pytest.raises(ValueError, match="criteria_weights is a list"):
            scored_by(h, *rows)
    assert [c["weight"] for c in scored_by(h, ("I", 1, "Merit", 7))["criteria"]] == [7]     # the solicitation's own need no setting


def test_a_weight_a_person_left_out_by_hand_is_never_mixed_with_the_agencys(sol):
    got = scored_by(sol, ("I", 1, "Merit", 60), ("I", 2, "Team", None), ("I", None, "Plan", None))
    assert got["weights"] == "organization" and [(c["name"], c["weight"]) for c in got["criteria"]] == [("Merit", 3), ("Team", 2), ("Plan", 1)]


def test_a_profile_with_no_criteria_says_nothing_of_them(sol):
    assert lib(sol).criteria_for(sol, None, "I") == {"criteria": [], "weights": "", "said": ""} == scored_by(sol, ("II", 1, "Results"))
