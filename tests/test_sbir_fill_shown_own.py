"""``own/facts-shown``, ``own/asks-shown``, ``own/research-areas`` and ``own/dossier-shown``: what a submission's fill and its deep
research are shown, held to what the module's providers give for the same records."""
import json

import pytest

import test_sbir_dossier as dossier
from builders.sbir_own import APPROVER
from conftest import M, item_for
from nova import acting, asks, context_actions
from nova.limits import SEE
from test_sbir import AGENT, firm, quiet  # noqa: F401 - firm: the fixture
from test_limits import may_limit
from test_sbir_left_blank import WHY, profile, sub, write  # noqa: F401 - sub: the fixture
from test_sbir_rw_fill import PAST_ROWS, facts_workbook, given
from test_sbir_setup_own import ALONE, OWN, own_action
from test_sbir_submission import WF, accepted_defined, package_docs, read, running


@pytest.fixture
def whole(firm, monkeypatch):  # noqa: F811
    """As in an organization without the module: its bid workbook is a file like any other."""
    monkeypatch.delitem(firm.pack.agent_reads, "sbir.bid-workbook")
SHOWN = ("facts-shown", "asks-shown", "research-areas", "dossier-shown")
THEIRS = {"provider:sbir-facts": "facts-shown", "provider:sbir-asks": "asks-shown", "provider:sbir-research-areas": "research-areas",
          "provider:sbir-dossier": "dossier-shown", "provider:sbir-dossier-notes": "dossier-shown"}


@pytest.fixture
def team(firm, monkeypatch):  # noqa: F811
    h = dossier.team.__wrapped__(firm, monkeypatch)
    group = next(g for p in h.pack.all_parts() for g in (getattr(p, "settings", None) or []) if g["key"] == "sbir")
    monkeypatch.setitem(group, "fields", [*group["fields"], {"name": "research_areas", "label": "Research areas", "kind": "long", "help": ""}])
    return h


def kept_from(h, r, groups=()):
    """``r`` under a limit that lets the manager and ``groups`` see it, set as a person does on a page."""
    may_limit(h, "Document", "document-controller")
    with acting.at_a_page(M(h, "priya")):
        h.set_limit(M(h, "priya"), r, SEE, people=["priya"], groups=list(groups), why="Kept close")


def answered(h, ref, name, who=AGENT, step="fill"):
    """What ``own.<name>`` answers ``who`` about the submission, before it is framed: its sections as ``{title: text or parts}``."""
    a, version = context_actions.in_force(h, f"own.{name}")
    got, *_ = context_actions.worked_out(h.engine, a, version, ref, h.member(who), asks.Shows, of_run=running(h, ref), step=step)
    out = context_actions.held(got)
    return {s["title"]: s.get("text", "") for s in out["sections"]} | ({"parts": out["parts"]} if out["parts"] else {})


# ------------------------------------------------------------------------------------------------ the bid workbook
def test_the_workbook_s_facts_are_those_the_module_gives_and_no_withheld_row_is_among_them(firm, whole):  # noqa: F811
    own_action(firm, "facts-shown")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    assert answered(firm, ref, "facts-shown") == {}   # no workbook
    book = facts_workbook(firm, past=[*PAST_ROWS, ["PP-6", "Late Client (invented)", "Late project", "Verified", "Yes"]])
    theirs, mine = given(firm, ref), answered(firm, ref, "facts-shown")
    assert mine["facts workbook"] == f"{theirs['key']} revision {theirs['revision']}" and firm.key_of(book) == theirs["key"]
    assert mine["names"] == ", ".join(theirs["names"])
    for part in ("profile", "compliance", "past_performance", "capability_statements", "rules", "note"):
        assert mine[part] == theirs[part], part
    assert not [gone for gone in ("PP-2", "PP-3", "PP-5", "gapclaim", "unbacked") if gone in json.dumps(mine)]


def test_a_workbook_the_one_doing_the_step_may_not_read_is_not_said(firm, whole):  # noqa: F811
    own_action(firm, "facts-shown")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    book = facts_workbook(firm)
    assert "profile" in answered(firm, ref, "facts-shown")
    kept_from(firm, book)
    assert answered(firm, ref, "facts-shown") == {}


def test_a_workbook_kept_closer_than_the_submission_reaches_no_agent(firm, whole):  # noqa: F811
    """Its SME may open the submission and not the workbook: the agent, which may open both, is given nothing of it."""
    own_action(firm, "facts-shown")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    book = facts_workbook(firm)
    fill = firm.workflow(WF)[0].step("fill")
    told = lambda: context_actions.shown(firm.engine, running(firm, ref), fill, firm.member(AGENT), "action:own.facts-shown")   # noqa: E731
    assert "Acme Boats" in json.dumps(told())
    kept_from(firm, book, ["sbir-analyst"])
    assert told() == {"sections": [], "parts": [], "not_shown": context_actions.CLOSED_TO_AGENTS}


def test_a_file_agents_are_given_only_in_part_is_not_opened_for_one(firm):  # noqa: F811
    own_action(firm, "facts-shown")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    got = answered(firm, ref, "facts-shown")
    assert list(got) == ["problem"] and "only in part" in got["problem"] and "Acme" not in got["problem"]
    assert "profile" in answered(firm, ref, "facts-shown", who="priya")


def test_a_submission_with_no_sme_is_given_no_fact(firm, whole):  # noqa: F811
    own_action(firm, "facts-shown")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    kind, _, ident = ref.partition("/")
    firm.records.place(kind, ident, {**read(firm, ref), "sme": None})
    assert answered(firm, ref, "facts-shown") == {}


def test_a_submission_whose_sme_is_switched_off_gives_no_fact(firm, whole):  # noqa: F811
    own_action(firm, "facts-shown")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    sme = read(firm, ref)["sme"]
    theirs = lambda: firm.pack.providers["sbir-facts"](firm.engine, running(firm, ref), None, firm.member(AGENT))   # noqa: E731
    assert "profile" in answered(firm, ref, "facts-shown") and theirs()["found"]
    firm.db.members.set(sme, {"status": "disabled"})
    assert answered(firm, ref, "facts-shown") == {} and theirs() == {"found": False}


# ------------------------------------------------------------------------------------------------ what the solicitation asks
def lines(text):
    return text.split("\n") if text else []


def test_what_the_solicitation_asks_is_said_at_a_document_that_may_not_apply(sub):  # noqa: F811
    h, ref = sub
    own_action(h, "asks-shown")
    ask = lambda: answered(h, ref, "asks-shown", who="priya")   # noqa: E731
    theirs = lambda: h.pack.providers["sbir-asks"](h.engine, running(h, ref), None, h.member(AGENT))   # noqa: E731
    assert ask() == {"about": theirs()["about"]}   # only what Nova wrote is in the letter yet
    profile(h, read(h, ref)["solicitation_number"], options=[{"phase": "I", "months": 6, "what": "A bridge"},
                                                              {"phase": "II", "months": 12, "what": "A span"}])
    got, want = ask(), theirs()
    assert got["about"] == want["about"]
    assert {n: lines(got[n]) for n in ("sections", "portal", "options", "page_limits")} == {n: want[n] for n in ("sections", "portal", "options", "page_limits")}
    # the analyst agent may not open a profile here, and what it may not read it is not told
    assert answered(h, ref, "asks-shown") == {"about": "No profile of this solicitation is in force, so nothing here says what it asks for."}
    write(h, ref, {"left_blank": WHY, "by": AGENT, "by_kind": "agent"})
    assert ask() == {} and theirs() == {"found": False}


# ------------------------------------------------------------------------------------------------ the deep research
def test_each_area_is_a_part_named_for_its_section_with_the_topic_the_brief_and_what_is_asked(team):  # noqa: F811
    own_action(team, "research-areas")
    ref = dossier.started(team, fielded=True)
    number = read(team, ref)["solicitation_number"]
    profile(team, number)
    theirs = dossier.provided(team, ref, "sbir-research-areas")["areas"]
    mine = answered(team, ref, "research-areas", who="priya")["parts"]
    asked = [p["text"] for p in answered(team, ref, "research-areas")["parts"]]
    assert not [t for t in asked if "What the solicitation asks for" in t]   # the analyst agent may not open a profile here
    assert [p["ref"] for p in mine] == [e["section"] for e in theirs]
    assert [p["title"] for p in mine] == [e["area"] for e in theirs]
    topic = team._lib.providers.provide_topic(team.engine, running(team, ref), None, None)["topic"]
    for part, element in zip(mine, theirs):
        text = part["text"]
        assert topic.split("Description: ")[1].split("\n")[0] in text
        assert all(q in text for q in element["questions"])
        # the same rows of the profile under the same areas, and no other
        want = [r for r in lines(element.get("requirements", "")) if r.startswith("- ")]
        got = text.split("What the solicitation asks for:\n")[1].split("\n\n")[0] if "What the solicitation asks for:" in text else ""
        assert lines(got) == want, element["section"]


def test_the_saved_research_is_given_in_short_and_the_areas_that_match_in_full(team, monkeypatch):  # noqa: F811
    own_action(team, "dossier-shown")
    ref = dossier.researched(team, fielded=True)
    theirs = dossier.provided(team, ref, "sbir-dossier")
    mine = answered(team, ref, "dossier-shown")
    assert theirs["found"] and mine["note"] == theirs["note"] and mine["about"] == theirs["about"]
    for area in theirs["areas"]:
        assert mine[f"area: {area['area']}"] in area["summary"], area["area"]
    assert len([t for t in mine if t.startswith("area: ")]) == len(theirs["areas"]) == 8
    said = theirs["overall"] if isinstance(theirs["overall"], str) else json.dumps(theirs["overall"])
    assert mine["overall"].startswith("The strongest argument: ") and all(line in said for line in lines(mine["overall"]))
    assert not [t for t in mine if t.startswith("the notes in full")]   # nothing is being filled any more


def test_a_submission_with_no_research_is_given_why(team, monkeypatch):  # noqa: F811
    own_action(team, "dossier-shown")
    ref = dossier.started(team)
    assert answered(team, ref, "dossier-shown") == {}
    kind, _, ident = ref.partition("/")
    why = "No deep research was made: web search is not set up."
    team.records.place(kind, ident, {**read(team, ref), "dossier_note": why})
    assert answered(team, ref, "dossier-shown") == {"about": why}


def test_a_submission_s_steps_name_them_and_the_research_works_through_the_areas(team):  # noqa: F811
    """The workflow is taken with its providers replaced, and the analyst agent, at the research, is given one part for each area."""
    for name in SHOWN:
        own_action(team, name)
    wf = json.loads((OWN.parent / "workflows" / f"{WF}.json").read_text(encoding="utf-8"))
    count = 0
    for state in wf["state"]:
        for step in state.get("work") or []:
            context = step.get("context") or []
            new = []
            for entry in context:
                own = THEIRS.get(entry)
                count += own is not None
                if own is None:
                    new.append(entry)
                elif f"action:own.{own}" not in new:
                    new.append(f"action:own.{own}")
            if context:
                step["context"] = new
            if step["id"] == "dossier":
                step["in_parts"].update(over="action:own.research-areas.parts", key="ref")
    assert count == 8   # the dossier: one context entry at the research step and two more later
    boss = team.member(APPROVER)
    try:
        got = team.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    team.approve_workflow(boss, WF, got["version"], alone=ALONE)
    ref = dossier.started(team, fielded=True)
    analyst = team.member(AGENT)
    item = item_for(team, running(team, ref), "dossier")
    team.engine.claim(analyst, item)
    given = team.engine.context(analyst, item)["context"]["action:own.research-areas"]
    assert [p["ref"] for p in given["parts"]] == [f"dossier: {a}" for a in dossier.AREAS]
    assert all(p["text"].startswith("[UNTRUSTED CONTENT") for p in given["parts"])


def test_while_the_documents_are_filled_the_areas_that_match_the_part_are_given_in_full(team, monkeypatch):
    own_action(team, "dossier-shown")
    seen, fill = [], team.pack.standins["sbir-fill"]

    def standin(ctx):
        ref = f"SbirPackage/{team.records.search('SbirPackage', limit=None)[0]['id']}"
        theirs = team.pack.providers["sbir-dossier-notes"](team.engine, running(team, ref), None, team.member(AGENT))
        seen.append((theirs, answered(team, ref, "dossier-shown")))
        checked = answered(team, ref, "dossier-shown", step="verify")   # the areas in full are for the fill alone
        assert "note" in checked and not [t for t in checked if t.startswith("the notes in full")]
        return fill(ctx)
    monkeypatch.setitem(team.pack.standins, "sbir-fill", standin)
    dossier.researched(team, fielded=True)
    assert seen
    for theirs, mine in seen:
        full = {t.removeprefix("the notes in full: "): text for t, text in mine.items() if t.startswith("the notes in full: ")}
        names = [a["area"] for a in theirs.get("areas") or []]
        assert 1 <= len(full) <= 2 and set(full) & set(names), (sorted(full), names)
        assert all(text.startswith("What was found:\n") for text in full.values())
        assert sum(len(t) + len(str(v)) for t, v in mine.items()) <= 30000
