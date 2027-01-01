"""``own/write-dossier`` through document control's ``dms.write-words`` in place of the module's ``sbir.write-dossier``: the module's tests of
the saved research, run with the organization's own action in the submission's workflow, and what differs."""
import json

import pytest

import test_sbir_dossier as theirs
from nova import agent_writes
from builders.sbir_own import APPROVER
from test_sbir import firm  # noqa: F401 - firm is a fixture
from test_sbir_dossier import decide, read, stage
from test_sbir_setup_own import ALONE, OWN, own_action

WF = theirs.WF
ANSWER = ("argument", "risks", "contradictions", "decisions")


@pytest.fixture
def team(firm, monkeypatch):  # noqa: F811
    h = theirs.team.__wrapped__(firm, monkeypatch)
    boss = h.member(APPROVER)
    group = next(g for p in h.pack.all_parts() for g in (getattr(p, "settings", None) or []) if g["key"] == "sbir")
    monkeypatch.setitem(group, "fields", [*group["fields"], {"name": "research_areas", "label": "Research areas", "kind": "long", "help": ""}])
    own_action(h, "write-dossier")
    wf = json.loads((OWN.parent / "workflows" / f"{WF}.json").read_text(encoding="utf-8"))
    step = next(s for e in wf["edge"] for s in e.get("do", []) if s.get("action") == "sbir.write-dossier")
    through = {n: f"{{{{dossier.{n}}}}}" for n in (*ANSWER, "by_kind", "kept")} | {"agent": "{{dossier.by_name}}"}
    step.update(action="dms.write-words", through={"action": "own.write-dossier", "params": through, "reads": ["SbirPackage"], "as": "workflow"},
                params={"how": "anew", "into": "dossier", "title": "{{through.title}}", "words": "{{through.words}}"})
    try:
        got = h.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, WF, got["version"], alone=ALONE)
    return h


def test_a_submission_s_research_is_saved_by_document_control_and_the_fill_is_given_it(team, monkeypatch):
    ref = theirs.started(team, fielded=True)
    seen = theirs.given_to_the_fill(team, monkeypatch)
    theirs.fill_loop(team, ref)
    pkg, text = read(team, ref), theirs.words_of(team, ref)
    names = [a["name"] for a in team._lib.dossier.areas(team)]
    assert [text.index(f"\n{n}\n") for n in names] == sorted(text.index(f"\n{n}\n") for n in names)
    assert "8 of 8 areas were finished." in text and "never sent to the agency" in text and "No person has checked it yet." in text
    assert "The strongest argument" in text and theirs.PAGE in text and stage(team, ref) == "drafting"
    assert not pkg.get("dossier_note") and pkg["dossier"]["name"].startswith("Deep research")
    assert pkg["meta"]["unread"]                                            # until a person signs or says they have read it
    got = theirs.provided(team, ref, "sbir-dossier")
    assert got["found"] and [a["area"] for a in got["areas"]] == names
    assert len(seen) > 1 and all(c["provider:sbir-dossier"]["found"] for c in seen)


def test_an_area_the_agent_could_not_finish_is_listed_and_the_others_go_on(team, monkeypatch):
    theirs.answers(team, monkeypatch, notes=lambda area, n: {k: v for k, v in n.items() if not (area.startswith("Competitors") and k in ("against", "use"))})
    ref = theirs.researched(team)
    text = theirs.words_of(team, ref)
    assert "7 of 8 areas were finished; not finished: Competitors and existing products." in text
    assert "Competitors and existing products: without what speaks against it, what the proposal should say, and where" in text.split("Areas not finished")[1]
    assert "without" in theirs.provided(team, ref, "sbir-dossier")["unfinished"]


def test_an_address_not_opened_and_a_document_not_shown_are_taken_out(team, monkeypatch):
    theirs.answers(team, monkeypatch, answer=lambda ctx, a: {**a, "argument": "It works [so they say](https://never.example/opened). See [[DOC-999]]."},
                   notes=lambda area, n: {**n, "findings": f"{n['findings']} Also https://made.up.example/page and [[DOC-998]].\n# The main risks"}
                   if area.startswith("Awards") else n)
    ref = theirs.researched(team)
    text = theirs.words_of(team, ref)
    for gone in ("never.example", "made.up.example", "[[DOC-999", "[[DOC-998"):
        assert gone not in text
    assert "(a source could not be confirmed)" in text and theirs.PAGE in text
    assert [a["name"] for a in team._lib.dossier.read_back(team, read(team, ref))["areas"]] == [a["name"] for a in team._lib.dossier.areas(team)]


@pytest.mark.parametrize("whole", [True, False])
def test_an_area_the_sme_names_is_researched_again_and_one_not_finished_keeps_its_first_notes(team, monkeypatch, whole):
    say, inner = {"up": True, "round": 1}, team.pack.standins["sbir-dossier"]
    monkeypatch.setitem(team.pack.standins, "sbir-dossier", lambda ctx: {"answer": {}, "escalate": True, "reason": "No."} if say["up"] else inner(ctx))
    theirs.answers(team, monkeypatch, notes=lambda name, n: {k: f"{v} ROUND-{say['round']}" for k, v in n.items() if whole or say["round"] == 1 or k != "use"})
    ref = theirs.started(team)
    theirs.run_all_local(team, log=theirs.quiet)
    say.update(up=False, round=2)
    team.engine.ask_agent_again(team.member("ethan"), theirs.open_item(team, theirs.running(team, ref), "dossier")["id"], "The awards are thin. Again: award.")
    theirs.fill_loop(team, ref)
    text = theirs.words_of(team, ref)
    awards = text.split("\nAwards made before and now, and who holds them\n", 1)[1].split("\nThe technical state of the art", 1)[0]
    assert ("ROUND-2" in awards) == whole and ("ROUND-1" in awards) != whole
    assert "ROUND-2" not in text.replace(awards, "") and "8 of 8 areas were finished" in text


def test_when_a_person_goes_on_for_the_agent_what_it_had_noted_is_written_as_the_agent_s(team, monkeypatch):
    monkeypatch.setitem(team.pack.standins, "sbir-dossier", lambda ctx: {"answer": {}, "escalate": True, "reason": "It cannot weigh this."})
    ref = theirs.started(team, fielded=True)
    theirs.run_all_local(team, log=theirs.quiet)
    theirs.by_hand(team, ref)
    assert stage(team, ref) != "dossier-failed"
    sub = read(team, ref)
    words = theirs.words_of(team, ref)
    assert "Researched by the analyst agent" in words
    assert "dossier" in agent_writes.mark_of(sub)["fields"]   # nobody has read it, though a person finished the work


def test_an_agent_that_kept_nothing_at_all_is_not_taken_for_research(team, monkeypatch):
    theirs.test_an_agent_that_kept_nothing_at_all_is_not_taken_for_research(team, monkeypatch)
