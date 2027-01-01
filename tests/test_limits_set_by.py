"""Who sets and lifts a limit on a record, and how (#682): a person, themselves, signed in on a page of Nova's. The first half walks every other way
in, one by one: each really gets as far as the call, and nothing changes. The second writes limits into what a record says, by every way a
record is written: none becomes one, and none is taken off. The last keeps the list of what writes a limit and asks nobody. All of it is invented."""
import ast
import contextvars
import importlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import test_mcp
from conftest import M, snapshot_onto
from dmstree import in_force, link, ref
from nova import acting, actions, hooks, importer, limits, mcp
from nova.hub import Denied, Invalid
from nova.limits import CHANGE, SEE
from nova.web import portal_api
from nova.web.server import App
from test_limits import AUTHORS, NOVA, _build, may_limit
from test_seed import _load_into, _run, seeded  # noqa: F401 - seeded is a fixture
from test_web import token

CHIT = {"id": "Chit", "label": "Chit", "plural": "Chits", "key": "CHT", "scheme": "documents", "title": "{name}",
        "strict": False, "field": [{"name": "name", "required": True}, {"name": "note"}]}   # it takes whatever else is written into it
STUB = {**CHIT, "id": "Stub", "label": "Stub", "plural": "Stubs", "key": "STB"}
CARD = {**CHIT, "id": "Card", "label": "Card", "plural": "Cards", "key": "CRD", "strict": True}   # and this one only its own fields, as most do
QUOTA = {**CHIT, "id": "Quota", "label": "Quota", "plural": "Quotas", "key": "QUO",   # and this one has fields of its own by these names
         "field": [*CHIT["field"], {"name": "limit", "type": "number"}, {"name": "limits"}]}
SAID = {"limits": {"see": {"people": ["jo"], "groups": [], "by": "jo", "at": "2026-01-05T08:00:00Z", "why": ""}}, "limit": "Chit/other", "limit_above": ["Chit/other"]}


def _with_chits(h) -> dict:
    at = _build(h)
    in_force(h, CHIT, STUB, CARD, QUOTA)
    may_limit(h, "Chit", AUTHORS)
    with acting.at_a_page(M(h, "sam")):
        h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam", "rana"])
        h.set_limit(M(h, "sam"), at["level 1"], CHANGE, people=["sam"])
    return at


@pytest.fixture
def yard(hub):
    """The yard of ``test_limits``, with a limit of either kind on the first folder, and chits, cards and quotas."""
    return hub, snapshot_onto(hub, "limits-set-by:yard", _with_chits, modules=["dms"])


def kept(h) -> tuple:
    """What there is of limits: beside each record (its mark, those above, its own), and on the track."""
    return ({r["_id"]: [r.get(k) for k in limits.COLUMNS[1:]] for r in h.db.records.find({}, fields=limits.COLUMNS) if set(limits.COLUMNS[1:]) & r.keys()},
            h.db.events.count({"action": {"$in": list(limits.EVENTS)}}))


CALLS = {   # who may, does each of them, one after the other
    "changes who is on one": lambda h, me, at: h.set_limit(me, at["level 1"], SEE, people=["sam", "rana", "jo"]),
    "lifts one": lambda h, me, at: h.lift_limit(me, at["level 1"], SEE),
    "lifts one on changing": lambda h, me, at: h.lift_limit(me, at["level 1"], CHANGE),
    "limits who sees it": lambda h, me, at: h.set_limit(me, at["top"], SEE, people=["sam"]),
    "limits who changes it": lambda h, me, at: h.set_limit(me, at["top"], CHANGE, people=["sam"])}


class Doing:
    """The calls, made from wherever this is called, with what each was answered."""
    def __init__(self, h, at):
        self.h, self.at, self.said = h, at, {}

    def __call__(self, me) -> str:
        for name, call in CALLS.items():
            try:
                call(self.h, me, self.at)
                self.said[name] = "done"
            except Denied as e:
                self.said[name] = str(e)
        return "answered"


def page(h, who="sam") -> dict:
    """What a browser sends with a form that ``who`` filled in on a page of Nova's."""
    return {"cookie": f"nova_session={h.start_session(M(h, who))}", "sec-fetch-site": "same-origin", "content-type": "application/json"}


def bearer(tok: str) -> dict:
    return {"authorization": f"Bearer {tok}", "content-type": "application/json"}


def sent(do, head: dict, path="/try", method="POST", body=b"{}", **app) -> None:
    """A request to a route whose own code makes the calls, as whoever Nova says it is from."""
    a = App(do.h, dev=False, **app)
    for m in ("GET", "POST"):
        a.route(m, "/try", lambda req: do(req["me"]))
        a.route(m, "/api/try", lambda req: {"ok": do(req["me"])})
    code, _, said = a.handle(method, path, head, body)
    assert code == 200, (code, said[:400])


# ------------------------------------------------------------------------------------------------ the one way in
@pytest.mark.parametrize("path", ["/try", "/api/try"])   # a form, and what a page's own script sends
def test_a_person_signed_in_on_a_page_sets_changes_and_lifts_one(yard, path):
    h, at = yard
    do = Doing(h, at)
    sent(do, page(h), path)
    assert do.said == dict.fromkeys(CALLS, "done")
    assert [set((h.db.records.get(at[n]).get("limits") or {})) for n in ("level 1", "top")] == [set(), {SEE, CHANGE}]
    assert not acting.is_at_a_page(M(h, "sam"))   # and once it is answered, nobody is there


# ------------------------------------------------------------------------------------------------ every other way in
def by_chat(do, mp):
    """A model acts for them, even while they sit at a page; and it is no way round to name them by their own row."""
    sam = M(do.h, "sam")
    with acting.at_a_page(sam), acting.acting_for(do.h, sam, "a-chat") as as_held:
        do(as_held)
        first = dict(do.said)
        do({k: v for k, v in sam.items() if k != "via_model"})
        assert "done" not in first.values()


def asked(do, path: str, head: dict) -> None:
    """A request that Nova answers without a page: one of its own, also where it is made while they are at a page."""
    with acting.at_a_page(M(do.h, "sam")):
        code, _, said = App(do.h, dev=False).handle("POST", path, head, b'{"jsonrpc":"2.0","id":1,"method":"ping"}')
    assert code == 200, said


def by_a_tool(do, mp):
    """MCP with a token of the person's own: no model is said to act for them."""
    mp.setattr(mcp, "handle", lambda hub, sid, member, msg, **_: (do(member) and {}, [], None))
    asked(do, "/mcp/organization", bearer(test_mcp.token(do.h, "sam")))


def by_the_portal(do, mp):
    mp.setattr(portal_api, "handle", lambda app, method, path, headers, body: (200, {}, do(M(do.h, "sam")).encode()))
    asked(do, "/api/portal/anything", page(do.h))


def by_a_module_s_own_address(do, mp):
    mp.setattr(hooks, "own_route", lambda pack, path: {"handle": lambda app, *a: (200, {}, do(M(do.h, "sam")).encode())})
    asked(do, "/x/anything", page(do.h))


def chit(h, head: dict, **data) -> dict:
    code, _, said = App(h, dev=False).handle("POST", "/api/records/Chit", head, json.dumps({"name": "Zephyr", **data}).encode())
    assert code == 200, said
    return json.loads(said)


def workflow(h, step: dict, **more) -> None:
    """What happens by itself once there is a new chit."""
    doc = {"id": "chit-in", "title": "A chit came in", "record": "Chit", "trigger": {"event": "record.created:Chit"},
           "start": {"to": "done", "do": [{"id": "go", "title": "Go", "on_fail": "failed", **step}]},
           "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}], **more}
    out = h.propose_workflow(M(h, "rana"), json.dumps(doc))
    h.approve_workflow(M(h, "amara"), "chit-in", out["version"])


def by_an_automation(do, mp):
    """A module's action, in a workflow that starts with what they do on a page."""
    mp.setitem(do.h.pack.actions, "yard.limit", lambda engine, run, step, params, actor: do(M(do.h, "sam")) and {})
    workflow(do.h, {"action": "yard.limit"})
    chit(do.h, page(do.h))


def own_action(h, code="def run(input):\n    return {}\n", **over) -> None:
    doc = {"id": "tidy", "title": "Tidy a chit", "record": "Chit", "params": [], "reads": ["name"], "writes": {"set": ["note"], "create": ["Card"]}, "code": code}
    out = h.propose_action(M(h, "amara"), json.dumps({**doc, **over}))
    h.approve_action(M(h, "rana"), "tidy", out["version"])


def by_an_own_action(do, mp):
    own_action(do.h)
    mp.setattr(actions.OwnEngine, "run", staticmethod(lambda block, inputs, meta: do(M(do.h, "sam")) and {"output": {}}))
    workflow(do.h, {"action": "own.tidy"})
    chit(do.h, page(do.h))


def by_a_job(do, mp):
    """Work that goes on in a thread of its own after they left the page, begun with all that was true there."""
    with acting.at_a_page(M(do.h, "sam")):
        t = threading.Thread(target=contextvars.copy_context().run, args=(do, M(do.h, "sam")))
        t.start()
        t.join()


def as_another(who):
    """Not a person, or none that is here, though something says they are at a page."""
    def way(do, mp):
        me = who if isinstance(who, dict) else M(do.h, who)
        do.h.authz.write([(f"group:{g}", "member", f"member:{me['id']}") for g in (AUTHORS, "document-controller")])
        with acting.at_a_page(me):
            do(me)
    return way


def named_by_another(do, mp):
    """Jo is at the page, and Sam is named."""
    with acting.at_a_page(M(do.h, "jo")):
        do(M(do.h, "sam"))


PROVIDER = SimpleNamespace(authenticate=lambda hub, tok: M(hub, "sam"))
WAYS = {
    "nobody's request": lambda do, mp: do(M(do.h, "sam")),
    "somebody who names them": named_by_another,
    "an agent": as_another("scribe-agent"),
    "a service": as_another("meter-feed"),
    "Nova itself": as_another(NOVA),
    "a chat that acts for them": by_chat,
    "their token, by the API": lambda do, mp: sent(do, bearer(token(do.h, "sam")), "/api/try"),
    "their token, at a page's address": lambda do, mp: sent(do, bearer(token(do.h, "sam"))),
    "their token, beside their sign-in": lambda do, mp: sent(do, {**page(do.h), **bearer(token(do.h, "sam"))}),
    "a token of whoever signs people in": lambda do, mp: sent(do, bearer("a.b.c"), "/api/try", oidc=PROVIDER),
    "a page that is only opened": lambda do, mp: sent(do, page(do.h), method="GET"),
    "a tool": by_a_tool,
    "the portal": by_the_portal,
    "an address a module answers itself": by_a_module_s_own_address,
    "an automation": by_an_automation,
    "an own action": by_an_own_action,
    "a job": by_a_job,
}


@pytest.mark.parametrize("way", WAYS)
def test_nobody_else_sets_or_lifts_one_by_any_other_way_in(yard, monkeypatch, way):
    h, at = yard
    before, do = kept(h), Doing(h, at)
    WAYS[way](do, monkeypatch)
    assert do.said.keys() == CALLS.keys(), "it never got as far as the calls"
    assert "done" not in do.said.values() and kept(h) == before, do.said
    if way not in ("an agent", "a service", "Nova itself", "a chat that acts for them"):   # (who are told that they are no person)
        assert set(do.said.values()) == {limits.AT_A_PAGE}
    denied = h.db.events.find_one({"action": "access.denied", "data.relation": "limiter"})
    assert denied or way in ("an agent", "a service", "Nova itself"), "a refusal is on the track"   # (theirs may be that they don't open it)


def test_who_is_at_a_page_is_one_person_by_themselves(hub):
    sam, jo, agent = M(hub, "sam"), M(hub, "jo"), M(hub, "scribe-agent")
    assert not acting.is_at_a_page(sam)
    with acting.at_a_page(sam):
        assert acting.is_at_a_page(sam) and not acting.is_at_a_page(jo)
        with acting.acting_for(hub, sam, "a-chat") as as_held:
            assert not acting.is_at_a_page(as_held) and not acting.is_at_a_page({"id": "sam", "kind": "person"})
        with acting.at_a_page(None):
            assert not acting.is_at_a_page(sam)
        assert acting.is_at_a_page(sam)
    with acting.at_a_page(agent):
        assert not acting.is_at_a_page(agent)


def test_only_the_owner_at_a_page_puts_somebody_on_a_limit_that_nobody_can_open(yard):
    h, at = yard
    with acting.at_a_page(M(h, "sam")):
        h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"])
    owner = M(h, "rana")
    h.set_status(owner, "sam", "disabled", stop="all")
    before = kept(h)
    with pytest.raises(Denied) as e:
        h.open_limit(owner, at["top"], SEE, "jo", "Sam left")
    assert str(e.value) == limits.AT_A_PAGE and kept(h) == before
    with acting.at_a_page(owner):
        assert set(h.open_limit(owner, at["top"], SEE, "jo", "Sam left").people) == {"sam", "jo"}


# ------------------------------------------------------------------------------------------------ what is written into a record
def stored(h, r: str) -> dict:
    return h.records.read(*r.split("/", 1))


def new_chit(h, **data) -> str:
    return ref(h.create_record(M(h, "sam"), "Chit", {"name": "Zephyr", **data}))


def by_tool(h, tool: str, **args) -> None:
    """A tool refuses what it doesn't say it takes, in words, and does it without that."""
    for more in (SAID, {}):
        out = mcp.call_tool(h, "organization", M(h, "sam"), tool, {**args, **more})
        assert bool(out.get("isError")) == bool(more) and (not more or "limit" in json.dumps(out)), out


def an_import(h, text: str, **more) -> dict:
    return importer.run(h, M(h, "sam"), json.dumps({"type": "Chit", "format": "ndjson", "columns": {"name": "name"}, **more}), text.encode())


MADE = {   # way -> what makes a chit with limits written into it
    "a call": lambda h: new_chit(h, **SAID, meta=SAID),
    "the API": lambda h: chit(h, bearer(token(h, "sam")), **SAID, meta=SAID),
    "a page's script": lambda h: chit(h, page(h), **SAID),
    "a tool": lambda h: by_tool(h, "create_chit", name="Zephyr"),
    "an import": lambda h: an_import(h, json.dumps({"name": "Zephyr", **SAID})),
    "Nova": lambda h: h.create_record(NOVA, "Chit", {"name": "Zephyr", **SAID}),
}


@pytest.mark.parametrize("way", MADE)
def test_a_new_record_brings_no_limit(yard, way):
    h, _ = yard
    before, had = kept(h), h.count_records(M(h, "sam"), "Chit")
    MADE[way](h)
    assert kept(h) == before and h.limit_marks_problems() == []
    assert h.count_records(M(h, "sam"), "Chit") == h.count_records(M(h, "jo"), "Chit") == had + 1
    for r in h.records.search("Chit", limit=None):
        assert not limits.OWN_KEYS & {*r, *r["meta"]}, way


def version(h, r: str) -> str:
    return stored(h, r)["meta"]["versionId"]


def patch(h, head: dict, r: str, data: dict) -> None:
    code, _, said = App(h, dev=False).handle("PATCH", f"/api/records/{r}", head, json.dumps({**data, "_version": version(h, r)}).encode())
    assert code == 200, said


def older_version(h, r: str) -> None:
    """An older version that holds them, however they came there, is the record again."""
    h.update_record(M(h, "sam"), r, {"note": "Second"})
    h.db.record_versions.update({"_id": f"{r}@1"}, {"$set": {f"data.{k}": v for k, v in SAID.items()}})
    from nova.live import live_of
    live_of(h).restore(M(h, "sam"), r, 1)


def deleted_and_back(h, r: str) -> None:
    with acting.at_a_page(M(h, "sam")):   # (who restores it has to be on them)
        for kind in (SEE, CHANGE):
            h.set_limit(M(h, "sam"), r, kind, people=["sam", "rana"])
    h.delete_record(M(h, "sam"), r, "Not needed")
    h.restore_record(M(h, "rana"), r)
    assert set(h.db.records.get(r)["limits"]) == {SEE, CHANGE} and h.kept_from(M(h, "jo"), r)
    with acting.at_a_page(M(h, "sam")):
        for kind in (SEE, CHANGE):
            h.set_limit(M(h, "sam"), r, kind, people=["sam"])


CHANGED = {
    "a call": lambda h, r: h.update_record(M(h, "sam"), r, {"note": "So", **SAID, "meta": SAID}),
    "taking them off": lambda h, r: h.update_record(M(h, "sam"), r, {"note": "So", **dict.fromkeys(SAID)}),
    "the API": lambda h, r: patch(h, bearer(token(h, "sam")), r, {"note": "So", **SAID, "meta": SAID}),
    "a page's script": lambda h, r: patch(h, page(h), r, {"note": "So", **dict.fromkeys(SAID)}),
    "a tool": lambda h, r: by_tool(h, "update_chit", id=r.split("/")[1], version=version(h, r), note="So"),
    "an import": lambda h, r: an_import(h, json.dumps({"name": "Zephyr", "id": r.split("/")[1], "note": "So", **SAID}), match="id", on_match="update",
                                        columns={"name": "name", "id": "id", "note": "note"}),
    "an older version": older_version,
    "deleting and restoring": deleted_and_back,
    "Nova": lambda h, r: h.update_record(NOVA, r, {"note": "So", **SAID}),
}


@pytest.mark.parametrize("way", CHANGED)
def test_a_change_of_a_record_neither_brings_a_limit_nor_takes_one_off(yard, way):
    h, _ = yard
    limited, free = new_chit(h), new_chit(h)
    with acting.at_a_page(M(h, "sam")):
        h.set_limit(M(h, "sam"), limited, SEE, people=["sam"])
        h.set_limit(M(h, "sam"), limited, CHANGE, people=["sam"])
    who = lambda: {r: (mark, over, {k: v["people"] for k, v in (on or {}).items()}) for r, (mark, over, on) in kept(h)[0].items()}   # noqa: E731
    before = who()
    assert before[limited] == (limited, None, {SEE: ["sam"], CHANGE: ["sam"]}) and free not in before
    for r in (limited,) if way == "deleting and restoring" else (limited, free):
        CHANGED[way](h, r)
        assert stored(h, r).get("note") == (None if way in ("an older version", "deleting and restoring") else "So")
        assert who() == before and not limits.OWN_KEYS & {*stored(h, r), *stored(h, r)["meta"]}, (way, r)
    assert h.kept_from(M(h, "jo"), limited) and not h.kept_from(M(h, "jo"), free) and h.limit_marks_problems() == []


def test_what_workflows_and_own_actions_write_brings_none(yard):
    """A workflow that would change one isn't taken, and what it makes goes without them; a card, which takes only its own fields, is not made at
    all, and neither is what the own action set with it."""
    h, _ = yard
    before = kept(h)
    with pytest.raises(Invalid) as e:
        workflow(h, {"action": "record.update", "params": {"set": {"note": "So", "limits": SAID["limits"]}}})
    assert any("limits" in p for p in e.value.problems), e.value.problems
    workflow(h, {"action": "record.create", "params": {"type": "Stub", "data": {"name": "Made", "limits": SAID["limits"]}}})
    new_chit(h)
    [stub] = h.records.search("Stub", limit=None)
    assert stub["name"] == "Made" and not limits.OWN_KEYS & stub.keys() and kept(h) == before
    own_action(h, f"def run(input):\n    return {{'set': {{'note': 'Own'}}, 'create': [{{'type': 'Card', 'data': {{'name': 'Made', 'limits': {SAID['limits']!r}}}}}]}}\n")
    workflow(h, {"action": "own.tidy"})
    r = new_chit(h)
    run = h.db.runs.find_one({"record": r, "workflow_id": "chit-in"})
    assert run["steps"]["go"]["state"] == "failed" and "limits is not a field" in run["steps"]["go"]["error"], run["steps"]["go"]
    assert "note" not in stored(h, r) and h.count_records(M(h, "sam"), "Card") == 0 and kept(h) == before


def test_a_record_that_becomes_another_kind_or_is_kept_elsewhere_has_the_limits_it_had(yard):
    h, at = yard
    limited, other = new_chit(h), new_chit(h)
    with acting.at_a_page(M(h, "sam")):
        h.set_limit(M(h, "sam"), limited, SEE, people=["sam"])
    for r, has in ((limited, {SEE: ["sam"]}), (other, {})):
        h.convert_record(NOVA, r, "Stub", {"name": "Zephyr", **SAID})
        new = f"Stub/{r.partition('/')[2]}"
        row = h.db.records.get(new)
        assert {k: v["people"] for k, v in (row.get("limits") or {}).items()} == has and row.get("limit") == (new if has else None), r
        assert not limits.OWN_KEYS & row["data"].keys()
    deep = at["deep"]   # it is under the limit on the folder it is moved out of, and has none of its own
    assert h.db.records.get(deep)["limit"] == at["level 1"]
    with pytest.raises(Invalid, match="has problems"):
        h.update_record(M(h, "sam"), deep, {"owned_by": link(at["space"]), **SAID})
    h.update_record(M(h, "sam"), deep, {"owned_by": link(at["space"])})
    row = h.db.records.get(deep)
    assert not limits.OWN_KEYS & {*row, *row["data"]} and h.limit_marks_problems() == []


def test_a_type_that_takes_only_its_own_fields_says_so_and_one_with_such_a_field_keeps_it(yard):
    h, _ = yard
    sam, before = M(h, "sam"), kept(h)
    card = ref(h.create_record(sam, "Card", {"name": "Zephyr", "meta": SAID}))
    for call in (lambda: h.create_record(sam, "Card", {"name": "Zephyr", **SAID}), lambda: h.update_record(sam, card, {"limit": "Chit/other"})):
        with pytest.raises(Invalid) as e:
            call()
        assert "limit" in e.value.problems[0] and "of this record type" in e.value.problems[0], e.value.problems
    quota = ref(h.create_record(sam, "Quota", {"name": "Diesel", "limit": 40, "limits": "Per week", "limit_above": ["Chit/other"]}))
    h.update_record(sam, quota, {"limit": 50})
    assert {k: stored(h, quota).get(k) for k in SAID} == {"limit": 50, "limits": "Per week", "limit_above": None}
    assert kept(h) == before and not h.kept_from(M(h, "jo"), quota) and h.limit_marks_problems() == []


def test_an_organization_that_is_saved_and_loaded_again_has_the_limits_it_had(seeded, monkeypatch, tmp_path, capsys):  # noqa: F811
    from nova.hub import Hub
    h, r = Hub(seeded["state"]), seeded["ref"]
    jo = M(h, "jo")
    may_limit(h, "Customer", *jo["roles"])
    with acting.at_a_page(jo):
        h.set_limit(jo, r, SEE, people=["jo"], why="Hers alone")
        h.set_limit(jo, r, CHANGE, people=["jo"])
    h.track.anchor()
    before = kept(h)
    assert set(before[0]) == {r}
    _run("--state", str(seeded["state"]), "seed", "save", str(tmp_path / "limited"))
    state = _load_into(seeded, monkeypatch, tmp_path, seeded["target"](), seed=tmp_path / "limited")
    again = Hub(state)
    assert kept(again) == before and again.limit_marks_problems() == []
    assert again.kept_from(M(again, "rana"), r) and not again.kept_from(M(again, "jo"), r)


# ------------------------------------------------------------------------------------------------ what writes one and asks nobody
# who calls ``Hub.write_limit`` or ``Hub.take_limit_off``, which ask nobody, and why it may. Everything else sets a limit by ``Hub.set_limit``.
# What a module's own code does is said beside the module's tests: ``MAY_WRITE`` in builders/<module>_limits.py
MAY_WRITE = {
    ("nova/limits.py", "LimitsMixin.set_limit"): "it has asked",
    ("nova/limits.py", "LimitsMixin.lift_limit"): "it has asked",
    ("nova/view_records.py", "ViewRecordsMixin._limit_as_shipped"): "whom a module's view is for is in the module's file, until a person sets another limit here",
    ("nova/view_records.py", "ViewRecordsMixin._rename_views"): "an upgrade's: a view under another id keeps the limit it had",
    ("nova/view_records.py", "ViewRecordsMixin._view_goes_by_limit"): "an upgrade's: the groups that a view's record named are its limit",
    ("nova/view_records.py", "ViewRecordsMixin.keep_to_one"): "a view that a chat may not put into a space is kept outside it for the person it was saved for alone: "
                                                               "it opens to nobody else, and only what they made themselves is limited so",
    ("nova/hub.py", "Hub.create_record"): "a space that a person at a page makes private: asked before it is made (_limit_as_made)",
    ("nova/limits.py", "LimitsMixin.limit_as"): "what a customer sends about a limited record starts with the same limit, before anybody here has read it",
    ("nova/limits.py", "LimitsMixin.limit_as_said"): "the record's type says that its own fields name who may see it, so whoever may write these says it, a workflow and an agent "
                                                     "as well: the limit is what they come to, and nobody sets another one there (OWN_FIELDS)",
    ("nova/engine.py", "Engine._take_limits"): "a space an action makes takes the limits people set on the one it is made in or one its approved "
                                                "definition names, so it opens to nobody who cannot open that one",
    ("nova/seed_owner.py", "_hand_limits"): "a seed is loaded, before anybody can sign in: its new owner takes the place of people who are switched off",
}
# what writes ``limits`` beside a record itself. Anything else goes through ``write_limit`` or ``lift_limit``
KEEPS = {
    ("nova/limits.py", "LimitsMixin.write_limit"): "the one place that sets one",
    ("nova/limits.py", "LimitsMixin.take_limit_off"): "the one place that takes one off: lift_limit has asked, and limit_as_said goes by the record's own fields",
    ("nova/limits.py", "LimitsMixin._limit_all_as_said"): "the type says from now on that its records' own fields name who may see each: what they come to",
    ("nova/limits.py", "LimitsMixin._limits_of_their_own"): "the type says it no more: the same people and groups stay on each, and the reason is said",
    ("nova/limits.py", "LimitsMixin.open_limit"): "the organization's owner puts one person on a limit that nobody can open any more: it has asked",
    ("nova/limits.py", "LimitsMixin._limits_carried"): "a record that became another one keeps those it had",
}
WRITES = {"set", "set_each", "update", "insert", "insert_many", "replace"}


def _calls():
    """Each call in Nova's own code, the modules' and the overlays': (file, the function it is in, the call)."""
    top = Path(__file__).resolve().parents[1]

    def walk(node, path, name):
        for c in ast.iter_child_nodes(node):
            inside = f"{name}.{c.name}".strip(".") if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else name
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute):
                yield path, inside, c
            yield from walk(c, path, inside)
    for d in ("nova", "modules", "overlays"):
        for f in sorted((top / d).rglob("*.py")):
            yield from walk(ast.parse(f.read_text()), str(f.relative_to(top)), "")


def _said_by_the_modules() -> dict:
    """``MAY_WRITE`` of each module that has one, which speaks of that module's code alone."""
    out = {}
    for f in sorted((Path(__file__).parent / "builders").glob("*_limits.py")):
        said = importlib.import_module(f"builders.{f.stem}").MAY_WRITE
        assert said and all(path.startswith(f"modules/{f.stem.removesuffix('_limits')}/") and why for (path, _), why in said.items()), f.name
        out |= said
    return out


def _says_limits(call) -> bool:
    """Whether ``limits``, or something in it, is named in what is written."""
    said = [n.value for a in (*call.args, *(k.value for k in call.keywords)) for n in ast.walk(a) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    return any(s == "limits" or s.startswith("limits.") for s in said)


def test_a_new_caller_of_what_asks_nobody_is_noticed():
    calls = list(_calls())
    writes = {(path, name) for path, name, c in calls if c.func.attr in ("write_limit", "take_limit_off")}
    assert writes == {*MAY_WRITE, *_said_by_the_modules()}, "a limit is set by Hub.set_limit; what Nova writes by itself is listed here, with why nobody is asked"
    keeps = {(path, name) for path, name, c in calls if c.func.attr in WRITES and getattr(c.func.value, "attr", "") == "records" and _says_limits(c)}
    assert keeps == set(KEEPS), "a limit is written by nova/limits.py alone"
