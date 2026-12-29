"""A person's, an agent's and a service's record are each of a type of their own under ``Member`` (nova/people.py), and an organization that kept
them all as ``Member`` has them so from its next start, with every id, key, reference and word it had (``split_type``, nova/retype.py)."""
import json
import re

import pytest

from conftest import M
from nova import people, query, remarks, schema
from nova.groups import HUB
from nova.hub import Denied, Invalid, NotFound
from nova.people import KIND_TYPES, MEMBER_TYPE
from nova.web.server import App
from nova.workflows import DefinitionError
from test_core_is_neutral import yard  # noqa: F401  (una and finn manage members and own policy; bo and mel do not)
from test_store_batch import trips  # noqa: F401
from test_team_in_setup import reads
from yardspace import shown

KINDS = list(KIND_TYPES.values())
BERTH = {"id": "Berth", "label": "Berth", "plural": "Berths", "extends": "Record", "scheme": "berths", "key": "BTH", "title": "{name}", "object_references": True,
         "field": [{"name": "name", "type": "string", "label": "Name"},
                   {"name": "keeper", "type": "reference", "target": [MEMBER_TYPE], "label": "Keeper"},
                   {"name": "crew", "type": "reference", "target": [MEMBER_TYPE], "label": "Crew", "list": True},
                   {"name": "pilot", "type": "reference", "target": ["Agent"], "label": "Pilot"}]}


@pytest.fixture
def team(yard):  # noqa: F811
    """The yard with a service, and a berth that names a member and an agent."""
    hub, _ = yard
    una = M(hub, "una")
    hub._create_member(una, {"id": "tide-feed", "kind": "service", "name": "Tide feed", "sponsor": "una"})
    in_force(hub, BERTH)
    return hub


def in_force(hub, doc, tid="", kind="type"):
    tid = tid or doc["id"]
    hub.approve(M(hub, "finn"), kind, tid, hub.propose(kind, M(hub, "una"), remarks.dumps(doc), "ours")["version"])


def berth(hub, **data):
    return hub.create_record(M(hub, "una"), "Berth", {"name": "C14", **data})


def page(hub, who, path):
    code, head, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code, head, body.decode()


def as_before(hub):
    """The organization as the version before left it: every member's record is a ``Member``, and there is no type of one kind."""
    kinds = hub.member_kind_types()
    for t in kinds.values():
        ids = [r["id"] for r in hub.db.records.find({"type": t}, fields=["id"])]
        hub.split_type(HUB, t, {i: MEMBER_TYPE for i in ids})
    for r in hub.db.records.find({"type": MEMBER_TYPE}):   # which said nothing of an agent's model
        hub.db.records.set(r["_id"], {"data": {k: v for k, v in r["data"].items() if k not in ("model", "max_risk")}})
    for t in kinds.values():
        hub.db.type_versions.delete({"type_id": t})
        hub.db.links.delete({"from_ref": f"TypeDefinition/{t}"})
        for table in ("records", "record_versions"):
            hub.db[table].delete({"type": "TypeDefinition", "id": t})
    hub._defs_reset()
    assert hub.member_kind_types() == {} and hub.split_types() == {}


def kept(hub, t) -> dict:
    """What each member's record says and stands with, whatever its type."""
    out = {}
    for r in hub.db.records.find({"type": {"$in": [MEMBER_TYPE, *KINDS]}} if t is None else {"type": t}):
        data = {k: v for k, v in r["data"].items() if k not in ("resourceType", "model", "max_risk", "meta")}
        out[r["id"]] = (data, r["key"], r["data"]["meta"]["key"], r.get("assignee"))
    return out


# ------------------------------------------------------------------------------------------ Member takes in all of them
def test_what_names_member_means_every_kind_and_a_kind_means_its_own(team):
    una = M(team, "una")
    by = {k: {m["id"] for m in team.members(k)} for k in KIND_TYPES}
    found = lambda q: {r["id"] for r in query.run(team, una, q, limit=500).rows}  # noqa: E731
    assert found("type = Member") == set().union(*by.values()) and all(by.values())
    for kind, t in KIND_TYPES.items():
        assert found(f"type = {t}") == by[kind] == {r["id"] for r in team.records.search(t, limit=None)}
    assert found("type = Member AND kind = agent") == by["agent"] and found("type = member") == found("type = Member")
    assert {r["id"] for r in team.records.search(MEMBER_TYPE, limit=None)} == found("type = Member")   # what an overlay's own code may ask
    d = shown(team, "una", type=MEMBER_TYPE, columns=["name", "kind"], limit=500)
    assert {r["id"] for r in d["rows"]} == found("type = Member")
    assert query.run(team, una, f'type = {MEMBER_TYPE} AND name = "Bo Zwicker"').rows[0]["resourceType"] == "Person"


def test_a_view_of_agents_has_what_only_an_agent_says(team):
    team._create_member(M(team, "una"), {"id": "tally-agent", "kind": "agent", "name": "Tally agent", "sponsor": "una",
                                         "profile": {**team.member("yard-agent")["profile"], "max_risk": "medium"}})
    rows = {r["id"]: r for r in shown(team, "una", type="Agent", columns=["name", "sponsor", "model", "max_risk"], limit=50)["rows"]}
    for a in ("yard-agent", "tally-agent"):
        profile = team.member(a)["profile"]
        assert (rows[a]["model"], rows[a]["max_risk"], rows[a]["sponsor"]) == (profile["model"], profile["max_risk"], "una"), a


# ------------------------------------------------------------------------------------------ a reference to one
def test_a_reference_is_kept_by_the_type_of_the_record_whoever_wrote_it(team):
    una = M(team, "una")
    rec = berth(team, keeper="Member/bo", crew=["Member/mel", {"reference": "Member/yard-agent"}], pilot="Member/yard-agent")
    held = lambda r: (r["keeper"], r["crew"], r["pilot"])  # noqa: E731
    want = ({"reference": "Person/bo"}, [{"reference": "Person/mel"}, {"reference": "Agent/yard-agent"}], {"reference": "Agent/yard-agent"})
    assert held(rec) == want == held(team.records.read("Berth", rec["id"]))
    assert {x["to_ref"] for x in team.db.links.find({"from_ref": f"Berth/{rec['id']}"})} == {"Person/bo", "Person/mel", "Agent/yard-agent"}
    team.update_record(una, f"Berth/{rec['id']}", {"keeper": "Member/mel"})
    assert team.records.read("Berth", rec["id"])["keeper"] == {"reference": "Person/mel"}
    for wrong in ({"keeper": "Agent/bo"}, {"keeper": "Person/nobody"}, {"keeper": "Member/nobody"}, {"pilot": "Person/bo"}, {"pilot": "Member/bo"}):
        with pytest.raises(Invalid):
            team.update_record(una, f"Berth/{rec['id']}", wrong)


def test_a_form_offers_the_people_of_it_and_the_agents_only_where_it_asks_for_agents(team):
    rt = team.record_type("Berth")
    people_here = {f"Person/{m['id']}" for m in team.members("person") if m["status"] == "active"}
    assert {r for r, _ in team.members_offered(rt.field("keeper"))} == people_here
    assert {r for r, _ in team.members_offered(rt.field("pilot"))} == {f"Agent/{m['id']}" for m in team.members("agent") if m["status"] == "active"}
    form = page(team, "una", "/records/Berth/new")[2]
    assert {r: form.count(f'value="{r}"') for r in people_here} == dict.fromkeys(people_here, 2)   # as the keeper and in the crew, once each
    assert form.count('value="Agent/yard-agent"') == 1 and "Member/" not in form and "Service/" not in form


@pytest.mark.parametrize("q, found", [('keeper = "Member/bo"', True), ('keeper = "Person/bo"', True), ('keeper = "Bo Zwicker"', True), ("keeper = me", False),
                                      ('keeper = "Member/mel"', False), ('keeper.name = "Bo Zwicker"', True), ('pilot = "Member/yard-agent"', True)])
def test_a_search_names_one_by_either_type_or_by_name(team, q, found):
    rec = berth(team, keeper="Person/bo", pilot="Agent/yard-agent")
    assert [r["id"] for r in query.run(team, M(team, "una"), f"type = Berth AND {q}").rows] == [rec["id"]] * found
    assert [r["id"] for r in query.run(team, M(team, "bo"), "type = Berth AND keeper = me").rows] == [rec["id"]]


def test_a_condition_written_with_the_old_name_still_finds_them(team):
    rec = berth(team, keeper="Person/bo")
    for where, there in (("record.keeper == 'Member/bo'", 1), ("record.keeper != 'Member/bo'", 0), ("record.keeper in ['Member/bo', 'Member/mel']", 1),
                         ("record.keeper == 'Person/bo'", 1), ("record.keeper == 'Bo Zwicker'", 1)):
        assert [r["id"] for r in shown(team, "una", type="Berth", columns=["name"], where=where)["rows"]] == [rec["id"]] * there, where


# ------------------------------------------------------------------------------------------ what an agent's record says
def test_an_agents_record_says_what_its_profile_in_force_says(team):
    una, finn = M(team, "una"), M(team, "finn")
    says = lambda: {k: team.records.read("Agent", "yard-agent").get(k) for k in ("model", "max_risk")}  # noqa: E731
    now = lambda: {"model": team.member("yard-agent")["profile"]["model"], "max_risk": team.member("yard-agent")["profile"]["max_risk"]}  # noqa: E731
    assert says() == now()
    more = "high" if now()["max_risk"] != "high" else "low"
    row = team.propose_agent_profile(una, "yard-agent", {"max_risk": more})
    if row["status"] == "proposed":
        assert says() == now() and says()["max_risk"] != more   # nothing of a proposal is said
        team.approve_agent_profile(finn, "yard-agent", row["version"])
    assert says() == now() and says()["max_risk"] == more
    back = team.propose_agent_profile(una, "yard-agent", {"max_risk": "low" if more == "high" else "high"})
    assert back["status"] == "active" if more == "high" else True
    assert says() == now()   # less of it, at once
    for change in ({"model": "another"}, {"max_risk": "high"}):
        with pytest.raises((Denied, Invalid)):
            team.update_record(una, "Agent/yard-agent", change)
    text = page(team, "una", "/records/Agent/yard-agent")[2]
    card = re.findall(r"<th>([^<]*)</th>", text[text.index('class="member-card"'):text.index("</table>", text.index('class="member-card"'))])
    assert card.index("Name") < card.index("Owner") < card.index("Model") < card.index("Highest risk")
    assert len(card) == len(set(card))   # each said once: by the record, no longer beside it


# ------------------------------------------------------------------------------------------ the names that were
def test_the_address_and_the_name_it_had_lead_to_it(team):
    from nova import mcp
    assert page(team, "mel", "/records/Person/bo")[2] == page(team, "mel", "/team/bo")[2]
    opened = set()
    for below in ("", "/assign", "/reporter", "/why", "/export"):
        for who in ("una", "mel"):
            (code, _, text), old = (page(team, who, f"/records/{t}/bo{below}") for t in ("Person", MEMBER_TYPE))
            assert (old[0], old[2]) == (code, text), (who, below)
            opened |= {(who, below)} if code == 200 else set()
    assert opened >= {("una", ""), ("mel", ""), ("una", "/why"), ("mel", "/export")}
    assert page(team, "mel", "/records/Member/nobody")[0] == page(team, "mel", "/records/Person/yard-agent")[0] == 404
    api = json.loads(page(team, "mel", "/api/records/Member/bo")[2])
    assert (api.get("record") or api)["resourceType"] == "Person"
    una = M(team, "una")
    for ref in ("Member/bo", "Person/bo"):
        assert team.read_record(una, ref)["id"] == "bo" and team.resolve_ref(ref) == "Person/bo"
    team.update_record(una, "Member/bo", {"title": "Shipwright"})
    assert team.records.read("Person", "bo")["title"] == "Shipwright"
    read = mcp.call_tool(team, "organization", una, "read_member", {"id": "bo"})
    assert not read["isError"] and read["structuredContent"]["ref"] == "Person/bo"
    with pytest.raises(NotFound):
        team.read_record(una, "Agent/bo")


# ------------------------------------------------------------------------------------------ an organization from before
def test_each_record_becomes_one_of_its_kind_with_all_that_is_its_own(team):
    from nova.live import Live
    una, mel = M(team, "una"), M(team, "mel")
    team.update_record(una, "Person/bo", {"title": "Shipwright", "manager": "una"})
    Live(team).comment(mel, "Person/bo", "Back on Monday")
    team.following.follow(mel, "Agent/yard-agent")
    rec = berth(team, keeper="Person/bo", crew=["Person/mel", "Agent/yard-agent"])
    digest = team._record_digest(team.records.read("Berth", rec["id"]))
    team.db.members.set("bo", {"prefs": {"filters": [{"id": "f1", "name": "Mine", "type": MEMBER_TYPE, "query": ""}]}})
    as_before(team)
    team.db.runs.insert({"_id": "run-x", "id": "run-x", "workflow_id": "w", "status": "running", "record": "Member/bo", "title": "t", "ctx": {"made": "Member/bo"}})
    old = team.track.append(una, "record.updated", "Member/bo", data={"changed": ["phone"]})
    was, runs = kept(team, MEMBER_TYPE), team.db.runs.count({})
    versions = {i: team.db.record_versions.count({"type": MEMBER_TYPE, "id": i}) for i in was}
    assert len(was) == team.db.members.count({}) and team.records.read("Berth", rec["id"])["keeper"] == {"reference": "Member/bo"}
    seq, told = team.track.head()["seq"], team.db.items.count({}) + team.db.outbox.count({})

    assert team.sync_member_records() == {"made": [], "changed": []}
    kinds = {m["id"]: KIND_TYPES[m["kind"]] for m in team.db.members.find({}, fields=["id", "kind"])}
    assert kept(team, None) == was and team.db.records.count({"type": MEMBER_TYPE}) == 0
    assert {r["id"]: r["type"] for r in team.db.records.find({"type": {"$in": KINDS}}, fields=["id", "type"])} == kinds
    for i, t in kinds.items():
        more = t == "Agent"   # which says its model from now on: one version more
        assert team.db.record_versions.count({"type": t, "id": i}) == versions[i] + more and team.key_of(f"{t}/{i}") == was[i][1], i
    assert team.db.record_versions.count({"type": MEMBER_TYPE}) == 0
    # what names one follows, and what covered the words covers them still
    held = team.records.read("Berth", rec["id"])
    assert (held["keeper"], held["crew"]) == ({"reference": "Person/bo"}, [{"reference": "Person/mel"}, {"reference": "Agent/yard-agent"}])
    assert held["meta"]["versionId"] == rec["meta"]["versionId"] and team._record_digest(held) == digest
    assert not team.db.links.exists({"to_ref": {"$regex": "^Member/"}}) and team.db.runs.get("run-x")["record"] == "Person/bo"
    assert "mel" in team.following.following_ids("Agent/yard-agent")
    assert [c["body"] for c in Live(team).comments(mel, "Person/bo")] == ["Back on Monday"]
    assert team.db.members.get("bo")["prefs"]["filters"][0]["type"] == MEMBER_TYPE   # a filter of every member, which it still is
    # the track says it of each, of nothing else, and nothing was set going
    events = team.db.events.find({"seq": {"$gt": seq}}, sort=[("seq", 1)])
    moved = {e["subject"]: e["data"]["from"] for e in events if e["action"] == "record.retyped"}
    assert moved == {f"{t}/{i}": f"Member/{i}" for i, t in kinds.items()}
    assert {e["action"] for e in events if e["subject"].split("/")[0] in KINDS} == {"record.retyped", "record.updated"}
    assert team.db.runs.count({}) == runs and team.db.items.count({}) + team.db.outbox.count({}) == told and team.verify()["ok"]
    assert old in [e["seq"] for e in team.db.events.find({"subject": {"$in": team.refs_of("Person/bo")}})]
    # and the next start writes nothing
    seq = team.track.head()["seq"]
    assert team.sync_member_records() == {"made": [], "changed": []} and team.track.head()["seq"] == seq


def test_a_failure_part_way_leaves_it_as_it_was_and_the_next_start_does_it(team, monkeypatch):
    as_before(team)
    was, seq = kept(team, MEMBER_TYPE), team.track.head()["seq"]
    with monkeypatch.context() as patch:
        patch.setattr(type(team), "_rename_what_is_not_records", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            team.sync_member_records()
    team._defs_reset()
    assert kept(team, MEMBER_TYPE) == was and team.track.head()["seq"] == seq and team.member_kind_types() == {}
    assert team.sync_member_records() == {"made": [], "changed": []} and kept(team, None) == was and set(team.member_kind_types().values()) == set(KINDS)


def test_who_may_do_what_is_the_same_before_and_after(team):
    acts = ("view", "create", "edit", "move", "delete", "comment")
    everyone = [m["id"] for m in team.members()]
    ask = lambda name: {(w, a, i): bool(team.may(M(team, w), a, name(i))) for w in everyone for a in acts for i in everyone}  # noqa: E731
    now = ask(team.member_ref_of)
    assert now == ask(lambda i: f"{MEMBER_TYPE}/{i}") and {a for (_, a, _), yes in now.items() if yes} >= {"view", "comment"}
    as_before(team)
    assert ask(lambda i: f"{MEMBER_TYPE}/{i}") == now
    team.sync_member_records()
    assert ask(team.member_ref_of) == now


# ------------------------------------------------------------------------------------------ names the organization has itself
CLUB = {"label": "Club thing", "plural": "Club things", "extends": "Record", "scheme": "berths", "key": "CLUB", "title": "{name}",
        "field": [{"name": "name", "type": "string", "label": "Name"}]}


@pytest.mark.parametrize("kind", list(KIND_TYPES))
@pytest.mark.parametrize("how", ["in force", "retired", "proposed", "called so"])
def test_a_type_of_its_own_by_that_name_stays_and_novas_takes_another(team, kind, how):
    own, una = KIND_TYPES[kind], M(team, "una")
    as_before(team)
    if how == "called so":   # by its label, which a search of the organization's names it by
        in_force(team, {**CLUB, "id": "ClubThing", "label": own, "plural": f"{own}s of the club"})
        thing = team.create_record(una, "ClubThing", {"name": "Ours"})
    elif how == "proposed":
        team.propose("type", una, remarks.dumps({**CLUB, "id": own}), "ours")
    else:
        in_force(team, {**CLUB, "id": own})
        thing = team.create_record(una, own, {"name": "Ours"}) if how == "in force" else None
        if how == "retired":
            team.retire(una, "type", own, "nobody uses it")
            team.approve_retirement(M(team, "finn"), "type", own)
    team.sync_member_records()
    novas = team.member_kind_types()
    assert novas == {**KIND_TYPES, kind: f"Member{own}"} and team.db.records.count({"type": MEMBER_TYPE}) == 0
    assert {r["id"] for r in team.records.search(novas[kind], limit=None)} == {m["id"] for m in team.members(kind)}
    rt = team.record_type(novas[kind])
    assert rt.label == f"{own} here"   # told from the organization's
    if how in ("in force", "called so"):
        assert team.records.read(thing["resourceType"], thing["id"])["name"] == "Ours"
        assert [r["id"] for r in query.run(team, una, f"type = {own}").rows] == [thing["id"]]   # the word means what it meant
    team._create_member(una, {"id": "new-one", "kind": kind, "name": "New One", "sponsor": None if kind == "person" else "una"})
    assert team.records.read(novas[kind], "new-one")["name"] == "New One" and page(team, "una", f"/records/{novas[kind]}/new-one")[0] == 200
    seq = team.track.head()["seq"]
    assert team.sync_member_records() == {"made": [], "changed": []} and team.track.head()["seq"] == seq


@pytest.mark.parametrize("kind", list(KIND_TYPES))
def test_one_made_later_by_that_name_is_refused_and_told_why(team, kind):
    with pytest.raises((Invalid, DefinitionError)) as said:
        team.propose("type", M(team, "una"), remarks.dumps({**CLUB, "id": KIND_TYPES[kind]}), "ours")
    assert f"{KIND_TYPES[kind]} is Nova's own, the type of the {people.MEMBER_KINDS[kind].lower()} who work here: give this type another id" in " ".join(said.value.problems)


def test_what_the_organization_wrote_on_member_stays_there_and_every_kind_has_it(team):
    una = M(team, "una")
    as_before(team)
    own = json.loads(people.member_type_source(team.record_type(MEMBER_TYPE).key))
    ours = {**own, "remark": ["Ours."], "field": [{"name": "office", "type": "choice", "choices": ["pier", "town"], "label": "Office", "self_change": True},
                                                  {"name": "model", "type": "string", "label": "Model"}]}   # which an agent's record would call its own
    in_force(team, ours)
    before = team._active_row("type", MEMBER_TYPE)["source"]
    for ref, said in (("Member/bo", {"office": "pier"}), ("Member/yard-agent", {"model": "Mark II", "office": "town"})):
        row = team.db.records.get(ref)
        team.db.records.set(ref, {"data": {**row["data"], **said}})
    team.sync_member_records()
    assert team._active_row("type", MEMBER_TYPE)["source"] == before and all(team.record_type(t).field("office") for t in KINDS)
    agent = team.records.read("Agent", "yard-agent")
    assert (agent["model"], agent["office"], agent["max_risk"]) == ("Mark II", "town", team.member("yard-agent")["profile"]["max_risk"])
    assert team.records.read("Person", "bo")["office"] == "pier"
    team.update_record(M(team, "bo"), "Person/bo", {"office": "town"})
    team.update_record(una, "Agent/yard-agent", {"model": "Mark III"})   # a word of the organization's, which the account says nothing of
    assert team.sync_member_records() == {"made": [], "changed": []}
    assert team.records.read("Agent", "yard-agent")["model"] == "Mark III"


@pytest.mark.parametrize("field", [{"name": "model", "type": "string", "label": "Mark"}, {"name": "make", "type": "string", "label": "Model"}])
def test_a_field_added_later_by_a_name_an_agents_record_has_is_refused_and_told_why(team, field):
    ours = {**json.loads(people.member_type_source(team.record_type(MEMBER_TYPE).key)), "field": [field]}
    with pytest.raises((Invalid, DefinitionError)) as said:
        team.propose("type", M(team, "una"), remarks.dumps(ours), "ours")
    assert f"field {field['name']}: an agent's record has a Model of Nova's own: give this field another name and label" in said.value.problems


def test_an_organization_adds_fields_to_every_member_or_to_one_kind(team):
    una = M(team, "una")
    ours = json.loads(people.member_type_source(team.record_type(MEMBER_TYPE).key))
    in_force(team, {**ours, "field": [{"name": "office", "type": "string", "label": "Office"}]})
    agents = json.loads(people.member_kind_source("agent"))
    in_force(team, {**agents, "field": [*agents["field"], {"name": "desk", "type": "string", "label": "Desk"}]})
    assert {t: [bool(team.record_type(t).field(n)) for n in ("office", "desk")] for t in KINDS} == {"Person": [True, False], "Agent": [True, True], "Service": [True, False]}
    team.update_record(una, "Agent/yard-agent", {"desk": "By the slip", "office": "Pier"})
    assert team.sync_member_records() == {"made": [], "changed": []} and team.records.read("Agent", "yard-agent")["desk"] == "By the slip"
    for wrong in ({"base": {}}, {"field": [{**agents["field"][1], "label": "Engine"}]}, {"lifecycle": {}}):   # and nothing of what Nova says of it
        with pytest.raises((Invalid, DefinitionError)):
            team.propose("type", una, remarks.dumps({**agents, **wrong}), "ours")


# ------------------------------------------------------------------------------------------ and it stays quick
def test_nothing_asks_more_of_the_database_with_more_people(team, monkeypatch):
    una = M(team, "una")
    rec = berth(team, keeper="Person/bo", crew=["Person/bo"])

    def asked():
        everyone = [f"Member/{m['id']}" for m in team.members()]
        asks = {"a start": team.sync_member_records, "all of them": lambda: team.records.read_many(everyone),
                **{p: lambda p=p: page(team, "una", p) for p in ("/records/Member", "/records/Person", "/records/Agent", f"/records/Berth/{rec['id']}", "/records/Berth/new")}}
        for ask in asks.values():
            ask()   # (what is worked out once and kept)
        return {name: len(reads(monkeypatch, ask)) for name, ask in asks.items()}
    few = asked()
    for i in range(60):   # more than a page of them
        team._create_member(una, {"id": f"more-{i}", "kind": "person", "name": f"More {i}"})
    team.sync_member_records()
    many = asked()
    assert {k: v for k, v in many.items() if v > few[k] + 2} == {}, (few, many)


def test_the_change_of_all_of_them_asks_as_often_however_many_there_are(team, trips):  # noqa: F811
    """It is one transaction, and MongoDB ends one after a minute: thousands of people, and what refers to them, are written in parts."""
    def asked() -> int:
        query.run(team, M(team, "una"), 'type = Berth AND keeper = "Bo Zwicker"')   # (their names are indexed the first time one is asked for)
        as_before(team)
        trips.log.clear()
        team.sync_member_records()
        return len(trips.log)
    berth(team, keeper="Person/bo")
    few = asked()
    for i in range(40):
        team._create_member(M(team, "una"), {"id": f"more-{i}", "kind": "person", "name": f"More {i}"})
        berth(team, keeper=f"Person/more-{i}", crew=["Person/bo"])
    assert asked() <= few + 5 and team.records.read("Berth", team.db.records.find_one({"type": "Berth", "key": "BTH-9"})["id"])["keeper"] == {"reference": "Person/more-7"}


def test_the_page_of_a_kind_says_what_it_has_none_of(team):
    said = {t: re.search(r"It builds on <b>Member</b>([^<]*)<", page(team, "mel", f"/define/types/{t}")[2]).group(1) for t in KINDS}
    assert said == {"Person": " and has all of its fields but Owner.", **dict.fromkeys(("Agent", "Service"), " and has all of its fields but Manager.")}


def test_the_text_of_each_kind_is_read_by_the_layout_every_definition_has():
    top = schema.parse(people.member_type_source())
    for kind in KIND_TYPES:
        rt = schema.parse(people.member_kind_source(kind), parent=top)
        assert people.kind_of_type(rt) == kind and [f["name"] for f in schema.list_columns(rt)] == \
            {"person": ["title", "phone", "manager"], "agent": ["sponsor", "model", "max_risk"], "service": ["sponsor", "title", "phone"]}[kind]
    assert people.kind_of_type(top) is None and people.names_all(top)
