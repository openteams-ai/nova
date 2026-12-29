"""The SBIR module reads the file the Download button on SBIR.gov's topic search gives (its header row is in words, one topic on
each row, no solicitation number, a program that may be BOTH, dates written out), as well as the snake_case CSV and the JSON it read
before. The file here is invented, in that file's exact header layout; nothing is downloaded."""

import csv
import io
import json

import pytest

from nova import schema
from test_sbir import (NOON, attach, batches, decide, firm, item_for, read, ref_of, refused, run_of, sbir_gov, settings_with,  # noqa: F401
                                  to_load)  # noqa: F401  (firm: the test organization's hub)

HEADER = ('"Topic Title","Topic Description","Topic Number",Phase,Program,Agency,Branch,"Close Date","Release Date","Open Date",'
          '"Solicitation Agency URL","Solicitation Status","Solicitation Year",SBIRTopicLink')
NSF_URL, DOE_URL = "https://funds.example/nsf-2027", "https://funds.example/doe-2027"
ROWS = [   # invented
    ["Tidal sensor analytics (invented)", "Software for sensor streams from tidal gauges.", "T-100", "Phase I", "BOTH", "NSF", "",
     "January 20, 2027", "November 4, 2026", "December 2, 2026", NSF_URL, "Open", "2027", "https://topics.example/t-100-nsf"],
    ["Open-source simulation kernel (invented)", "A simulation kernel released with its code.", "T-101", "Phase I", "BOTH", "NSF", "",
     "January 20, 2027", "November 4, 2026", "December 2, 2026", NSF_URL, "Open", "2027", "https://topics.example/t-101"],
    ["Cloud scheduling for laboratories (invented)", "Scheduling of laboratory jobs on shared cloud.", "T-100", "Phase I", "SBIR", "DOE",
     "Office of Science", "February 3, 2027", "November 10, 2026", "December 8, 2026", DOE_URL, "Open", "2027",
     "https://topics.example/t-100-doe"],
    ["Python tools for beamlines (invented)", "Python tools that run a beamline.", "T-102", "Phase I", "SBIR", "DOE", "Office of Science",
     "February 3, 2027", "November 10, 2026", "December 8, 2026", DOE_URL, "Open", "2027", ""],
    ["Software for drone fleets (invented)", "Software that plans routes for drone fleets.", "T-200", "Phase II", "STTR", "DOD", "Army",
     "March 10, 2027", "December 1, 2026", "January 5, 2027", "https://funds.example/dod-2027", "Open", "2027", ""],
    ["Machine learning for crop sensors (invented)", "Learning from noisy crop sensor readings.", "T-300", "Phase I", "SBIR", "NSF", "",
     "January 20, 2027", "November 4, 2026", "December 2, 2026", NSF_URL, "Open", "2027", ""],
    ["Scientific data catalogues (invented)", "Catalogues for scientific data.", "T-102", "Phase I", "BOTH", "NSF", "",
     "June 2, 2027", "April 1, 2027", "May 3, 2027", NSF_URL, "Upcoming", "2027", ""],
]


def website_csv(rows=ROWS, head=HEADER) -> bytes:
    out = io.StringIO()
    out.write(head + "\r\n")
    csv.writer(out, quoting=csv.QUOTE_MINIMAL).writerows(rows)
    return out.getvalue().encode()


def narrowed(h, **cfg):
    src = h._lib.source
    base = {**h._lib.config.settings(h), "keywords": [], "agencies": [], "programs": ["SBIR", "STTR"]}
    return src.narrow({**base, **cfg}, src.parse_export(website_csv()), by_agency=True)


def test_the_website_s_file_is_read_with_its_headers_in_words_and_one_solicitation_for_each_agency_and_close_date(firm):
    sols = firm._lib.source.parse_export(website_csv(), "topics.csv")
    assert [(s["agency"], s["program"], s["close_date"], [t["topic_number"] for t in s["solicitation_topics"]]) for s in sols] == [
        ("NSF", "BOTH", "January 20, 2027", ["T-100", "T-101"]),   # the two NSF rows with the same program and dates are one
        ("DOE", "SBIR", "February 3, 2027", ["T-100", "T-102"]),
        ("DOD", "STTR", "March 10, 2027", ["T-200"]),
        ("NSF", "SBIR", "January 20, 2027", ["T-300"]),            # same agency and close date, another program: never merged
        ("NSF", "BOTH", "June 2, 2027", ["T-102"])]                # same agency and program, another close date: never merged
    assert len({s["solicitation_number"] for s in sols}) == 5     # each one is named, so a topic number is told apart by it
    first = sols[0]
    assert first["solicitation_topics"][0]["sbir_topic_link"] == "https://topics.example/t-100-nsf"   # SBIRTopicLink
    assert first["solicitation_topics"][0]["topic_title"] == "Tidal sensor analytics (invented)"
    assert (first["solicitation_agency_url"], first["release_date"], first["open_date"], first["solicitation_year"],
            first["current_status"], first["phase"]) == (NSF_URL, "November 4, 2026", "December 2, 2026", "2027", "Open", "Phase I")
    assert sols[1]["solicitation_topics"][0]["branch"] == "Office of Science"
    assert sols[4]["current_status"] == "Upcoming"


def test_headers_are_read_without_regard_to_case_or_spacing_and_a_file_with_no_topic_number_is_sent_to_the_download_button(firm):
    src = firm._lib.source
    row = ["T-1", "A topic (invented)", "NSF", "SBIR"]
    for head in ("TOPIC NUMBER,topic title,AGENCY,program", " Topic-Number ,Topic_Title,agency , PROGRAM", "topic_number,topic_title,agency,program"):
        (sol,) = src.parse_export((head + "\n" + ",".join(row) + "\n").encode())
        assert sol["agency"] == "NSF" and sol["solicitation_topics"][0]["topic_title"] == "A topic (invented)"
    assert src.header_name("SBIRTopicLink") == "sbir_topic_link" and src.header_name("Solicitation Agency URL") == "solicitation_agency_url"
    for bad in (b"name,city\nA,B\n", b'"Title","Number"\n"A","1"\n'):
        said = refused(lambda: src.parse_export(bad), ValueError)[0]
        assert "topic_number" in said and "Download button on SBIR.gov's topic search" in said


def test_a_program_naming_both_programs_survives_the_filter_and_a_program_the_organization_does_not_follow_is_dropped(firm):
    both = {t["topic_number"] for s in narrowed(firm, programs=["SBIR"]) for t in s["solicitation_topics"]}
    programs = lambda sols: {(s["agency"], s["program"]) for s in sols}   # noqa: E731
    nsf = ("NSF", "SBIR and STTR")   # the file says BOTH
    assert programs(narrowed(firm, programs=["SBIR"])) == {nsf, ("DOE", "SBIR"), ("NSF", "SBIR")}   # STTR alone is dropped
    assert programs(narrowed(firm, programs=["STTR"])) == {nsf, ("DOD", "STTR")}                   # SBIR alone is dropped
    assert programs(narrowed(firm, programs=["SBIR", "STTR"])) == {nsf, ("DOE", "SBIR"), ("NSF", "SBIR"), ("DOD", "STTR")}
    assert programs(narrowed(firm, programs=[])) == programs(narrowed(firm, programs=["SBIR", "STTR"]))   # nothing listed follows all
    assert both == {"T-100", "T-101", "T-102", "T-300"}
    match = firm._lib.source.program_matches
    assert match(["SBIR"], "BOTH") and match(["STTR"], "both") and match(["STTR"], "SBIR/STTR") and match(["SBIR"], "SBIR / STTR")
    assert match(["SBIR"], "SBIR") and not match(["SBIR"], "STTR") and not match(["SBIR", "STTR"], "Other") and not match(["SBIR"], "")
    assert not match(["SBIR"], "SBIRX") and match([], "Anything")


def test_a_topic_open_to_both_programs_and_both_phases_says_so_in_words_and_counts_for_each_program(firm):
    """SBIR.gov's file writes BOTH for either, and most of its topics were so in December 2026."""
    lib = firm._lib
    made = [["Tidal sensors (invented)", "Sensors.", "T-1", "BOTH", "BOTH", "NSF", "", "July 7, 2027", "", "", NSF_URL, "Open", "2027", ""],
            ["Harbour tools (invented)", "Tools.", "T-2", "Phase I", "SBIR", "NASA", "", "July 7, 2027", "", "", NSF_URL, "Open", "2027", ""]]
    cfg = {**lib.config.settings(firm), "keywords": [], "agencies": []}
    rows = lib.source.rows_of(lib.source.narrow(cfg, lib.source.parse_export(website_csv(made)), by_agency=True))
    assert [(r["program"], r["phase"]) for r in rows] == [("SBIR and STTR", "Phase I and II"), ("SBIR", "Phase I")]
    assert rows[0]["solicitation_number"] == "NSF BOTH 2027-07-07"     # what names a topic is as it was: none comes back as new
    assert lib.summary.programs_of(rows) == "SBIR, STTR"
    assert lib.summary.programs_of([{"program": "BOTH"}]) == "SBIR, STTR"   # a batch that was collected before


def test_a_submission_of_a_topic_of_both_phases_is_a_phase_i_proposal_in_its_documents_and_in_its_research(firm, monkeypatch):
    lib = firm._lib
    known = lambda **row: lib.assign.known_values(firm, row, "").get("program_phase")   # noqa: E731
    assert known(program="BOTH", phase="BOTH") == known(program="SBIR and STTR", phase="Phase I and II") == "SBIR and STTR Phase I"
    assert known(program="STTR", phase="Phase II") == "STTR Phase II" and known(program="SBIR") == "SBIR"
    asks = [{"phase": "I", "order": 1, "heading": "Problem"}, {"phase": "II", "order": 1, "heading": "Results"}]
    monkeypatch.setattr(lib.solicitation, "profile_for", lambda *a: {"sections": asks})
    assert [lib.dossier._required(firm, {"resourceType": "SbirPackage", "id": "x", "phase": p}) for p in ("BOTH", "Phase II")] == [["Problem:"], ["Results:"]]


def test_the_agency_s_address_and_the_close_date_reach_the_rows_and_a_topic_number_two_agencies_share_stays_two_rows(firm):
    src = firm._lib.source
    sols = narrowed(firm)
    assert sols[0]["solicitation_agency_url"] == NSF_URL and sols[0]["release_date"] == "November 4, 2026" and sols[0]["current_status"] == "Open"
    rows = src.rows_of(sols)
    assert len(rows) == 7
    t100 = [r for r in rows if r["topic_number"] == "T-100"]
    assert [(r["agency"], r["program"], r["close_date"]) for r in t100] == [("NSF", "SBIR and STTR", "2027-01-20"), ("DOE", "SBIR", "2027-02-03")]
    t102 = [r for r in rows if r["topic_number"] == "T-102"]
    assert [(r["agency"], r["close_date"]) for r in t102] == [("DOE", "2027-02-03"), ("NSF", "2027-06-02")]
    assert [r["link"] for r in t100] == ["https://topics.example/t-100-nsf", "https://topics.example/t-100-doe"]
    assert next(r for r in rows if r["topic_number"] == "T-200")["link"] == "https://funds.example/dod-2027"   # no topic link: the agency's
    ids = src.row_ids(rows)
    assert len(set(ids)) == 7 and all(i == r["topic_number"] or i.endswith("/" + r["topic_number"]) for i, r in zip(ids, rows))


def test_the_snake_case_csv_and_the_json_shapes_still_read(firm):
    src = firm._lib.source
    (sol,) = src.parse_export(b"solicitation_number,solicitation_title,agency,program,close_date,topic_number,topic_title,sbir_topic_link\n"
                              b"N-1,A solicitation (invented),DOE,SBIR,01/14/2027,T-1,A topic (invented),https://topics.example/1\n"
                              b"N-1,A solicitation (invented),DOE,SBIR,01/14/2027,T-2,Another topic (invented),\n")
    assert sol["solicitation_number"] == "N-1" and sol["solicitation_title"] == "A solicitation (invented)"   # a number given is the key
    assert [t["topic_number"] for t in sol["solicitation_topics"]] == ["T-1", "T-2"] and sol["close_date"] == "01/14/2027"
    two = src.parse_export(b"solicitation_number,agency,program,topic_number\nN-1,DOE,SBIR,T-1\nN-2,DOE,SBIR,T-1\n")
    assert [s["solicitation_number"] for s in two] == ["N-1", "N-2"]
    body = [{"solicitation_number": "A", "solicitation_topics": [{"topic_number": "T-1"}]}]
    assert src.parse_export(json.dumps(body).encode()) == body == src.parse_export(json.dumps({"results": body}).encode())


def test_the_lead_loads_the_website_s_file_and_its_topics_land_in_the_batch(firm, monkeypatch):
    ref = to_load(firm, monkeypatch, agencies=["NSF", "DOE", "DOD"])
    kind = firm.record_type("SbirBatch")
    why = lambda: schema.shows(kind, kind.field("fetch_error"), read(firm, ref))   # noqa: E731
    assert why()                                                 # why the topics were not read, and what to do about it
    attach(firm, ref, website_csv(), name="topics.csv")
    decide(firm, "priya", ref, "sbir-batch", "load", "loaded")
    b = read(firm, ref)
    assert b["fetch_error"] and not why()                        # done: the page no longer asks for the file, and the record keeps it
    assert b["topic_count"] == 7 and len(b["topics"]) == 7
    assert sorted((r["agency"], r["topic_number"]) for r in b["topics"] if r["topic_number"] == "T-100") == [("DOE", "T-100"), ("NSF", "T-100")]
    assert {r["close_date"] for r in b["topics"]} == {"2027-01-20", "2027-02-03", "2027-03-10", "2027-06-02"}
    assert next(r for r in b["topics"] if r["topic_number"] == "T-200")["link"] == "https://funds.example/dod-2027"


def begun(h, monkeypatch, **settings):
    """A month a lead has begun, its topics not collected yet, and SBIR.gov (invented), which would answer."""
    fake = sbir_gov(h, monkeypatch, **settings)
    h.engine._now = NOON
    h.engine.start(h.member("priya"), "sbir-batch")
    (b,) = batches(h)
    return fake, ref_of("SbirBatch", b)


def test_a_file_attached_before_the_topics_are_collected_is_what_the_batch_holds_and_sbir_gov_is_not_asked(firm, monkeypatch):
    """The way in for a topic SBIR.gov does not list yet (one in pre-release): no failure is needed first."""
    fake, ref = begun(firm, monkeypatch, agencies=["DOD"])
    attach(firm, ref, website_csv(), name="topics.csv")
    firm._lib.collect.collect(firm, NOON)
    b = read(firm, ref)
    assert [r["topic_number"] for r in b["topics"]] == ["T-200"] and b["snapshot"]["blob"] and not b.get("fetch_error")
    assert not fake.calls and not fake.site.calls
    assert item_for(firm, run_of(firm, ref, "sbir-batch"), "review")


def test_a_file_attached_early_that_does_not_read_says_why_and_the_lead_attaches_another(firm, monkeypatch):
    fake, ref = begun(firm, monkeypatch, agencies=["DOD"])
    attach(firm, ref, b"not,an\nexport,at all\n", name="topics.csv")
    firm._lib.collect.collect(firm, NOON)
    b = read(firm, ref)
    assert "The attached export was not read: this is not an SBIR export" in b["fetch_error"] and "SBIR.gov was not asked" in b["fetch_error"]
    assert not b.get("topics") and not fake.calls and not fake.site.calls
    attach(firm, ref, website_csv(), name="topics.csv")
    decide(firm, "priya", ref, "sbir-batch", "load", "loaded")
    assert [r["topic_number"] for r in read(firm, ref)["topics"]] == ["T-200"]
