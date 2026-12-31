"""``modules/sbir/own/open-batch``: the month's batch opened by an action of an organization's own, beside the module's ``sbir.open-batch`` on the
same invented month (#770). Each is held to the same spaces, folders, batch, limits and history. The SBIR settings name two spaces that are not
there; the own action takes their limit from the space named SBIR, which a person made."""
import json
from pathlib import Path

import pytest

from builders.sbir_own import APPROVER
from conftest import M, private
from nova import limits, remarks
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


def own_in_force(h):
    """The organization's own version of the month's workflow, which calls its own action: a batch is made by ``sbir-batch`` alone."""
    doc = remarks.raw((OWN / "open-batch.json").read_text(encoding="utf-8"))
    doc.update(id="open-month", code=(OWN / "open-batch.py").read_text(encoding="utf-8"))
    boss = h.member(APPROVER)
    got = h.propose_action(boss, remarks.dumps(doc))
    h.approve_action(boss, "open-month", got["version"], alone="the only policy owner of this organization")
    wf = json.dumps({"id": "sbir-batch", "title": "Open the month", "record": "SbirBatch", "trigger": {},
                     "start": {"to": "done", "makes": "open", "do": [{"id": "open", "title": "Open", "action": "own.open-month",
                                                                       "reads": ["Space", "DocumentFolder", "SbirBatch"], "writes": ["Space"],
                                                                       "params": {"started_by": "{{run.started_by}}", "started_by_kind": "{{run.started_by_kind}}"}}]},
                     "state": [{"id": "done", "label": "Done", "terminal": True}]})
    got = h.propose_workflow(boss, wf)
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
    if how == "own":
        own_in_force(h)
    st = open_month(h, how)
    assert st["state"] == "done", st
    got = made(h)
    assert got["folders"] == FOLDERS and got["batches"] == [BATCH]
    documents, templates = got[DOCUMENTS], got[TEMPLATES]
    assert documents["see"] == SIX and documents["people"] == [] and documents["change"] is None and not documents["templates"]
    assert documents["line"].startswith("A folder for each month") and templates["line"].startswith("The templates the SBIR work")
    # where they differ: the module leaves the researcher's and the reviewer's groups off the templates; one source space gives both the same
    assert templates["see"] == (FOUR if how == "module" else SIX) and templates["templates"]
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


@pytest.mark.parametrize("groups", [None, []], ids=["no space", "no limit"])
def test_without_the_space_named_sbir_and_its_limit_it_makes_nothing_and_says_what_to_make(firm, groups):
    h = firm
    if groups is not None:
        source(h, groups)
    own_in_force(h)
    st = open_month(h, "own")
    assert st["state"] == "failed" and "Make a space named SBIR first" in st["error"], st
    assert [made(h)["folders"], made(h)["batches"]] == [[], []] and not {DOCUMENTS, TEMPLATES} & {s["name"] for s in h.records.search("Space", limit=None)}


def test_a_space_it_finds_that_everybody_may_see_is_refused(firm):
    h = firm
    source(h)
    h.create_record(M(h, "priya"), "Space", {**h.space_defaults("Space"), "name": DOCUMENTS})
    own_in_force(h)
    st = open_month(h, "own")
    assert st["state"] == "failed" and "is open to everyone" in st["error"], st
    assert h.records.search("SbirBatch", limit=None) == []


def test_the_run_is_about_the_batch_the_own_action_made(firm):
    h = firm
    source(h)
    own_in_force(h)
    run = h.engine.start(M(h, "priya"), "sbir-batch")
    assert h.engine.run(run["id"])["record"].startswith("SbirBatch/")
