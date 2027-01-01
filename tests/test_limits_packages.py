"""A document of a package that a limit keeps from somebody is not there on the package either (#682): its page, its panels, its dialogs, its
exports and what an agent or an automation writes on it. A package is still judged by every document it holds: when nothing else holds it, whoever
makes the move is told that something does, in the same words however much it is. In a bid everybody reads, with a volume that Jo is kept out of
(all invented)."""
import json
from types import SimpleNamespace

import pytest

from conftest import M, give_workflow_to, off_the_list, tree_org
from dmstree import NOVA, decide, doc, folder, from_folder, office, output_of, package, read, ref, release, release_contents, space, template, use, cards
from nova import list_actions
from nova.hub import HubError
from nova.limits import SEE
from nova.web.server import App
from test_dms_left_blank import blank, open_run_id, parts
from test_dms_open_changes import agent_of, text
from test_dms_packages import LOOK_OVER
from test_dms_required_fields import dlib, docs_of, file_of, fill, made
from test_dms_scores import close, idea, save, start
from test_dms_templates import document_xml, docx, para, sdt
from test_limits import AUTHORS, groups, may_limit
from test_limits_everywhere import WORD, Yard, asked, differs, queries, tells, tools_asked

pytestmark = pytest.mark.usefixtures("at_a_page")

NAMED = "documents it holds that are not named here"


class Bid(Yard):
    """A package made from a template, with fields left to fill in its Cover letter and its Costs, and under :meth:`limited` a volume in it."""

    def __init__(self, hub, required: bool):
        super().__init__(hub)
        self.pkg = made(hub, required=required)
        self.docs = {t: r for t, (r, _) in docs_of(hub, self.pkg).items()}
        self.at = {"pkg": self.pkg, "space": read(hub, self.pkg)["owned_by"]["reference"], **self.docs}
        self.blobs = [read(hub, self.docs["Costs"])["file"]["blob"]]
        self.put(limits={"fields": {"theme": 3}})

    def put(self, **data) -> None:
        """The package as it is kept, with ``data``: no event and no version, so nothing but what it says is another."""
        self.hub.records.place(*self.pkg.split("/", 1), {k: v for k, v in {**read(self.hub, self.pkg), **data}.items() if v is not None})

    def held(self, title: str, words: str = "") -> str:
        """A document of the volume that holds the package: two fields to fill, a third with more words than its most, a change an agent made."""
        h, agent = self.hub, agent_of(self.hub)["name"]
        file = docx(para("Lead: ", sdt(1, "lead", "Lead")), para("Rate: ", sdt(2, "rate", "Rate")), para("Theme: ", sdt(3, "theme", "Theme")),
                    para(f"{WORD} was "), extra=None) if not words else text(agent)
        r = ref(doc(h, "sam", title, self.kept["volume"], (f"{title}.docx", file)))
        self.blobs += [read(h, r)["file"]["blob"]]
        return r

    def more(self, n: int, changed: bool = True) -> None:
        h = self.hub
        one = self.held(f"{WORD} overhaul {n}")
        pf = dlib(h).package_fields
        pf.fill_document(h, M(h, "sam"), one, read(h, one), {"theme": f"The {WORD} is far too long for its field"}, by="Sam")
        self.blobs += [read(h, one)["file"]["blob"]]
        blank = self.held(f"{WORD} scrap {n}")
        if changed:
            self.kept[f"changed {n}"] = self.held(f"{WORD} pack {n}", "changed")
        h.records.place(*blank.split("/", 1), {**read(h, blank), "left_blank": "(intentionally left blank)", "blank_because": f"No {WORD} takes part", "blank_by": "member:sam"})
        self.kept |= {f"doc {n}": one, f"blank {n}": blank}

    def judged(self, doc_ref: str) -> None:
        """The reviewer's words on a document, as a review from before the limit has them: a passage, a suggestion and what was not read of it.
        (The score is the same: it is left as the workflow wrote it.)"""
        S = dlib(self.hub).scores
        got = S.assessment_of(read(self.hub, self.pkg))
        last = got["rounds"][-1]
        last["cut"] = [*(last.get("cut") or []), {"document": doc_ref, "said": f"Only the first part of the {WORD} was read."}]
        last["criteria"][1]["passages"] = [{"document": doc_ref, "heading": WORD, "quote": f"The {WORD} is far too long"}]
        got["suggestions"].append({"n": 7 + len(got["suggestions"]), "document": doc_ref, "place": WORD, "heading": WORD, "about": "Merit", "change": f"Say more of the {WORD}.",
                                   "gain": "some", "who": "person", "wrong": True, "state": "open", "because": ""})
        self.put(assessment=got, **{k: v for k, v in S.as_fields(S.tidy(self.hub, got)).items() if k != "score"})

    def limited(self, changed: bool = True) -> None:
        h = self.hub
        self.kept["volume"] = ref(folder(h, "sam", f"{WORD} volume", self.pkg))
        self.more(1, changed)
        k = h.key_of(self.docs["Cover letter"])
        start(h, self.pkg, ("Merit", 3), ("Team", 1), checks=["Claims"])
        save(h, self.pkg, 3, why="It says little.")
        save(h, self.pkg, 2, why="It names nobody.")
        save(h, self.pkg, suggestions=[idea(k, "client", change="Name the client.")])
        close(h, self.pkg)
        self.judged(self.kept["doc 1"])
        self.by("sam", "set_limit", self.kept["volume"], SEE, people=["sam", "rana", "amara"], why=f"The {WORD} is not for everybody")


@pytest.fixture
def org(hub, frozen_clock):
    tree_org(hub)
    may_limit(hub, "Document", AUTHORS, "document-controller")
    groups(hub, "jo", AUTHORS)
    return hub


def pkg_run(b: Bid) -> dict:
    return {"id": "r", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": b.pkg, "started_by": "jo"}


def words(b: Bid, who: str) -> dict[str, tuple[int, str]]:
    """What ``who`` is told of the package beside its page: each panel of the module by itself, each warning of a dialog, and the refusal of a move."""
    h, me, out = b.hub, M(b.hub, who), {}
    rec = h.read_record(me, b.pkg)
    S = dlib(h).scores
    for name, p in h.pack.panels.items():
        if h.is_a("DocumentPackage", p["of"]):
            out[f"panel {name}"] = (200, json.dumps(p["show"](h, me, b.pkg, rec), default=str))
            out[f"panel {name} as it was"] = (200, json.dumps(p["show"](h, me, b.pkg, {k: v for k, v in read(h, b.pkg).items() if k not in S.SAID}), default=str))
    for name in ("dms-still-to-fill", "dms-package-left", "dms-left-blank", "dms-figures-drawn", "dms-package-score"):
        out[f"warning {name}"] = (200, "\n".join(h.pack.providers[name](h.engine, pkg_run(b), None, me)))
    out["panel beside the page"] = (200, cards(h, who, b.pkg))   # the cards its screen places
    out["panel open changes"] = (200, json.dumps(list_actions.worked_out(h, me, "dms.open-changes", b.pkg)))
    out["refusal"] = (200, moved(b, who))
    return out


def moved(b: Bid, who: str) -> str:
    """What is said to ``who`` as they send the package for review: "" when it goes."""
    try:
        b.hub.update_record(M(b.hub, who), b.pkg, {"status": "review"})
    except HubError as exc:
        return " ".join([str(exc), *getattr(exc, "problems", [])])
    return ""


def walked(b: Bid, who: str) -> dict[str, tuple[int, str]]:
    app, refs = App(b.hub, dev=True), list(b.at.values())
    urls = [u for u in queries(b, refs, (WORD, "overhaul")) if "Slip" not in u]
    urls += [f"/records/{r}{more}" for r in refs for more in ("", "/edit", "/history.csv", "/export", "/export?format=csv", "?tab=review", "?tab=documents")]
    urls += [f"/api/records/{r}{more}" for r in refs for more in ("", "/links")] + ["/", "/tasks", "/runs", "/board", "/records/DocumentPackage", "/records/DocumentPackage/export?all=1"]
    out = {u: asked(app, who, u) for u in dict.fromkeys(urls)} | tools_asked(b, who, refs, (WORD, "overhaul")) | words(b, who)
    assert [f"{code} {what}" for what, (code, _) in out.items() if code >= 500] == []
    return out


@pytest.mark.parametrize("required", [True, False], ids=["every field required", "fields may stay open"])
def test_a_package_says_nothing_of_a_document_under_a_limit_and_more_of_them_change_none(org, required):
    b = Bid(org, required)
    b.limited()
    asked_from = org.db.events.find_one({}, sort=[("seq", -1)])["seq"]
    before = walked(b, "jo")
    told = tells(b, before)
    org.db.events.delete({"actor": "jo", "seq": {"$gt": asked_from}})
    b.more(2)
    b.judged(b.kept["doc 2"])
    differ = differs(before, walked(b, "jo"))
    assert (told, differ) == ({}, {}), json.dumps({"told": told, "differ": differ}, indent=1)
    only = {"refusal"} | (set() if required else {"warning dms-package-left", "warning dms-still-to-fill"})   # where there is no other reason
    assert {what for what, (_, text) in before.items() if NAMED in text} <= only
    assert [what for what, (_, text) in before.items() if what.startswith(("panel", "warning")) and "you may not" in text] == []
    theirs = words(b, "sam")
    silent = [what for what in ("panel beside the page", "panel dms.score as it was", "panel dms.suggestions as it was", "panel open changes", "warning dms-left-blank",
                                "warning dms-package-score", "warning dms-still-to-fill") if WORD not in theirs[what][1]]
    assert silent == [], json.dumps(theirs, indent=1)


# ------------------------------------------------------------------------------------------------ what still holds the package
def filled(b: Bid) -> None:
    """Every field that is for everybody, filled."""
    fill(b.hub, b.pkg, {"client": "Acme (invented)", "theme": "By rail", "lead": "Kim Roy", "rate": 120, "start": "2027-01-04"})


def test_a_package_that_only_a_limited_document_holds_says_so_with_no_name_and_no_number(org):
    b = Bid(org, True)
    b.limited(changed=False)
    filled(b)
    said = words(b, "jo")
    assert tells(b, said) == {}
    assert f"some are not, in {NAMED}" in said["refusal"][1] and f"Some are left to fill in {NAMED}" in said["warning dms-package-left"][1]
    assert f"Something is over a limit in {NAMED}" in said["refusal"][1]
    b.more(2, changed=False)
    b.more(3, changed=False)
    assert words(b, "jo") == said                       # one or ten: the same words
    assert f"{WORD} overhaul 1" in words(b, "sam")["refusal"][1]


def test_an_approval_that_may_go_on_with_fields_left_warns_of_none_in_a_limited_document(org):
    b = Bid(org, False)
    b.limited(changed=False)
    b.put(limits=None)
    said = words(b, "jo")["warning dms-still-to-fill"]
    assert "Cover letter" in said[1] and NAMED not in said[1] and tells(b, {"it": said}) == {}
    b.more(2, changed=False)
    assert words(b, "jo")["warning dms-still-to-fill"] == said and f"{WORD} overhaul 2" in words(b, "sam")["warning dms-still-to-fill"][1]


def test_a_change_an_agent_made_in_a_limited_document_holds_the_package_and_is_said_with_no_number(org):
    b = Bid(org, False)
    b.limited()
    b.put(limits=None)
    said = moved(b, "jo")
    assert f"changes an agent made are not all settled in {NAMED}" in said and WORD not in said
    b.more(2)
    assert moved(b, "jo") == said and "still open in 2 of its documents" in moved(b, "sam")
    b.hub.update_record(M(b.hub, "sam"), b.docs["Cover letter"], {"file": b.hub.add_file(M(b.hub, "sam"), "Document", text(agent_of(org)["name"]), "Cover.docx",
                                                                                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert "still open in one of its documents" in moved(b, "jo")      # what they may see of it is said as before, and that alone


# ------------------------------------------------------------------------------------------------ what is written for everybody who opens it
def given(b: Bid) -> dict[str, tuple[int, str]]:
    """What an agent or an automation is given of the package, to write on it for everybody who opens it."""
    h, lib = b.hub, dlib(b.hub)
    run, auto = pkg_run(b), h.engine.automation_actor(pkg_run(b))
    out = {"scored": lib.scores.read_package(h, b.pkg), "chunk": h.pack.providers["dms-next-to-fill"](h.engine, run, None, None),
           "chunks": h.pack.providers["dms-left-to-fill"](h.engine, run, None, None), "a person's": lib.package_fields.person_left(h, b.pkg),
           "left": h.pack.actions["dms.package-fields"](h.engine, run, None, {}, auto), "over": lib.package_fields.limit_problems(h, read(h, b.pkg) | {"resourceType": "DocumentPackage"}, M(h, "sam"), shared=True)}
    return {k: (200, json.dumps(v, default=str)) for k, v in out.items()}


def test_an_agent_that_works_on_a_package_is_given_no_document_that_fewer_may_see(org):
    b = Bid(org, True)
    b.limited()
    before = given(b)
    assert tells(b, before) == {} and "Cover letter" in str(before["scored"]) and "Cover letter" in str(before["left"])
    b.more(2)
    assert given(b) == before
    lead = lambda r: "Kim Roy" in document_xml(file_of(org, r))   # noqa: E731
    filled(b)
    assert (lead(b.docs["Cover letter"]), lead(b.kept["doc 1"])) == (True, False)      # and nothing is filled in there
    b.by("sam", "lift_limit", b.kept["volume"], SEE, "Agreed")
    assert set(tells(b, given(b))) == {"scored", "chunk", "chunks", "left", "over"}


def test_a_reviewer_s_visit_is_given_what_the_one_who_does_it_may_open_and_nothing_under_a_limit(org, monkeypatch):
    b = Bid(org, True)
    b.limited()
    start(org, b.pkg, ("Merit", 1), title="Second score")
    work = SimpleNamespace(instructions="", fields=[], context=[])
    monkeypatch.setattr(org.engine, "skill_of", lambda run, step: None)
    monkeypatch.setattr(org.engine, "agents_that_could", lambda step: [])
    visit = lambda who: org.pack.providers["dms-scoring"](org.engine, pkg_run(b), work, M(org, who))   # noqa: E731
    mine, sam = visit("jo"), visit("sam")                                          # sam is on the limit; jo is not
    for got in (mine, sam):                                                        # for everybody who opens the package: neither is given it
        assert tells(b, {"visit": (200, json.dumps(got, default=str))}) == {} and got["criterion"] == "Merit"
    assert "Cover letter" in str(mine["documents"])
    off_the_list(org, monkeypatch, ("Document",), "jo")
    assert visit("jo")["documents"] == [] and visit("jo")["not_shown"] == ["A document you may not open was not shown."]
    assert "Cover letter" in str(visit("sam")["documents"])


def test_a_limit_on_the_package_itself_leaves_nothing_out_of_it(org):
    b = Bid(org, True)
    b.kept["volume"] = ref(folder(org, "sam", f"{WORD} volume", b.pkg))
    b.more(1)
    b.by("sam", "set_limit", b.pkg, SEE, people=["sam", "rana"], why="Not for everybody")
    assert set(tells(b, given(b))) == {"scored", "chunk", "chunks", "left", "over"}
    assert org.kept_closer([b.kept["doc 1"], b.docs["Costs"]], b.pkg) == set() and org.kept_closer([b.kept["doc 1"]], b.at["space"]) == {b.kept["doc 1"]}
    b.by("sam", "set_limit", b.docs["Costs"], SEE, people=["sam", "rana", "amara"], why="No fewer than the package")
    b.by("sam", "set_limit", b.kept["volume"], SEE, people=["sam", "amara"], why="Not for everybody who has the package")
    assert org.kept_closer([b.docs["Costs"], b.kept["doc 1"]], b.pkg) == {b.kept["doc 1"]}      # who is on both is what counts, not that it has one of its own


def test_a_withdrawal_counts_no_work_on_a_limited_document(org):
    b = Bid(org, False)
    b.limited()
    act = lambda name, **params: org.pack.actions[name](org.engine, {**pkg_run(b), "started_by": "sam"}, None, {"package": b.pkg, **params}, NOVA)["summary"]   # noqa: E731
    org.approve_workflow(M(org, "amara"), "look-over", org.propose_workflow(M(org, "rana"), LOOK_OVER, "a second look")["version"])
    give_workflow_to(org, "look-over", "document-author")
    other = org.engine.start(M(org, "sam"), "look-over", record=b.kept["doc 1"])
    with org.db:
        said = act("dms.withdraw-package", reason="Not needed")
        assert said.endswith("its open tasks were closed.") and org.engine.run(other["id"])["status"] == "cancelled"


def test_a_release_counts_no_limited_document(org):
    h = org
    pkg, cover, costs = parts(h)
    blank(h, cover)
    fill(h, pkg, {"client": "Acme (invented)", "rate": 120, "start": "2027-01-04"})
    h.set_limit(M(h, "sam"), cover, SEE, people=["sam", "amara"], why=f"The {WORD}")
    release_contents(h, pkg)
    h.update_record(M(h, "sam"), pkg, {"status": "review"})
    decide(h, pkg, "approve", workflow="dms-package")
    assert (read(h, cover)["status"], read(h, costs)["status"]) == ("released", "released")
    said = str(h.db.runs.get(open_run_id(h, pkg)))
    assert f"Every document in {h.key_of(pkg)} was released by itself before." in said and "intentionally left blank" not in said


# ------------------------------------------------------------------------------------------------ a tree that is made again
def bound(h, what) -> tuple[str, str]:
    """A template (or a folder) with a part that Jo is kept out of: ``(it, the part)``."""
    top = what(h)
    part = folder(h, "sam", f"{WORD} annexes", top)
    doc(h, "sam", f"{WORD} plan", part, ("Plan.docx", office("docx", "plan")))
    return ref(top), ref(part)


def test_a_template_used_by_somebody_kept_from_a_part_of_it_makes_the_rest_and_says_nothing(org):
    h, where = org, space(org, "Bids")
    tpl, part = bound(h, lambda h: template(h, "sam", "Bid pack", space(h, "Templates")))
    doc(h, "sam", "Notes", tpl, ("Notes.docx", office("docx", "notes")))
    release(h, tpl)
    h.set_limit(M(h, "sam"), part, SEE, people=["sam", "amara"], why=f"The {WORD}")
    _, out = use(h, tpl, "Jo's bid", where, keeper="jo", who="jo")
    assert (out["gaps"], out["documents"], WORD in str(out)) == ([], 1, False) and not read(h, out["package"]).get("gaps")
    assert [c for c in h.db.live_comments.find({"ref": out["package"]})] == []


def test_a_template_made_from_a_folder_with_a_part_kept_from_its_maker_says_nothing_of_it(org):
    h = org
    top, part = bound(h, lambda h: folder(h, "sam", "Forms", space(h, "Work")))
    doc(h, "sam", "Notes", top, ("Notes.docx", office("docx", "notes")))
    h.set_limit(M(h, "sam"), part, SEE, people=["sam", "amara"], why=f"The {WORD}")
    _, out = from_folder(h, top, "Forms pack", who="rana")
    assert (out["gaps"], out["documents"], WORD in str(out)) == ([], 1, False)


def test_a_package_that_somebody_is_kept_from_does_not_stop_their_own_of_the_same_name(org):
    h, where = org, space(org, "Bids")
    tpl = ref(template(h, "sam", "Bid pack", space(h, "Templates")))
    doc(h, "sam", "Notes", tpl, ("Notes.docx", office("docx", "notes")))
    release(h, tpl)
    _, first = use(h, tpl, "Harbour bid", where)
    with pytest.raises(HubError) as e:
        use(h, tpl, "Harbour bid", where, keeper="jo", who="jo")
    assert "already there" in str(getattr(e.value, "problems", "")) + str(e.value)
    h.set_limit(M(h, "sam"), first["package"], SEE, people=["sam"], why="Not yet")
    _, own = use(h, tpl, "Harbour bid", where, keeper="jo", who="jo")
    assert own["package"] != first["package"] and own["documents"] == 1


def test_what_is_made_from_a_limited_template_does_not_name_it(org):
    h, where = org, space(org, "Bids")
    tpl = ref(template(h, "sam", f"{WORD} pack", space(h, "Templates")))
    doc(h, "sam", "Notes", tpl, ("Notes.docx", office("docx", "notes")))
    release(h, tpl)
    h.set_limit(M(h, "sam"), tpl, SEE, people=["sam", "amara"], why=f"The {WORD}")
    run, out = use(h, tpl, "Another bid", where)
    made_ = docs_of(h, out["package"])["Notes"]
    assert made_[1]["change_summary"] == "First version, made as a copy." and out["revision"] is None and output_of(h, run)["documents"] == 1


def test_the_list_of_a_template_s_fields_has_none_of_a_document_that_fewer_may_see(org):
    h = org
    tpl = ref(template(h, "sam", "Bid pack", space(h, "Templates")))
    one, two = (ref(doc(h, "sam", t, tpl, (f"{t}.docx", docx(para(f"{t}: ", sdt(1, tag, tag.title())), extra=None)))) for t, tag in (("Letter", "lead"), (f"{WORD} costs", "rate")))
    found = lambda: (sorted(dlib(h).field_definitions.template_fields(h, tpl)[0]), h.pack.providers["dms-template-undefined"](h.engine, {"record": tpl}, None, None))   # noqa: E731
    fields, lines = found()
    assert fields == ["lead", "rate"] and WORD in str(lines)
    h.set_limit(M(h, "sam"), two, SEE, people=["sam", "amara"], why=f"The {WORD}")
    fields, lines = found()
    assert fields == ["lead"] and WORD not in str(lines) and "Letter" in str(lines) and one


def test_a_limited_workbook_of_facts_fills_no_field_of_a_package_that_more_people_may_open(org, monkeypatch):
    h, lib = org, dlib(org)
    b = Bid(h, True)
    facts = ref(doc(h, "sam", f"{WORD} facts", space(h, "Company"), ("Facts.xlsx", office("xlsx"))))
    monkeypatch.setattr(lib.facts, "title_of", lambda hub: f"{WORD} facts")
    monkeypatch.setattr(lib.package_fields, "definitions_of", lambda hub, pkg: {"client": {"by": "", "source": "fact"}})
    monkeypatch.setattr(lib.facts, "named_by", lambda source: ("Company", "Name"))
    monkeypatch.setattr(lib.facts, "released", lambda hub, title: {"ref": facts, "key": h.key_of(facts), "revision": 1, "data": b""})
    monkeypatch.setattr(lib.xlsx_write, "read_tables", lambda data: [{"sheet": "Company", "headers": ["Fact", "Value"], "rows": [{"Fact": "Name", "Value": "Acme (invented)"}]}])
    monkeypatch.setattr(lib.package_fields, "definition_of", lambda defs, key: defs.get(key))
    monkeypatch.setattr(lib.field_definitions, "value_problems", lambda d, value: [])
    h.set_limit(M(h, "sam"), facts, SEE, people=["sam"], why=f"The {WORD}")
    assert lib.facts.fill_package(h, NOVA, b.pkg, M(h, "sam")) == {"filled": 0, "from": "", "problem": ""}
    h.lift_limit(M(h, "sam"), facts, SEE, "Agreed")
    assert lib.facts.fill_package(h, NOVA, b.pkg, M(h, "sam"))["from"] == f"{h.key_of(facts)} revision 1"


def test_how_many_packages_a_person_has_beside_them_is_of_those_there_are_for_them(org):
    """A folder that holds packages: its page, for somebody one of them is not there for."""
    h, where = org, space(org, "Bids")
    box = ref(folder(h, "sam", "The box", where))
    package(h, "Open bid", box)
    app = App(h, dev=True)
    was = asked(app, "jo", f"/records/{box}")
    h.set_limit(M(h, "sam"), ref(package(h, f"{WORD} bid", box)), SEE, people=["sam"], why=f"The {WORD}")
    assert differs({"box": was}, {"box": asked(app, "jo", f"/records/{box}")}) == {}
