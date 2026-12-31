"""The workflow editor's "Propose both" (issue #448, P5): when the record type a workflow is about does not name it, the editor
says so, with what naming it changes, and proposes the workflow and the type naming it as one change. Walked on the equipment
loan of tests/test_check_together.py."""
import copy
import json
import re
from urllib.parse import urlencode

import pytest

from conftest import M
from nova import remarks
from nova.web.server import App
from test_check_together import FLOW, LOAN, in_force, kept
from test_propose_together import statuses
from test_web import call, server, token  # noqa: F401 - server is a fixture
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on
from test_workflow_editor_in_browser import READY, editing

BARE = {k: v for k, v in LOAN.items() if k != "workflow"}   # a type that names no workflow
BARE["lifecycle"] = {**LOAN["lifecycle"], "transition": [{"from": ["asked"], "to": "lent"}, {"from": ["lent"], "to": "back"}]}
OTHER = {**copy.deepcopy(FLOW), "id": "lend-by-post", "title": "Lend by post"}


def check(server, who, flow) -> dict:  # noqa: F811
    code, reply = call(server, "POST", "/api/workflows/check", who, body={"model": flow})
    assert code == 200
    return json.loads(reply)


def propose(hub, server, flow, who="jo", **more):  # noqa: F811
    """The editor's form posted with "Propose both", and where it leads (``Location``), or the page that came back."""
    app = App(hub, dev=True)
    body = urlencode({"source": "", "model": json.dumps(flow), "note": "to lend tools", "both": "1", **more})
    code, headers, page = app.handle("POST", "/workflows/propose", {
        "cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}, body.encode())
    return headers["Location"] if code == 303 else page.decode()


def test_a_type_that_names_no_workflow_is_changed_with_it_and_approved_once(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    got = check(server, token(hub, "jo"), FLOW)
    assert got["ok"] and got["unnamed"] == {"both": True, "says": (
        "The Equipment loan record type names no workflow, so its records do not follow this one. Propose both changes the type "
        "to name it, and one approval puts the two in force.")}
    where = propose(hub, server, FLOW)
    tid = where.removeprefix("/define/together/")
    (loan, flow) = [row for _, row in hub.rows_together(tid)]
    assert remarks.raw(loan["source"]) == {**BARE, "workflow": "equipment-loan"}
    assert remarks.raw(flow["source"]) == {k: v for k, v in FLOW.items() if v}   # as the diagram writes it: no empty trigger
    assert loan["author"] == flow["author"] == "jo" and loan["note"] == flow["note"] == "to lend tools"
    page = call(server, "GET", where, token(hub, "amara"))[1]
    assert "Its records follow the equipment-loan workflow." in page
    hub.approve_together(M(hub, "amara"), tid)
    assert statuses(hub, tid) == ["active"] * 2 and check(server, token(hub, "jo"), FLOW)["unnamed"] is None
    rec = hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "ladder"})
    run = hub.db.runs.find_one({"record": f"EquipmentLoan/{rec['id']}"})
    assert run["workflow_id"] == "equipment-loan" and run["status"] == "running"


def test_a_type_that_names_another_says_that_only_new_records_follow_this_one_and_so_it_is(hub, server):  # noqa: F811
    asked = {**LOAN, "workflow": {"id": "lend-by-post", "when": "record.status == 'asked'"}}
    in_force(hub, ("type", asked), ("workflow", OTHER))
    rec = hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "ladder"})
    says = check(server, token(hub, "jo"), FLOW)["unnamed"]["says"]
    assert says == ("The Equipment loan record type names another workflow, Lend by post. If you propose both, new equipment loans "
                    "follow this one instead. Those made before keep Lend by post, and its open work on them goes on.")
    tid = propose(hub, server, FLOW).removeprefix("/define/together/")
    loan = remarks.raw(hub.rows_together(tid)[0][1]["source"])
    assert loan["workflow"] == {"id": "equipment-loan", "when": "record.status == 'asked'"}   # when it starts one is as it was
    page = call(server, "GET", f"/define/together/{tid}", token(hub, "amara"))[1]   # and whoever signs reads it too
    assert ("New equipment loans follow the equipment-loan workflow instead of the lend-by-post workflow. The one equipment loan "
            "there is keeps lend-by-post, and any open work goes on.") in page
    hub.approve_together(M(hub, "amara"), tid)
    new = hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "drill"})
    assert [[(r["workflow_id"], r["status"]) for r in hub.db.runs.find({"record": f"EquipmentLoan/{x['id']}"})] for x in (rec, new)] \
        == [[("lend-by-post", "running")], [("equipment-loan", "running")]]


def test_it_is_not_said_of_a_workflow_that_needs_no_naming(hub, server):  # noqa: F811
    in_force(hub, ("type", LOAN), ("workflow", FLOW))
    jo = token(hub, "jo")
    assert check(server, jo, FLOW)["unnamed"] is None
    beside = copy.deepcopy(OTHER)   # its stops are its own: it moves no loan
    for old, new in (("asked", "ringing"), ("lent", "rung"), ("back", "over")):
        beside = json.loads(json.dumps(beside).replace(f'"{old}"', f'"{new}"'))
    assert check(server, jo, beside)["unnamed"] is None
    assert check(server, jo, OTHER)["unnamed"]["both"]   # this one moves it
    in_force(hub, ("type", BARE))
    assert check(server, jo, beside)["unnamed"]["both"]   # nothing starts it: no trigger of its own, and no type names it
    assert check(server, jo, {**beside, "trigger": {"schedule": "daily 09:00"}})["unnamed"] is None
    assert check(server, jo, {**FLOW, "record": "Nothing"})["unnamed"] is None


def test_it_is_said_to_a_policy_owner_whose_groups_do_not_read_its_records(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE))
    jo = token(hub, "jo")
    assert not hub.may_read(hub.member("jo"), "EquipmentLoan")
    code, page = call(server, "GET", "/define/types/EquipmentLoan", jo)   # what a type says is no secret: its page tells them
    assert code == 200 and "Due back" in page
    assert check(server, jo, FLOW)["unnamed"]["both"]


def test_a_type_whose_scope_record_chooses_the_workflow_is_not_changed(hub, server):  # noqa: F811
    desk = {"id": "LoanDesk", "label": "Loan desk", "plural": "Loan desks", "scheme": "workshop-service", "title": "{name}",
            "field": [{"name": "name", "label": "Name", "required": True},
                      {"name": "way", "label": "Way of lending", "type": "choice", "choices": ["lend-by-post", "lend-in-person"]}]}
    scoped = {**LOAN, "workflow": {"id": "lend-by-post", "from": "desk.way"}, "field": [
        *LOAN["field"], {"name": "desk", "label": "Desk", "type": "reference", "target": ["LoanDesk"]}]}
    person = {**OTHER, "id": "lend-in-person", "title": "Lend in person"}
    in_force(hub, ("type", desk), ("type", LOAN), ("workflow", OTHER), ("workflow", person), ("type", scoped))
    jo = token(hub, "jo")
    assert check(server, jo, FLOW)["unnamed"] == {"both": False, "says": (
        "Which workflow equipment loans follow is chosen by their desk: add this one to its choices.")}
    assert [check(server, jo, x)["unnamed"] for x in (OTHER, person)] == [None, None]   # the desks may choose either
    assert propose(hub, server, FLOW) == "/workflows/equipment-loan#v1"


def test_a_type_that_names_it_by_now_is_left_as_it_is(hub, server):  # noqa: F811
    in_force(hub, ("type", LOAN))
    assert propose(hub, server, FLOW) == "/workflows/equipment-loan#v1"
    assert len(hub.definition_versions("type", "EquipmentLoan")) == 1


def test_a_problem_in_either_proposes_nothing_and_the_editor_says_it_once(hub, server):  # noqa: F811
    named = {**BARE, "lifecycle": {**BARE["lifecycle"], "labels": {"lent": "Out"}}}
    in_force(hub, ("type", named))
    before = kept(hub)
    bad = copy.deepcopy(FLOW)
    bad["state"][0]["work"][0]["due"] = "soon"
    for flow, said in ((bad, ["step lend: due is a duration"]), (FLOW, ["lifecycle.labels: 'lent' is a state of the equipment-loan"])):
        page = propose(hub, server, flow, who="amara")   # who may read the type, so its problem links to its page
        boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S)[1])
        assert [p[:len(s)] for p, s in zip(boot["problems"], said, strict=True)] == said
        assert boot["data"]["state"] == flow["state"] and 'value="to lend tools"' in page
        assert boot["unnamed"] is None if flow is bad else boot["unnamed"]["both"]   # one that cannot be read has its own problems first
        assert boot["places"][0] == ({"at": ["work", 0, 0], "field": "due"} if flow is bad else
                                     {"type": "EquipmentLoan", "href": "/define/types/EquipmentLoan"})
    assert kept(hub) == before


def test_the_text_alone_offers_it_too(hub, server):  # noqa: F811
    in_force(hub, ("type", BARE), ("workflow", FLOW))
    page = call(server, "GET", "/workflows/equipment-loan/edit?plain=1", token(hub, "jo"))[1]
    assert "record type names no workflow" in page and '<button class="secondary" name="both" value="1">Propose both</button>' in page
    in_force(hub, ("type", LOAN))
    page = call(server, "GET", "/workflows/equipment-loan/edit?plain=1", token(hub, "jo"))[1]
    assert "names no workflow" not in page and 'name="both"' not in page


OFFER = "document.querySelector('#wf-propose [name=both]')"


def written(page):
    """The workflow written in the Text tab, and back to the diagram, where the button comes."""
    page.click("#wf-editor [data-tab=toml]")
    page.until("!document.querySelector('#wf-text').hidden")
    page.run(f"(() => {{ const t = document.querySelector('#wf-toml'); t.value = {json.dumps(json.dumps(FLOW))}; "
             "t.dispatchEvent(new Event('input', { bubbles: true })); })()")
    page.click("#wf-editor [data-tab=visual]")
    page.until(f"!{OFFER}.hidden && document.querySelector('#wf-status .ed-type').textContent.includes('names no workflow')")


def press_both(page):
    page.click("#wf-propose [name=note]")
    page.type("to lend tools")
    page.click("#wf-propose [name=both]")


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("window,touch", [((1440, 900), False), ((390, 844), True)], ids=["desk", "phone"])
def test_the_editor_offers_it_as_the_workflow_is_edited_and_the_press_leads_to_the_whole_change(hub, window, touch):
    in_force(hub, ("type", BARE))
    with editing(hub, window=window, touch=touch) as page:
        page.until(READY)
        assert page.run(f"{OFFER}.hidden && !document.querySelector('#wf-status .ed-type')")   # about the main type, not a loan
        written(page)
        assert page.run(f"document.documentElement.scrollWidth <= {window[0]}")
        press_both(page)
        page.until("location.pathname.startsWith('/define/together/') && document.querySelector('#decide')")
        assert page.run("document.querySelector('h1').textContent") == (
            "A change to the Equipment loan record type and the Lend equipment workflow")
        assert page.run("document.querySelector('#type-EquipmentLoan .type-preview').textContent.includes('Asked for')")


@pytest.mark.integration   # a browser
def test_a_problem_of_the_type_comes_back_in_the_editor_with_the_button_still_there(hub):
    in_force(hub, ("type", {**BARE, "lifecycle": {**BARE["lifecycle"], "labels": {"lent": "Out"}}}))
    with editing(hub) as page:
        page.until(READY)
        written(page)
        press_both(page)
        page.until("document.querySelector('#wf-status .ed-problems li')")   # the page came back: it says them without asking again
        assert "'lent' is a state of the equipment-loan" in page.run("document.querySelector('#wf-status .ed-problems').textContent")
        assert page.run(f"!{OFFER}.hidden && document.querySelector('#wf-propose [name=note]').value === 'to lend tools'")
