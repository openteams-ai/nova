"""Who may do what, as lists of groups, changed on the Access tab of a record type and of a workflow (nova/access_edit.py,
nova/web/access_pages.py): a change is proposed by one policy owner and takes effect only when another approves it, signed.
The boatyard (una and finn own policy; bo and mel do not; yard-agent is an agent) is the organization."""

import urllib.parse

import pytest

from conftest import kept_by_schemes, M
from nova import pack as packmod
from nova.hub import Denied, Invalid
from test_core_is_neutral import yard as built_yard  # noqa: F401

FORM = {"content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def yard(built_yard, monkeypatch):  # noqa: F811
    """The boatyard where a type still goes by its scheme: what is tried here is how a scheme's lists are changed."""
    kept_by_schemes(built_yard[0], monkeypatch)
    return built_yard


def _as(mid):
    return {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", **FORM}


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def _get(app, mid, path):
    return app.handle("GET", path, _as(mid), b"")


def _post(app, mid, path, pairs):
    return app.handle("POST", path, _as(mid), urllib.parse.urlencode(pairs).encode())


def _lists(hub, sid="yardwork"):
    return hub.scheme_lists(sid)


# ------------------------------------------------------------------------------------------ the lists as they stand
def test_a_schemes_lists_are_read_from_the_tuples_the_organizations_access_wrote(yard):  # noqa: F811
    hub, _ = yard
    lists = _lists(hub)
    assert lists["edit"] == ["dock-office", "online-desk", "shipwright", "yard-lead"] == lists["create"] == lists["move"]
    assert lists["delete"] == lists["edit"]
    assert hub.scheme_viewers("berths") == ["dock-office", "shipwright", "yard-lead"]
    assert hub.types_of_scheme("yardwork") == ["Job"]
    wf = hub.workflow_lists("yard-job")
    assert wf["start"] == ["dock-office", "online-desk", "yard-lead"]
    assert {x["id"] for x in wf["exits"]} >= {"estimated", "go-ahead", "drop", "finished"}
    assert hub.organization_lists()["policy_owner"] == ["yard-lead"]


# ------------------------------------------------------------------------------------------ a change waits for a second policy owner
def test_a_change_to_a_schemes_lists_waits_for_a_second_policy_owner_and_then_takes_effect(yard):  # noqa: F811
    hub, _ = yard
    una, finn, bo, mel = M(hub, "una"), M(hub, "finn"), M(hub, "bo"), M(hub, "mel")
    assert bo["roles"] == ["shipwright"] and hub.allowed(bo, "edit", ("type", "Job"))
    new = {**_lists(hub), "edit": ["yard-lead"], "delete": ["yard-lead"]}
    with pytest.raises(Denied):
        hub.propose_access(bo, ("scheme", "yardwork"), new)             # only a policy owner proposes
    row = hub.propose_access(una, ("scheme", "yardwork"), new, "tighten editing")
    assert row["status"] == "proposed" and row["key"] == "scheme:yardwork" and row["payload"]["lists"].keys() == {"edit", "delete"}
    assert _lists(hub)["edit"] != ["yard-lead"]                           # nothing is in force until another approves
    shipwright = bo
    with pytest.raises(Denied):
        hub.approve_policy(una, "access", "scheme:yardwork", row["version"])   # not by who proposed it
    assert any("who may do what" in w["what"].lower() or "access to" in w["what"] for w in hub.waiting_approvals(finn))
    hub.approve_policy(finn, "access", "scheme:yardwork", row["version"])
    assert _lists(hub)["edit"] == ["yard-lead"] and _lists(hub)["create"] != ["yard-lead"]
    assert not hub.allowed(shipwright, "edit", ("type", "Job"))
    signed = hub.db.events.find_one({"action": "policy.approved", "subject": "policy:access:scheme:yardwork"})
    assert signed["actor"] == "finn" and signed["data"]["asked_by"] == "una"
    assert hub.db.events.find_one({"action": "access.changed"})["data"]["after"]["scheme:yardwork#editor"] == ["yard-lead"]
    assert hub.policy_history("access", "scheme:yardwork")[0]["status"] == "active"
    wider = hub.propose_access(una, ("scheme", "yardwork"), {"view": ["everyone"]})        # a group added is written too
    hub.approve_policy(finn, "access", "scheme:yardwork", wider["version"])
    assert _lists(hub)["view"] == ["everyone"] and hub.allowed(M(hub, "mel"), "view", ("type", "Job"))


def test_a_proposal_is_checked_when_it_is_made_and_nothing_to_change_is_refused(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    with pytest.raises(Invalid, match="nothing to propose"):
        hub.propose_access(una, ("scheme", "yardwork"), _lists(hub))
    with pytest.raises(Invalid, match="no group nobody-here"):
        hub.propose_access(una, ("scheme", "yardwork"), {"edit": ["nobody-here"]})
    with pytest.raises(Invalid, match="no access scheme"):
        hub.propose_access(una, ("scheme", "nothing"), {"edit": ["yard-lead"]})
    with pytest.raises(Invalid, match="not named in the organization"):
        hub.propose_access(una, ("organization",), {"policy_owner": ["everyone"]})


def test_a_newer_proposal_replaces_one_still_waiting_and_a_withdrawn_one_does_nothing(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    first = hub.propose_access(una, ("scheme", "yardwork"), {"delete": ["yard-lead"]})
    second = hub.propose_access(una, ("scheme", "yardwork"), {"delete": ["yard-lead", "dock-office"]})
    assert second["version"] == first["version"] + 1
    with pytest.raises(Invalid):
        hub.approve_policy(finn, "access", "scheme:yardwork", first["version"])
    hub.withdraw_policy(una, "access", "scheme:yardwork", second["version"])
    assert _lists(hub)["delete"] == ["dock-office", "online-desk", "shipwright", "yard-lead"]


def test_the_words_of_a_proposal_say_each_list_as_it_will_be_and_what_nobody_may_do_then(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    row = hub.propose_access(una, ("scheme", "yardwork"), {"delete": [], "edit": ["everyone"]})
    lines = hub.policy_words(row)["lines"]
    assert any(l.startswith("Who may delete Yard jobs records: nobody (now ") for l in lines)
    assert any("Nobody may delete Yard jobs records: its delete list names no group." in l for l in lines)
    assert any("Everyone may edit Yard jobs records" in l for l in lines)
    assert hub.policy_words(row)["title"] == "Change who may do what with Yard jobs records"


# ------------------------------------------------------------------------------------------ a workflow's start and exits
def test_a_workflows_start_and_exit_lists_change_by_approval_and_decide_who_may_start_and_take_them(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    desk = next(m for m in hub.members("person") if "dock-office" in m["roles"] and "yard-lead" not in m["roles"])
    assert hub.allowed(desk, "start", ("workflow", "yard-job"))
    row = hub.propose_access(una, ("workflow", "yard-job"), {"start": ["yard-lead"], "exits": {"drop": ["yard-lead"]}})
    assert row["payload"]["start"] == ["yard-lead"] and row["payload"]["exits"] == {"drop": ["yard-lead"]}
    assert hub.allowed(desk, "start", ("workflow", "yard-job"))             # not yet
    hub.approve_policy(finn, "access", "workflow:yard-job", row["version"])
    assert hub.workflow_lists("yard-job")["start"] == ["yard-lead"]
    assert not hub.allowed(desk, "start", ("workflow", "yard-job"))
    assert not hub.allowed(desk, "take", ("exit", "yard-job", "drop")) and hub.allowed(una, "take", ("exit", "yard-job", "drop"))
    assert {x["id"]: x["groups"] for x in hub.workflow_lists("yard-job")["exits"]}["drop"] == ["yard-lead"]
    with pytest.raises(Invalid, match="no exit nowhere"):
        hub.propose_access(una, ("workflow", "yard-job"), {"exits": {"nowhere": ["yard-lead"]}})


def test_a_start_list_changed_here_survives_the_workflow_being_read_again(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_access(una, ("workflow", "yard-job"), {"start": ["yard-lead"]})
    hub.approve_policy(finn, "access", "workflow:yard-job", row["version"])
    hub._sync_starters(hub.workflow("yard-job")[0])         # a new version of the workflow is put in force
    assert hub.workflow_lists("yard-job")["start"] == ["yard-lead"]


def test_what_was_changed_here_is_put_back_after_the_pack_writes_its_lists_again(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_access(una, ("scheme", "yardwork"), {"delete": ["yard-lead"]})
    hub.approve_policy(finn, "access", "scheme:yardwork", row["version"])
    fresh = packmod.load(str(hub.pack.dir), run_code=False, run_modules=False)   # an upgrade reads the pack's files again
    hub.authz.write(hub._grant_tuples(fresh))                # and writes what they say
    assert _lists(hub)["delete"] != ["yard-lead"]
    assert hub.keep_access_lists() is True
    assert _lists(hub)["delete"] == ["yard-lead"] and hub.keep_access_lists() is False


# ------------------------------------------------------------------------------------------ the organization's lists
def test_the_organizations_lists_change_by_approval_and_never_give_an_agent_a_power(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_access(una, ("organization",), {"break_glass": ["dock-office"]})
    hub.approve_policy(finn, "access", "organization", row["version"])
    assert hub.organization_lists()["break_glass"] == ["dock-office"]
    more = hub.propose_access(una, ("organization",), {"policy_owner": ["yard-lead", "dock-office"]})
    mel = M(hub, "mel")
    assert not hub.is_policy_owner(mel)
    hub.approve_policy(finn, "access", "organization", more["version"])
    assert hub.is_policy_owner(M(hub, "mel")) and hub.organization_lists()["policy_owner"] == ["dock-office", "yard-lead"]
    far = hub.propose_access(una, ("organization",), {"member_admin": ["yard-lead", "shipwright"]})   # the agent is in it
    with pytest.raises(Invalid, match="only a person"):
        hub.approve_policy(finn, "access", "organization", far["version"])


# ------------------------------------------------------------------------------------------ on the pages
def test_a_record_type_has_no_access_tab_and_its_page_lists_the_permission_specifications_that_name_it(yard):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    for who in ("mel", "una"):
        code, headers, _ = _get(app, who, "/define/types/Job/access")   # an address from before
        assert code == 303 and dict(headers).get("Location") == "/define/types/Job"
        code, _, page = _get(app, who, "/define/types/Job")
        assert code == 200 and b'href="/define/types/Job/access"' not in page and b"Propose this change" not in page
    assert b'href="/records/PermissionSpecification/standard"' in _get(app, "una", "/define/types/Job")[2]


def test_a_change_proposed_on_the_tab_waits_on_the_page_and_the_second_owner_approves_it_there(yard):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    pairs = [("view", g) for g in ("dock-office", "yard-lead")] + [("create", "yard-lead"), ("edit", "yard-lead"),
                                                                    ("delete", "yard-lead"), ("move", "yard-lead"),
                                                                    ("note", "only the lead edits")]
    hub.propose_access(M(hub, "una"), ("scheme", "yardwork"), {a: [g for x, g in pairs if x == a] for a in ("view", "create", "edit", "delete", "move")},
                       "only the lead edits")
    code, _, page = _get(app, "una", "/define/types/Job")
    assert code == 200 and b"Waiting for approval" in page and b"Approve and sign" not in page
    assert b"You proposed it: another policy owner approves it, or you alone, as the organization's owner" in page
    assert hub.scheme_lists("yardwork")["edit"] != ["yard-lead"]
    code, _, page = _get(app, "finn", "/define/types/Job")
    assert b"Approve and sign" in page and b"Who may edit Yard jobs records: Yard lead" in page and b"Proposed by Una" in page
    code, headers, _ = _post(app, "finn", "/settings/policy/approve", [("kind", "access"), ("key", "scheme:yardwork"), ("version", "1")])
    assert code == 303 and str(dict(headers).get("Location", "")).split("?")[0].endswith("/define/types/Job")
    assert hub.scheme_lists("yardwork")["edit"] == ["yard-lead"]


def test_lists_as_they_are_are_nothing_to_propose_and_a_person_who_is_no_owner_is_refused(yard):  # noqa: F811
    hub, _ = yard
    with pytest.raises(Invalid, match="nothing to propose"):
        hub.propose_access(M(hub, "una"), ("scheme", "yardwork"), hub.scheme_lists("yardwork"))
    with pytest.raises(Denied):
        hub.propose_access(M(hub, "mel"), ("scheme", "yardwork"), {"edit": ["yard-lead"]})


def test_no_record_type_s_page_says_a_scheme_or_takes_a_list(yard):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    said = (b"Access scheme", b"own access", b"Propose this change", b'/access"', b"/access/own")
    for tid in hub.record_types():
        code, _, page = _get(app, "una", f"/define/types/{tid}")
        main = page.partition(b"<main")[2]
        assert code == 200 and not [x for x in said if x in main], tid
    for path in ("/define/types/new", "/define/types/Job/edit"):
        code, _, page = _get(app, "una", path)
        assert code == 200 and not [x for x in said if x in page.partition(b"<main")[2]], path
    for path in ("/define/types/Job/access", "/define/types/Job/access/own"):
        assert _post(app, "una", path, [("edit", "yard-lead")])[0] in (404, 405)
    assert not hub.policy_waiting()


def test_a_workflows_access_tab_lists_start_and_each_exit_and_proposes_a_change(yard):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    assert _get(app, "mel", "/workflows/yard-job/access")[0] == 403
    assert b'href="/workflows/yard-job/access"' not in _get(app, "mel", "/workflows/yard-job")[2]
    code, _, page = _get(app, "una", "/workflows/yard-job/access")
    assert code == 200 and b"Start" in page and b"Exit from To agree: Go ahead" in page and b"Exit from To agree: Drop the job" in page
    code, _, page = _get(app, "una", "/workflows/yard-job/access")
    assert b'name="start" value="yard-lead" checked' in page and b'name="exit:go-ahead"' in page
    code, _, wf = _get(app, "una", "/workflows/yard-job")
    assert b'href="/workflows/yard-job/access"' in wf
    pairs = [("start", "yard-lead"), ("exit:drop", "yard-lead"), ("note", "")]
    code, _, page = _post(app, "una", "/workflows/yard-job/access", pairs)
    assert code == 200 and b"Waiting for approval" in page and b"Who may start Yard job: Yard lead" in page
    code, _, _ = _post(app, "finn", "/settings/policy/approve", [("kind", "access"), ("key", "workflow:yard-job"), ("version", "1")])
    assert code == 303 and hub.workflow_lists("yard-job")["start"] == ["yard-lead"]
    code, _, page = _post(app, "una", "/workflows/yard-job/access", [("start", "yard-lead"), ("exit:drop", "yard-lead")])
    assert code == 422 and b"nothing to propose" in page


def test_a_list_nobody_may_take_is_warned_of_before_it_is_approved(yard):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    row = hub.propose_access(M(hub, "una"), ("scheme", "yardwork"), {"view": ["yard-lead"], "move": [], "delete": []})
    words = hub.policy_words(row)["lines"]
    assert "Take care: Nobody may move Yard jobs records: its move list names no group." in words
    assert any(x.startswith("Take care: Nobody may delete Yard jobs records") for x in words)
    assert b"Take care: Nobody may move Yard jobs records" in _get(app, "finn", "/define/types/Job")[2]
