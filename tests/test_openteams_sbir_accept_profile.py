"""Accepting a batch uses the solicitation's profile (``SbirSolicitation``) when one is in force for a topic's solicitation number: the
proposal cap refuses the accept before anything is made, the limits go to the submission's package (and a package over one is refused
at send for review), the portal parts become the submission's checklist (the table ``portal_checklist``), and sections the template
lacks or has out of order are said in a comment. With no profile in force the submission is made as before, with a comment saying so."""
import pytest

from conftest import quiet
from nova.agents.runner import run_all_local

from nova import office_write
from test_openteams_sbir import (  # noqa: F401  (the fixtures and helpers shared with the batch tests)
    accept, assign_topics, decide, firm, kept, read, refused, run_of, released_submission_template, space_page, stop, submissions,
)
from test_openteams_sbir_submission import SMES, comments_on
from test_openteams_sbir_agency_templates import A, B, topics

NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}   # a test made profile is in force at once, as a seed is
NO_PROFILE = "No solicitation record was in force"


def number_of(h, ref, topic):
    return next(r["solicitation_number"] for r in read(h, ref)["topics"] if r["topic_number"] == topic)


def profile(h, number, status="in-force", **own):
    att = h.add_file(h.member("priya"), "SbirSolicitation", b"Solicitation text.", "solicitation.txt", "text/plain")
    rec = {"solicitation_number": number, "keeper": "priya", "status": status, "file": att,
           "font": "Arial", "font_size": 11, "font_size_max": 12.5, "margins_in": 1,
           "sections": [{"phase": "I", "order": 1, "heading": "Technical Objectives", "max_words": 3},
                        {"phase": "I", "order": 2, "heading": "Identification and Significance", "max_words": 50}],
           "page_limits": [{"phase": "I", "document": "Technical volume", "max_pages": 15}],
           "portal_parts": [{"phase": "I", "name": "Technical Abstract", "what": "Summary", "limit": "250 words"},
                            {"phase": "II", "name": "Not for phase one", "what": "x"}], **own}
    try:
        got = h.create_record(NOVA, 'SbirSolicitation', rec, start_workflow=False)
    except Exception as exc:
        raise AssertionError(getattr(exc, 'problems', exc))
    return f"SbirSolicitation/{got['id']}"


def general(h, headings=("Technical Objectives", "Identification and Significance")):
    """A released "SBIR submission template" whose one Word document has these headings, the first with five words under it."""
    from dmstree import doc, ref as ref_of_record, release, template
    space = f"DocumentSpace/{space_page(h)['id']}"
    t = template(h, "priya", "SBIR submission template", space)
    blocks = []
    for k, name in enumerate(headings):
        blocks += [("h1", name), ("p", "one two three four five" if k == 0 else "short")]
    doc(h, "priya", "Technical volume", t, file=("Technical volume.docx", office_write.docx("Technical volume", blocks)))
    release(h, ref_of_record(t), who="priya", controller="ethan")


def batch(h, numbers=(A, B)):
    ref = kept(h)
    assign_topics(h, ref, {n: SMES[n] for n in numbers})
    return ref


def decide_accept(h, ref):
    got = decide(h, "priya", ref, "openteams-sbir-batch", "assign", "accept")
    run_all_local(h, log=quiet)
    r = run_of(h, ref, "openteams-sbir-batch")
    print("RUN", stop(h, ref), r["status"], {k: str(v)[:400] for k, v in r["steps"].items() if k in ("assign", "find", "make", "choices")})
    # the accept's steps (find, make) run as the workflow's own
    return got


def notes(h, pkg):
    return " ".join(str(c.get("text") or c.get("body") or c) for c in comments_on(h, pkg))


def ref_of(p):
    return f"SbirPackage/{p['id']}"


def test_the_smallest_and_largest_font_size_go_to_the_limits_and_a_largest_below_the_smallest_is_said(firm):
    sol = firm.pack.scripts.sbir_solicitation
    assert sol.limits_for({"font_size": 11, "font_size_max": 12}, "I")["format"] == {"font": None, "size": 11, "size_max": 12, "margins_in": None}
    assert sol.limits_for({"font_size": 11}, "I")["format"]["size_max"] is None
    got, problems = sol.parse({"font_size": 11, "font_size_max": 12})
    assert problems == [] and (got["font_size"], got["font_size_max"]) == (11, 12)
    _, problems = sol.parse({"font_size": 12, "font_size_max": 11})
    assert problems == ["font_size_max (the largest font size) is below font_size (the smallest)"]
    _, problems = sol.parse({"font_size_max": 0})
    assert problems and problems[0].startswith("font_size_max is a positive number")


def test_over_the_cap_refuses_the_accept_in_words_with_nothing_made(firm):
    h = firm
    general(h)
    ref = kept(h)
    topics(h, ref, **{A: {"solicitation_number": "DEMO-CAP-01"}, B: {"solicitation_number": "DEMO-CAP-01"}})
    assign_topics(h, ref, {A: SMES[A], B: SMES[B]})
    profile(h, "DEMO-CAP-01", max_proposals=1)
    said = " ".join(refused(lambda: decide_accept(h, ref)))
    assert "allows 1 proposal(s)" in said and "DEMO-CAP-01" in said and "2 topic(s)" in said and "Nothing was made" in said
    assert not submissions(h) and stop(h, ref) == "under-review"


def test_withdrawn_submissions_do_not_count_toward_the_cap_and_live_ones_do(firm):
    h = firm
    general(h)
    ref = batch(h, (A,))
    number = number_of(h, ref, A)
    profile(h, number, max_proposals=1)
    cap = h.pack.scripts.sbir_assign.cap_problems
    row = [r for r in read(h, ref)["topics"] if r["topic_number"] == A][0]
    assert cap(h, [row]) == []
    made = h.records.create("SbirPackage", {"resourceType": "SbirPackage", "title": "x", "topic_number": "X-1", "solicitation_number": number, "status": "drafting"})
    assert len(cap(h, [row])) == 1
    h.records.update("SbirPackage", made["id"], {**h.records.read("SbirPackage", made["id"]), "result": "withdrawn"})
    assert cap(h, [row]) == []
    h.records.update("SbirPackage", made["id"], {**h.records.read("SbirPackage", made["id"]), "result": "", "status": "withdrawn"})
    assert cap(h, [row]) == []


def test_an_open_cap_lets_the_accept_pass_and_the_limits_checklist_and_headings_land_on_the_submission(firm):
    h = firm
    general(h)
    ref = batch(h, (A,))
    number = number_of(h, ref, A)
    profile(h, number, max_proposals=2)
    decide_accept(h, ref)
    (pkg,) = submissions(h)
    assert pkg["limits"] == {"pages": {"Technical volume": 15}, "format": {"font": "Arial", "size": 11, "size_max": 12.5, "margins_in": 1},
                             "sections": {"Technical Objectives": 3, "Identification and Significance": 50}}
    assert [(r["name"], r["done"]) for r in pkg["portal_checklist"]] == [("Technical Abstract", False)]
    assert "Summary" in pkg["portal_checklist"][0]["guidance"] and "250 words" in pkg["portal_checklist"][0]["guidance"]
    assert NO_PROFILE not in notes(h, ref_of(pkg)) and "does not match" not in notes(h, ref_of(pkg))   # the template has every section, in order
    # a package over a limit is refused at send for review: five words under a heading that may hold three
    pf = h.pack.modules[[m.id for m in h.pack.modules].index("dms")].module.lib.package_fields
    said = " ".join(str(x) for x in pf.check_package_filled({**pkg, "resourceType": "SbirPackage"}, h))
    assert "over its limits" in said and "Technical Objectives" in said and "5 words, 2 more than the 3" in said


def test_headings_the_template_lacks_or_has_out_of_order_are_said_in_a_comment_and_the_accept_goes_on(firm):
    h = firm
    general(h, headings=("Identification and Significance", "Technical Objectives"))   # the profile asks for objectives first
    ref = batch(h, (A,))
    profile(h, number_of(h, ref, A))
    decide_accept(h, ref)
    (pkg,) = submissions(h)
    said = notes(h, ref_of(pkg))
    assert "does not match the solicitation's sections" in said and "comes before" in said


def test_a_missing_heading_is_said(firm):
    h = firm
    general(h, headings=("Technical Objectives",))
    ref = batch(h, (A,))
    profile(h, number_of(h, ref, A))
    decide_accept(h, ref)
    (pkg,) = submissions(h)
    assert "“Identification and Significance”, which the template does not have" in notes(h, ref_of(pkg))


def test_with_no_profile_in_force_it_is_made_as_before_with_a_comment_saying_so(firm):
    h = firm
    general(h)
    ref = batch(h, (A,))
    profile(h, number_of(h, ref, A), status="drafting")      # a draft, or a superseded one, is not in force
    decide_accept(h, ref)
    (pkg,) = submissions(h)
    assert not pkg.get("limits") and not pkg.get("portal_checklist")
    assert NO_PROFILE in notes(h, ref_of(pkg))


def test_a_submission_already_made_and_not_withdrawn_counts_against_the_cap_at_accept(firm):
    h = firm
    general(h)
    ref = batch(h, (A,))
    number = number_of(h, ref, A)
    profile(h, number, max_proposals=1)
    h.records.create("SbirPackage", {"resourceType": "SbirPackage", "title": "x", "topic_number": "X-1", "solicitation_number": number, "status": "drafting"})
    said = " ".join(refused(lambda: decide_accept(h, ref)))
    assert "1 submission(s) already made" in said and "Nothing was made" in said and len(submissions(h)) == 1
