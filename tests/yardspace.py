"""A yard kept in basins, for tests of lists over records of any type: on the boatyard (tests/packs/neutral), a basin holds
lockers, chores, faults and notes, and a locker holds the same and claims, to any depth.

Una, the yard lead, reads all of it but what is in the vault, a basin private to Finn. Kit, at the online desk, reads the yard's
work (the scheme ``yardwork``) and nothing in the scheme ``berths``: no claim. A chore goes to do, doing, done; a fault goes
reported, mending, checking, closed, or is dropped; a note goes nowhere."""
import json

from conftest import snapshot_hub
from nova import pack as packmod
from nova import views as viewmod
from nova.web.server import App
from specs import without_plain
from test_core_is_neutral import NEUTRAL

HELD = {"name": "owned_by", "label": "Kept in"}


def _kind(tid, label, scheme="yardwork", fields=(), lifecycle=None, owner=("Basin", "Locker"), **more):
    doc = {"id": tid, "label": label, "scheme": scheme, "title": "{name}", "owner": list(owner),
           "field": [{"name": "name", "required": True}, HELD, *fields], **more}
    if lifecycle:
        states, moves, extra = lifecycle
        doc["field"].append({"name": extra.pop("field", "status"), "label": "Status", "type": "choice", "choices": states})
        doc["lifecycle"] = {"field": doc["field"][-1]["name"], "initial": states[0],
                            "transition": [{"from": [a], "to": b, "label": f"Make it {b}", **(x[0] if x else {})} for a, b, *x in moves], **extra}
    return doc


BASIN = {"id": "Basin", "label": "Basin", "key": "BSN", "scheme": "yardwork", "title": "{name}",
         "members": {"field": "people", "restricted": "private"},
         "field": [{"name": "name", "required": True}, {"name": "people", "type": "member", "list": True},
                   {"name": "private", "type": "boolean"}]}
LOCKER = _kind("Locker", "Locker", key="LKR")
CHORE = _kind("Chore", "Chore", key="CHR", due="due", fields=[{"name": "due", "type": "date"}, {"name": "rank", "rank": True, "show": False}],
              lifecycle=(["todo", "doing", "done"], [("todo", "doing"), ("doing", "done"), ("doing", "todo"), ("done", "doing")],
                         {"labels": {"todo": "To do", "doing": "Under way", "done": "Done"}}))
FAULT = _kind("Fault", "Fault", key="FLT", fields=[{"name": "seen", "type": "datetime"}, {"name": "cause"}],
              lifecycle=(["reported", "mending", "checking", "closed", "dropped"],
                         [("reported", "mending"), ("mending", "checking"), ("checking", "closed", {"asks": ["cause"]}), ("reported", "dropped")],
                         {"field": "stage", "labels": {"checking": "Being checked"}, "terminal": ["closed", "dropped"]}))
CLAIM = _kind("Claim", "Scrape claim", "berths", key="CLM", due="due", owner=["Locker"], fields=[{"name": "due", "type": "date"}],
              lifecycle=(["open", "settled"], [("open", "settled")], {"terminal": ["settled"]}))
NOTE = _kind("YardNote", "Yard note")
TYPES = (BASIN, LOCKER, CHORE, FAULT, CLAIM, NOTE)


def _build(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")
    h.add_member(una, {"id": "kit", "name": "Kit Boudreau", "kind": "person", "roles": ["online-desk"]})
    without_plain(h, "YardNote")   # a note goes nowhere
    for doc in TYPES:
        h.approve(finn, "type", doc["id"], h.propose("type", una, json.dumps(doc), "what the basins hold")["version"])
    ids = {}

    def make(t, name, at=None, who=una, **data):
        ids[name] = f"{t}/{h.create_record(who, t, {'name': name, **({'owned_by': ids[at]} if at else {}), **data})['id']}"
    make("Basin", "Harbour", people=["una", "kit"])
    make("Basin", "Dry dock", people=["una"])
    make("Basin", "Vault", people=["finn"], private=True, who=finn)
    make("Locker", "Shelf", "Harbour")
    make("Chore", "Sweep the slip", "Harbour", due="2026-12-10")
    make("Chore", "Paint the bollards", "Shelf", due="2026-12-11")
    make("Fault", "Bent cleat", "Shelf")
    make("Claim", "Settle the scrape", "Shelf", due="2026-12-10")
    make("YardNote", "Tide table", "Shelf")
    make("Chore", "Prop the hull", "Dry dock")
    make("Chore", "Count the silver", "Vault", who=finn)
    h.move_record(una, ids["Paint the bollards"], "doing")
    for st in ("mending", "checking"):
        h.move_record(una, ids["Bent cleat"], st)
    return ids


def basins(monkeypatch, tmp_path):
    """``(hub, {name: ref})``: the yard as ``_build`` leaves it."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path)
    return snapshot_hub("yard-in-basins", NEUTRAL, _build, result=True)


def make(hub, t, name, at, who="una", **data):
    """One more record, by its name, in ``at`` (a ref); its own ref."""
    return f"{t}/{hub.create_record(hub.member(who), t, {'name': name, 'owned_by': at, **data})['id']}"


def view_of(hub, *widgets, of=None):
    """A view of ``widgets`` as the hub accepts it, and what is wrong with it."""
    made, wrong = [], []
    for i, w in enumerate(widgets):
        one, bad = viewmod.widget({"kind": "table", "type": "Record", **w}, i)
        made.append(one)
        wrong += bad
    v = viewmod.View(id="t", title="T", widgets=made, of=of)
    return v, wrong + (hub.check_view(v) if not wrong else [])


def shown(hub, who, of=None, quick=None, **w):
    """One widget over records of any type as ``who`` is shown it; ``of``: in a view of that record."""
    v, wrong = view_of(hub, w, of=of.split("/")[0] if of else None)
    assert not wrong, wrong
    me = hub.member(who)
    return viewmod.compute(hub, me, v, viewmod.context(hub, me, v, of), quick)[0]


def names(d) -> list[str]:
    return [r["name"] for r in d["rows"]]


def html(hub, who, d, live=True) -> str:
    me = hub.member(who)
    app = App(hub, dev=False)
    app._local.me = me
    return app.view_widget({"me": me, "query": {}, "path": "/views/t"}, me, d, live=live)
