"""Every record has an assignee, of whatever type, a space too (issue #553, phase 5 of #510): who has it now. It is the core's,
beside the record's place and not in its fields, so changing it writes no version (``nova/assignees.py``)."""

import json
import re
from pathlib import Path

import pytest

from conftest import M, item_for, notices_told, run_on, set_access, tree_org
from dmstree import NOVA, doc, folder, read, ref, space
from nova import remarks, schema
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_subtasks import HEAD, edge, state, task

TYPES = Path(__file__).resolve().parents[1] / "modules/dms/types"

ERRAND = {
    "id": "Errand", "key": "ERR", "label": "Errand", "scheme": "workshop-service", "title": "{summary}",
    "field": [{"name": "summary", "required": True}, {"name": "helper", "label": "Who does it", "type": "member"},
              {"name": "status", "type": "choice", "choices": ["open", "under-way", "done"]}],
    "lifecycle": {"field": "status", "initial": "open", "transition": [
        {"from": ["open"], "to": "under-way"}, {"from": ["open", "under-way"], "to": "done"},
        {"from": ["done"], "to": "open"}]},
}
BY_FIELD = {**ERRAND, "assignee": "helper"}


def in_force(hub, doc: dict):
    try:
        version = hub.propose("type", M(hub, "rana"), remarks.dumps(doc), "")["version"]
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    hub.approve(M(hub, "amara"), "type", doc["id"], version)
    return hub.record_type(doc["id"])


@pytest.fixture
def desk(hub):
    in_force(hub, ERRAND)
    return hub


@pytest.fixture
def tree(hub):
    tree_org(hub)
    return hub


def errand(hub, by="amara", rtype="Errand", **data):
    actor = by if isinstance(by, dict) else M(hub, by)
    return f"{rtype}/{hub.create_record(actor, rtype, {'summary': 'Order gloves', **data})['id']}"


def has(hub, r) -> str | None:
    """Who has the record: in what it is kept as, and in the column lists are read by, which never differ."""
    r = r if isinstance(r, str) else ref(r)
    row = hub.db.records.get(r)
    assert row["data"]["meta"].get("assignee") == row.get("assignee"), r
    return row.get("assignee")


def given(hub, r) -> list[tuple]:
    """Each change of who has it on the track: who made it, from whom, to whom."""
    return [(e["actor"], e["data"]["from"], e["data"]["to"]) for e in
            hub.db.events.find({"action": "record.assigned", "subject": r if isinstance(r, str) else ref(r)}, sort=[("seq", 1)])]


def who_only_reads(hub) -> dict:
    """Amara, no technician any more: a director reads the errands and writes none."""
    hub.set_roles(M(hub, "rana"), "amara", ["workshop-director", "agent-sponsor"])
    assert hub.may_read(M(hub, "amara"), "Errand") and not hub.may_write(M(hub, "amara"), "Errand")
    return M(hub, "amara")


def leaves(hub, who: str, asks="rana", approves="amara") -> None:
    """Someone is switched off, as two policy owners do it; what they answer for stops with them."""
    hub.request_switch_off(M(hub, asks), who, "left", stop="all")
    hub.approve_switch_off(M(hub, approves), who)


def versions(hub, r) -> int:
    t, _, i = r.partition("/")
    return hub.db.record_versions.count({"type": t, "id": i})


def page(hub, who, path, form=None):
    head = {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    code, headers, body = App(hub, dev=True).handle("POST" if form is not None else "GET", path, head, (form or "").encode())
    return code, headers, body.decode() if isinstance(body, bytes) else body


# ------------------------------------------------------------------------------------------------- never empty
def test_whoever_makes_a_record_has_it_a_space_too(tree):
    h = tree
    in_force(h, ERRAND)
    where = space(h, "Manual")
    d = doc(h, "sam", "Hand washing", folder(h, "rana", "One", where))
    assert has(h, where) == "rana" and has(h, errand(h, by="noor")) == "noor" and has(h, d) == "sam"
    assert given(h, where) == []   # nobody gave it to them: the event that made it says who made it


def test_what_an_automation_or_an_agent_makes_goes_to_whoever_has_what_is_above_it(tree):
    h = tree
    where = space(h, "Manual")
    h.assign(M(h, "rana"), ref(where), "amara")
    top = h.create_record(NOVA, "DocumentFolder", {"title": "One", "owned_by": ref(where)})
    assert has(h, top) == "amara"                                                  # the space's
    h.assign(M(h, "rana"), ref(top), "sam")
    assert has(h, h.create_record(NOVA, "DocumentFolder", {"title": "Two", "owned_by": ref(top), "parent": ref(top)})) == "sam"


def test_at_the_top_it_goes_to_whoever_set_it_going_and_last_to_the_owner(desk):
    hub = desk
    act = hub.track.append(M(hub, "noor"), "thing.asked", "x")
    between = hub.track.append(NOVA, "step.done", "x", cause=act)
    made = hub.create_record(NOVA, "Errand", {"summary": "Order gloves"}, cause=between)
    assert has(hub, f"Errand/{made['id']}") == "noor"
    assert [m["id"] for m in hub._answering_people()][:2] == ["rana", "amara"]       # the owner, then the other policy owner
    assert not hub.may_read(M(hub, "rana"), "Errand") and has(hub, errand(hub, by=NOVA)) == "amara"   # the owner reads no errands


def test_what_a_workflows_step_makes_goes_to_whoever_set_the_workflow_going(desk):
    """A step's write names no cause, only its run: whose act started that run is found from it."""
    hub = desk
    walked(hub, work("price"), under_way=work("fetch"))
    run = run_on(hub, errand(hub, by="noor"), "errand-flow")
    made = hub.create_record(NOVA, "Errand", {"summary": "Order more gloves"}, run_id=run["id"])
    assert has(hub, f"Errand/{made['id']}") == "noor"


def test_it_stays_with_them_through_every_edit_move_and_change_of_kind(desk):
    hub = desk
    in_force(hub, {"id": "LongErrand", "label": "Long errand", "extends": "Errand"})
    r = errand(hub)
    hub.assign(M(hub, "amara"), r, "noor")
    hub.update_record(M(hub, "liam"), r, {"summary": "Order more gloves"})
    hub.move_record(M(hub, "liam"), r, "under-way")
    assert has(hub, r) == "noor"
    kind = hub.change_kind(M(hub, "amara"), r, "LongErrand", {})
    assert has(hub, kind) == "noor"


# ------------------------------------------------------------------------------------------------- giving it to someone
def test_giving_it_to_someone_writes_no_version_and_the_history_says_who_did(tree):
    h = tree
    d = ref(doc(h, "sam", "Hand washing", space(h, "Manual"), ("Hand washing.pdf", b"%PDF-1.4\n%%EOF\n")))
    where = ref(space(h, "Beta"))
    n, was = versions(h, where), read(h, where)
    h.assign(M(h, "rana"), where, "amara")
    now = read(h, where)
    assert versions(h, where) == n and now["meta"]["versionId"] == was["meta"]["versionId"] and has(h, where) == "amara"
    assert {k: v for k, v in now.items() if k != "meta"} == {k: v for k, v in was.items() if k != "meta"}
    assert now["meta"]["lastUpdated"] == was["meta"]["lastUpdated"] and given(h, where) == [("rana", "rana", "amara")]
    (row,) = [x for x in h.history_rows(M(h, "rana"), where) if x["change"] == "Assignee"]
    assert (row["before"], row["after"], row["version"]) == (M(h, "rana")["name"], M(h, "amara")["name"], None)
    assert f"Given to {M(h, 'amara')['name']}" in [x["text"] for x in h.record_timeline(M(h, "rana"), where)]
    h.assign(M(h, "rana"), where, "amara")
    assert len(given(h, where)) == 1 and h.track.verify()["ok"]                    # it was theirs already: nothing happened
    assert has(h, d) == "sam"


def test_signatures_stand_when_it_changes_hands(desk):
    hub = desk
    in_force(hub, {**ERRAND, "id": "Permit", "key": "PMT", "label": "Permit",
                   "signature": [{"meaning": "I checked this", "roles": []}]})
    r = errand(hub, rtype="Permit")
    hub.sign_record(M(hub, "liam"), r, "I checked this")
    hub.assign(M(hub, "amara"), r, "noor")
    (sig,) = hub.signatures(M(hub, "amara"), r)
    assert sig["current"] is True and has(hub, r) == "noor"


def test_only_a_person_here_who_can_open_the_record_is_given_it(desk):
    hub = desk
    r, amara = errand(hub), M(hub, "amara")
    agent = next(m for m in hub.members("agent"))
    for to, why in (("sam", "cannot open this record"), (agent["id"], "is not a person"), ("nobody", "is not a person")):   # sam reads no service records
        with pytest.raises(Invalid, match=why):
            hub.assign(amara, r, to)
    leaves(hub, "noor")
    with pytest.raises(Invalid, match="is switched off"):
        hub.assign(amara, r, "noor")
    offered = {m["id"] for m in hub.assignable_people(r)}
    assert "liam" in offered and not offered & {"sam", "noor", agent["id"]} and has(hub, r) == "amara" and given(hub, r) == []


def test_who_may_say_who_has_it(desk):
    hub = desk
    r = errand(hub, by="liam")
    reader = who_only_reads(hub)
    with pytest.raises(Denied, match="may not write"):
        hub.assign(reader, r, "noor")
    hub.assign(M(hub, "noor"), r, reader["id"])                                    # whoever may write the record may
    hub.assign(reader, r, "noor")                                                  # and whoever has it hands it on
    assert has(hub, r) == "noor"
    hub.delete_record(M(hub, "noor"), r, "made twice")
    with pytest.raises(Invalid, match="was deleted"):
        hub.assign(M(hub, "liam"), r, "noor")


# ------------------------------------------------------------------------------------------------- a field that says it already
def test_a_field_its_type_names_is_the_assignee_and_there_are_never_two(desk):
    hub = desk
    in_force(hub, BY_FIELD)
    r, amara = errand(hub, helper="noor"), M(hub, "amara")
    assert has(hub, r) == "noor"
    hub.update_record(amara, r, {"helper": "liam"})
    assert has(hub, r) == "liam" and given(hub, r) == []                           # the edit itself says it: not twice
    n = versions(hub, r)
    hub.assign(amara, r, "noor")                                                   # it is an edit of the field
    assert hub.records.read(*r.split("/"))["helper"] == "noor" and has(hub, r) == "noor" and versions(hub, r) == n + 1
    hub.update_record(amara, r, {"helper": None})
    assert has(hub, r) == "noor"                                                   # left empty, it stays with whoever had it


def test_a_documents_owner_is_its_assignee(tree):
    h = tree
    where = space(h, "Manual")
    d = doc(h, "sam", "Hand washing", where, keeper="rana")
    assert has(h, d) == "rana"
    empty = h.create_record(NOVA, "Document", {"title": "Notes", "owned_by": ref(where)})
    assert has(h, empty) == "rana" and not empty.get("keeper")                     # nobody named: whoever has the space
    code, _, html = page(h, "rana", f"/records/{ref(d)}")
    assert code == 200 and "<th>Assignee</th><td>" not in html and "<th>Owner</th>" in html   # one row says it, never two
    assert "<th>Assignee</th><td>" in page(h, "rana", f"/records/{ref(empty)}")[2]
    assert "It is saved as the record’s Owner: a new version." in page(h, "rana", f"/records/{ref(empty)}/assign")[2]


def test_a_type_names_a_member_field_of_one_value():
    def problems(**said):
        with pytest.raises(schema.DefinitionError) as refused:
            schema.parse(json.dumps({**BY_FIELD, **said}))
        return refused.value.problems
    assert problems(assignee="helpr") == ["assignee: there is no field 'helpr' (did you mean \"helper\"?)"]
    assert problems(assignee="status") == ["assignee: status is choice; it is a member field that names one person"]
    several = [{**f, "list": True} if f["name"] == "helper" else f for f in ERRAND["field"]]
    assert problems(field=several) == ["assignee: helper is a list of member; it is a member field that names one person"]
    own = [{**f, "scheme": "workshop-private"} if f["name"] == "helper" else f for f in ERRAND["field"]]
    assert problems(field=own) == ["assignee: helper is read on an access scheme of its own; who has a record is said to whoever may open it"]


def test_a_type_under_a_base_takes_its_line_by_the_field_that_holds_it():
    def says(**more):
        return schema.parse(json.dumps({"id": "Note", "key": "NTE", "label": "Note", "scheme": "x", "extends": "Page", **more})).assignee
    lead = [{"name": "lead", "label": "Lead", "type": "member"}, {"name": "second", "label": "Second", "type": "member"}]
    assert says() == "keeper" and says(field=lead, base={"keeper": "lead"}) == "lead"
    assert says(field=lead, assignee="second") == "second" and says(base={"keeper": False}) is None
    assert says(field=[{"name": "keeper", "label": "Owner", "type": "member", "scheme": "y"}]) is None   # not everyone who opens it may read it
    for kind, path in (("Document", "keeper"), ("DocumentFolder", "keeper"), ("WatchedPage", "watcher")):
        assert schema.parse((TYPES / f"{kind}.json").read_text()).assignee == path


# ------------------------------------------------------------------------------------------------- the workflow's steps
def work(wid, whose=""):
    return task(wid, script=False).replace('kind = "task"\n', f'kind = "task"\n{whose}')


HELPERS = 'assign_to = "{{record.helper}}"\n'


def approved(hub, wid: str, flow: str) -> None:
    try:
        version = hub.propose_workflow(M(hub, "rana"), flow, "errands")["version"]
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    hub.approve_workflow(M(hub, "amara"), wid, version)


def walked(hub, *open_work, under_way, doc=ERRAND):
    """Errands that a workflow walks: open, under way, done."""
    head = HEAD.replace("pieces-flow", "errand-flow").replace("Writeup", "Errand").replace('to = "draft"', 'to = "open"')
    flow = (head + state("open", *open_work) + state("under-way", under_way) + state("done")
            + edge("begun", "open", "under-way") + edge("fetched", "under-way", "done"))
    approved(hub, "errand-flow", flow)
    in_force(hub, {**doc, "workflow": "errand-flow", "lifecycle": {**{k: v for k, v in doc["lifecycle"].items() if k != "transition"},
                                                                   "abandoned": {"open": "open", "under-way": "under-way"}}})
    groups = ["workshop-assistant", "workshop-technician"]
    set_access(hub, "errand-flow", exits={"begun": groups, "fetched": groups})


def test_a_step_that_gives_someone_the_work_gives_them_the_record(desk):
    hub = desk
    walked(hub, work("price"), under_way=work("fetch", HELPERS))
    r = errand(hub, helper="liam")
    run = run_on(hub, r, "errand-flow")
    assert has(hub, r) == "amara"                                                  # work that waits for a group is with nobody yet
    price = item_for(hub, run, "price")
    hub.engine.claim(M(hub, "noor"), price)
    assert has(hub, r) == "noor"                                                   # taken: theirs
    n = versions(hub, r)
    hub.engine.complete(M(hub, "noor"), price, {"note": "12"})
    assert hub.engine.item(item_for(hub, run, "fetch"))["assignee"] == "liam" and has(hub, r) == "liam"
    assert versions(hub, r) == n + 1                                               # the move's own, and none for who has it
    assert given(hub, r) == [("noor", "amara", "noor"), (given(hub, r)[1][0], "noor", "liam")]
    said = [x["text"] for x in hub.record_timeline(M(hub, "amara"), r)]
    assert not any(t.startswith("Given to") for t in said)                         # the step's own line says it, once


def test_a_step_leaves_a_field_that_says_who_has_it_alone(desk):
    hub = desk
    walked(hub, work("price"), under_way=work("fetch"), doc=BY_FIELD)
    r = errand(hub, helper="liam")
    hub.engine.claim(M(hub, "noor"), item_for(hub, run_on(hub, r, "errand-flow"), "price"))
    assert has(hub, r) == "liam"                                                   # the field says who has it, whoever does a step


def test_work_of_another_workflow_leaves_it_with_whoever_has_it(desk):
    hub = desk
    walked(hub, work("price"), under_way=work("fetch"))
    plain = errand(hub)
    head = HEAD.replace("pieces-flow", "look").replace("Writeup", "Errand").replace('to = "draft"', 'to = "looking"')
    approved(hub, "look", head + state("looking", work("see", 'assign_to = "liam"\n')) + state("looked") + edge("seen", "looking", "looked"))
    set_access(hub, "look", start=["workshop-technician"])
    hub.engine.start(M(hub, "amara"), "look", record=plain)
    assert hub.db.items.exists({"assignee": "liam", "step_id": "see"}) and has(hub, plain) == "amara"


def test_the_work_goes_with_the_record_or_neither_does(desk):
    hub = desk
    walked(hub, work("price"), under_way=work("fetch"))
    r, amara = errand(hub), M(hub, "amara")
    price = item_for(hub, run_on(hub, r, "errand-flow"), "price")
    hub.engine.claim(M(hub, "noor"), price)
    assert not hub.engine.may_reassign(M(hub, "liam"), hub.engine.item(price))
    with pytest.raises(Invalid, match=f"{M(hub, 'noor')['name']} has the work on it now"):
        hub.assign(M(hub, "liam"), r, "liam")
    assert has(hub, r) == "noor"
    assert hub.engine.may_reassign(amara, hub.engine.item(price))
    hub.assign(amara, r, "liam")
    assert has(hub, r) == "liam" == hub.engine.holder(hub.engine.item(price))
    assert given(hub, r)[-1] == ("amara", "noor", "liam") and len(given(hub, r)) == 2
    # nobody wrote a reason: none is on the work or in Liam's notice, and Noor's says where it went
    assert hub.engine.item(price)["note"] == ""
    told = {who: [i["title"] for i in notices_told(hub, {"kind": "notice", "assignee": who})] for who in ("liam", "noor")}
    name = {who: M(hub, who)["name"] for who in ("amara", "liam")}
    what = hub.engine.what(hub.engine.item(price))
    assert f"{name['amara']} gave you \u201c{what}\u201d." in told["liam"] and f"{name['amara']} moved \"{what}\" off you: the record is with {name['liam']} now" in told["noor"], told


# ------------------------------------------------------------------------------------------------- someone leaves
def test_what_someone_had_goes_to_whoever_has_the_record_above_when_they_leave(tree):
    h = tree
    in_force(h, ERRAND)
    amara, where = M(h, "amara"), space(h, "Manual")
    one = folder(h, "sam", "One", where)
    two = folder(h, "sam", "Two", one)
    over, alone = folder(h, "sam", "Three", where), errand(h, by="noor")
    h.assign(amara, ref(over), "liam")                                             # handed over first
    d = doc(h, "sam", "Hand washing", two, keeper="sam")
    n = versions(h, ref(d))
    assert h.records_with("sam") == 3
    leaves(h, "sam")
    assert [has(h, x) for x in (one, two, over, d)] == ["rana", "rana", "liam", "rana"] and h.records_with("sam") == 0
    assert read(h, ref(d))["keeper"] == "sam" and versions(h, ref(d)) == n         # what it says is as it was
    assert given(h, two) == [("amara", "sam", "rana")]
    leaves(h, "noor")
    assert has(h, alone) == "amara"                                                # nothing above it: the first who can open it


def test_it_goes_past_someone_who_cannot_open_the_record(tree):
    h = tree
    rana, where = M(h, "rana"), space(h, "Manual")
    one = folder(h, "sam", "One", where)
    h.assign(rana, ref(where), "liam")
    h.write_limit(NOVA, ref(where), "see", ["rana", "sam"], [], back=False)   # (and Liam has it still)
    assert not h.following.may_read(M(h, "liam"), ref(one)) and has(h, where) == "liam"
    leaves(h, "sam")
    assert has(h, one) == "rana" and h.following.may_read(rana, ref(one))          # the one person left who can open it


# ------------------------------------------------------------------------------------------------- records from before
def forget(hub, *refs):
    """As the database was before records had an assignee."""
    for r in refs:
        hub.db.records.update({"_id": r}, {"$unset": {"assignee": "", "data.meta.assignee": ""}})
    hub.db.del_setting("records_assigned")


def test_records_from_before_are_given_whoever_they_name_or_made_them_or_has_what_is_above(tree):
    h = tree
    where = h.create_record(M(h, "amara"), "Space", {**h.space_defaults("Space"), "name": "Manual"})
    top = h.create_record(NOVA, "DocumentFolder", {"title": "One", "owned_by": ref(where)})
    deep = h.create_record(NOVA, "DocumentFolder", {"title": "Two", "owned_by": ref(top), "parent": ref(top)})
    named = doc(h, "sam", "Hand washing", where, keeper="liam")
    every = [ref(x) for x in (where, top, deep, named)]
    h.update_record(M(h, "rana"), ref(where), {"name": "The manual"})              # who edited it since did not make it
    forget(h, *every)
    seq, n = h.track.head()["seq"], [versions(h, r) for r in every]
    h._assignees_ready()
    assert [has(h, r) for r in every] == ["amara", "amara", "amara", "liam"]
    assert h.track.head()["seq"] == seq and [versions(h, r) for r in every] == n   # nothing changed hands
    assert not h.db.records.exists({"assignee": None})


def test_a_type_that_starts_to_name_a_field_shows_the_person_in_it(desk):
    hub = desk
    r, empty = errand(hub, helper="noor"), errand(hub)
    assert has(hub, r) == "amara"
    in_force(hub, BY_FIELD)
    assert has(hub, r) == "noor" and has(hub, empty) == "amara" and given(hub, r) == []


# ------------------------------------------------------------------------------------------------- the pages
def test_the_page_says_who_has_it_and_gives_it_to_someone_else(desk):
    hub = desk
    r, noor = errand(hub), M(hub, "noor")["name"]
    _, _, html = page(hub, "liam", f"/records/{r}")
    assert f'<th>Assignee</th><td><a href="/records/Person/amara">{M(hub, "amara")["name"]}</a>' in html and f'href="/records/{r}/assign"' in html
    _, _, dialog = page(hub, "liam", f"/records/{r}/assign")
    assert '<option value="amara" selected' in dialog and re.search(f'<option value="noor"[^>]*>{noor}</option>', dialog) and 'value="sam"' not in dialog
    code, headers, _ = page(hub, "liam", f"/records/{r}/assign", "to=noor")
    assert code == 303 and has(hub, r) == "noor"
    code, _, html = page(hub, "liam", f"/records/{r}/assign", "to=sam")
    assert code == 422 and "cannot open this record" in html and has(hub, r) == "noor"
    reader = who_only_reads(hub)
    assert "/assign" not in page(hub, reader["id"], f"/records/{r}")[2]
    errand(hub, by="noor")
    assert f"Each of the {hub.records_with('noor')} records they have goes to whoever has the record above it" in page(hub, "amara", "/team/noor")[2]
