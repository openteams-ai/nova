"""The month's table and summary as an organization's own (#770): ``own/keep-review`` and ``own/write-summary`` work out the words,
document control's ``dms.write-words`` and ``dms.write-table`` put them into the batch's Word document, and ``own/accept-batch`` reads the
assignees. Each is compared with the module's workflow on the same invented batch."""
import json
import re

import pytest

import test_sbir_research as theirs
from builders.sbir_own import APPROVER
from conftest import say_access
from dmstree import NOVA
from nova import acting
from nova.limits import SEE
from test_sbir import (assign_topics, company_documents, decide, file_of, firm, firm_of, note_of, opened, read, run_of, word_lib,  # noqa: F401 - firm is a fixture
                       words_of)
from test_sbir_accept_own import READS
from test_sbir_research import BATCH, agents, drafted
from test_sbir_setup_own import ALONE, OWN, own_action
from test_sbir_write_own import DRAFT, through

OWNED = ("write-draft", "keep-review", "write-summary", "accept-batch")
LOOK = {"look_outcome": "{{look.outcome}}", "look_by": "{{look.by_name}}", "look_comment": "{{look.comment}}",
        "again_outcome": "{{look-again.outcome}}", "again_by": "{{look-again.by_name}}", "again_comment": "{{look-again.comment}}"}
TEMPLATE = "SBIR monthly opportunities"


def step(sid, action, params=None, **more):
    return {"id": sid, "title": more.pop("title", sid.replace("-", " ").capitalize()), "action": action, "params": params or {}, **more}


def keep_steps(s, work):
    """The module's ``sbir.keep-review`` step ``s`` as the organization's own steps; the last keeps the id the steps after it wait for."""
    own, sid, blank = f"{s['id']}-read", s["id"], s["params"].get("blank") is True
    params = {"blank": True, "person": s["params"]["person"]} if blank else {
        "agent": f"{{{{{work}.by_name}}}}", "person": s["params"]["person"], "assessments": f"{{{{{work}.assessments}}}}",
        "outside_kind": f"{{{{{work}.outside.kind}}}}", "outside_web": f"{{{{{work}.outside.web}}}}"}
    out = [step(own, "own.keep-review", params, reads=["SbirBatch"])]
    anew = {"how": "anew", "title": f"{{{{{own}.title}}}}", "words": f"{{{{{own}.words}}}}"}
    after, when = own, None
    if blank:
        anew.update(template_named=TEMPLATE, values=f"{{{{{own}.values}}}}", places=f"{{{{{own}.places}}}}")
    else:   # only where the draft's own write left the batch with no file
        when = f"{own}.missing"
    out.append(step(f"{sid}-anew", "dms.write-words", anew, after=[after], **({"when": when} if when else {})))
    after = f"{sid}-anew"
    if blank:   # the draft kept as written is taken off the batch once the document without it is made
        out.append(step(f"{sid}-forget", "record.update", {"ref": "{{run.record}}", "set": {"draft_review": None}}, after=[after]))
        after = f"{sid}-forget"
    out.append(step(sid, "dms.write-words", {"how": "note", "words": f"{{{{{own}.note}}}}"}, after=[after], title=s["title"]))
    return out


def summary_steps(s):
    sid, own = s["id"], f"{s['id']}-work"
    params = {**{k: v for k, v in s["params"].items()}, **(LOOK if s["params"]["how"] in ("accepted", "rejected") else {})}
    work = lambda n: f"{{{{{own}.{n}}}}}"  # noqa: E731
    first = step(own, "own.write-summary", params, reads=["SbirBatch", "SbirPackage"], on_fail="released", **({"after": s["after"]} if s.get("after") else {}))
    writes = [("fill", {"how": "fill", "values": work("values")}),
              ("after-note", {"how": "after-note", "heading": work("heading"), "words": work("words")}),
              ("anew", {"how": "anew", "template_named": TEMPLATE, "title": work("title"), "words": work("words"), "values": work("values"), "places": work("places")}),
              ("note", {"how": "note", "words": work("note")})]
    out, after = [first], own
    for name, body in writes:
        mode = "anew" if name == "note" else name
        out.append(step(f"{sid}-{name}", "dms.write-words", body, after=[after], when=f"{own}.mode == '{mode}'", on_fail="released"))
        after = f"{sid}-{name}"
    out.append(step(sid, "record.update", {"ref": "{{run.record}}", "set": {"programs": work("programs")}}, after=[after],
                    when=f"{own}.mode != 'done'", on_fail="released", title=s["title"]))
    return out


def own_workflow(accepting=True):
    wf = json.loads((OWN.parent / "workflows" / "sbir-batch.json").read_text(encoding="utf-8"))
    for edge in wf["edge"]:
        do = []
        for s in edge.get("do", []):
            action = s.get("action")
            if action == "sbir.write-draft":
                work = "redo" if s["id"] == "write-draft-again" else "review"
                body = {"how": "anew", "title": "{{through.title}}", "words": "{{through.words}}", "template_named": TEMPLATE,
                        "values": "{{through.values}}", "places": "{{through.places}}", "known_in": "snapshot", "keep_as": "draft_review"}
                do.append({**s, **through("write-draft", work, DRAFT, body)})
            elif action == "sbir.keep-review":
                do += keep_steps(s, "redo" if edge["id"] in ("keep-again", "drop-again") else "review")
                if s.get("after"):
                    do[-len(keep_steps(s, "review"))]["after"] = s["after"]
            elif action == "sbir.write-table":
                do.append({**s, "action": "dms.write-table"})
            elif action == "sbir.read-assignees" and accepting:
                continue   # own/accept-batch reads the table itself
            elif action == "sbir.accept-batch" and accepting:
                do.append({"id": s["id"], "title": s["title"], "action": "own.accept-batch", "reads": READS, "params": s["params"]})
            elif action == "sbir.write-summary":
                do += summary_steps(s)
            else:
                do.append(s)
        if do:
            edge["do"] = do
    return wf


def own_in_force(h, accepting=True):
    boss = h.member(APPROVER)
    for name in OWNED if accepting else OWNED[:-1]:
        own_action(h, name)
    try:
        got = h.propose_workflow(boss, json.dumps(own_workflow(accepting)))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, BATCH, got["version"], alone=ALONE)


def made(monkeypatch, how, accepting=True):
    h = theirs.team.__wrapped__(firm_of(monkeypatch), monkeypatch)
    say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)
    if how == "own":
        own_in_force(h, accepting)
    return h


def both(monkeypatch, act, accepting=True):
    got = {}
    for how in ("module", "own"):
        with monkeypatch.context() as m:
            got[how] = act(how, made(m, how, accepting))
    return got["module"], got["own"]


def close(h, ref, outcome, **answer):
    """The lead accepts or rejects the month; what an own action wrote from the agent's answer goes into force only once a person says they
    have read it."""
    if (read(h, ref).get("meta") or {}).get("unread"):
        with acting.at_a_page(h.member("priya")):
            h.mark_read(h.member("priya"), ref)
    decide(h, "priya", ref, BATCH, "assign", outcome, **answer)


def plain(text):
    return " ".join(str(text or "").split())


def titleless(text):
    """A cited document by its key alone: the module writes its title after it, which an own action is not told."""
    return re.sub(r"(DOC-\d+) \((?:[^()]|\([^()]*\))*\)", r"\1", text)


def row(r):
    return {k: titleless(plain(r.get(k))) for k in ("topic_number", "fit", "pursue", "reason", "asks", "matches", "angle", "missing", "rules_out", "award",
                                         "assignee")}


def summary_of(h, ref):
    words = plain(words_of(h, ref))
    return words[words.index("Monthly summary"):words.index("Monthly summary") + 600] if "Monthly summary" in words else words[:900]


def test_keeping_the_review_gives_the_rows_note_and_table_of_the_module(monkeypatch):
    def act(how, h):
        ref = drafted(h)
        decide(h, "priya", ref, BATCH, "look", "keep")
        batch = read(h, ref)
        return {"rows": [row(r) for r in batch["topics"]], "note": note_of(h, ref), "table": plain(words_of(h, ref)).count("Recommended"),
                "unread": bool((batch.get("meta") or {}).get("unread")), "kept": bool((batch.get("meta") or {}).get("kept"))}
    module, own = both(monkeypatch, act)
    assert module["rows"][0]["fit"] and module["rows"][0]["matches"]
    # stricter: the organization's own rows are written by an automation from the agent's words, so the batch says again that nobody has read it
    assert own.pop("unread") and not module.pop("unread")
    assert own == module
    assert "kept by Priya" in own["note"]


def test_where_the_draft_could_not_be_written_keeping_writes_none_of_its_words(monkeypatch):
    h = made(monkeypatch, "own")
    company_documents(h)
    ref = opened(h)
    with monkeypatch.context() as m:
        m.setattr(word_lib(h).words, "MAX_WORDS", 5)   # the draft's write fails
        agents(h)
    assert not file_of(h, ref)
    decide(h, "priya", ref, BATCH, "look", "keep")
    words = plain(words_of(h, ref))
    assert "could not be written into this document" in words and "Past work that matches" not in words and "Ranking" not in words
    assert "kept by Priya" in note_of(h, ref) and read(h, ref)["topics"][0]["topic_number"] in words


def test_dropping_the_review_leaves_the_topics_alone(monkeypatch):
    def act(how, h):
        ref = drafted(h)
        decide(h, "priya", ref, BATCH, "look", "drop")
        words = plain(words_of(h, ref))
        batch = read(h, ref)
        assert not batch.get("draft_review") and not any(r.get("fit") for r in batch["topics"])
        return {"note": note_of(h, ref), "analyst": "What the topic asks for" in words, "dropped": "dropped the analyst agent's review" in words,
                "table": batch["topics"][0]["topic_number"] in words}
    module, own = both(monkeypatch, act)
    assert own == module and own["dropped"] and own["table"] and not own["analyst"]


def test_where_the_document_cannot_be_made_again_dropping_loses_nothing(monkeypatch):
    h = made(monkeypatch, "own")   # the organization's own only: this limit is its write's, not the module's
    company_documents(h)
    ref = drafted(h)
    before = words_of(h, ref)
    with monkeypatch.context() as m:
        m.setattr(word_lib(h).words, "MAX_WORDS", 1)
        decide(h, "priya", ref, BATCH, "look", "drop")
    assert run_of(h, ref, BATCH)["steps"]["table-anew"]["state"] == "failed"
    assert read(h, ref).get("draft_review") and words_of(h, ref) == before


def test_accepting_writes_the_keys_into_the_table_and_the_summary(monkeypatch):
    def act(how, h):
        ref = drafted(h)
        decide(h, "priya", ref, BATCH, "look", "keep", comment="Good work.")
        agents(h)
        first = read(h, ref)["topics"][0]["topic_number"]
        assign_topics(h, ref, {first: "ethan"})
        close(h, ref, "accept")
        batch = read(h, ref)
        assert batch["status"] == "released", run_of(h, ref, BATCH)
        sub = batch["topics"][0]["submission"]["reference"]
        words = plain(words_of(h, ref))
        assert h.key_of(sub) in words and summary_of(h, ref)
        return {"programs": batch["programs"], "summary": summary_of(h, ref), "rows": [row(r) for r in batch["topics"]]}
    module, own = both(monkeypatch, act)
    assert "assigned 1 topic" in module["summary"]
    assert own == module


def test_a_submission_fewer_may_see_than_the_batch_is_not_named_in_the_summary(monkeypatch):
    # (the module's accept here: own/accept-batch accepts nothing while a submission it may not copy from is on the batch)
    def act(how, h):
        ref = drafted(h)
        decide(h, "priya", ref, BATCH, "look", "keep")
        agents(h)
        space = f"Space/{next(x['id'] for x in h.records.search('Space', limit=None) if x.get('name') == 'SBIR Documents')}"
        hidden = h.create_record(NOVA, "SbirPackage", {"title": "Kept closer (invented)", "topic_number": "KC-001", "batch": {"reference": ref},
                                                       "owned_by": {"reference": space}, "sme": "chloe", "lead": "priya"}, start_workflow=False)
        sref = f"SbirPackage/{hidden['id']}"
        with monkeypatch.context() as m:   # (who may set a limit, and from where, is not what is tried here)
            m.setattr(type(h), "_may_not_limit", lambda *a: None)
            m.setattr(type(h), "_at_a_page_only", lambda *a: None)
            h.set_limit(h.member("priya"), sref, SEE, people=["priya"], why="Kept to the lead (invented)")
        assert h.may(h.member("sophie"), "view", h.records.read(*sref.split("/"))).stopped is not None
        assign_topics(h, ref, {read(h, ref)["topics"][0]["topic_number"]: "ethan"})
        close(h, ref, "accept")
        words = summary_of(h, ref)
        assert "accepted the batch" in words and h.key_of(sref) not in words and "KC-001" not in words, words
        return titleless(words[:words.index("Ethan Bouchard")])
    module, own = both(monkeypatch, act, accepting=False)
    assert own == module


def test_rejecting_the_batch_says_who_and_why_in_the_summary(monkeypatch):
    def act(how, h):
        ref = drafted(h)
        decide(h, "priya", ref, BATCH, "look", "keep")
        agents(h)
        close(h, ref, "reject-all", comment="Nothing for us this month.")
        return summary_of(h, ref)
    module, own = both(monkeypatch, act)
    assert "rejected the whole batch" in module
    assert own == module


def test_the_new_kinds_of_write_take_a_person_s_words_only(monkeypatch):
    h = made(monkeypatch, "own")
    wf = own_workflow()
    s = next(s for e in wf["edge"] for s in e.get("do", []) if s["id"] == "file")
    s["params"] = {"how": "note", "words": "{{review.title}}"}
    boss = h.member(APPROVER)
    got = h.propose_workflow(boss, json.dumps(wf))
    h.approve_workflow(boss, BATCH, got["version"], alone=ALONE)
    ref = drafted(h)
    before = note_of(h, ref)
    decide(h, "priya", ref, BATCH, "look", "keep")
    assert note_of(h, ref) == before and "No person has checked it yet" in before
    assert any("takes a person's own words" in str(v) for v in run_of(h, ref, BATCH)["steps"].values())


def test_the_table_is_not_written_into_a_released_document(monkeypatch):
    h = made(monkeypatch, "own")
    ref = drafted(h)
    decide(h, "priya", ref, BATCH, "look", "drop")
    close(h, ref, "reject-all", comment="Nothing for us this month.")
    before = file_of(h, ref)
    write = h.pack.actions["dms.write-table"]
    with pytest.raises(Exception, match="only a draft is written"):
        write(h.engine, {"record": ref, "id": "x"}, None, {"field": "topics", "columns": [{"label": "Topic", "field": "topic_number"}]},
              h.member("priya"))
    assert file_of(h, ref) == before


@pytest.mark.parametrize("action", ["write-draft", "keep-review", "write-summary"])
def test_the_month_s_words_are_read_alike(action):
    """``month_of`` and ``programs_of`` are written in each action that needs them (an own action imports nothing)."""
    ns = {}
    exec((OWN / f"{action}.py").read_text(encoding="utf-8"), ns)   # noqa: S102 - the module's own file
    assert ns["month_of"]({"period": "2026-12", "run": 2}) == "December 2026-2"
    assert ns["month_of"]({"title": "  A  batch "}) == "A batch"
    assert ns["programs_of"]([{"program": "both"}, {"program": "SBIR"}, {"program": "Other"}]) == "SBIR, STTR, Other"
