"""A type of an organization's own whose records' fields say who may see each (``[members]``, #682): the limit such a record has is what its fields come
to, written with every version of it, and set in no other way. When the type stops saying so, its records stay limited as they were. On the
clients of ``test_reach_core.py`` (all invented)."""
import json

import pytest

from conftest import M, private_to
from nova import limits
from nova.hub import Denied, Invalid
from nova.limits import CHANGE, SEE
from test_dms_private_spaces import sent
from test_limits import may_limit
from test_reach_core import AUTOMATION, CLIENT, CREWED, _in_force, _on, _world
from test_record_head import ask, words

pytestmark = pytest.mark.usefixtures("at_a_page")

GROUP = "workshop-assistant"   # the group that is in every client
UNSAID = CLIENT.replace('[members]\nfield = "people"\noverride = ["workshop-assistant"]\nrestricted = "private"\n', "")


@pytest.fixture
def clients(hub):
    """``(hub, refs)``, with Amara and Liam on the list of who may limit clients."""
    refs = _world(hub)
    may_limit(hub, "Client", "workshop-manager", "workshop-technician")
    assert all(hub.listed(M(hub, who), "limit", refs["cove"]) for who in ("amara", "liam"))
    return hub, refs


def limit_events(h, ref: str) -> list[tuple]:
    return [(e["action"], e["actor"], sorted(e["data"]["people"]), e.get("cause")) for e in
            h.db.events.find({"subject": ref, "action": {"$in": list(limits.EVENTS)}}, sort=[("seq", 1)])]


def last(h, ref: str, action: str = "record.updated") -> int:
    return h.db.events.find({"subject": ref, "action": action}, sort=[("seq", -1)], limit=1)[0]["seq"]


def test_its_limit_is_what_its_fields_come_to_with_every_write(clients):
    h, refs = clients
    amara, cove = M(h, "amara"), refs["cove"]
    assert private_to(h, cove) is None and limit_events(h, cove) == []
    h.update_record(amara, cove, {"private": True})
    assert private_to(h, cove) == (["amara"], [GROUP]) and h.reach(M(h, "liam")).keeps_from(refs["audit_cove"])
    h.update_record(AUTOMATION, cove, {"people": ["amara", "liam"]})   # by a step of a workflow: it writes the fields, and they are the client's to write
    h.update_record(amara, cove, {"private": False})
    assert private_to(h, cove) is None and not h.reach(M(h, "rana")).keeps_from(refs["audit_cove"])
    said = limit_events(h, cove)
    assert [x[:3] for x in said] == [("limit.set", "amara", ["amara"]), ("limit.changed", "fixture", ["amara", "liam"]), ("limit.lifted", "amara", [])]
    assert said[-1][3] == last(h, cove) and h.verify()["problems"] == []


def test_nobody_sets_changes_or_lifts_that_limit_but_through_the_fields(clients):
    h, refs = clients
    amara, liam = M(h, "amara"), M(h, "liam")
    for ref, who in ((refs["cove"], amara), (refs["acme"], amara), (refs["bolt"], liam)):
        assert h.limit_refusal(who, ref, SEE, [who["id"]]) == [limits.OWN_FIELDS] == ["Its own fields say who may see it: change them there."]
        with pytest.raises(Invalid, match="Its own fields say who may see it"):
            h.set_limit(who, ref, SEE, [who["id"]])
        with pytest.raises(Invalid, match="Its own fields say who may see it"):
            h.lift_limit(who, ref, SEE)
    assert _on(h, refs["bolt"]) == (["liam"], [GROUP]) and private_to(h, refs["cove"]) is None
    # who may change it is said by no field: that limit is theirs to set, and what is under it has limits of its own
    h.set_limit(amara, refs["acme"], CHANGE, ["amara"])
    h.set_limit(amara, refs["audit_acme"], SEE, ["amara"])
    assert h.reach(M(h, "rana")).change_kept_from(refs["acme"]) and h.reach(M(h, "rana")).keeps_from(refs["audit_acme"])
    h.update_record(amara, refs["acme"], {"people": ["amara", "rana", "liam"]})
    assert h.reach(liam).keeps_from(refs["audit_acme"]) and not h.reach(liam).keeps_from(refs["acme"])
    assert h.verify()["problems"] == []


def test_its_panel_says_who_may_see_it_and_that_the_fields_say_so(clients):
    h, refs = clients
    page = ask(h, "GET", f"/records/{refs['acme']}/limits", who="amara")[2].split("<main", 1)[-1]
    see, change = page.split("Who may change it", 1)[0], page.split("Who may change it", 1)[1]
    assert limits.OWN_FIELDS in words(see) and "Amara Okafor" in words(see) and "<input type=\"radio\"" not in see
    assert "<input type=\"radio\"" in change or 'type="radio"' in change
    form = {"see_who": "some", "see": "member:amara", "see_seen": "", "change_who": "some", "change": "member:amara", "change_seen": ""}
    code, page = sent(h, "amara", f"/records/{refs['acme']}/limits", form)   # first it says what changes
    mark = page.split('name="told" value="', 1)[1].split('"', 1)[0]
    code, page = sent(h, "amara", f"/records/{refs['acme']}/limits", {**form, "told": mark})
    assert code == 303 and h.reach(M(h, "rana")).change_kept_from(refs["acme"]), words(page)[:400]   # who may change it is set there
    assert _on(h, refs["acme"]) == (["amara", "rana", "scribe-agent"], [GROUP])                     # and who may see it is not, whatever is sent


def test_one_nobody_can_open_any_more_stays_open_to_whom_the_owner_put_on_it_until_the_fields_name_somebody(clients):
    """Bolt is Liam's alone, who leaves, and nobody is in the group that is in every client."""
    h, refs = clients
    rana, bolt = M(h, "rana"), refs["bolt"]
    for m in h.members():
        if GROUP in m["roles"]:
            h.authz.delete([(f"group:{GROUP}", "member", f"member:{m['id']}")])
    h.db.members.set("liam", {"status": "disabled"})
    assert [s.limit.on for s in h.stuck_limits(rana)] == [bolt]
    h.open_limit(rana, bolt, SEE, "amara", "Liam has left")
    amara = M(h, "amara")
    assert private_to(h, bolt)[0] == ["amara", "liam"] and h.verify()["problems"] == []
    h.update_record(amara, bolt, {"name": "Bolt and Sons"})     # a write that says nothing of who is in it
    assert private_to(h, bolt)[0] == ["amara", "liam"] and h.verify()["problems"] == []
    h.update_record(amara, bolt, {"people": ["jo"]})             # one that names somebody who can sign in: they alone
    assert private_to(h, bolt)[0] == ["jo"] and h.reach(amara).keeps_from(bolt) and h.verify()["problems"] == []


def test_a_group_its_fields_name_is_given_to_somebody_by_two_policy_owners(clients):
    h, refs = clients
    _in_force(h, CREWED)
    rana, amara = M(h, "rana"), M(h, "amara")
    crew = "workshop-meter-interface"
    before = h.beyond_roles(amara)
    assert crew not in before
    h.update_record(M(h, "liam"), refs["bolt"], {"crew": [crew]})
    assert h.beyond_roles(amara) == before | {crew, GROUP}   # Amara is not in Bolt: neither the group it names nor the one in every client is theirs to give alone
    h.update_record(M(h, "liam"), refs["bolt"], {"crew": [], "private": False})
    assert crew not in h.beyond_roles(amara) and rana


def test_a_limit_that_is_not_what_the_fields_say_is_found_by_verify(clients):
    h, refs = clients
    h.db.records.update({"_id": refs["bolt"]}, {"$set": {"limits.see.people": ["liam", "jo"]}})
    said = " ".join(h.verify()["problems"])
    assert f"records: 1 are limited to others than their own fields say ({refs['bolt']})" in said
    h.db.records.update({"_id": refs["bolt"]}, {"$set": {"limits.see.people": ["liam"]}})
    assert h.verify()["problems"] == []


def test_when_the_type_says_so_no_more_each_stays_limited_and_it_is_theirs_to_change(clients):
    """The people and groups are the same, no work goes back, and the fields say nothing of who sees the record from then on."""
    h, refs = clients
    who = lambda: {(m["id"], r): h.reach(M(h, m["id"])).keeps_from(r) for m in h.members() for r in refs.values()}   # noqa: E731
    before, on = who(), _on(h, refs["acme"])
    _in_force(h, UNSAID)
    assert who() == before and _on(h, refs["acme"]) == on
    see = h.db.records.get(refs["acme"])["limits"]["see"]
    assert see["why"] == "It was a private client." and see["by"] == "hub" and h.verify()["problems"] == []
    amara = M(h, "amara")
    h.update_record(amara, refs["acme"], {"people": ["amara"]})   # a list of people now, and no more
    assert _on(h, refs["acme"]) == on
    h.set_limit(amara, refs["acme"], SEE, ["amara", "rana"])
    assert h.verify()["problems"] == []
    # and one that says so again is refused while a client is limited to others than its fields say
    with pytest.raises(Invalid) as no:
        _in_force(h, CLIENT)
    assert any("limited" in p for p in no.value.problems), no.value.problems
    h.set_limit(amara, refs["acme"], SEE, ["amara"], [GROUP])
    _in_force(h, CLIENT)
    assert _on(h, refs["acme"]) == (["amara"], [GROUP]) and h.verify()["problems"] == []


def test_a_type_that_begins_to_say_so_limits_what_there_is_by_its_fields_and_its_work_goes_back(hub):
    """In the transaction of its approval: who the fields leave out no longer opens it, and has nothing left to do there."""
    from nova import schema
    _in_force(hub, UNSAID)
    amara = M(hub, "amara")
    acme = hub.create_record(amara, "Client", {"name": "Acme", "people": ["amara"], "private": True})
    ref = f"Client/{acme['id']}"
    assert private_to(hub, ref) is None and not hub.reach(M(hub, "liam")).keeps_from(ref)
    hub.assign(amara, ref, "liam")
    _in_force(hub, CLIENT)
    assert private_to(hub, ref) == (["amara"], [GROUP]) and hub.reach(M(hub, "liam")).keeps_from(ref)
    assert (hub.records.read(*ref.split("/"))["meta"].get("assignee") or "") != "liam" and hub.verify()["problems"] == []
    assert schema.first(hub.records.read(*ref.split("/")), "private") is True


def test_one_that_is_kept_in_a_private_space_is_open_to_who_may_open_both(hub):
    """A limit covers everything under it, so the space's holds for the project too, whatever the project's own list says."""
    project = {"id": "Project", "label": "Project", "plural": "Projects", "key": "PRJ", "scheme": "workshop-service", "owner": ["Space"], "title": "{name}",
               "members": {"field": "people", "restricted": "private"},
               "field": [{"name": "name", "required": True}, {"name": "owned_by", "label": "Kept in", "type": "reference", "target": ["Space"], "rel": "part-of"},
                         {"name": "people", "type": "member", "list": True}, {"name": "private", "type": "boolean"}]}
    hub.approve(M(hub, "amara"), "type", "Project", hub.propose("type", M(hub, "rana"), json.dumps(project))["version"])
    space = hub.create_record(AUTOMATION, "Space", {**hub.space_defaults("Space"), "name": "The office"})
    at = {"reference": f"Space/{space['id']}"}
    made = {name: f"Project/{hub.create_record(AUTOMATION, 'Project', {'name': name, 'owned_by': at, **says})['id']}" for name, says in (
        ("Open", {"people": ["amara"]}), ("Shut", {"private": True, "people": ["amara", "liam"]}))}
    hub.write_limit(AUTOMATION, at["reference"], SEE, ["amara", "noor"], [])
    opens = {name: sorted(m for m in ("amara", "liam", "noor") if not hub.reach(M(hub, m)).keeps_from(ref)) for name, ref in made.items()}
    assert opens == {"Open": ["amara", "noor"], "Shut": ["amara"]} and hub.verify()["problems"] == []
    with pytest.raises(Denied):
        hub.read_record(M(hub, "liam"), made["Shut"])
