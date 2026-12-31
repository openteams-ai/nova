"""What a person opens on a page, read in their chat (#790): ``read_page`` answers as the page does, in parts, and tells a model nothing the
page would not tell it. The last test holds the list of pages still without a reading, which only goes down."""
import json

import pytest

import mcp_yard as y
from mcp_yard import call, ok, refused
from nova import mcp, mcp_reading, pack as packmod
from nova.hub import Invalid
from nova.web.server import App

SECRET = "Gannet mooring dispute"
EVERYONE = ["yard-lead", "shipwright", "dock-office"]


def _spaces(pack):
    pack["access"]["schemes"]["spaces"] = {a: EVERYONE for a in ("view", "create", "edit", "delete", "move")}


# a hearing is work about a record only the harbour master reads, with a name that says what it is
HEARING = {"id": "hearing", "title": "Hearing", "record": "Dispute", "summary": "Hear it.", "start": {"to": "open"},
           "state": [{"id": "open", "label": "Open", "tone": "active",
                      "work": [{"id": "look", "title": "Look into it", "kind": "task", "fields": [{"name": "found", "type": "string"}]}]},
                     {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
           "edge": [{"id": "heard", "from": "open", "to": "done"}]}
PACK = y.overlay("reading", workflows=[HEARING], change=_spaces)


def _build(hub):
    una, olive = hub.member("una"), hub.member("olive")

    def make(t, who=una, **v):
        return f"{t}/{hub.create_record(who, t, v)['id']}"
    dispute = make("Dispute", olive, what=SECRET)
    errand = make("Errand", olive, what="Fetch the winch", about={"reference": dispute})
    hub.update_record(olive, errand, {"what": "Fetch the big winch", "about": {"reference": dispute}, "doer": "bo"},
                      expected_version="1", comment="The small one is broken")
    run = hub.engine.start(olive, "fetch", record=errand, inputs={})["id"]
    clock = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
    hearing = hub.engine.start(olive, "hearing", record=dispute, inputs={})["id"]
    space = f"Space/{hub.create_record(clock, 'Space', {**hub.space_defaults('Space'), 'name': 'Slipway'})['id']}"
    return {"dispute": dispute, "errand": errand, "run": run, "space": space, "hearing": hearing}


@pytest.fixture
def yard(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return y.yard("mcp_reading", PACK, _build)


def read(hub, mid, what, *, model=True, **args):
    return call(hub, mid, "read_page", {"what": what, **args}, sid=mcp.CORE, model=model)


def rows(hub, mid, what, **kw):
    return ok(read(hub, mid, what, **kw))["rows"]


def said(out):
    return json.dumps(out, default=str, ensure_ascii=False)


# ------------------------------------------------------------------------------------------ a record
def test_a_records_versions_and_what_changed_between_two(yard):
    hub, ids = yard
    now = {r["field"]: r["value"] for r in rows(hub, "olive", "version", of="Fetch the big winch", model=False)}
    assert now["What"] == "Fetch the big winch" and SECRET in now["About"]
    first = ok(read(hub, "olive", "version", of=ids["errand"], version=1, model=False))
    assert first["versions"] == [1, 2] and {"field": "What", "value": "Fetch the winch"} in first["rows"]
    changed = ok(read(hub, "olive", "changes", of=ids["errand"]))
    assert (changed["from_version"], changed["to_version"]) == (1, 2)
    assert {"field": "What", "was": "Fetch the winch", "now": "Fetch the big winch"} in changed["rows"]
    assert "no such version" in refused(read(hub, "olive", "version", of=ids["errand"], version=9), "not_found", "not-found")


def test_a_model_is_told_nothing_of_a_record_its_person_reads_and_it_may_not(yard):
    hub, ids = yard
    assert SECRET in said(rows(hub, "olive", "links", of=ids["errand"], model=False))
    for what in ("version", "changes", "history", "links", "work"):
        assert SECRET not in said(ok(read(hub, "olive", what, of=ids["errand"]))), what
    assert ids["dispute"] not in said(rows(hub, "olive", "links", of=ids["errand"]))
    closed = refused(read(hub, "olive", "history", of=ids["dispute"]), "not_found", "not-found")
    assert f"there is no {ids['dispute']}" in closed and SECRET not in closed


def test_nor_of_the_work_about_it(yard):
    hub, ids = yard
    for what in ("waiting", "work"):
        theirs = said(ok(read(hub, "olive", what, model=False)))
        assert SECRET in theirs or ids["hearing"] in theirs, what
        chats = said(ok(read(hub, "olive", what)))
        assert SECRET not in chats and ids["hearing"] not in chats and "Look into it" not in chats, what
    assert "not yours to open" in refused(read(hub, "olive", "work", of=ids["hearing"]), "not_found", "not-found")


def test_history_is_newest_first_with_who_and_the_note(yard):
    hub, ids = yard
    got = rows(hub, "olive", "history", of=ids["errand"])
    assert got[-1]["by"] == got[0]["by"] == "Olive Ash" and got[0]["at"] >= got[-1]["at"]
    assert any(r.get("note") == "The small one is broken" for r in got)


def test_links_go_both_ways(yard):
    hub, ids = yard
    assert [r["ref"] for r in rows(hub, "olive", "links", of=ids["errand"], model=False)] == [ids["dispute"]]
    assert [r["ref"] for r in rows(hub, "olive", "links", of=ids["dispute"], model=False)] == [ids["errand"]]


# ------------------------------------------------------------------------------------------ work
def test_the_work_of_a_record_says_where_each_step_stands_and_why_one_failed(yard):
    hub, ids = yard
    piece, step, *_ = rows(hub, "bo", "work", of=ids["run"])
    assert [r["work"] for r in rows(hub, "bo", "work", of=ids["errand"]) if r["work"] == ids["run"]]
    assert (piece["work"], piece["status"], step["step"]) == (ids["run"], "running", "Plan it")
    hub.db.runs.set(ids["run"], {"steps.plan.state": "failed", "steps.plan.error": "the tide was out"})
    assert rows(hub, "bo", "work", of=ids["run"])[1]["error"] == "the tide was out"
    assert [r["work"] for r in rows(hub, "bo", "work")] == [ids["run"]]


def test_what_waits_and_for_whom(yard):
    hub, ids = yard
    got = rows(hub, "bo", "waiting", of=ids["errand"])
    assert [r["record"] for r in got] == [ids["errand"]] and got[0]["title"]


def test_notices_are_told_without_their_words(yard):
    hub, ids = yard
    hub.engine._notice(hub.engine.run(ids["run"]), None, "Mind the slip", assignee="bo")
    got = ok(read(hub, "bo", "notices"))
    assert [r["record"] for r in got["rows"]] == [ids["errand"]] and "Mind the slip" not in said(got)


# ------------------------------------------------------------------------------------------ a space, its views, the organization
def test_a_space_says_its_specifications_and_views_and_a_view_gives_its_rows(yard):
    hub, ids = yard
    got = rows(hub, "una", "space", of="Slipway")
    assert any("specification" in r for r in got)
    views = [r for r in got if "view" in r]
    assert views
    out = ok(read(hub, "una", "view", of=views[0]["view"]))
    assert out["view"] == views[0]["view"] and out["rows"]
    assert "there is no view" in refused(read(hub, "una", "view", of="no-such-view"), "not_found", "not-found")


def test_the_settings_a_page_shows(yard):
    hub, _ = yard
    assert "organization" in [r["of"] for r in rows(hub, "una", "settings")]
    got = {r["setting"]: r["value"] for r in rows(hub, "una", "settings", of="organization")}
    assert got["Name"] == hub.organization["name"]


def test_a_secret_among_the_settings_is_not_told(yard):
    hub, _ = yard
    fields = [{"name": "berths", "label": "Berths", "kind": "number"}, {"name": "gate_code", "label": "Gate code", "kind": "text", "secret": True},
              {"name": "dock_token", "label": "Dock token", "kind": "text"}]
    hub.pack.settings = packmod.settings_schema([{"key": "dock", "label": "Dock work", "fields": fields}], "the organization")
    hub.db.set_setting("organization", {**(hub.db.get_setting("organization", {}) or {}), "dock": {"berths": 4, "gate_code": "8812", "dock_token": "t-1"}})
    assert rows(hub, "una", "settings", of="dock") == [{"setting": "Berths", "value": "4"}]


def test_the_access_report_is_a_policy_owners(yard):
    hub, ids = yard
    people = [hub.member(m) for m in ("una", "olive", "bo", "finn", "mel")]
    other = next(m["id"] for m in people if not hub.is_policy_owner(m))
    assert "may not report who accessed a file" in refused(read(hub, other, "access", of=ids["errand"]), "denied")
    owner = next(m["id"] for m in people if hub.is_policy_owner(m))
    got = rows(hub, owner, "access", of=ids["errand"], model=False)
    assert got and {r["record"] for r in got} == {ids["errand"]}


def test_a_lesson_is_read_and_not_finished(yard):
    hub, _ = yard
    first = rows(hub, "bo", "lessons")[0]["of"]
    assert rows(hub, "bo", "lessons", of=first)[0]["say"]
    assert not hub.db.get_setting("lessons_finished:bo", None)


def test_the_tool_is_a_persons(yard):
    hub, _ = yard
    assert "read_page" in {t["name"] for t in mcp.tools(hub, mcp.CORE, hub.member("bo"))}
    assert "read_page" not in {t["name"] for t in mcp.tools(hub, mcp.CORE, hub.member("yard-agent"))}
    assert "of: is required" in refused(read(hub, "bo", "history"), "invalid")


def test_work_of_a_group_for_people_only_is_not_the_chats(yard):
    hub, ids = yard
    [item] = [i["id"] for i in hub.db.items.find({"run_id": ids["run"]})]
    hub.db.items.set(item, {"role": "harbour-master"})
    assert item in said(rows(hub, "olive", "waiting", model=False))
    assert item not in said(rows(hub, "olive", "waiting"))
    mine, chats = rows(hub, "olive", "work", of=ids["run"], model=False), rows(hub, "olive", "work", of=ids["run"])
    assert "Plan it" in said(mine) and "Plan it" not in said(chats) and chats[0]["note"] == mcp_reading.KEPT_STEPS


# ------------------------------------------------------------------------------------------ parts (no database)
def test_a_long_answer_is_cut_into_parts_and_nothing_is_lost():
    rows_ = [{"field": "Words", "value": "x" * 30_000}, *({"n": n} for n in range(250))]
    got, part = [], 1
    while True:
        out = mcp_reading._cut("Here.", rows_, {}, part)
        assert len(json.dumps(out["rows"])) <= mcp.CONTENT_MAX and len(out["rows"]) <= mcp_reading.ROWS
        got += out["rows"]
        if part == out["parts"]:
            break
        assert f"part {part + 1}." in out["_text"]
        part += 1
    assert "".join(r.get("value", "") for r in got) == "x" * 30_000 and [r["n"] for r in got if "n" in r] == list(range(250))
    with pytest.raises(Invalid):
        mcp_reading._cut("Here.", rows_, {}, part + 1)


# ------------------------------------------------------------------------------------------ every page has its reading, or is counted
# Each page a person opens, by its address: the reading that gives it (a value of ``what``, or another tool), "-" for what is no page to
# read (a form, a part of a page fetched again, a file of a page), "page" for what only a person does there, "building" for a
# definition (read_definition), and MISSING for what the chat cannot read yet.
MISSING = "missing"
MISSING_AT_MOST = 31
NOT_READ = {"-", "page", "building", MISSING}
RECORD = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)"   # written R below
BY_READING = {
    "-": [r"/", r"/all-work/now", r"/board/now", r"/your-work/now", r"/panel/in", r"/items/(?P<iid>[\w-]+)/now", r"/views/(?P<vid>[\w.-]+)/changed",
        r"/organization/logo", r"/outbox/(?P<oid>\d+)/files/(?P<blob>[0-9a-f]{64})", r"/create", r"/team/new", r"/settings/groups/new",
        r"/schedule/new", r"/settings/practice", r"/settings/search", r"/search/suggest", r"/search/advanced/suggest", r"/search/advanced/build",
        r"/search/advanced/export", r"/settings/permissions/(?P<rid>[\w-]+)/field", r"/settings/permissions/(?P<rid>[\w-]+)/line",
        r"/settings/permissions/of/(?P<ref>organization|[A-Za-z]\w*/[\w-]+)", r"/items/(?P<iid>[\w-]+)/(?P<verb>take-over|release)", r"/actions/new",
        r"/actions/(?P<aid>[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)?)/edit", r"/blocks/new", r"/blocks/(?P<bid>[\w-]+)/edit", r"/workflows/new",
        r"/workflows/(?P<wid>[\w-]+)/edit", r"/records/R/assign", r"/records/R/delete", r"/records/R/draw", r"/records/R/drop-revision",
        r"/records/R/field/(?P<field>[A-Za-z_][\w]*)", r"/records/R/files-stamp", r"/records/R/kind", r"/records/R/link", r"/records/R/move",
        r"/records/R/moves", r"/records/R/not-allowed", r"/records/R/offered", r"/records/R/reporter", r"/records/R/reschedule",
        r"/records/R/spaces/(?P<stype>[A-Za-z][\w]*)/(?P<sid>[\w.-]+)", r"/records/R/started-from", r"/records/R/strip", r"/records/R/tab",
        r"/records/R/take-back", r"/records/(?P<rtype>[A-Za-z][\w]*)/import", r"/records/(?P<rtype>[A-Za-z][\w]*)/new",
        r"/specification-sets-copy"],
    "page": [r"/login", r"/logout", r"/setup", r"/me/passphrase", r"/items/(?P<iid>[\w-]+)/answer", r"/items/(?P<iid>[\w-]+)/decide",
        r"/items/(?P<iid>[\w-]+)/ask-again", r"/specification-sets/(?P<rid>[\w.-]+)",   # (a set is approved there; each part is a record, read_*)
        r"/asks/(?P<aid>[\w-]+)"],   # (where the person answers what their own chat asked)
    "building": [r"/actions", r"/actions/(?P<aid>[A-Za-z0-9_.\-]+)", r"/actions/(?P<aid>[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)?)", r"/blocks",
        r"/blocks/(?P<bid>[\w-]+)", r"/workflows", r"/workflows/(?P<wid>[\w-]+)", r"/workflows/(?P<wid>[\w-]+)/bpmn",
        r"/workflows/(?P<wid>[\w-]+)/access", r"/define/structure", r"/define/together/(?P<tid>[\w-]+)", r"/define/skills/(?P<did>[\w-]+)/file",
        r"/define/(?P<kinds>types|screens|views|skills|gates|setup|settings)",
        r"/define/(?P<kinds>types|screens|views|skills|gates|setup|settings)/(?P<did>[\w-]+)",
        r"/define/(?P<kinds>types|screens|views|skills|gates|setup|settings)/(?P<did>[\w-]+)/edit",
        r"/define/(?P<kinds>types|screens|views|skills|gates|setup|settings)/new", r"/define/types/(?P<did>[\w-]+)/access",
        r"/define/types/(?P<did>[\w-]+)/new-screen", r"/define/types/(?P<did>[\w-]+)/screens/(?P<vid>[\w-]+)", r"/define/views/(?P<did>[\w-]+)/edit",
        r"/define/views/(?P<vid>[\w-]+)/file", r"/define/views/new"],
    "version": [r"/records/R/revisions/(?P<version>\d{1,9})"],
    "changes": [r"/records/R/compare"],
    "history": [r"/records/R/changes", r"/records/R/history\.csv", r"/records/R/journey"],
    "work": [r"/records/R/activity", r"/records/R/work-rows", r"/runs", r"/runs/(?P<rid>[\w-]+)"],
    "waiting": [r"/board", r"/records/R/waiting-now", r"/team/(?P<mid>[\w-]+)/queue"],
    "view": [r"/views/(?P<vid>[a-z][a-z0-9-]*)", r"/listed/view/(?P<vid>[a-z][a-z0-9-]*)/(?P<key>[\w.-]+)"],
    "settings": [r"/settings", r"/settings/organization", r"/settings/declared/(?P<key>[a-z][a-z0-9_]*)"],
    "access": [r"/access"],
    "lessons": [r"/learn", r"/learn/(?P<lid>[\w.-]+)"],
    "search_*": [r"/records/(?P<rtype>[A-Za-z][\w]*)", r"/records"],
    "read_*": [r"/records/R"],
    "read_comments": [r"/records/R/threads"],
    "read_item": [r"/items/(?P<iid>[\w-]+)"],
    "list_inbox": [r"/your-work"],
    "find_by_key": [r"/(?P<key>[A-Za-z][A-Za-z0-9]{0,7}-[0-9]{1,9})"],
    "query_records": [r"/search/advanced"],
    "sources_search": [r"/search"],
    "start_*": [r"/start", r"/start/(?P<wid>[a-z][a-z0-9-]*)"],
    MISSING: [r"/connectors", r"/modules", r"/modules/(?P<mid>[a-z][a-z0-9-]*)", r"/outbox", r"/pages/(?P<mod>[a-z0-9-]+)/(?P<name>[a-z0-9-]+)",
        r"/listed/screen/(?P<sid>[a-z][a-z0-9-]*)/(?P<key>[\w.-]+)", r"/me/filters", r"/me/settings", r"/schedule", r"/settings/access",
        r"/settings/analytics", r"/settings/connections", r"/settings/data-location", r"/settings/deleted", r"/settings/frames", r"/settings/limits",
        r"/settings/setup", r"/settings/sign-in-groups", r"/team", r"/team/(?P<mid>[\w-]+)", r"/track", r"/track/(?P<seq>\d+)",
        r"/records/(?P<rtype>[A-Za-z][\w]*)/export", r"/records/R/export", r"/records/R/files/(?P<blob>[0-9a-f]{64})", r"/records/R/limits",
        r"/records/R/pieces", r"/records/R/spaces", r"/records/R/trace", r"/records/R/why", r"/records/R/workflow"],
}
PAGES = {page.replace("/records/R", RECORD): reading for reading, pages in BY_READING.items() for page in pages}

def test_every_page_has_a_reading_or_is_counted_as_missing(yard):
    hub, _ = yard
    there = {p.pattern.removesuffix("/?$") for m, p, *_ in App(hub).routes if m == "GET" and not p.pattern.startswith("/api/")}
    assert sorted(there - set(PAGES)) == [], "a new page: say which reading gives it"
    tools = {"search_*", "read_*", "list_inbox", "read_item", "read_comments", "find_by_key", "query_records", "sources_search", "start_*"}
    assert {v for v in PAGES.values()} <= NOT_READ | tools | set(mcp_reading.WHATS)
    missing = sorted(k for k, v in PAGES.items() if v == MISSING)
    assert len(missing) <= MISSING_AT_MOST, missing
