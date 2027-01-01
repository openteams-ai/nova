"""SBIR records under a limit (#682): for somebody a submission, a batch, a solicitation's profile or a template is kept from, no page, panel, list or
export of the module says it or counts it, and what the module writes on a record or gives an agent to read for it names nothing that fewer people
may see than that record. In the invented organization of ``test_sbir``: Priya leads, Sophie is a manager who is kept out (a policy owner too: what the
track tells her is in tests/test_limits_everywhere.py)."""
import json
import re

import pytest

from conftest import M
from dmstree import NOVA
from nova import schema
from nova.hub import HubError
from nova.limits import SEE
from nova.web.server import App
from test_dms_required_fields import dlib
from test_dms_scores import close, save, start
from test_limits import may_limit
from test_limits_everywhere import WORD, asked, differs, tells, tools_asked
from test_sbir import WF, assign_topics, decide, firm, kept, package_docs, history_comments, read, refused, run_of, words_of  # noqa: F401  (the fixture and helpers shared with the batch tests)
from test_sbir_accept_profile import general, profile
from test_sbir_agency_templates import A, B, agency_template, batch_of, navy, topics  # noqa: F401
from test_sbir_submission import accepted, comments_on, made
from test_sbir_template_missing import NASA, NAVY, missing, ref_of_sub

pytestmark = pytest.mark.usefixtures("at_a_page")

NAMELESS = "does not allow as many proposals of one company"


class Firm:
    """The firm, what everybody opens in it (``at``) and what is under a limit (``kept``), as the walk of the core asks and reads it."""

    def __init__(self, h, **at):
        self.hub, self.at, self.kept, self.blobs = h, at, {}, [""]
        for t in ("SbirPackage", "SbirBatch", "SbirSolicitation", "SbirTemplate"):
            may_limit(h, t, "sbir-lead")

    def keep(self, name: str, r: str, *people: str) -> str:
        self.hub.set_limit(M(self.hub, "priya"), r, SEE, people=["priya", *people], why=f"The {WORD}")
        self.kept[name] = r
        return r

    def another(self, n: int) -> str:
        """A submission for a topic of the batch that had none, under a limit."""
        h, batch = self.hub, self.at["batch"]
        rows = [dict(r) for r in read(h, batch)["topics"]]
        row = next(r for r in rows if not r.get("submission"))
        got = h.create_record(NOVA, "SbirPackage", {"title": f"{WORD} submission {n}", "topic_number": row["topic_number"], "close_date": row["close_date"], "sme": "ethan", "lead": "priya",
                                                    "keeper": "ethan", "batch": {"reference": batch}, "owned_by": read(h, self.at["open"])["owned_by"], "no_task": True}, start_workflow=False)
        row["submission"] = {"reference": f"SbirPackage/{got['id']}"}
        h.records.place(*batch.split("/", 1), {**read(h, batch), "topics": rows})
        return self.keep(f"submission {n}", f"SbirPackage/{got['id']}", "ethan")


def pages(f: Firm, who: str) -> dict[str, tuple[int, str]]:
    app, refs = App(f.hub, dev=True), list(f.at.values())
    urls = ["/", "/views/sbir-month", "/pages/sbir/still-open", f"/pages/sbir/still-open?of={f.hub.key_of(f.at['open'])}", "/tasks", "/runs?all=1", "/board", "/records?all=1",
            f"/search?q={WORD}", f"/search/suggest?q={WORD}", "/records/SbirPackage", "/records/SbirPackage?group=status", "/records/SbirPackage/export?format=csv", "/records/SbirPackage/export?all=1&format=csv", "/api/places?type=Document"]
    urls += [f"/records/{r}{x}" for r in refs for x in ("", "/edit", "/history.csv", "/export", "?tab=links", "?tab=history", "?tab=documents")] + [f"/api/records/{r}" for r in refs]
    out = {u: asked(app, who, u) for u in urls} | tools_asked(f, who, refs, (WORD, "submission"))
    assert [f"{code} {u}" for u, (code, _) in out.items() if code >= 500] == []
    return out


# ------------------------------------------------------------------------------------------------ what a person is shown
def test_the_pages_of_the_module_leave_out_a_submission_under_a_limit_and_count_none(firm, frozen_clock):   # noqa: F811
    h = firm
    subs = made(h, fielded=True)
    f = Firm(h, open=subs[A], batch=schema.ref_of(read(h, subs[A])["batch"]))
    f.keep("second", subs[B], "chloe")
    h.records.place(*subs[B].split("/", 1), {**read(h, subs[B]), "title": f"{WORD} submission"})
    f.told = lambda got: {u: marks for u, marks in tells(f, got, (WORD, "submission")).items()   # noqa: E731 - (the batch's history has the words of the accept, written before the limit)
                          if marks != [h.key_of(subs[B])] or not u.startswith(f"/records/{f.at['batch']}")}
    assert f.told(pages(f, "sophie")) == {}
    h.db.events.delete({"actor": "sophie"})   # (what she asked is told to her)
    before = pages(f, "sophie")
    h.db.events.delete({"actor": "sophie"})
    f.another(1)
    f.another(2)
    after = pages(f, "sophie")
    for got in (before, after):
        code, page = got["/views/sbir-month"]
        got["/views/sbir-month"] = code, re.sub(r'data-view-tag="[^ >]*', "", page)
    assert (f.told(after), differs(before, after)) == ({}, {}), json.dumps(differs(before, after), indent=1)
    assert re.search(r"Submissions under way</h2>(?:<[^>]*>|\s)*1<", before["/views/sbir-month"][1])
    told = tells(f, pages(f, "priya"), (WORD, "submission"))
    assert {"/views/sbir-month", "/pages/sbir/still-open", "/records/SbirPackage", "/records/SbirPackage/export?format=csv", f"/api/records/{f.at['batch']}"} <= set(told), sorted(told)


def test_the_page_of_what_is_still_open_answers_the_key_of_a_limited_submission_as_a_key_of_nothing(firm):   # noqa: F811
    h = firm
    subs = made(h, fielded=True)
    f = Firm(h, open=subs[A])
    key = h.key_of(f.keep("second", subs[B], "chloe"))
    show = h.pack.pages["sbir.still-open"]["show"]
    said = []
    for of in (key, "SBIR-9999"):
        try:
            said.append(json.dumps(show(h, M(h, "sophie"), {"of": of}), default=str).replace(of, "KEY"))
        except HubError as exc:
            said.append(f"{type(exc).__name__}: {exc}".replace(of, "KEY"))
    assert said[0] == said[1]
    assert h.short_title(read(h, subs[B])) in json.dumps(show(h, M(h, "priya"), {"of": key}), default=str)


def test_a_document_of_a_submission_under_a_limit_is_in_no_count_of_what_is_still_open(firm):   # noqa: F811
    h = firm
    subs = accepted(h, (A,), fielded=True)
    f = Firm(h, open=subs[A])
    may_limit(h, "Document", "sbir-lead")
    app = App(h, dev=True)
    urls = ["/pages/sbir/still-open", f"/pages/sbir/still-open?of={h.key_of(subs[A])}", f"/records/{subs[A]}"]
    costs = package_docs(h, subs[A])["Cost workbook"]
    h.records.place(*costs.split("/", 1), {**read(h, costs), "title": f"{WORD} workbook"})
    whole = {u: asked(app, "sophie", u) for u in urls}
    f.keep("costs", costs, "ethan")
    f.blobs.append(read(h, costs)["file"]["blob"])
    assert tells(f, {u: asked(app, "sophie", u) for u in urls}) == {}
    assert set(tells(f, whole)) == set(urls)


# ------------------------------------------------------------------------------------------------ what is written on a batch
def test_what_is_written_on_a_batch_names_no_submission_that_fewer_may_see(firm):   # noqa: F811
    h, lib = firm, firm._lib
    subs = made(h)
    f = Firm(h, open=subs[A])
    batch = schema.ref_of(read(h, subs[A])["batch"])
    key, other = h.key_of(subs[B]), h.key_of(subs[A])
    f.keep("second", subs[B], "chloe")
    cells = [lib.tables.shown(h, {"type": "reference"}, {"reference": r}, batch) for r in (subs[A], subs[B])]
    assert cells == [other, ""]
    assert [line.split()[0] for line in lib.summary._assigned(h, batch)] == [other]
    h.lift_limit(M(h, "priya"), subs[B], SEE, "Agreed")
    assert sorted(line.split()[0] for line in lib.summary._assigned(h, batch)) == sorted([key, other])
    assert lib.tables.shown(h, {"type": "reference"}, {"reference": subs[B]}, batch) == key
    f.keep("the batch", batch)      # who may see the batch are fewer now than who may see its submissions
    assert len(lib.summary._assigned(h, batch)) == 2


def test_a_batch_accepted_into_a_limited_folder_does_not_name_the_submissions_it_made(firm):   # noqa: F811
    h = firm
    general(h)
    batch = kept(h)
    assign_topics(h, batch, {A: "ethan"})
    may_limit(h, "DocumentFolder", "sbir-lead", "document-controller")
    pages_ = h._lib.pages
    where = pages_.month_folders(h, NOVA, pages_.space_ref_of(h, read(h, batch)), read(h, batch)["period"], None)["submissions"]
    h.set_limit(M(h, "priya"), where, SEE, people=["priya", "ethan"], why=f"The {WORD}")
    decide(h, "priya", batch, "sbir-batch", "assign", "accept")
    (sub,) = h.records.search("SbirPackage", limit=None)
    key = h.key_of(f"SbirPackage/{sub['id']}")
    said = [json.dumps(e, default=str) for e in h.db.events.find({"subject": batch}) if key in json.dumps(e, default=str)]
    assert (said, key in words_of(h, batch)) == ([], False)
    assert "Submissions made for the assigned topics." in " ".join(history_comments(h, batch, "sophie"))


# ------------------------------------------------------------------------------------------------ what refuses an accept
def said_of_accept(h, batch: str, who: str = "priya") -> str:
    return " ".join(refused(lambda: decide(h, who, batch, "sbir-batch", "assign", "accept")))


def test_a_cap_reached_with_a_limited_submission_refuses_with_no_number_and_no_name(firm):   # noqa: F811
    h = firm
    general(h)
    batch = kept(h)
    topics(h, batch, **{A: {"solicitation_number": "DEMO-CAP-01"}})
    assign_topics(h, batch, {A: "ethan"})
    f = Firm(h, batch=batch)
    asks = profile(h, "DEMO-CAP-01", max_proposals=1)
    lib, rows = h._lib, [r for r in read(h, batch)["topics"] if r["topic_number"] == A]
    space = read(h, batch)["owned_by"]
    one = h.create_record(NOVA, "SbirPackage", {"title": f"{WORD} submission", "topic_number": "X-1", "solicitation_number": "DEMO-CAP-01", "keeper": "chloe", "sme": "chloe",
                                                "batch": {"reference": batch}, "owned_by": space, "no_task": True}, start_workflow=False)
    r = f"SbirPackage/{one['id']}"
    caps = lambda who: " ".join(lib.assign.cap_problems(h, rows, batch, who and M(h, who)))   # noqa: E731
    assert "1 submission(s) already made" in caps("sophie") and "1 submission(s) already made" in caps(None)
    h.set_limit(M(h, "priya"), r, SEE, people=["priya", "chloe"], why=f"The {WORD}")
    assert NAMELESS in caps("sophie") and NAMELESS in caps(None) and not any(x in caps("sophie") for x in ("1 submission", "allows 1", WORD))
    assert "1 submission(s) already made" in caps("priya") and "1 submission(s) already made" in said_of_accept(h, batch)
    h.lift_limit(M(h, "priya"), r, SEE, "Agreed")
    f.keep("asks", asks)
    assert NAMELESS in caps("sophie") and "allows 1 proposal" in caps("priya")


def test_two_templates_for_one_agency_are_told_with_no_name_of_a_limited_one(navy):   # noqa: F811
    h, _, nav = navy
    one, two = agency_template(h, nav, "I", "Navy one"), agency_template(h, nav, "I", f"{WORD} template")
    batch = batch_of(h, {A: NAVY})
    f = Firm(h, batch=batch)
    row = [next(r for r in read(h, batch)["topics"] if r["topic_number"] == A)]
    f.keep("template", two)
    for who in ("sophie", None):
        (said,) = h._lib.assign.conflict_problems(h, row, batch, who and M(h, who))
        assert "Navy one" in said and "one that is not named here" in said and WORD not in said and h.key_of(two) not in said
    assert f"{WORD} template" in said_of_accept(h, batch) and one


# ------------------------------------------------------------------------------------------------ what a submission is given
def test_a_profile_that_fewer_may_see_than_the_submission_is_not_used_for_it(firm):   # noqa: F811
    h = firm
    subs = accepted(h, (A,), fielded=True)
    f, ref_ = Firm(h, open=subs[A]), subs[A]
    number = read(h, ref_)["solicitation_number"]
    asks = profile(h, number, criteria=[{"phase": "I", "order": 1, "name": f"{WORD} merit", "asks": "Is it sound?"}])
    sol, me = h._lib.solicitation, M(h, "priya")
    given = lambda: {n: json.dumps(h.pack.providers[n](h.engine, run_of(h, ref_, WF), None, me), default=str) for n in ("sbir-asks", "sbir-scoring-documents")}   # noqa: E731
    assert sol.profile_for(h, number, ref_)["id"] == asks.split("/")[1] and "Technical Objectives" in str(given())
    f.keep("asks", asks)
    assert sol.profile_for(h, number, ref_) is None and sol.profile_for(h, number) is not None
    assert "Technical Objectives" not in str(given()) and WORD not in str(given())
    f.keep("the submission", ref_)      # nobody may see it whom the profile is kept from
    assert sol.profile_for(h, number, ref_)["id"] == asks.split("/")[1]


def test_a_submission_is_given_nothing_of_the_review_of_a_batch_that_fewer_may_see(firm):   # noqa: F811
    h = firm
    subs = accepted(h, (A,))
    f = Firm(h, open=subs[A])
    review = lambda: h.pack.providers["sbir-kept-review"](h.engine, run_of(h, subs[A], WF), None, None)   # noqa: E731
    assert review()["found"] is True
    f.keep("batch", schema.ref_of(read(h, subs[A])["batch"]))
    assert review() == {"found": False}


def test_a_facts_workbook_that_fewer_may_see_than_the_submission_is_not_given_for_it(firm, monkeypatch):   # noqa: F811
    h, facts = firm, dlib(firm).facts
    subs = accepted(h, (A,))
    f = Firm(h, open=subs[A])
    may_limit(h, "Document", "sbir-lead")
    book = f"Document/{next(d['id'] for d in h.records.search('Document', limit=None) if d['title'].startswith('Capability statement'))}"
    monkeypatch.setattr(facts, "title_of", lambda hub: "The facts")
    monkeypatch.setattr(facts, "released", lambda hub, title: {"ref": book, "key": h.key_of(book), "revision": 1, "data": b""})
    monkeypatch.setattr(dlib(h).xlsx_write, "read_tables", lambda data: [])
    given = lambda: h.pack.providers["sbir-facts"](h.engine, run_of(h, subs[A], WF), None, None)   # noqa: E731
    assert (given()["found"], given()["key"]) == (True, h.key_of(book))
    f.keep("facts", book, "ethan")      # whom it is read for is on the limit, and most who open the submission are not
    assert given() == {"found": False}


def test_what_the_agents_are_given_of_a_submission_leaves_out_a_limited_document_of_it(firm):   # noqa: F811
    h, lib = firm, firm._lib
    subs = accepted(h, (A,), fielded=True)
    f, ref_ = Firm(h, open=subs[A]), subs[A]
    may_limit(h, "Document", "sbir-lead")
    docs = package_docs(h, ref_)
    key = h.key_of(docs["Cost workbook"])
    h.records.place(*docs["Cover sheet"].split("/", 1), {**read(h, docs["Cover sheet"]), "left_blank": "(intentionally left blank)", "blank_because": f"No {WORD} takes part"})
    given = lambda: {"closing": lib.fill._closing(h, ref_), "blank": json.dumps(lib.scores._blank(h, ref_)),   # noqa: E731
                     "asked": json.dumps(lib.dossier._asked(h, ref_))}
    whole = given()
    assert key in whole["closing"] and WORD in whole["closing"] and WORD in whole["blank"] and "Cost workbook" in whole["asked"]
    f.keep("costs", docs["Cost workbook"], "ethan")
    f.keep("cover", docs["Cover sheet"], "ethan")
    got = given()
    assert not [k for k, v in got.items() if key in v or WORD in v or "Cost workbook" in v or h.key_of(docs["Cover sheet"]) in v], got


def test_the_score_of_a_submission_says_nothing_of_a_limited_document(firm):   # noqa: F811
    h = firm
    subs = made(h, (A,), fielded=True)
    f, ref_ = Firm(h, open=subs[A]), subs[A]
    may_limit(h, "Document", "sbir-lead")
    statements = lambda: json.dumps(h._lib.scores.statements(h, ref_), default=str)   # noqa: E731
    costs = package_docs(h, ref_)["Cost workbook"]
    assert h.key_of(costs) in statements()
    f.keep("costs", costs, "ethan")
    assert h.key_of(costs) not in statements()
    start(h, ref_, ("Merit", 1))
    save(h, ref_, 3, why="It says little.")
    close(h, ref_)
    assert "Cost workbook" not in json.dumps(dlib(h).scores.read_package(h, ref_), default=str)
    assert h.key_of(f.kept["costs"]) not in "\n".join(h.pack.providers["sbir-before-approval"](h.engine, run_of(h, ref_, WF), None, M(h, "sophie")))


# ------------------------------------------------------------------------------------------------ profiles and templates
def test_a_profile_that_takes_the_place_of_a_limited_one_does_not_name_it(firm):   # noqa: F811
    h = firm
    act = lambda r: h.pack.actions["sbir.supersede-profile"](h.engine, {"id": "", "record": r}, None, {"by": "priya"}, NOVA)   # noqa: E731
    f = Firm(h)
    old, new = profile(h, "DEMO-2027-01"), profile(h, "DEMO-2027-01")
    f.keep("old", old)
    with h.db:
        assert act(new) == {"superseded": [], "summary": "No older profile was in force."}
    assert read(h, old)["status"] == "superseded"
    assert f"Superseded by {h.key_of(new)}." in " ".join(str(c) for c in comments_on(h, old))
    third = f.keep("third", profile(h, "DEMO-2027-01"))
    with h.db:
        assert act(third)["superseded"] == [h.key_of(new)]
    said = " ".join(str(c) for c in comments_on(h, new))
    assert "Superseded by a newer profile." in said and h.key_of(third) not in said


def test_a_submission_does_not_name_a_limited_template_that_is_being_made_for_it(navy):   # noqa: F811
    h = navy[0]
    missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    f = Firm(h, open=sub)
    decide(h, "priya", sub, WF, "pick", "new-template")
    new = schema.ref_of(read(h, sub)["new_template"])
    f.keep("template", new)
    with pytest.raises(ValueError) as e:
        h._lib.assign.act_new_template(h.engine, run_of(h, sub, WF), None, {}, M(h, "priya"))
    assert "is already being made" in str(e.value) and h.key_of(new) not in str(e.value)


def test_a_new_template_in_a_limited_space_is_said_on_the_submission_with_no_name(navy, monkeypatch):   # noqa: F811
    h = navy[0]
    missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    Firm(h, open=sub)
    may_limit(h, "Space", "sbir-lead")
    lib = h._lib
    cfg = lib.config.settings(h)
    space = lib.pages.templates_space_of(h, cfg) or lib.pages.ensure_space(h, NOVA, cfg, "priya", "templates_space")
    h.set_limit(M(h, "priya"), f"Space/{space['id']}", SEE, people=["priya"], why=f"The {WORD}")
    decide(h, "priya", sub, WF, "pick", "new-template")
    new = schema.ref_of(read(h, sub)["new_template"])
    said = " ".join(str(c) for c in comments_on(h, sub))
    assert "A new template, which fewer people may open, was made for Phase I" in said and h.key_of(new) not in said


# ------------------------------------------------------------------------------------------------ what the modules show and give
ASKED = {  # every page, panel and provider of the modules, and the test that asks it as somebody a limit keeps out (or why none does)
    "test_limits_packages.py": {"dms.fields-to-fill", "dms.left-blank", "dms.left-blank-in-package", "dms.score", "dms.suggestions", "dms.open-changes", "dms-still-to-fill", "dms-package-left",
                                "dms-next-to-fill", "dms-left-to-fill", "dms-left-blank", "dms-figures-drawn", "dms-package-score", "dms-template-undefined",
                                "dms-scoring"},
    "a page that is now a view, and shows nothing of its own": {"sbir.month"},
    "test_sbir_limits.py": {"sbir.still-open", "sbir-asks", "sbir-scoring-documents", "sbir-kept-review", "sbir-before-approval", "sbir-facts"},
    "of the run's own record alone": {"dms.page-watch", "dms-document-fields", "sbir-batch", "sbir-topic", "sbir-research-topics", "sbir-research-areas", "sbir-dossier", "sbir-dossier-notes", "sbir-solicitation"},
    "of the assessment of the run's own record, which leaves limited documents out as it is written": {"sbir-changes", "sbir-scoring-next", "sbir-left-to-score", "sbir-left-to-check",
                                                                                              "dms-left-to-score", "dms-left-to-check", "dms-changes"},
}


def test_every_page_panel_and_provider_of_the_modules_is_asked_as_somebody_a_limit_keeps_out(firm):
    """A new one is asked in one of these tests, and named here."""
    pack = firm.pack
    there = {n for n in (*pack.pages, *pack.panels, *pack.providers) if n.startswith(("dms", "sbir"))}
    assert there == {n for some in ASKED.values() for n in some}
