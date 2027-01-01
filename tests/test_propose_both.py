"""The workflow editor's "Propose it and name it in a workflow specification" (issue #448, P5; #768): where no workflow specification
names a workflow for its record type yet, one press proposes the workflow and the next version of a specification with a line that
names it, approved once, both or neither. Walked on the equipment loan of tests/test_check_together.py, kept in spaces."""
import copy
import json
import re
from urllib.parse import urlencode

import pytest

from conftest import M, a_document_space, say_access
from nova import approved, plain, specifications
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_check_together import FLOW, LOAN, in_force, kept
from test_propose_together import statuses
from test_web import call, server, token  # noqa: F401 - server is a fixture
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on
from test_workflow_editor_in_browser import READY, editing

BARE = {**{k: v for k, v in LOAN.items() if k != "workflow"}, "owner": ["Space"]}   # a type that names no workflow, kept in spaces
BARE["lifecycle"] = {**LOAN["lifecycle"], "transition": [{"from": ["asked"], "to": "lent"}, {"from": ["lent"], "to": "back"}]}
OTHER = {**copy.deepcopy(FLOW), "id": "lend-by-post", "title": "Lend by post"}
NAMED = {**LOAN, "owner": ["Space"]}
STANDARD = f"{specifications.WORKFLOWS}/{specifications.STANDARD}"
NONE = "No workflow specification names it yet. Records follow it in the spaces whose workflow specification names it."


def check(server, who, flow) -> dict:  # noqa: F811
    code, reply = call(server, "POST", "/api/workflows/check", who, body={"model": flow})
    assert code == 200
    return json.loads(reply)


def propose(hub, server, flow, who="jo", spec=STANDARD, **more):  # noqa: F811
    """The editor's form posted with that button, and where it leads (``Location``), or the page that came back."""
    app = App(hub, dev=True)
    body = urlencode({"source": "", "model": json.dumps(flow), "note": "to lend tools", "both": "1", "specification": spec, **more})
    code, headers, page = app.handle("POST", "/workflows/propose", {
        "cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}, body.encode())
    return headers["Location"] if code == 303 else page.decode()


def own(rows) -> list:
    """The lines but those of Nova's own plain workflow, for the types that have none (#768)."""
    return [x for x in rows or [] if x["workflow"] != plain.ID]


def lines(hub) -> list:
    return own(specifications.says(hub, STANDARD).get("workflows"))


def state(hub) -> str:
    return hub.records.read(*STANDARD.split("/"))[approved.STATUS]


def yard(hub) -> str:
    return a_document_space(hub)   # the first open space there is, or one made


def loan(hub, space, item="ladder") -> str:
    return f"EquipmentLoan/{hub.create_record(M(hub, 'amara'), 'EquipmentLoan', {'item': item, 'owned_by': {'reference': space}})['id']}"


def runs(hub, ref) -> list:
    return [(r["workflow_id"], r["status"]) for r in hub.db.runs.find({"record": ref})]


def test_one_press_proposes_the_workflow_and_the_line_and_one_approval_puts_both_in_force(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    got = check(server, token(hub, "jo"), FLOW)
    assert got["ok"] and got["unnamed"]["says"] == NONE
    assert got["unnamed"]["choices"] == [{"ref": STANDARD, "name": "Standard"}]
    tid = propose(hub, server, FLOW).removeprefix("/define/together/")
    ((kind, row),) = hub.rows_together(tid)
    assert kind == "workflow" and row["author"] == "jo" and row["named_in"]["ref"] == STANDARD
    assert state(hub) == approved.REVIEW and lines(hub) == []   # what is in force is as it was
    assert hub.names_together(tid) == "the Lend equipment workflow and a workflow specification"
    page = call(server, "GET", f"/define/together/{tid}", token(hub, "amara"))[1]
    assert "gets a line: Equipment loans follow the Lend equipment workflow." in page and ">Approve and sign<" in page
    assert NONE not in page   # named by this very change
    assert "<h3>Spaces it changes</h3>" in page and "<h3>What it does</h3>" in page   # what the specification's own page tells its approver
    assert "equipment-loan not in force" not in page and "What it reaches" not in page   # no second count beside the specification's
    assert [x["href"] for x in hub.waiting_approvals(M(hub, "amara"))] == [f"/define/together/{tid}"]   # once, as one
    told = [(n["assignee"], n["output"]["where"]) for n in hub.db.items.find({"kind": "notice", "status": "open"})]
    assert sorted(told) == [("amara", f"/define/together/{tid}"), ("rana", f"/define/together/{tid}")]   # and told of it once
    hub.approve_together(M(hub, "amara"), tid)
    assert statuses(hub, tid) == ["active"] and state(hub) == approved.IN_FORCE
    assert lines(hub) == [{"type": "EquipmentLoan", "workflow": "equipment-loan"}]
    again = check(server, token(hub, "jo"), FLOW)["unnamed"]
    assert again["says"] == "It is named for equipment loans by the workflow specification Standard." and not again["choices"]
    assert hub.record_type("EquipmentLoan").workflow is None   # the type is as it was
    assert runs(hub, loan(hub, yard(hub))) == [("equipment-loan", "running")]


def test_neither_part_is_approved_alone_and_neither_author_approves(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    tid = propose(hub, server, FLOW, who="rana").removeprefix("/define/together/")
    with pytest.raises(Invalid, match="proposed together with a workflow specification"):
        hub.approve_workflow(M(hub, "amara"), "equipment-loan", 1)
    with pytest.raises(Denied, match="proposed together with the Lend equipment workflow"):
        hub.approve_record(M(hub, "amara"), STANDARD, approved.IN_FORCE)
    page = call(server, "GET", f"/records/{STANDARD}", token(hub, "amara"))[1]
    assert f'href="/define/together/{tid}">Approve them together</a>' in page
    with pytest.raises(Denied, match="does not approve it"):
        hub.approve_together(M(hub, "rana"), tid)
    assert statuses(hub, tid) == ["proposed"] and state(hub) == approved.REVIEW


def test_whoever_wrote_the_specification_s_line_does_not_approve_either(hub):
    in_force(hub, ("type", BARE))
    tid = hub.propose_together(M(hub, "rana"), [{"kind": "workflow", "id": "equipment-loan", "source": json.dumps(FLOW)}],
                               naming=STANDARD)["together"]
    hub.db.workflow_versions.update({"together": tid}, {"$set": {"author": "jo"}})   # (as if another had written the workflow)
    with pytest.raises(Denied, match="does not approve it"):
        hub.approve_together(M(hub, "rana"), tid)


@pytest.mark.parametrize("by", ["jo", "amara"], ids=["taken back", "declined"])
def test_withdrawn_or_declined_the_specification_says_what_is_in_force(hub, server, by):  # noqa: F811
    in_force(hub, ("type", BARE))
    tid = propose(hub, server, FLOW).removeprefix("/define/together/")
    hub.withdraw(M(hub, by), "workflow", "equipment-loan", 1, "not yet")
    assert statuses(hub, tid) == ["withdrawn"] and state(hub) == approved.DRAFT
    assert own(hub.records.read(*STANDARD.split("/")).get("workflows")) == [] == lines(hub)
    propose(hub, server, {**FLOW, "title": "Lend tools"})   # and the next one finds it free
    assert state(hub) == approved.REVIEW


def test_a_specification_sent_back_and_changed_is_not_approved_with_it(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    tid = propose(hub, server, FLOW).removeprefix("/define/together/")
    hub.move_record(M(hub, "amara"), STANDARD, approved.DRAFT, comment="not so")
    hub.update_record(M(hub, "amara"), STANDARD, {"about": "Changed."})
    with pytest.raises(Invalid, match="changed since it was proposed"):
        hub.approve_together(M(hub, "rana"), tid)
    assert statuses(hub, tid) == ["proposed"] and hub.versions("equipment-loan")[0]["status"] == "proposed"
    assert "changed since it was proposed" in call(server, "GET", f"/define/together/{tid}", token(hub, "rana"))[1]


def test_a_specification_somebody_else_is_changing_is_not_offered(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    hub.move_record(M(hub, "amara"), STANDARD, approved.DRAFT)
    hub.update_record(M(hub, "amara"), STANDARD, {"about": "Changing."})   # only its words: that would go in with ours
    assert not check(server, token(hub, "jo"), FLOW)["unnamed"]["choices"]
    assert "cannot be changed with this workflow now" in propose(hub, server, FLOW)


def test_where_records_there_follow_another_it_is_named_on_the_specification_s_page(hub, server):  # noqa: F811
    asked = {**NAMED, "workflow": {"id": "lend-by-post", "when": "record.status == 'asked'"}}
    in_force(hub, ("type", BARE), ("workflow", OTHER), ("type", asked))
    jo = token(hub, "jo")
    assert check(server, jo, FLOW)["unnamed"]["choices"]   # no record there yet
    ref = loan(hub, yard(hub))
    said = check(server, jo, FLOW)["unnamed"]
    used = bool(specifications.spaces_using(hub, STANDARD))
    if not used:   # a space that names no workflow specification is on the usual: Standard sets up none of them
        assert said["choices"]
        return
    assert not said["choices"] and said["href"] == f"/records/{STANDARD}" and "name it on the page of" in said["says"]
    assert "cannot be changed with this workflow now" in propose(hub, server, FLOW)
    assert runs(hub, ref) == [("lend-by-post", "running")]


def test_a_type_that_names_another_keeps_it_where_no_specification_names_one(hub, server):  # noqa: F811
    asked = {**NAMED, "workflow": {"id": "lend-by-post", "when": "record.status == 'asked'"}}
    in_force(hub, ("type", BARE), ("workflow", OTHER), ("type", asked))
    said = check(server, token(hub, "jo"), FLOW)["unnamed"]["says"]
    assert said == f"{NONE} Elsewhere equipment loans follow Lend by post, which the Equipment loan record type still names."


def test_it_is_not_said_of_a_workflow_that_needs_no_naming(hub, server):  # noqa: F811
    in_force(hub, ("type", NAMED), ("workflow", FLOW))
    jo = token(hub, "jo")
    assert check(server, jo, FLOW)["unnamed"] is None
    beside = copy.deepcopy(OTHER)   # its stops are its own: it moves no loan
    for old, new in (("asked", "ringing"), ("lent", "rung"), ("back", "over")):
        beside = json.loads(json.dumps(beside).replace(f'"{old}"', f'"{new}"'))
    assert check(server, jo, beside)["unnamed"] is None
    assert check(server, jo, OTHER)["unnamed"]["choices"]   # this one moves it
    in_force(hub, ("type", BARE))
    assert check(server, jo, beside)["unnamed"]["choices"]   # nothing starts it: no trigger of its own, and nothing names it
    assert check(server, jo, {**beside, "trigger": {"schedule": "daily 09:00"}})["unnamed"] is None
    assert check(server, jo, {**FLOW, "record": "Nothing"})["unnamed"] is None


def test_it_is_said_to_a_policy_owner_whose_groups_do_not_read_its_records(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    jo = token(hub, "jo")
    assert not hub.may_read(hub.member("jo"), "EquipmentLoan")
    code, page = call(server, "GET", "/define/types/EquipmentLoan", jo)   # what a type says is no secret: its page tells them
    assert code == 200 and "Due back" in page
    assert check(server, jo, FLOW)["unnamed"]["choices"]


def test_a_type_whose_scope_record_chooses_the_workflow_is_offered_nothing(hub, server):  # noqa: F811
    desk = {"id": "LoanDesk", "label": "Loan desk", "plural": "Loan desks", "scheme": "workshop-service", "title": "{name}",
            "field": [{"name": "name", "label": "Name", "required": True},
                      {"name": "way", "label": "Way of lending", "type": "choice", "choices": ["lend-by-post", "lend-in-person"]}]}
    scoped = {**LOAN, "workflow": {"id": "lend-by-post", "from": "desk.way"}, "field": [
        *LOAN["field"], {"name": "desk", "label": "Desk", "type": "reference", "target": ["LoanDesk"]}]}
    person = {**OTHER, "id": "lend-in-person", "title": "Lend in person"}
    in_force(hub, ("type", desk), ("type", LOAN), ("workflow", OTHER), ("workflow", person), ("type", scoped))
    jo = token(hub, "jo")
    assert check(server, jo, FLOW)["unnamed"] == {"choices": [], "href": "", "link": "Workflow specifications", "says": (
        "Which workflow equipment loans follow is chosen by their desk: add this one to its choices.")}
    assert [check(server, jo, x)["unnamed"] for x in (OTHER, person)] == [None, None]   # the desks may choose either
    assert "cannot be changed with this workflow now" in propose(hub, server, FLOW)
    assert hub.versions("equipment-loan") == []


def test_a_problem_in_either_proposes_nothing_and_the_editor_says_it(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    before = kept(hub)
    bad = copy.deepcopy(FLOW)
    bad["state"][0]["work"][0]["due"] = "soon"
    page = propose(hub, server, bad, who="amara")
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S)[1])
    assert boot["problems"][0].startswith("step lend: due is a duration") and 'value="to lend tools"' in page
    assert boot["data"]["state"] == bad["state"]
    page = propose(hub, server, FLOW, spec="WorkflowSpecification/nothing")
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S)[1])
    assert "cannot be changed with this workflow now" in boot["problems"][0]
    assert kept(hub)[0] == before[0] and state(hub) == approved.IN_FORCE


def test_the_text_alone_offers_it_too(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE), ("workflow", FLOW))
    page = call(server, "GET", "/workflows/equipment-loan/edit?plain=1", token(hub, "jo"))[1]
    assert NONE in page and 'name="both" value="1">Propose it and name it in a workflow specification</button>' in page
    in_force(hub, ("type", NAMED))
    page = call(server, "GET", "/workflows/equipment-loan/edit?plain=1", token(hub, "jo"))[1]
    assert NONE not in page and 'name="both"' not in page


OFFER = "document.querySelector('#wf-propose .wf-naming')"


def written(page):
    """The workflow written in the Text tab, and back to the diagram, where the button comes."""
    page.click("#wf-editor [data-tab=toml]")
    page.until("!document.querySelector('#wf-text').hidden")
    page.run(f"(() => {{ const t = document.querySelector('#wf-toml'); t.value = {json.dumps(json.dumps(FLOW))}; "
             "t.dispatchEvent(new Event('input', { bubbles: true })); })()")
    page.click("#wf-editor [data-tab=visual]")
    page.until(f"!{OFFER}.hidden && document.querySelector('#wf-status').textContent.includes('No workflow specification names it')")


def press(page):
    page.click("#wf-propose [name=note]")
    page.type("to lend tools")
    page.click("#wf-propose [name=both]")


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("window,touch", [((1440, 900), False), ((390, 844), True)], ids=["desk", "phone"])
def test_the_editor_offers_it_as_the_workflow_is_edited_and_the_press_leads_to_the_whole_change(hub, window, touch):
    in_force(hub, ("type", BARE))
    with editing(hub, window=window, touch=touch) as page:
        page.until(READY)
        assert page.run(f"{OFFER}.offsetParent === null")   # about the main type, not a loan
        written(page)
        assert page.run(f"document.documentElement.scrollWidth <= {window[0]}")
        assert page.run(f"{OFFER}.querySelector('label').offsetParent === null")   # one specification: nothing to choose
        press(page)
        page.until("location.pathname.startsWith('/define/together/') && document.querySelector('#decide')")
        assert page.run("document.querySelector('h1').textContent") == (
            "A change to the Lend equipment workflow and a workflow specification")
        assert page.run("document.querySelector('#named').textContent.includes('Equipment loans follow the Lend equipment workflow')")


@pytest.mark.integration   # a browser
def test_a_refusal_comes_back_in_the_editor_with_the_button_still_there(hub):
    in_force(hub, ("type", BARE))
    with editing(hub) as page:
        page.until(READY)
        written(page)
        hub.move_record(M(hub, "amara"), STANDARD, approved.DRAFT)   # somebody else begins a change of it meanwhile
        hub.update_record(M(hub, "amara"), STANDARD, {"about": "Changing."})
        press(page)
        page.until("document.querySelector('#wf-status .ed-problems li')")
        assert "cannot be changed with this workflow now" in page.run("document.querySelector('#wf-status .ed-problems').textContent")
        assert page.run("document.querySelector('#wf-propose [name=note]').value === 'to lend tools'")


def test_after_a_decline_whoever_declined_it_may_still_approve_the_next_one(hub, server):  # noqa: F811
    """Two policy owners: the draft that the decline leaves says what is in force, so whoever declined has written nothing of it."""
    in_force(hub, ("type", BARE))
    assert sorted(m["id"] for m in hub.db.members.find({}) if m["kind"] == "person" and hub.is_policy_owner(M(hub, m["id"]))) == ["amara", "rana"]
    for n in range(2):   # and again
        propose(hub, server, {**FLOW, "title": f"Lend equipment {n}"}, who="rana")
        ((_, row),) = hub.rows_together(hub.db.workflow_versions.find_one({"status": "proposed"})["together"])
        hub.withdraw(M(hub, "amara"), "workflow", "equipment-loan", row["version"], "not yet")
    tid = propose(hub, server, FLOW, who="rana").removeprefix("/define/together/")
    assert hub.revision_authors(STANDARD) == {"rana"}
    hub.approve_together(M(hub, "amara"), tid)
    assert state(hub) == approved.IN_FORCE


def test_a_change_set_back_and_made_again_is_still_its_first_writer_s(hub):
    in_force(hub, ("type", BARE))
    amara, rana = M(hub, "amara"), M(hub, "rana")
    was, about = (hub.records.read(*STANDARD.split("/"))[k] for k in ("name", "about"))
    hub.move_record(amara, STANDARD, approved.DRAFT)
    hub.update_record(amara, STANDARD, {"about": "Mine."})
    hub.update_record(amara, STANDARD, {"about": about})   # set back: it says what is approved
    assert hub.revision_authors(STANDARD) == set()
    hub.update_record(rana, STANDARD, {"name": f"{was} of ours"})
    assert hub.revision_authors(STANDARD) == {"rana"}
    hub.update_record(rana, STANDARD, {"name": was, "about": "Mine."})   # what amara wrote, put back by another
    assert hub.revision_authors(STANDARD) == {"amara", "rana"}


def test_somebody_who_may_not_edit_the_specification_declines_all_of_it(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    tid = propose(hub, server, FLOW).removeprefix("/define/together/")
    say_access(hub, specifications.SCHEME, {"edit": ["document-author"]})   # amara declines proposals and writes no specification
    assert not hub.may(M(hub, "amara"), "edit", STANDARD)
    hub.withdraw(M(hub, "amara"), "workflow", "equipment-loan", 1, "not yet")
    assert statuses(hub, tid) == ["withdrawn"] and state(hub) == approved.DRAFT and lines(hub) == []
    assert hub.revision_authors(STANDARD) == set()
