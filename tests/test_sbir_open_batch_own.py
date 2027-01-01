"""``modules/sbir/own/open-batch``: the month's batch opened by an action of an organization's own, beside the module's ``sbir.open-batch`` on the
same invented month (#770). Each is held to the same spaces, folders, batch, limits and history. The SBIR settings name two spaces that are not
there; the own action takes their limit from the space named SBIR, which a person made."""
import json
from types import SimpleNamespace
from pathlib import Path

import pytest

from builders.sbir_own import APPROVER, agencies_field
from conftest import M, private
from nova.hub import Invalid
from nova import limits, remarks, state_moves
from test_sbir import NOON, SETTINGS, firm_of

pytestmark = pytest.mark.usefixtures("at_a_page")

OWN = Path(__file__).resolve().parents[1] / "modules" / "sbir" / "own"
DOCUMENTS, TEMPLATES = "SBIR Work", "SBIR Forms"   # neither is there before the month is opened
CLOCK = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
FOUR = ["sbir-analyst", "sbir-lead", "sbir-manager", "sbir-sme"]
SIX = sorted([*FOUR, "sbir-researcher", "sbir-reviewer"])


@pytest.fixture
def firm(monkeypatch):
    h = firm_of(monkeypatch)
    h.db.set_setting("organization_local", {"sbir": {**SETTINGS["sbir"], "space": DOCUMENTS, "templates_space": TEMPLATES}})
    h.engine.now = lambda: NOON
    return h


def source(h, groups=SIX):
    """The space a person makes by hand, and who may see it."""
    made = h.create_record(M(h, "priya"), "Space", {**h.space_defaults("Space"), "name": "SBIR"})
    if groups:
        private(h, made, [], groups)
    return made


def templates_by_hand(h):
    """The templates space as a person makes it: its own limit, fewer groups than the work's."""
    private(h, h.create_record(M(h, "priya"), "Space", {**h.space_defaults("Space"), "name": TEMPLATES, "holds_templates": True}), [], FOUR)


def own_in_force(h, code=None):
    """The organization's own version of the month's workflow, which calls its own action: a batch is made by ``sbir-batch`` alone."""
    doc = remarks.raw((OWN / "open-batch.json").read_text(encoding="utf-8"))
    doc.update(id="open-month", code=code or (OWN / "open-batch.py").read_text(encoding="utf-8"))
    boss = h.member(APPROVER)
    got = h.propose_action(boss, remarks.dumps(doc))
    h.approve_action(boss, "open-month", got["version"], alone="the only policy owner of this organization")
    wf = json.dumps({"id": "sbir-batch", "title": "Open the month", "record": "SbirBatch", "usual": True, "trigger": {},
                     "start": {"to": "done", "makes": "open", "do": [{"id": "open", "title": "Open", "action": "own.open-month",
                                                                       "reads": ["Space", "DocumentFolder", "SbirBatch"], "writes": ["Space"],
                                                                       "params": {"started_by": "{{run.started_by}}", "started_by_kind": "{{run.started_by_kind}}"}}]},
                     "state": [{"id": "done", "label": "Done", "terminal": True}]})
    got = h.propose_workflow(boss, wf)
    row = h.db.workflow_versions.get(f"sbir-batch@{got['version']}")
    if state_moves.of_version(h, "sbir-batch", h.workflow_of(row)[0]):   # batches follow it: they are left as they are
        state_moves.say_for_version(h, boss, "sbir-batch", got["version"], False, {})
    h.approve_workflow(boss, "sbir-batch", got["version"], alone="the only policy owner of this organization")
    row = h.propose_access(boss, ("workflow", "sbir-batch"), {"start": list(M(h, "priya")["roles"])})
    h.approve_policy(boss, "access", "workflow:sbir-batch", row["version"], alone="the only policy owner of this organization")


def open_month(h, how, who="priya"):
    """The month opened by ``sbir-batch``, the module's or the organization's own version of it: the run's first step."""
    run = h.engine.start(M(h, who) if who else CLOCK, "sbir-batch", via_automation=not who)
    return h.engine.run(run["id"])["steps"]["open"]


def named(h, kind, ref):
    rec = h.records.read(*ref.split("/", 1))
    return rec.get("name") or rec.get("title")


def path(h, rec):
    up = (rec.get("parent") or rec.get("owned_by") or {}).get("reference")
    if not up:
        return rec.get("title") or rec.get("name")
    return f"{path(h, h.records.read(*up.split('/', 1)))}/{rec.get('title') or rec.get('name')}"


def made(h):
    """What opening a month left behind, by names."""
    out = {}
    for space in h.records.search("Space", limit=None):
        if space["name"] in (DOCUMENTS, TEMPLATES):
            kept = (h.row_of(f"Space/{space['id']}") or {}).get("limits") or {}
            out[space["name"]] = {"line": space.get("description"), "templates": bool(space.get("holds_templates")),
                                  "see": sorted(kept[limits.SEE]["groups"]), "people": kept[limits.SEE]["people"], "change": kept.get(limits.CHANGE)}
    out["folders"] = sorted(path(h, f) for f in h.records.search("DocumentFolder", limit=None) if path(h, f).startswith(DOCUMENTS))
    out["batches"] = sorted([b["title"], b["period"], int(b.get("run") or 0), b["keeper"], path(h, b)] for b in h.records.search("SbirBatch", limit=None))
    return out


def history(h):
    """What the track says of what was made: each record's events that say it was made or limited."""
    out = []
    for kind in ("Space", "DocumentFolder", "SbirBatch"):
        for rec in h.records.search(kind, limit=None):
            ref = f"{kind}/{rec['id']}"
            if (at := path(h, rec)).startswith((DOCUMENTS, TEMPLATES)):
                out += [(e["action"], e["actor_kind"], at.rsplit("/", 1)[-1]) for e in h.db.events.find({"subject": ref})
                        if e["action"] in ("record.created", "limit.set", "limit.changed")]
    return sorted(out)


FOLDERS = [f"{DOCUMENTS}/December 2026", f"{DOCUMENTS}/December 2026/Submissions", f"{DOCUMENTS}/December 2026/Topics"]
BATCH = ["SBIR topics: December 2026", "2026-12", 0, "priya", f"{DOCUMENTS}/December 2026/Topics/SBIR topics: December 2026"]


@pytest.mark.parametrize("how", ["module", "own"])
def test_the_month_is_opened_alike(firm, how):
    h = firm
    source(h)
    templates_by_hand(h)
    if how == "own":
        own_in_force(h)
    st = open_month(h, how)
    assert st["state"] == "done", st
    got = made(h)
    assert got["folders"] == FOLDERS and got["batches"] == [BATCH]
    documents, templates = got[DOCUMENTS], got[TEMPLATES]
    assert documents["see"] == SIX and documents["people"] == [] and documents["change"] is None and not documents["templates"]
    assert documents["line"].startswith("A folder for each month")
    assert templates["see"] == FOUR and templates["templates"]
    events = history(h)
    assert [(a, k) for a, k, at in events if at == DOCUMENTS] == [("limit.set", "automation"), ("record.created", "automation")], events
    assert [(a, k) for a, k, at in events if at == "December 2026"] == [("record.created", "automation")], events


@pytest.mark.parametrize("how", ["module", "own"])
def test_a_second_run_of_the_month_takes_the_folders_that_are_there(firm, how):
    h = firm
    source(h)
    if how == "own":
        own_in_force(h)
    assert open_month(h, how)["state"] == "done"
    if how == "module":
        h.engine.cancel(M(h, "priya"), next(r["id"] for r in h.engine.runs(status="running") if r["workflow_id"] == "sbir-batch"), "again")
    assert open_month(h, how)["state"] == "done"
    got = made(h)
    assert got["folders"] == FOLDERS and [b[:3] for b in got["batches"]] == [BATCH[:3], ["SBIR topics: December 2026-2", "2026-12", 2]]


def test_the_clock_makes_nothing_where_the_month_has_its_batch(firm):
    h = firm
    source(h)
    own_in_force(h)
    assert open_month(h, "own")["state"] == "done"
    before = made(h)
    st = open_month(h, "own", who=None)
    assert st["state"] == "done" and made(h) == before, st


def nothing_made(h):
    assert [made(h)["folders"], made(h)["batches"]] == [[], []] and not {DOCUMENTS, TEMPLATES} & {s["name"] for s in h.records.search("Space", limit=None)}


@pytest.mark.parametrize("spaces, said", [(0, "there is no space called SBIR"), (2, "there are 2 spaces called SBIR")])
def test_it_is_approved_only_where_the_space_it_names_is_one(firm, spaces, said):
    h = firm
    for _ in range(spaces):
        source(h)
    with pytest.raises(Invalid) as e:
        own_in_force(h)
    assert said in "; ".join(e.value.problems), e.value.problems


def test_the_approval_settles_which_space_is_meant_and_says_who_may_see_it(firm):
    h = firm
    first = source(h)
    own_in_force(h)
    approval = next(e for e in h.db.events.find({"action": "action.approved", "subject": "action:open-month"}))
    assert approval["data"]["limits_from"] == [f"Space/{first['id']}"]
    meaning = (approval.get("signed") or approval["data"]["signed"])["meaning"]
    assert "the space SBIR (" in meaning and "only these may see now: " in meaning
    h.update_record(M(h, "priya"), f"Space/{first['id']}", {"name": "SBIR before"})
    source(h)   # another takes the name: the run goes by the one that was approved
    assert open_month(h, "own")["state"] == "failed"
    nothing_made(h)


def test_without_the_limit_on_the_source_space_it_makes_nothing(firm):
    h = firm
    source(h, [])
    own_in_force(h)
    assert open_month(h, "own")["state"] == "failed"
    nothing_made(h)


def test_a_space_it_finds_that_everybody_may_see_is_refused(firm):
    h = firm
    source(h)
    h.create_record(M(h, "priya"), "Space", {**h.space_defaults("Space"), "name": DOCUMENTS})
    own_in_force(h)
    assert open_month(h, "own")["state"] == "failed"
    assert h.records.search("SbirBatch", limit=None) == []


THERE_ALREADY = """def run(input, nova):
    return {'output': {'reference': nova.records.find('SbirBatch', limit=5)[0]['ref'], 'made': True}}
"""


def test_a_run_takes_up_no_record_the_action_did_not_make(firm):
    h = firm
    source(h)
    assert open_month(h, "module")["state"] == "done"
    own_in_force(h, THERE_ALREADY)
    run = h.engine.start(M(h, "priya"), "sbir-batch")
    got = h.engine.run(run["id"])
    assert got["steps"]["open"]["state"] == "failed" and "it did not make" in got["steps"]["open"]["error"], got["steps"]["open"]
    assert not got["record"]


def test_the_run_is_about_the_batch_the_own_action_made(firm):
    h = firm
    source(h)
    own_in_force(h)
    run = h.engine.start(M(h, "priya"), "sbir-batch")
    assert h.engine.run(run["id"])["record"].startswith("SbirBatch/")


def test_the_start_form_says_no_agency_is_chosen_and_which_templates_space_to_make(firm, monkeypatch):
    agencies_field(firm, monkeypatch)
    boss = firm.member(APPROVER)
    doc = remarks.raw((OWN / "start-note.json").read_text(encoding="utf-8"))
    doc.update(id="start-note", code=(OWN / "start-note.py").read_text(encoding="utf-8"))
    try:
        got = firm.propose_action(boss, remarks.dumps(doc))
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    firm.approve_action(boss, "start-note", got["version"], alone="the only policy owner of this organization")
    wf = SimpleNamespace(start_note_check="start-note", start_note=None, record="SbirBatch", id="sbir-batch")

    def said():
        return " ".join(n["words"] for n in firm.engine.start_notes(wf, M(firm, "priya")))
    said_of = {**SETTINGS["sbir"], "space": DOCUMENTS, "templates_space": TEMPLATES, "agencies": []}
    firm.db.set_setting("organization_local", {"sbir": said_of})
    assert "No agency is chosen yet, so this batch takes the new topics of every agency that name one" in said()
    assert f"There is no space named {TEMPLATES} that you may open" in said()
    templates_by_hand(firm)
    assert "There is no space" not in said() and "No agency is chosen" in said()
    firm.create_record(M(firm, "priya"), "Agency", {"name": "Department of Energy", "identifier": "DOE"})
    assert said() == ""
    firm.db.set_setting("organization_local", {"sbir": {**said_of, "templates_space": "Forms"}})
    assert "There is no space named Forms that you may open" in said()


@pytest.mark.parametrize("how", ["module", "own"])
def test_with_nobody_in_the_lead_group_the_stopped_run_says_so(firm, how, monkeypatch):
    h = firm
    source(h)
    if how == "own":
        own_in_force(h)
    real = h.active_holders
    monkeypatch.setattr(h, "active_holders", lambda group, *a, **k: [] if group == "sbir-lead" else real(group, *a, **k))
    try:
        said = open_month(h, how, who=None).get("error", "")
    except Exception as exc:  # noqa: BLE001 - a start that makes nothing is refused in the step's words
        said = str(exc)
    assert "nobody is in the SBIR lead group" in said, said
    nothing_made(h)
