"""Setup's own workflow (nova/setup_flow.py, #623 phase 8): what can be changed of it and what can't, in the editor, as text and from the
chat; that a definition and a specification both go by it; and that there is always a way into force that a second person signs."""
import json
import re

import pytest

from conftest import M, notices_told
from nova import approved, definition_records, remarks, setup_flow, specifications
from nova.hub import Denied, Invalid
from nova.setup_flow import DRAFT, FLOW, IN_FORCE, KIND, RETIRED, REVIEW, SHIPPED, changed, parse
from nova.workflows import DefinitionError
from specs import WORKFLOWS, draft, follows
from test_carried_workflow import POST
from test_mcp import call, enable
from test_module_added_pages import _get, _post
from test_specifications import yard  # noqa: F401  (a workshop that lends equipment: rana, its owner, and amara own policy; liam, noor and jo don't)
from test_web import passphrase

PAGE = f"/define/setup/{FLOW}"
MANAGERS, TECHNICIANS, ASSISTANTS = "workshop-manager", "workshop-technician", "workshop-assistant"
LOOK = [("add_state", {"label": "First look", "after": DRAFT}), ("remove_move", {"from": DRAFT, "to": REVIEW}),
        ("add_move", {"from": DRAFT, "to": "first-look", "label": "Send"}), ("add_move", {"from": "first-look", "to": REVIEW, "label": "Pass on"}),
        ("add_move", {"from": "first-look", "to": DRAFT, "label": "Send back"})]


def said(*ops, source: str = SHIPPED) -> str:
    """The workflow Nova comes with, with these operations made."""
    for op, says in ops:
        source = changed(source, op, says)
    return source


def wrong(text) -> str:
    with pytest.raises(DefinitionError) as no:
        parse(text if isinstance(text, str) else json.dumps(text))
    return "; ".join(no.value.problems)


def with_(where: str, i: int, **says) -> dict:
    """What Nova comes with, but one state or move says this too."""
    doc = remarks.raw(SHIPPED)
    doc[where][i].update(says)
    return doc


def ask(frm: str, to: str, **says) -> tuple:
    return "set_move", {"from": frm, "to": to, **says}


def follow(hub, *ops, by: str = "amara", second: str = "rana") -> int:
    """The workflow is this from now on: proposed by one policy owner, and approved by the other."""
    n = hub.propose(KIND, M(hub, by), said(*ops), "ours")["version"]
    hub.approve(M(hub, second), KIND, FLOW, n)
    return n


def titled(hub, title: str) -> str:
    return json.dumps({**remarks.raw(hub._active_row("workflow", POST)["source"]), "title": title})


def change(hub, who: str = "liam", title: str = "Lend it by post", note: str = "clearer") -> int:
    """A change of a workflow, sent."""
    return hub.propose_workflow(M(hub, who), titled(hub, title), note)["version"]


def told(hub, who: str) -> list[str]:
    return [t["title"] for t in notices_told(hub, {"kind": "notice", "status": "open", "assignee": who}) if t["title"].startswith("A change to")]


def standing_of(hub, ref: str) -> str:
    return hub.records.read(*ref.split("/"))["status"]


# ------------------------------------------------------------------------------------------ what it may say (no database)
def test_what_nova_comes_with_is_what_there_always_was():
    flow = parse(SHIPPED)
    assert json.dumps(approved.lifecycle("Approved", ["name"], flow)) == json.dumps(approved.lifecycle("Approved", ["name"]))
    assert approved.signature("Approved", flow) == approved.signature("Approved")
    assert (flow.between, flow.first, flow.approves_from) == ([REVIEW], REVIEW, [REVIEW])


@pytest.mark.parametrize("text, why", [
    ({**remarks.raw(SHIPPED), "start": {"on": ["Job"]}}, "start"), ({**remarks.raw(SHIPPED), "schedule": "0 7 * * *"}, "schedule"),
    (with_("state", 1, work=[{"id": "look", "agent": "scribe-agent"}]), "work"), (with_("state", 1, on_enter=["mail.send"]), "on_enter"),
    (with_("move", 0, do=[{"action": "mail.send"}]), "do"), (with_("move", 1, check=[{"must": "true"}]), "check"),
])
def test_it_has_no_word_for_an_automation_an_action_code_an_agent_or_a_schedule(text, why):
    assert f"{why}: {setup_flow.NOT_HERE}" in wrong(text)


@pytest.mark.parametrize("ops, why", [
    ([("remove_move", {"from": REVIEW, "to": IN_FORCE})], "nothing could be approved any more"),
    ([("remove_state", {"state": REVIEW})], "a second person looks at a change in a state of its own"),
    ([("add_state", {"label": "Aside", "after": REVIEW})], "no move leads to Aside"),
    ([("add_state", {"label": "Aside", "after": REVIEW}), ("add_move", {"from": REVIEW, "to": "aside", "label": "Park"})], "never leaves again"),
    ([("remove_move", {"from": IN_FORCE, "to": DRAFT})], "nothing in force could be changed any more"),
    ([("add_state", {"label": "Aside", "after": REVIEW}), ("add_move", {"from": DRAFT, "to": "aside", "label": "Park"}),
      ("add_move", {"from": "aside", "to": DRAFT, "label": "Back"})], "a change that is sent goes to one place"),
])
def test_a_way_into_force_is_always_there(ops, why):
    assert why in wrong(said(*ops))


@pytest.mark.parametrize("text, why", [
    (with_("move", 1, sign=False), "it is always signed, by a second person"), (with_("move", 0, to=IN_FORCE), "to a state in which somebody looks at it"),
    (with_("move", 3, to=REVIEW), "out of in-force it goes"), (with_("state", 3, id="gone"), "state retired: it is always there"),
    (with_("move", 1, gates=[{"gate": "signed", "as": "Checked"}]), "gate signed: it is not for Setup's workflow"),
    (with_("move", 0, gates=[{"gate": "not-earlier", "wrote": True}]), "on a move out of a state in which somebody looks at what was written"),
])
def test_what_is_always_kept_is_kept_whatever_the_text_says(text, why):
    assert why in wrong(text)


def test_each_operation_changes_that_and_nothing_else():
    was = remarks.raw(SHIPPED)
    now = lambda *ops: remarks.raw(said(*ops))   # noqa: E731
    assert now(("add_state", {"label": "First look", "after": DRAFT}))["state"][:2] == [was["state"][0], {"id": "first-look", "label": "First look"}]
    assert now(("rename_state", {"state": REVIEW, "label": "Checked by two"}))["state"][1] == {"id": REVIEW, "label": "Checked by two"}
    assert [s["id"] for s in now(("move_state", {"state": RETIRED, "after": ""}))["state"]] == [RETIRED, DRAFT, REVIEW, IN_FORCE]
    gone = now(*LOOK, ("remove_state", {"state": "first-look"}))
    assert gone["state"] == was["state"] and [m for m in gone["move"] if m["from"] == DRAFT] == []   # with its moves
    assert now(*LOOK)["move"][-2:] == [{"from": "first-look", "to": REVIEW, "label": "Pass on"}, {"from": "first-look", "to": DRAFT, "label": "Send back"}]
    assert now(ask(REVIEW, IN_FORCE, label="Agree", groups=[MANAGERS], comment=True, gates=[{"gate": "a-person"}]))["move"][1] == {
        "from": REVIEW, "to": IN_FORCE, "sign": True, "label": "Agree", "groups": [MANAGERS], "comment": True, "gates": [{"gate": "a-person"}]}
    assert now(ask(REVIEW, DRAFT, comment=True), ask(REVIEW, DRAFT, comment=False)) == was


@pytest.mark.parametrize("op, says, why", [
    ("add_automation", {"from": REVIEW}, setup_flow.NOT_HERE), ("set_move", {"from": DRAFT, "to": REVIEW, "do": ["mail.send"]}, setup_flow.NOT_HERE),
    ("remove_state", {"state": IN_FORCE}, "is always there"), ("add_move", {"from": DRAFT, "to": IN_FORCE, "label": "At once"}, "looks at it"),
    ("rename_state", {"state": "nowhere", "label": "Here"}, "there is no state 'nowhere'"), ("add_state", {"label": " "}, "say what the state is called"),
], ids=["automation", "action", "always there", "past the review", "no such state", "no name"])
def test_no_other_operation_is_made(op, says, why):
    with pytest.raises(setup_flow.NotDone, match=re.escape(why)):
        changed(SHIPPED, op, says)


# ------------------------------------------------------------------------------------------ whether somebody can go it
def test_a_change_nobody_could_go_is_refused(yard):  # noqa: F811
    amara = M(yard, "amara")

    def no(*ops) -> str:
        with pytest.raises(Invalid) as why:
            yard.propose(KIND, amara, said(*ops), "x")
        return "; ".join(why.value.problems)
    assert "there is no group 'harbour'" in no(ask(REVIEW, DRAFT, groups=["harbour"]))
    assert "nobody is in the Service assistant" in no(ask(DRAFT, REVIEW, groups=["workshop-service-assistant"]))   # an agent is in it: no person
    assert "no policy owner is in the Assistant" in no(ask(REVIEW, IN_FORCE, groups=[ASSISTANTS]))
    assert "nobody could approve what they write" in no(ask(REVIEW, IN_FORCE, groups=["workshop-director"]))   # amara alone, who is not the owner
    assert "there is no gate 'calm'" in no(ask(REVIEW, DRAFT, gates=[{"gate": "calm"}]))
    assert not yard.definition_versions(KIND, FLOW)[1:]
    follow(yard, ask(REVIEW, IN_FORCE, groups=[MANAGERS]))   # rana, the organization's owner, who may approve alone with a reason
    assert yard.setup_flow().move(REVIEW, IN_FORCE)["groups"] == [MANAGERS]


def test_a_change_of_it_goes_by_the_one_in_force_and_is_proposed_by_itself(yard):  # noqa: F811
    asks = ask(REVIEW, IN_FORCE, comment=True)
    n = yard.propose(KIND, M(yard, "liam"), said(asks), "say why")["version"]
    yard.approve(M(yard, "amara"), KIND, FLOW, n)   # without a word: the one in force asks for none
    with pytest.raises(Denied, match="asks for a comment"):
        yard.approve(M(yard, "rana"), KIND, FLOW, m := yard.propose(KIND, M(yard, "amara"), said(asks, ask(REVIEW, DRAFT, comment=True)), "")["version"])
    yard.approve(M(yard, "rana"), KIND, FLOW, m, comment="both ways, then")
    with pytest.raises(Denied, match="approv"):   # whoever wrote it never does
        yard.approve(M(yard, "amara"), KIND, FLOW, yard.propose(KIND, M(yard, "amara"), said(asks), "")["version"], comment="mine")
    with pytest.raises(Invalid):
        yard.propose_together(M(yard, "amara"), [{"kind": KIND, "id": FLOW, "source": said()}, {"kind": "workflow", "id": POST, "source": titled(yard, "Post")}], "")


# ------------------------------------------------------------------------------------------ a definition goes by it
def test_a_change_goes_from_state_to_state_and_only_the_last_puts_it_in_force(yard):  # noqa: F811
    follow(yard, *LOOK, ask("first-look", REVIEW, groups=[ASSISTANTS], comment=True), ask(REVIEW, IN_FORCE, comment=True))
    ref, n = f"WorkflowDefinition/{POST}", change(yard)
    assert (standing_of(yard, ref), yard.record_type("WorkflowDefinition").lifecycle["labels"]["first-look"]) == ("first-look", "First look")
    assert any("waits in First look" in t for t in told(yard, "noor")) and not told(yard, "rana") and not told(yard, "amara")
    assert not [w for w in yard.waiting_approvals(M(yard, "rana")) if "Lend" in w["what"]]
    with pytest.raises(Denied, match="it waits in First look, and nothing comes into force from there"):
        yard.approve_workflow(M(yard, "rana"), POST, n, comment="fine")
    with pytest.raises(Denied, match="Pass on is a move the Assistant group makes"):
        yard.move_version(M(yard, "rana"), "workflow", POST, n, REVIEW, "fine")
    with pytest.raises(Denied, match="asks for a comment"):
        yard.move_version(M(yard, "noor"), "workflow", POST, n, REVIEW)
    with pytest.raises(Denied, match="a person, never an agent"):
        yard.move_version(M(yard, "service-admin-agent"), "workflow", POST, n, REVIEW, "fine")
    with pytest.raises(Invalid, match="no state 'in-force' in which"):
        yard.move_version(M(yard, "noor"), "workflow", POST, n, IN_FORCE, "fine")
    yard.move_version(M(yard, "noor"), "workflow", POST, n, REVIEW, "it reads well")
    assert standing_of(yard, ref) == REVIEW and not told(yard, "noor") and told(yard, "rana") and told(yard, "amara")
    with pytest.raises(Denied, match="asks for a comment"):
        yard.approve_workflow(M(yard, "rana"), POST, n)
    yard.approve_workflow(M(yard, "rana"), POST, n, comment="the words are right")
    assert standing_of(yard, ref) == IN_FORCE and yard.workflow(POST)[0].title == "Lend it by post"
    acts = [(e["action"], e["data"].get("comment")) for e in yard.track.list(subject=f"workflow:{POST}", limit=2)]
    assert sorted(acts) == [("workflow.approved", "the words are right"), ("workflow.moved", "it reads well")] and yard.verify()["ok"]


def test_several_together_go_as_one(yard):  # noqa: F811
    follow(yard, *LOOK)
    amara, hand = M(yard, "amara"), yard._active_row("workflow", "equipment-loan")["source"]
    tid = yard.propose_together(M(yard, "liam"), [{"kind": "workflow", "id": POST, "source": titled(yard, "Post")}, {
        "kind": "workflow", "id": "equipment-loan", "source": json.dumps({**remarks.raw(hand), "title": "Hand"})}], "both")["together"]
    n = yard.rows_together(tid)[0][1]["version"]
    with pytest.raises(Denied, match="it waits in First look"):
        yard.approve_together(amara, tid)
    yard.move_version(amara, "workflow", POST, n, REVIEW)
    assert {yard.setup_stage_of(r) for _, r in yard.rows_together(tid)} == {REVIEW}
    yard.approve_together(amara, tid)
    assert (yard.workflow(POST)[0].title, yard.workflow("equipment-loan")[0].title) == ("Post", "Hand")


def test_who_begins_sends_sends_back_and_retires_is_said_by_it(yard):  # noqa: F811
    follow(yard, ask(IN_FORCE, DRAFT, groups=[TECHNICIANS]), ask(DRAFT, REVIEW, comment=True), ask(REVIEW, DRAFT, groups=[ASSISTANTS]),
           ask(IN_FORCE, RETIRED, groups=[MANAGERS, "workshop-director"], comment=True))
    with pytest.raises(Denied, match="Change it is a move the Technician group makes"):
        change(yard, "jo")
    with pytest.raises(Denied, match="Change it is a move"):
        yard.keep_draft(M(yard, "jo"), "workflow", titled(yard, "Mine"), "")
    with pytest.raises(Denied, match="asks for a comment"):
        change(yard, note="")
    n = change(yard)
    with pytest.raises(Denied, match="Send back is a move the Assistant group makes"):
        yard.withdraw_workflow(M(yard, "rana"), POST, n, "no")
    yard.withdraw_workflow(M(yard, "noor"), POST, n, "not yet")   # no policy owner, and it is theirs to do
    yard.withdraw_workflow(M(yard, "liam"), POST, change(yard), "")   # and whoever sent one always takes it back
    yard.db.runs.update({"workflow_id": POST}, {"$set": {"status": "done"}}, many=True)
    with pytest.raises(Denied, match="asks for a comment"):
        yard.retire(M(yard, "amara"), "workflow", POST, "")


def test_whoever_wrote_it_may_be_kept_from_a_move(yard):  # noqa: F811
    follow(yard, *LOOK, ask("first-look", REVIEW, gates=[{"gate": "not-earlier", "wrote": True}]))
    n = change(yard, "amara")
    assert yard.onward(M(yard, "amara"), "workflow", yard.db.workflow_versions.get(f"{POST}@{n}")) == []
    with pytest.raises(Denied, match="whoever wrote it does not also make this move"):
        yard.move_version(M(yard, "amara"), "workflow", POST, n, REVIEW)
    yard.move_version(M(yard, "rana"), "workflow", POST, n, REVIEW)


# ------------------------------------------------------------------------------------------ and so does a specification
def test_a_specification_goes_by_it_too(yard):  # noqa: F811
    under = draft(yard, WORKFLOWS, name="Under way", workflows=follows(EquipmentLoan=POST))
    follow(yard, *LOOK, ask("first-look", REVIEW, groups=[ASSISTANTS], comment=True), ask(REVIEW, IN_FORCE, comment=True))
    rt = yard.record_type(WORKFLOWS)
    assert rt.lifecycle["states"] == [DRAFT, "first-look", REVIEW, IN_FORCE, RETIRED] and set(yard.specification_types()) == set(specifications.KINDS) - set(specifications.REPLACED)
    amara, rana, noor = (M(yard, w) for w in ("amara", "rana", "noor"))
    yard.move_record(M(yard, "liam"), under, "first-look")
    with pytest.raises(Denied, match="Pass on is a move the Assistant group makes"):
        yard.move_record(amara, under, REVIEW, comment="fine")
    with pytest.raises((Denied, Invalid)):
        yard.approve_record(amara, under, IN_FORCE)
    with pytest.raises(Invalid, match="asks for a comment"):
        yard.move_record(noor, under, REVIEW)
    # nor does either go round it by writing the state itself
    with pytest.raises(Denied, match="Pass on is a move the Assistant group makes"):
        yard.update_record(amara, under, {approved.STATUS: REVIEW}, comment="fine")
    with pytest.raises(Invalid, match="asks for a comment"):
        yard.update_record(noor, under, {approved.STATUS: REVIEW})
    yard.move_record(noor, under, REVIEW, comment="it reads well")
    with pytest.raises((Denied, Invalid), match="comment"):
        yard.approve_record(rana, under, IN_FORCE)
    assert approved.in_force(yard, under) is None
    yard.approve_record(rana, under, IN_FORCE, comment="fine")
    assert approved.in_force(yard, under) and yard.verify()["ok"]


def test_its_types_have_its_states_from_nowhere_else(yard):  # noqa: F811
    doc = remarks.raw(yard._active_row("type", WORKFLOWS)["source"])
    doc["lifecycle"]["labels"][REVIEW] = "Whatever"
    with pytest.raises(Invalid) as no:
        yard.propose("type", M(yard, "amara"), json.dumps(doc), "x")
    assert "lifecycle: everything in Setup goes by Setup's workflow" in "; ".join(no.value.problems)
    doc = remarks.raw(yard._active_row("type", WORKFLOWS)["source"])
    n = yard.propose("type", M(yard, "amara"), json.dumps({**doc, "summary": "Our own words."}), "x")["version"]
    yard.approve(M(yard, "rana"), "type", WORKFLOWS, n)
    follow(yard, ("rename_state", {"state": REVIEW, "label": "Checked"}))   # and the organization's own words stay, when Nova starts again too
    yard.keep_own_types()
    assert yard.record_type(WORKFLOWS).summary == "Our own words." and yard.record_type(WORKFLOWS).lifecycle["labels"][REVIEW] == "Checked"
    assert yard.record_type(definition_records.type_of("workflow")).lifecycle["labels"][REVIEW] == "Checked"


# ------------------------------------------------------------------------------------------ putting it back
def test_a_state_in_which_something_waits_does_not_go(yard):  # noqa: F811
    follow(yard, *LOOK)
    spec = draft(yard, WORKFLOWS, workflows=follows(EquipmentLoan=POST))
    n = change(yard)
    yard.move_record(M(yard, "liam"), spec, "first-look")
    m = yard.propose(KIND, M(yard, "amara"), SHIPPED, "x")["version"]
    yard.move_version(M(yard, "rana"), KIND, FLOW, m, REVIEW)
    with pytest.raises(Invalid, match="2 changes wait in First look, which would go"):
        yard.approve(M(yard, "rana"), KIND, FLOW, m)
    yard.restore_setup_flow(M(yard, "rana"), "nobody could go it")   # from Settings it goes at once, and nothing is lost or approved
    assert yard.setup_stage_of(yard.db.workflow_versions.get(f"{POST}@{n}")) == REVIEW == standing_of(yard, spec) == standing_of(yard, f"WorkflowDefinition/{POST}")
    yard.approve_workflow(M(yard, "amara"), POST, n)
    yard.approve_record(M(yard, "amara"), spec, IN_FORCE)
    assert yard.verify()["ok"]


def test_what_waited_in_a_state_that_went_does_not_go_back_to_it_when_there_is_one_by_that_name_again(yard):  # noqa: F811
    twice = [*LOOK, ("add_state", {"label": "Second look", "after": "first-look"}), ("remove_move", {"from": "first-look", "to": REVIEW}),
             ("add_move", {"from": "first-look", "to": "second-look", "label": "Pass on"}),
             ("add_move", {"from": "second-look", "to": REVIEW, "label": "Pass on"}), ("add_move", {"from": "second-look", "to": DRAFT, "label": "Send back"})]
    follow(yard, *twice)
    n = change(yard)
    yard.move_version(M(yard, "rana"), "workflow", POST, n, "second-look")
    yard.restore_setup_flow(M(yard, "rana"), "too many looks")
    follow(yard, *twice)
    assert yard.setup_stage_of(yard.db.workflow_versions.get(f"{POST}@{n}")) == REVIEW


def test_the_owner_puts_it_back_from_settings_and_nobody_else_does(yard):  # noqa: F811
    v2 = follow(yard, ask(REVIEW, IN_FORCE, groups=[MANAGERS]))
    page = _get(yard, "rana", PAGE)
    assert "Put it in force now" in page and "The one Nova came with" in page and "Put it in force now" not in _get(yard, "amara", PAGE)
    assert _post(yard, "amara", "/define/setup/restore", alone="mine")[0] == 403 and yard.setup_flow().move(REVIEW, IN_FORCE)["groups"]
    with pytest.raises(Denied, match="reason"):
        yard.restore_setup_flow(M(yard, "rana"), " ")
    assert _post(yard, "rana", "/define/setup/restore", alone="nobody can go it", version="")[0] == 403   # it is a signature
    code, _, body = _post(yard, "rana", "/define/setup/restore", alone="nobody can go it", version="", passphrase=passphrase(yard, "rana"))
    assert code == 303, body[:300]
    assert remarks.same_meaning(yard._active_row(KIND, FLOW)["source"], SHIPPED)
    ev = next(e for e in yard.track.list(subject=f"{KIND}:{FLOW}", limit=5) if e["action"] == f"{KIND}.approved")
    assert (ev["actor"], ev["data"]["alone_reason"], ev["data"]["restored"]) == ("rana", "nobody can go it", True)
    with pytest.raises(Invalid, match="was never in force"):
        yard.restore_setup_flow(M(yard, "rana"), "x", 99)
    yard.restore_setup_flow(M(yard, "rana"), "it did work", v2)   # an earlier one, too
    assert yard.setup_flow().move(REVIEW, IN_FORCE)["groups"] == [MANAGERS]


# ------------------------------------------------------------------------------------------ in the browser, and from the chat
def test_the_editor_has_a_button_for_each_thing_that_can_be_changed(yard):  # noqa: F811
    def push(op: str, **says) -> None:
        code, _, body = _post(yard, "liam", "/define/setup/change", op=op, **says)
        assert code == 303, body[:400]

    def mine():
        return parse(yard.drafts(KIND, FLOW, "liam")[0]["source"])
    page = _get(yard, "liam", f"{PAGE}/edit")
    assert set(re.findall(r'name="op" value="(\w+)"', page)) == set(setup_flow.OPERATIONS)
    main = page[page.index("<h1"):].lower()
    assert not [w for w in ("agent", "schedule", "automation", "webhook") if f'name="{w}' in main]
    push("add_state", label="First look", after=DRAFT)
    page = _get(yard, "liam", f"{PAGE}/edit")
    assert "It can't be sent yet" in page and "no move leads to First look" in page and "Send it" not in page
    push("remove_move", **{"from": DRAFT, "to": REVIEW})
    push("add_move", **{"from": DRAFT, "to": "first-look"}, label="Send")
    push("add_move", **{"from": "first-look", "to": REVIEW}, label="Pass on")
    push("rename_state", state="first-look", label="A first look")
    push("move_state", state=RETIRED, after="")
    push("set_move", **{"from": "first-look", "to": REVIEW, f"group.{ASSISTANTS}": "on", "gate.not-earlier": "on"}, label="Pass it on", comment="1", gates="1")
    got = mine()
    assert [s["id"] for s in got.states] == [RETIRED, DRAFT, "first-look", REVIEW, IN_FORCE] and got.label("first-look") == "A first look"
    assert got.move("first-look", REVIEW) == {"from": "first-look", "to": REVIEW, "label": "Pass it on", "groups": [ASSISTANTS], "comment": True, "sign": False,
                                              "gates": [{"gate": "not-earlier", "wrote": True}]}
    assert _post(yard, "liam", "/define/setup/change", op="add_automation", label="x")[0] == 422
    n = yard.drafts(KIND, FLOW, "liam")[0]["version"]
    assert "Send it" in _get(yard, "liam", f"{PAGE}/edit") and _post(yard, "liam", f"{PAGE}/{n}/send", note="two looks")[0] == 303
    shown = _get(yard, "amara", PAGE)
    assert "A first look is a new state." in shown and "Approve and sign" in shown
    assert _post(yard, "amara", f"{PAGE}/{n}/approve")[0] == 303 and yard.setup_flow().first == "first-look"
    push("remove_state", state="first-look")
    assert [s["id"] for s in remarks.raw(yard.drafts(KIND, FLOW, "liam")[0]["source"])["state"]] == [RETIRED, DRAFT, REVIEW, IN_FORCE]


def test_somebody_else_s_draft_of_it_is_carried_on_in_the_editor(yard):  # noqa: F811
    n = yard.keep_draft(M(yard, "liam"), KIND, said(("rename_state", {"state": REVIEW, "label": "Checked"})), "words")["version"]
    page = _get(yard, "amara", f"{PAGE}/edit?draft={n}")
    assert "Begin your own from it" in page and "Checked" in page and 'value="add_state"' not in page
    assert _post(yard, "amara", "/define/setup/change", op="begin", begun_from=str(n))[0] == 303
    mine, = yard.drafts(KIND, FLOW, "amara")
    assert parse(mine["source"]).label(REVIEW) == "Checked" and mine["based_on"] == n and 'value="add_state"' in _get(yard, "amara", f"{PAGE}/edit")


def test_the_page_of_what_waits_offers_each_reader_their_moves(yard):  # noqa: F811
    follow(yard, *LOOK, ask("first-look", REVIEW, groups=[ASSISTANTS], comment=True), ask(REVIEW, IN_FORCE, comment=True))
    n = change(yard)
    page = {w: _get(yard, w, f"/workflows/{POST}") for w in ("noor", "rana", "jo")}
    act = f"/define/move/workflow/{POST}/{n}"
    assert act in page["noor"] and "It waits in First look" in page["noor"] and act not in page["rana"] and act not in page["jo"]
    assert "Approve and sign" not in page["rana"] and "nothing comes into force from there" in page["rana"]
    assert _post(yard, "noor", act, to=REVIEW, comment="it reads well")[0] == 303
    assert "Why you approve it *" in _get(yard, "rana", f"/workflows/{POST}")
    code, _, body = _post(yard, "rana", f"/workflows/{POST}/{n}/approve", comment="fine")
    assert code == 303 and yard.workflow(POST)[1]["version"] == n, body[:300]


def test_the_chat_changes_it_by_the_same_operations_and_no_others(yard):  # noqa: F811
    enable(yard, "setup")
    check = lambda **a: call(yard, "setup", "jo", "check_change", {"kind": KIND, "id": FLOW, **a})["structuredContent"]   # noqa: E731
    ops = [{"op": op, **says} for op, says in LOOK]
    good = check(ops=ops)
    assert good["ok"], good
    assert "First look is a new state." in good["impact"]
    assert setup_flow.NOT_HERE in "; ".join(check(ops=[{"op": "add_automation", "from": REVIEW}])["problems"])
    assert setup_flow.NOT_HERE in "; ".join(check(text=json.dumps(with_("move", 0, do=[{"action": "mail.send"}])))["problems"])
    assert "nothing could be approved any more" in "; ".join(check(ops=[{"op": "remove_move", "from": REVIEW, "to": IN_FORCE}])["problems"])
    made = call(yard, "setup", "jo", "propose_change", {"kind": KIND, "id": FLOW, "ops": ops, "note": "two looks"})["structuredContent"]
    assert made["status"] == "proposed" and made["link"] == f"{PAGE}#v{made['version']}" and yard.setup_flow().first == REVIEW
