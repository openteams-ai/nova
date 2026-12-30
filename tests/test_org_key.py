"""The organization's key (#753, ``nova/org_key.py``): the first owner may do everything the lists would answer, while they are signed in on a page
themselves; what it does not open; what the track says was done with it; and who it goes to. Everything here is invented."""
import json
import re
import urllib.parse

import pytest

import test_mcp
from conftest import M, private, snapshot_onto
from dmstree import ref
from nova import acting, cli, history, mcp
from nova.hub import Denied, Hub, HubError, Invalid
from nova.limits import SEE
from nova.permissions import KEY, LIST
from nova.web.server import App
from test_limits import _build
from test_seed import _load_into, _run, seeded  # noqa: F401 - seeded is a fixture

FLOW = "answer-enquiry"
OWNER, SECOND = "olivia-owner", "mark-tremblay"
AUTOMATIC = {   # what starts without anybody: on an event, and on the clock
    "note-read": {"event": "record.signed:Enquiry", "when": "event.meaning == 'I read it'"},
    "note-daily": {"schedule": "daily 07:00", "for_each": "Enquiry", "where": "record.stage == 'open'"}}


@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    """An overlay of the base organization alone, with one type and one workflow, and nobody on a list of either."""
    d = tmp_path_factory.mktemp("overlays") / "enquirydesk"
    for sub in ("types", "workflows"):
        (d / sub).mkdir(parents=True)
    (d / "types" / "Enquiry.json").write_text(json.dumps({
        "id": "Enquiry", "key": "ENQ", "label": "Enquiry", "plural": "Enquiries", "scheme": "desk", "title": "{title}",
        "signature": [{"meaning": "I checked it", "roles": ["checker"]}],
        "field": [{"name": "title", "type": "string", "required": True},
                  {"name": "stage", "type": "choice", "choices": ["open", "closed"], "required": True}],
        "lifecycle": {"field": "stage", "initial": "open", "transition": [{"from": ["open"], "to": "closed", "label": "Close it"}]}}))
    (d / "workflows" / f"{FLOW}.json").write_text(json.dumps({
        "id": FLOW, "title": "Answer an enquiry", "summary": "Somebody answers it.", "record": "Enquiry", "start": {"to": "answering"},
        "state": [{"id": "answering", "label": "Answering", "tone": "active", "work": [{
                       "id": "answer", "title": "Answer it", "kind": "task", "persons_only": True, "fields": [{"name": "said", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
        "edge": [{"id": "answered", "from": "answering", "to": "done"}]}))
    for wid, trigger in AUTOMATIC.items():
        (d / "workflows" / f"{wid}.json").write_text(json.dumps({
            "id": wid, "title": f"By itself: {wid}", "summary": "Nova does it by itself.", "record": "Enquiry", "trigger": trigger,
            "start": {"label": "Noted", "do": [{"id": "note", "title": "Close it", "action": "record.update",
                                                "params": {"ref": "{{run.record}}", "set": {"stage": "closed"}}}]}}))
    (d / "pack.json").write_text(json.dumps({
        "base": "base", "requires": [],
        "organization": {"requires_core": "1.19", "id": "enquirydesk", "name": "Enquiry Desk", "escalation_role": "lead", "timezone": "America/Toronto",
                         "data_residency": "Canada"},
        "schemes": [{"id": "desk", "name": "Desk questions", "description": "The desk's questions.", "record_types": ["Enquiry"]}],
        "groups": [{"id": "lead", "name": "Lead", "description": "Approves changes."},
                   {"id": "checker", "name": "Checker", "description": "Checks an answer.", "agents_only": True}],
        "access": {"schemes": {"desk": {}}, "workflows": {FLOW: {"start": [], "exits": {}}},
                   "organization": {"policy_owner": ["lead"], "member_admin": ["lead"]}}}))
    return str(d)


@pytest.fixture
def org(desk, tmp_path, monkeypatch):
    """The organization as ``nova init --owner`` leaves it, and a second person who is a policy owner as well, without the key."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    state = tmp_path / "state"
    cli.main(["--state", str(state), "init", "--overlay", desk, "--owner", "Olivia Owner"])
    h = Hub(state)
    h.state = state
    h.db.members.insert({**h.db.members.get(OWNER), "_id": SECOND, "id": SECOND, "name": "Mark Tremblay"})
    h.authz.write([(o, r, f"member:{SECOND}") for o, r, s in h.authz.read() if s == f"member:{OWNER}" and r != "owner"])
    return h


def sent(h, who, method, path, body=None, form=None, *, tok=None):
    """A request as a browser that ``who`` is signed in on makes it, or with a token: the code and what was answered."""
    head = {"authorization": f"Bearer {tok}"} if tok else {"cookie": f"nova_session={h.start_session(M(h, who))}", "sec-fetch-site": "same-origin"}
    head["content-type"] = "application/x-www-form-urlencoded" if form is not None else "application/json"
    raw = urllib.parse.urlencode(form).encode() if form is not None else json.dumps(body or {}).encode() if method != "GET" else b""
    code, _, out = App(h, dev=False).handle(method, path, head, raw)
    return code, out.decode()


def made(h, title="Where is the boat?") -> str:
    """An enquiry that Nova itself makes, so nobody had to be let in for it."""
    return "Enquiry/" + h.records.create("Enquiry", {"title": title, "stage": "open"})["id"]


def last(h, action, **more) -> dict:
    return h.db.events.find_one({"action": action, **more}, sort=[("seq", -1)])


WAYS = {   # each thing the lists here let nobody do, as the page does it: what is sent, and the event it leaves
    "view": (lambda r: ("GET", f"/records/{r}", None), "record.viewed"),
    "make": (lambda r: ("POST", "/api/records/Enquiry", {"title": "Is it late?"}), "record.created"),
    "change": (lambda r: ("PATCH", f"/api/records/{r}", {"title": "Where was the boat?", "_version": 1}), "record.updated"),
    "move": (lambda r: ("POST", f"/records/{r}/move", None, {"to": "closed"}), "record.updated"),
    "start": (lambda r: ("POST", "/api/runs", {"workflow": FLOW, "record": r}), "run.started")}
DONE = (200, 303)


@pytest.mark.parametrize("wid", ("note-read", "note-daily"))
def test_what_starts_by_itself_is_no_button_for_the_holder_until_a_list_names_who_starts_it(org, wid):
    r, me = made(org), M(org, OWNER)

    def offered() -> set:
        code, page = sent(org, OWNER, "GET", f"/records/{r}")
        assert code == 200
        return {x for x in (FLOW, *AUTOMATIC) if f'value="{x}"' in page or f"/start/{x}?" in page}
    assert offered() == {FLOW}
    with acting.at_a_page(me):
        assert org.can(me, "starter", f"workflow:{wid}") and not org.start_offered(me, org.workflow(wid)[0])   # they may, and are not asked to
    org.authz.write([(f"workflow:{wid}", "starter", "group:checker#member")])
    assert offered() == {FLOW, wid}


# ------------------------------------------------------------------------------------------------ what it opens
@pytest.mark.parametrize("way", WAYS)
def test_the_first_owner_does_on_a_page_what_no_list_lets_them_and_the_track_says_with_the_key(org, way):
    r = made(org)
    request, event = WAYS[way]
    assert org.key_holder()["id"] == OWNER
    code, said = sent(org, OWNER, *request(r))
    assert code in DONE, (code, said[:600])
    ev = last(org, event)
    assert ev["actor"] == OWNER and ev["data"]["with_key"] is True
    code, said = sent(org, SECOND, *request(made(org)))   # as much a policy owner, without it
    assert code in (403, 404), (code, said[:300])
    assert org.track.verify()["ok"]


@pytest.mark.parametrize("way", WAYS)
def test_the_same_person_may_not_through_a_token_of_theirs(org, way):
    r = made(org)
    before = org.records.read(*r.split("/"))
    code, said = sent(org, OWNER, *WAYS[way][0](r), tok=org.issue_token(M(org, OWNER), OWNER, "mine"))
    assert code in (403, 404), (code, said[:300])
    assert org.records.read(*r.split("/")) == before and last(org, WAYS[way][1], subject=r) is None


def test_no_tool_no_model_no_agent_and_nothing_by_itself_has_it(org):
    r, me = made(org), M(org, OWNER)
    assert not org.may(me, "view", r) and org.key_holder()["id"] == OWNER   # a plain call: nobody is on a page
    assert mcp.call_tool(org, "core", me, "find_by_key", {"key": "ENQ-1"})["isError"]
    with acting.at_a_page(me):
        assert org.may(me, "view", r)
        with acting.acting_for(org, me, "a-chat") as model:
            assert not org.may(model, "view", r) and not org.may(me, "edit", r)
        assert not org.may({**me, "kind": "agent"}, "view", r)
        with acting.at_a_page(None):   # what Nova does by itself because of what they did
            assert not org.may(me, "view", r)
        with org.definitions_read_once():   # nor by what a request keeps of what its reader reaches
            org.read_as(me)
            reach = org._reach_now(me)
            assert org._reach_now(me) is reach
            with acting.at_a_page(None):
                assert org._reach_now(me) is not reach


def test_a_chat_over_mcp_finds_nothing_for_whoever_holds_it(org):
    made(org)
    mcp.ask_access(org, M(org, OWNER), "core", roles=[r["id"] for r in org.roles()], members=[OWNER], reason="test", acknowledged=True,
                   clients=[{"name": "test client", "runs_in": mcp.residency(org)}])
    mcp.approve_access(org, M(org, SECOND), "core")
    tok = test_mcp.token(org, OWNER, servers=("core",), on=False)
    head = {"authorization": f"Bearer {tok}", "content-type": "application/json", "accept": "application/json, text/event-stream"}

    def found():
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "find_by_key", "arguments": {"key": "ENQ-1"}}}
        code, _, said = App(org, dev=False).handle("POST", "/mcp/core", head, json.dumps(body).encode())
        assert code == 200, said
        return "Where is the boat?" in said.decode()
    assert not found()
    org.authz.write([(org.lists_for("Enquiry"), "viewer", f"member:{OWNER}")])   # what they are on a list for is found
    assert found()


def test_a_list_and_a_search_hold_the_records_too(org):
    made(org)
    assert "Where is the boat?" in sent(org, OWNER, "GET", "/records/Enquiry")[1]
    assert "Where is the boat?" in sent(org, OWNER, "GET", "/search?q=boat")[1]
    assert "Where is the boat?" not in sent(org, SECOND, "GET", "/search?q=boat")[1]


def test_they_take_the_work_nobody_s_group_takes_and_sign_what_a_group_signs(org):
    r = made(org)
    sent(org, OWNER, "POST", "/api/runs", {"workflow": FLOW, "record": r})
    item = org.db.items.find_one({"kind": "task"})
    code, said = sent(org, SECOND, "POST", f"/api/items/{item['id']}/complete", {"output": {"said": "It is in the shed."}})
    assert code in (403, 404), said
    code, said = sent(org, OWNER, "POST", f"/api/items/{item['id']}/complete", {"output": {"said": "It is in the shed."}})
    assert code == 200, said
    assert last(org, "item.completed")["data"]["with_key"] is True
    step = org.workflow(FLOW)[0].steps[0]
    assert not org.takes_exit(M(org, OWNER), step, None, "answered")
    with acting.at_a_page(M(org, OWNER)):
        assert org.takes_exit(M(org, OWNER), step, None, "answered") and not org.takes_exit(M(org, SECOND), step, None, "answered")
        org.sign_record(M(org, OWNER), r, "I checked it")
    assert last(org, "record.signed")["data"]["with_key"] is True


def test_nothing_says_with_the_key_where_the_lists_say_yes(org):
    """Somebody who approves nothing and manages nobody holds it, and is on the lists of the type: it was needed for nothing they do with a record."""
    who = "lea-roy"
    org.db.members.insert({**org.db.members.get(OWNER), "_id": who, "id": who, "name": "Lea Roy"})
    org.authz.write([(org.lists_for("Enquiry"), rel, f"member:{who}") for rel in ("viewer", "creator", "editor", "mover", "deleter")]
                    + [(f"workflow:{FLOW}", "starter", f"member:{who}")])
    org.give_key(who)
    assert not org.is_policy_owner(M(org, who))
    for way in WAYS:
        r = made(org)
        code, said = sent(org, who, *WAYS[way][0](r))
        assert code in DONE, (code, said[:300])
        ev = last(org, WAYS[way][1])
        assert ev["actor"] == who and "with_key" not in ev["data"], way
    assert "with the organization’s key" not in sent(org, who, "GET", f"/records/{r}?tab=history")[1]


def test_the_history_of_a_record_says_what_was_done_with_it(org):
    r = made(org)
    sent(org, OWNER, *WAYS["change"][0](r))
    org.authz.write([(org.lists_for("Enquiry"), rel, f"member:{SECOND}") for rel in ("viewer", "editor")])
    org.update_record(M(org, SECOND), r, {"title": "Is it back?"})
    with acting.at_a_page(M(org, OWNER), looking=True):
        by = {x["actor"]["id"]: x["actor"] for x in org.history_rows(M(org, OWNER), r)}
    assert by[OWNER]["with_key"] is True and "with_key" not in by[SECOND]
    assert history.actor_line(by[OWNER]) == "Olivia Owner with the organization’s key" and history.actor_line(by[SECOND]) == "Mark Tremblay"
    assert "with the organization’s key" in App(org, dev=False)._history_actor(by[OWNER])


# ------------------------------------------------------------------------------------------------ alone, and their own groups
def test_they_put_themselves_in_a_group_and_approve_it_alone_with_a_reason(org):
    org.authz.delete([("group:lead", "member", f"member:{OWNER}")])
    me, page = M(org, OWNER), f"/team/{OWNER}"
    with pytest.raises(Denied, match="nobody changes their own groups"):
        org.set_roles(me, OWNER, ["lead"])
    assert f'action="{page}/roles"' in sent(org, OWNER, "GET", page)[1] and f'action="/team/{SECOND}/roles"' not in sent(org, SECOND, "GET", f"/team/{SECOND}")[1]
    with acting.at_a_page(me):
        org.set_roles(me, OWNER, ["lead"])
        with pytest.raises(Denied):
            org.approve_roles(me, OWNER)   # not without a reason
        assert [x["href"] for x in org.waiting_approvals(me, alone=True)] == [page] and org.waiting_approvals(me) == []
    assert f'action="{page}/approve-roles"' in sent(org, OWNER, "GET", page)[1]
    with acting.at_a_page(me):
        org.approve_roles(me, OWNER, alone="Nobody else is here yet")
    assert "lead" in org.roles_of(OWNER) and last(org, "member.roles_changed")["data"]["with_key"] is True


def test_they_start_a_new_group_with_themselves_in_it(org):
    me, crew = M(org, OWNER), {"name": "Boat crew", "description": "Rows.", "people": [OWNER]}
    with pytest.raises(Invalid, match="approves changes here"):
        org.propose_group(M(org, SECOND), **{**crew, "people": [SECOND]})   # nobody else does
    row = org.propose_group(me, **crew)
    with pytest.raises(Denied, match="nobody approves a group they are put in themselves"):
        org.approve_policy(me, "group", row["key"], row["version"], alone="Nobody else is here yet")
    with acting.at_a_page(me):
        org.approve_policy(me, "group", row["key"], row["version"], alone="Nobody else is here yet")
    assert row["key"] in org.roles_of(OWNER) and last(org, "policy.approved")["data"]["with_key"] is True


def test_a_holder_who_is_not_the_owner_approves_alone_with_the_key_and_it_says_so(org):
    org.give_key(SECOND)
    me = M(org, SECOND)
    text = json.dumps({"id": "Slip", "label": "Slip", "plural": "Slips", "key": "SLP", "scheme": "desk", "title": "{name}", "field": [{"name": "name", "required": True}]})
    v = org.propose("type", me, text)["version"]
    with pytest.raises(Denied):
        org.approve(me, "type", "Slip", v, alone="Nobody else is here yet")
    with acting.at_a_page(me):
        org.approve(me, "type", "Slip", v, alone="Nobody else is here yet")
    ev = last(org, "type.approved")
    assert ev["data"]["alone"] == "key" and ev["data"]["with_key"] is True
    assert ev["data"]["signed"]["meaning"].endswith(", approved alone, with the organization's key")
    assert org.versions_approved_alone("type.approved", "type:Slip") == {v: "key"}


# ------------------------------------------------------------------------------------------------ what stays shut
@pytest.fixture
def yard(hub):
    """The yard of ``test_limits``: Sam limits a folder, and there is a private space of Rana's. Jo, who is on neither, is given the key."""
    at = snapshot_onto(hub, "org-key:yard", _shut, modules=["dms"])
    hub.give_key("jo")
    return hub, at


def _shut(h) -> dict:
    at = _build(h)
    with acting.at_a_page(M(h, "sam")):
        h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam", "rana"])
    rana = M(h, "rana")
    at["private"] = private(h, ref(h.create_record(rana, "Space", {**h.space_defaults("Space"), "name": "Rana's own"})), ["rana"])
    return at


def test_a_limited_record_and_a_private_space_of_somebody_else_stay_shut(yard):
    h, at = yard
    jo = M(h, "jo")
    with acting.at_a_page(jo):
        assert h.holds_key(jo) and h.may(jo, "edit", at["top"])
        for x in ("level 1", "deep", "private"):
            assert not h.may(jo, "view", at[x]) and not h.may(jo, "edit", at[x]), x
            with pytest.raises(HubError):
                h.read_record(jo, at[x])
    assert sent(h, "jo", "GET", f"/records/{at['private']}")[0] in (403, 404) and sent(h, "jo", "GET", f"/records/{at['deep']}")[0] in (403, 404)


def test_they_do_not_let_themselves_in_through_a_group_the_limit_names(yard):
    h, at = yard
    with acting.at_a_page(M(h, "sam")):
        h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam"], groups=["document-controller"])
    jo = M(h, "jo")
    with acting.at_a_page(jo):
        assert "document-controller" in h.shut_groups(jo)
        h.set_roles(jo, "jo", ["document-controller", "agent-sponsor"])
        with pytest.raises(Denied, match="another policy owner puts you in"):
            h.approve_roles(jo, "jo", alone="Nobody else is here yet")
    assert not h.may(M(h, "jo"), "view", at["level 1"]) and "document-controller" not in h.roles_of("jo")


def test_who_wrote_it_does_not_give_way_to_the_key(org):
    assert org.guards_give_way(M(org, OWNER)) is False
    org.give_key(SECOND)
    r, me = made(org), M(org, SECOND)
    with acting.at_a_page(me):
        org.update_record(me, r, {"title": "Mine now"})
        assert "changed" in (org.not_by_refusal(["record.editors"], me, r) or "")


# ------------------------------------------------------------------------------------------------ in words
def test_why_says_it_in_words_and_the_access_review_shows_the_lists_with_it(org):
    r = made(org)
    with acting.at_a_page(M(org, OWNER)):
        assert [(s.rule, s.ok) for s in org.may(M(org, OWNER), "view", r).steps][0] == (KEY, True)
    assert [(s.rule, s.ok) for s in org.may(M(org, SECOND), "view", r, every=True).steps][0] == (LIST, False)
    code, page = sent(org, OWNER, "GET", f"/records/{r}/why?person={OWNER}")
    assert code == 200 and "You hold the organization’s key, so no list keeps you from it." in page
    org.authz.write([(org.lists_for("Enquiry"), rel, f"member:{SECOND}") for rel in ("viewer", "editor")])
    assert "Olivia Owner holds the organization’s key, so no list keeps them from it." in sent(org, SECOND, "GET", f"/records/{r}/why?person={OWNER}")[1]
    assert "Olivia Owner holds the organization’s key" in sent(org, SECOND, "GET", "/settings/access")[1]
    page = sent(org, OWNER, "GET", f"/settings/access?by=person&id={OWNER}")[1]
    assert "You hold the organization’s key" in page
    with acting.at_a_page(None):
        assert not next(t for t in org.access_of_member(M(org, OWNER))["types"] if t["id"] == "Enquiry")["can"]["view"]
    assert "holds the organization’s key" not in sent(org, OWNER, "GET", f"/settings/access?by=person&id={SECOND}")[1]


# ------------------------------------------------------------------------------------------------ who has it
def test_settings_say_who_holds_it_and_only_the_holder_hands_it_over(org):
    mine, theirs = sent(org, OWNER, "GET", "/settings/organization")[1], sent(org, SECOND, "GET", "/settings/organization")[1]
    assert "You hold the organization’s key" in mine and "/settings/key/put-away" in mine
    assert "Olivia Owner holds the organization’s key" in theirs and "/settings/key/" not in theirs
    assert sent(org, SECOND, "POST", "/settings/key/hand-over", form={"to": SECOND})[0] == 403
    assert org.key_holder()["id"] == OWNER
    code, _ = sent(org, OWNER, "POST", "/settings/key/hand-over", form={"to": SECOND})
    assert code == 303 and org.key_holder()["id"] == SECOND
    ev = last(org, "key.handed_over")
    assert (ev["actor"], ev["subject"], ev["data"]) == (OWNER, f"member:{SECOND}", {"from": OWNER})
    r = made(org)
    assert sent(org, SECOND, "GET", f"/records/{r}")[0] == 200 and sent(org, OWNER, "GET", f"/records/{r}")[0] in (403, 404)


def test_put_away_nobody_has_it_until_the_command_line_gives_it(org, capsys):
    assert sent(org, OWNER, "POST", "/settings/key/put-away", form={})[0] == 303
    assert org.key_holder() is None and last(org, "key.put_away")["actor"] == OWNER
    assert "Nobody holds it" in sent(org, SECOND, "GET", "/settings/organization")[1]
    r = made(org)
    assert sent(org, OWNER, "GET", f"/records/{r}")[0] in (403, 404)
    cli.main(["--state", str(org.state), "owners", "key", "--give", SECOND])
    assert "Mark Tremblay holds the organization's key" in capsys.readouterr().out
    org = Hub(org.state)
    ev = last(org, "key.given")
    assert org.key_holder()["id"] == SECOND and ev["actor_kind"] == "installer" and "from" not in ev["data"]
    cli.main(["--state", str(org.state_dir), "owners", "key", "--give", OWNER])   # never two
    org = Hub(org.state_dir)
    assert org.key_holder()["id"] == OWNER and last(org, "key.given")["data"]["from"] == SECOND
    assert sent(org, SECOND, "GET", f"/records/{r}")[0] in (403, 404)


def test_it_is_neither_handed_over_nor_put_away_but_on_a_page_nor_to_an_agent(org):
    me = M(org, OWNER)
    for act in (lambda: org.hand_over_key(me, SECOND), lambda: org.put_key_away(me)):
        with pytest.raises(Denied):
            act()
        with acting.at_a_page(me, looking=True), pytest.raises(Denied):   # nor by opening an address
            act()
    with acting.at_a_page(me):
        for to in ("", OWNER, "nobody-here"):
            with pytest.raises(Invalid):
                org.hand_over_key(me, to)
    assert org.key_holder()["id"] == OWNER


def test_a_holder_who_is_switched_off_holds_nothing_and_does_not_get_it_back(org):
    org.give_key(SECOND)
    org.db.members.set(SECOND, {"status": "disabled"})
    assert org.key_holder() is None   # whatever is kept of it
    org.db.members.set(SECOND, {"status": "active"})
    assert org.key_holder()["id"] == SECOND
    org._set_status({"id": "server-holder", "kind": "installer"}, org.member(SECOND), "disabled", "gone")
    assert org.key_holder() is None and last(org, "key.put_away")["data"]["why"] == "switched off"
    org._set_status({"id": "server-holder", "kind": "installer"}, org.member(SECOND), "active", "back")
    assert org.key_holder() is None


def test_setup_reminds_the_holder_once_there_is_a_second_policy_owner(org):
    app, me = App(org, dev=False), M(org, OWNER)
    with acting.at_a_page(me, looking=True):
        assert "/settings/organization#key" in app.org_key_reminder(me)
        assert app.org_key_reminder(me) in app.setup_contents(me)
        assert app.org_key_reminder(M(org, SECOND)) == ""
        org.db.members.set(SECOND, {"status": "disabled"})
        assert org.policy_owner_count() == 1 and app.org_key_reminder(me) == ""


def test_an_organization_that_is_there_already_has_no_holder(hub):
    assert hub.key_holder() is None and hub.db.get_setting("organization_key") is None
    rana = M(hub, "rana")
    with acting.at_a_page(rana):
        assert not hub.holds_key(rana)
    assert "Nobody holds it" in sent(hub, "rana", "GET", "/settings/organization")[1]


def test_a_seed_carries_no_key(seeded, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NOVA_DATABASE_NAME", seeded["src_db"])
    h = Hub(seeded["state"])
    h.give_key("jo")
    out = tmp_path / "with-key"
    _run("--state", str(seeded["state"]), "seed", "save", str(out))
    assert "organization_key" not in (out / "settings.jsonl").read_text()
    rows = (out / "settings.jsonl")   # and one that was made to hold it
    rows.write_text(rows.read_text() + json.dumps({"_id": "organization_key", "value": {"member": "jo", "at": "2026-01-01T00:00:00Z"}}) + "\n")
    m = json.loads((out / "manifest.json").read_text())
    m["collections"]["settings"] += 1
    from nova import seed as seedmod
    (out / "manifest.json").write_text(json.dumps(m))
    m["digest"] = seedmod.contents_digest(out)
    (out / "manifest.json").write_text(json.dumps(m))
    state = _load_into(seeded, monkeypatch, tmp_path, seeded["target"](), seed=out)
    assert Hub(state).key_holder() is None and Hub(state).db.get_setting("organization_key") is None


def test_each_page_that_offers_it_asks_first(org):
    page = sent(org, OWNER, "GET", "/settings/organization")[1]
    forms = re.findall(r'<form[^>]*action="/settings/key/[^>]*>', page)
    assert len(forms) == 2 and all("data-confirm=" in f and "data-confirm-label=" in f for f in forms)
