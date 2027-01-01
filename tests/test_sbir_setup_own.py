"""Setting up a submission by an organization's own workflow (#770): its own action finds the template, document control's ``dms.use-template``
makes the documents in the submission. The same batch, on the same invented organization, is accepted with the module's submission workflow
and with that one, and what is left behind is compared."""
import json
from pathlib import Path

import pytest

from builders.sbir_own import APPROVER
from conftest import say_access
from test_dms_templates import document_xml, dotx, para, sdt
from nova import remarks, schema
from test_sbir import decide, firm, firm_of, read, refused, released_submission_template, run_of, sbir_code  # noqa: F401
from test_sbir_agency_templates import A, B, agency_template, batch_of, navy  # noqa: F401
from test_sbir_submission import comments_on, package_docs, stage
from test_sbir_template_missing import NASA, NAVY, accept_only, mine

OWN = Path(__file__).resolve().parents[1] / "modules" / "sbir" / "own"
ALONE = "the only policy owner of this organization"


KNOWN = ("topic_number", "topic_title", "agency", "solicitation_number", "program_phase", "close_date", "sme", "proposal_key")


def volume_with_facts():
    """A volume with a field the analyst agent fills, and one for each thing Nova knows of a topic when it makes it."""
    parts = [para(f"{tag}: ", sdt(10 + i, tag, tag)) for i, tag in enumerate(KNOWN)]
    return ("Technical volume.dotx", dotx(para("Objectives: ", sdt(2, "objectives", "Technical objectives")), *parts))


def own_action(h, name):
    boss = h.member(APPROVER)
    doc = remarks.raw((OWN / f"{name}.json").read_text(encoding="utf-8"))
    doc.update(id=name, code=(OWN / f"{name}.py").read_text(encoding="utf-8"))
    try:
        got = h.propose_action(boss, remarks.dumps(doc))
    except Exception as exc:
        raise AssertionError((name, getattr(exc, "problems", exc))) from None
    h.approve_action(boss, name, got["version"], alone=ALONE)


def own_workflow():
    """The module's submission workflow as far as its setup goes, with each of its actions replaced by the organization's own."""
    theirs = json.loads((OWN.parent / "workflows" / "sbir-submission.json").read_text(encoding="utf-8"))
    reads = ["Agency", "SbirTemplate", "Template", "SbirBatch", "SbirSolicitation"]
    by = {"by": "{{record.lead}}"}

    def find(sid, **params):
        return {"id": sid, "title": "Find the released template of its agency and phase", "action": "own.use-template", "reads": reads,
                "refuses": True, "params": {**by, **params}}

    def make(sid, found, when=None):
        steps = [{"id": sid, "title": "Make the documents from the template", "action": "dms.use-template", "refuses": True,
                  "params": {"into": "{{run.record}}", "template": "{{%s.template}}" % found, "values": "{{%s.values}}" % found,
                             "values_from": "{{%s.batch_key}}" % found, "key_field": "proposal_key", "key_said": "the submission's own key"}},
                 {"id": f"{sid}-said", "title": "Say what bears on the submission", "action": "own.use-template", "reads": reads,
                  "params": {**by, "made": True, "problem": "{{%s.problem}}" % sid, "headings": "{{%s.headings}}" % sid}}]
        return [{**s, "when": when} for s in steps] if when else steps

    prepare = {"by": "{{record.lead}}", "start_from": "{{pick.start_from}}"}
    types = ["Agency", "SbirTemplate", "Template", "Space"]
    drafted = "{{prepare.agency}}"
    new = [{"id": "prepare", "title": "See that a new template may be made", "action": "own.new-template", "reads": types, "refuses": True,
            "params": prepare},
           {"id": "copy", "title": "Make a draft template as a copy", "action": "dms.use-template", "refuses": True, "when": "prepare.start != ''",
            "params": {"template": "{{prepare.start}}", "where": "{{prepare.space}}", "title": "{{prepare.title}}", "keeper": "{{prepare.lead}}",
                       "kind": "SbirTemplate", "fields": {"agency": {"reference": drafted}, "phase": "{{prepare.phase}}"}}},
           {"id": "empty", "title": "Make an empty draft template", "action": "record.create", "when": "prepare.start == ''",
            "params": {"type": "SbirTemplate", "data": {"title": "{{prepare.title}}", "owned_by": {"reference": "{{prepare.space}}"},
                                                        "keeper": "{{prepare.lead}}", "agency": {"reference": drafted}, "phase": "{{prepare.phase}}"}}}]
    for which, when in (("copy", "prepare.start != ''"), ("empty", "prepare.start == ''")):
        new += [{"id": f"link-{which}", "title": "Keep the new template on the submission", "action": "record.update", "when": when,
                 "params": {"ref": "{{run.record}}", "set": {"new_template": {"reference": "{{%s.reference}}" % which}}}},
                {"id": f"say-{which}", "title": "Say what was made", "action": "own.new-template", "reads": types, "when": when,
                 "params": {**prepare, "made": True, "start_from": "{{prepare.start}}", "template": "{{%s.reference}}" % which}}]
    do = {"check-again": [find("recheck", strict=True), *make("make-again", "recheck")],
          "use-this": [find("chosen", template="{{pick.template}}"), *make("make-chosen", "chosen")],
          "template-released": [find("use-new", strict=True), *make("make-new", "use-new")],
          "new-template": new, "another-way": [],
          "withdraw-missing": [s if s["action"] != "sbir.tell" else
                               {"id": s["id"], "title": s["title"], "action": "own.tell", "params": {"managers": True, "reason": "{{pick.reason}}"}}
                               for e in theirs["edge"] if e["id"] == "withdraw-missing" for s in e["do"]]}
    def plain(steps):   # an own action says in its definition that it refuses; a step of it says nothing
        return [{k: v for k, v in x.items() if k != "refuses"} for x in steps]
    edges = [{**e, "to": "filling" if e["to"] == "researching" else e["to"], "do": plain(do[e["id"]])} for e in theirs["edge"] if e["id"] in do]
    edges.append({"id": "give-up", "label": "Give it up", "from": "drafting", "to": "withdrawn"})   # a state has a way out of its own
    states = [s for s in theirs["state"] if s["id"] in ("template-missing", "template-coming", "withdrawn")]
    # the state those two are steps of, without its work, which is no part of setting a submission up
    states.insert(0, {k: v for k, v in next(s for s in theirs["state"] if s["id"] == "drafting").items() if k in ("id", "label", "tone")})
    return {"id": "sbir-submission", "title": theirs["title"], "record": "SbirPackage", "usual": True,
            "start": {"when": theirs["start"]["when"], "to": "filling", "label": "Submission made", "do": [
                {k: v for k, v in find("find").items() if k != "refuses"}, {"id": "no-template", "title": "Wait for a template", "to": "template-missing", "when": "find.found == false"},
                *[{k: v for k, v in x.items() if k != "refuses"} for x in make("make", "find", when="find.found == true")]]},
            "state": [*states, {"id": "filling", "label": "Being filled", "within": "drafting", "terminal": True}], "edge": edges}


def own_in_force(h):
    """The organization's own version of the submission's workflow, as far as its setup goes."""
    boss = h.member(APPROVER)
    for name in ("use-template", "new-template", "tell"):
        own_action(h, name)
    try:
        got = h.propose_workflow(boss, json.dumps(own_workflow()))
    except Exception as exc:
        raise AssertionError(chr(10).join(x[:400] for x in getattr(exc, "problems", [str(exc)]))) from None
    h.approve_workflow(boss, "sbir-submission", got["version"], alone=ALONE)


def said(h, ref):
    return sorted((c.get("body") or str(c)) for c in comments_on(h, ref))


def left_behind(h, ref):
    """A submission as setting it up left it."""
    p = read(h, ref)
    out = {"state": stage(h, ref), "status": p.get("status"), "made_from": read(h, schema.ref_of(p["made_from"]))["title"] if p.get("made_from") else None,
           "revision": p.get("made_from_revision"), "gaps": p.get("gaps"), "comments": said(h, ref)}
    docs = []
    for title, did in package_docs(h, ref).items():
        rec = read(h, did)
        docs.append((title, rec["file"]["name"], document_xml(h.db.get_file(rec["file"]["blob"])[0]), rec.get("status"), rec.get("keeper"),
                     (h.row_of(did) or {}).get("limits"), sorted(e["data"].get("comment") or "" for e in h.db.events.find({"subject": did, "action": "record.updated"}))))
    out["documents"] = sorted(docs, key=repr)
    out["history"] = sorted((e["action"], e["actor_kind"]) for e in h.db.events.find({"subject": ref})
                            if "dossier_note" not in (e.get("data") or {}).get("changed", ()) and e["action"] in ("record.created", "record.updated", "record.transitioned", "comment.added"))
    return out


def set_up(navy, how, rows, agencies=("everyone",)):
    h, dod, nav = navy
    tpl = agency_template(h, nav, "I", "Navy Phase I", file=volume_with_facts())
    if agencies:   # what the action reads goes into the submission: everybody who reads documents has to be able to read it
        say_access(h, "sbir", {"view": list(agencies)}, by="priya", approver=APPROVER)
    if how == "own":
        own_in_force(h)
    ref = batch_of(h, rows)
    accept_only(h, ref)
    return h, tpl


@pytest.mark.parametrize("how", ["module", "own"])
def test_a_submission_is_set_up_alike(navy, how):
    h, tpl = set_up(navy, how, {A: NAVY, B: NASA})
    made, waiting = (left_behind(h, f"SbirPackage/{mine(h, n)['id']}") for n in (A, B))
    assert made["state"] == "filling" and made["status"] == "drafting" and made["made_from"] == "Navy Phase I" and made["revision"] == 1
    assert made["documents"] and all(d[3] == "draft" and d[4] == mine(h, A)["sme"] for d in made["documents"])
    words = made["documents"][0][2]
    assert mine(h, A)["topic_number"] in words and h.key_of(f"SbirPackage/{mine(h, A)['id']}") in words and h.member(mine(h, A)["sme"])["name"] in words
    assert any("No solicitation record was in force" in c for c in made["comments"])
    assert waiting["state"] == "template-missing" and not waiting["documents"] and waiting["made_from"] is None
    assert any("No released Phase I template for National Aeronautics and Space Administration" in c for c in waiting["comments"])


def test_the_own_way_leaves_what_the_module_leaves(monkeypatch):
    """Word for word, the same batch on two organizations made alike."""
    got = {}
    for how in ("module", "own"):
        h, _ = set_up(navy.__wrapped__(firm_of(monkeypatch)), how, {A: NAVY, B: NASA})
        got[how] = {n: left_behind(h, f"SbirPackage/{mine(h, n)['id']}") for n in (A, B)}
    # where they differ: the module's step that sees whether to research says why it did not, on the record (research is not part of this);
    # and what it says in Template missing is written by Nova, where an organization's own action's comment is a named person's (the lead's)
    theirs, ours = got["module"][B]["history"], got["own"][B]["history"]
    assert ("comment.added", "automation") in theirs and ("comment.added", "person") in ours
    theirs.remove(("comment.added", "automation"))
    ours.remove(("comment.added", "person"))
    assert got["module"][A]["made_from"] and got["own"] == got["module"]


@pytest.mark.parametrize("phase", ["Phase I", "PHASE II", "Phase III", "I", "II", "III", "1", "2", "3", "BOTH", "Phase I and II", "phase-ii",
                                   "Phase  2", "SBIR", "", None, "II/III", "Year 21", "iv"])
def test_the_own_action_reads_a_phase_as_the_module_does(firm, phase):
    own = {}
    exec((OWN / "use-template.py").read_text(encoding="utf-8"), own)   # noqa: S102 - the module's own file
    module = next(m.module for m in firm.pack.modules if m.id == "sbir").lib.solicitation
    assert own["asked_phase"](phase) == module.asked_phase(phase)


def waiting(navy, how):
    """A batch with a NASA topic, for which there is no template: its submission waits in Template missing."""
    h, tpl = set_up(navy, how, {A: NASA})
    sub = f"SbirPackage/{mine(h, A)['id']}"
    assert stage(h, sub) == "template-missing"
    return h, sub


def nasa(h):
    return next(f"Agency/{a['id']}" for a in h.records.search("Agency", limit=None) if a.get("identifier") == "NASA")


def pick(h, sub, outcome, **answer):
    decide(h, "priya", sub, "sbir-submission", "pick" if stage(h, sub) == "template-missing" else "await-template", outcome, **answer)


def notices(h, ref):
    """Who was told by the steps that tell, in the words each reads (a notice is stored as only "A notice")."""
    rows = h.db.items.find({"run_id": run_of(h, ref, "sbir-submission")["id"], "kind": "notice"})
    return sorted((h.member(i["assignee"])["name"], h.engine.item_told(h.member(i["assignee"]), i)["title"]) for i in rows if i["step_id"].endswith("told"))


def templates(h):
    return sorted((t["title"], t["status"], t["keeper"], t.get("phase"), schema.ref_of(t["made_from"]) is not None if t.get("made_from") else False)
                  for t in h.records.search("SbirTemplate", limit=None))


def why_not(how, h, sub, outcome, **answer):
    """The words of a way out that does not go through: the module refuses the click, an own action leaves the lead's work open again."""
    if how == "module":
        return " ".join(refused(lambda: pick(h, sub, outcome, **answer)))
    pick(h, sub, outcome, **answer)
    return run_of(h, sub, "sbir-submission")["steps"]["pick"]["again"]


def both(monkeypatch, act):
    got = {how: act(how, navy.__wrapped__(firm_of(monkeypatch))) for how in ("module", "own")}
    assert got["own"] == got["module"]
    return got["own"]


def test_check_again_is_refused_while_missing_and_goes_on_once_released(monkeypatch):
    def act(how, firm):
        h, sub = waiting(firm, how)
        assert "Release an SBIR template for its agency and phase" in why_not(how, h, sub, "check-again") and stage(h, sub) == "template-missing"
        agency_template(h, nasa(h), "I", "NASA Phase I", file=volume_with_facts())
        pick(h, sub, "check-again")
        left = left_behind(h, sub)
        return left["made_from"], left["status"], left["documents"]
    assert both(monkeypatch, act)[0] == "NASA Phase I"


def test_a_chosen_template_makes_the_documents(monkeypatch):
    def act(how, firm):
        h, sub = waiting(firm, how)
        chosen = next(f"SbirTemplate/{t['id']}" for t in h.records.search("SbirTemplate", limit=None))
        pick(h, sub, "use-this", template=chosen)
        left = left_behind(h, sub)
        return left["made_from"], left["documents"]
    assert both(monkeypatch, act)[0] == "Navy Phase I"


def test_a_chosen_template_that_was_never_released_is_refused(monkeypatch):
    def act(how, firm):
        h, sub = waiting(firm, how)
        draft = h.create_record(h.member("priya"), "SbirTemplate", {"title": "Not yet released", "owned_by": read(h, sub)["owned_by"],
                                                                 "agency": {"reference": nasa(h)}, "phase": "I"})
        if how == "own":   # without the module's rule on the answer, which an organization without the module does not have
            monkeypatch.setattr(sbir_code(h).assign, "guard_pick", lambda *a, **k: [])
        words = " ".join(why_not(how, h, sub, "use-this", template=f"SbirTemplate/{draft['id']}").split())
        assert "Choose a released template, or release this one first." in words, words
        assert stage(h, sub) == "template-missing" and not left_behind(h, sub)["documents"]
    both(monkeypatch, act)


def test_a_new_template_is_made_as_a_copy_and_used_once_released(monkeypatch):
    def act(how, firm):
        h, sub = waiting(firm, how)
        general = released_submission_template(h, file=volume_with_facts())
        pick(h, sub, "new-template")
        assert stage(h, sub) == "template-coming"
        made = next(t for t in h.records.search("SbirTemplate", limit=None) if t.get("phase") == "I" and t["status"] == "draft")
        new = f"SbirTemplate/{made['id']}"
        assert schema.ref_of(read(h, sub)["new_template"]) == new and schema.ref_of(made["made_from"]) == general
        comments = [c.replace(h.key_of(new), "NEW").replace(h.key_of(general), "GEN") for c in said(h, sub)]
        docs = sorted((t, read(h, d)["file"]["name"], read(h, d)["status"]) for t, d in package_docs(h, new).items())
        again = templates(h)
        pick(h, sub, "another-way")
        why = why_not(how, h, sub, "new-template").replace(h.key_of(new), "NEW")
        assert "is already a draft template for Phase I" in why
        return comments, docs, again, stage(h, sub)
    assert both(monkeypatch, act)[3] == "template-missing"


def test_a_withdrawn_one_says_why_and_tells_the_lead_and_managers(monkeypatch):
    def act(how, firm):
        h, sub = waiting(firm, how)
        pick(h, sub, "withdraw-missing", reason="no longer wanted (invented)")
        rec = read(h, sub)
        told = notices(h, sub)
        assert told, "nobody was told"
        return rec.get("status"), rec.get("withdrawn_reason"), told
    both(monkeypatch, act)


HEADINGS = [[], ["Technical objectives"], ["1. Technical Objectives", "Work plan"], ["Work plan", "Technical objectives"], ["Approach"]]


@pytest.mark.parametrize("headings", HEADINGS)
@pytest.mark.parametrize("phase", ["Phase I", "II", "BOTH"])
def test_the_own_action_compares_headings_as_the_module_does(firm, headings, phase):
    own = {}
    exec((OWN / "use-template.py").read_text(encoding="utf-8"), own)   # noqa: S102 - the module's own file
    module = next(m.module for m in firm.pack.modules if m.id == "sbir").lib.solicitation
    profile = {"sections": [{"phase": "I", "order": 2, "heading": "Work plan"}, {"phase": "I", "order": 1, "heading": "Technical objectives"},
                            {"phase": "II", "order": 1, "heading": "III. Commercialisation"}]}
    assert own["heading_problems"](profile, phase, headings) == module.heading_problems(profile, phase, headings)


@pytest.mark.parametrize("phase", ["Phase I", "PHASE II", "3", "BOTH", "", None, "iv"])
def test_the_new_template_action_reads_a_phase_as_the_module_does(firm, phase):
    own = {}
    exec((OWN / "new-template.py").read_text(encoding="utf-8"), own)   # noqa: S102
    module = next(m.module for m in firm.pack.modules if m.id == "sbir").lib.solicitation
    assert own["asked_phase"](phase) == module.asked_phase(phase)
