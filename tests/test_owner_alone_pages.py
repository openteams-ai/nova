"""The pages that offer "approve alone, as the organization's owner" (issue 121, phase 2): the button shows to the owner only
where the plain approval is refused to them, the form needs a reason and the signer's passphrase, and a call made with a token
never approves alone."""

import pytest

from conftest import kept_by_schemes, M
from test_owner_alone_every_approval import CONTROLS, drawing
from test_web import browser, call, passphrase, server, token  # noqa: F401 - server is a fixture


def has_button(page: str) -> bool:
    return "Approve alone, as the organization" in page


def ask_director(hub, asker):
    hub.set_roles(M(hub, asker), "liam", ["workshop-technician", "workshop-director"])
    assert hub.role_request("liam")


def sign_in(hub, server, who):
    words = passphrase(hub, who)
    page = browser(server)
    assert page("POST", "/login", {"member": who, "passphrase": words})[0] == 303
    return page, words


def test_the_button_shows_to_the_owner_who_asked_and_not_to_anyone_else(hub, server):
    ask_director(hub, "rana")
    owner, _ = sign_in(hub, server, "rana")
    assert has_button(owner("GET", "/team/liam")[1])
    other, _ = sign_in(hub, server, "amara")
    page = other("GET", "/team/liam")[1]
    assert "Approve these groups" in page and not has_button(page)   # a second person approves plainly


def test_the_button_is_not_there_where_the_owner_may_approve_plainly(hub, server):
    ask_director(hub, "amara")
    owner, _ = sign_in(hub, server, "rana")
    page = owner("GET", "/team/liam")[1]
    assert "Approve these groups" in page and not has_button(page)


def test_the_owners_dialog_of_a_move_is_headed_as_the_approval_it_is_and_says_calmly_how(hub, server):
    drawing(hub, "rana")   # a record a power signs into force, sent by the owner
    owner, _ = sign_in(hub, server, "rana")
    (waits,) = hub.waiting_approvals(M(hub, "rana"), alone=True)
    ref = waits["href"].split("/records/", 1)[1].split("#")[0].split("?")[0].removesuffix("/move")
    code, page = owner("GET", f"/records/{ref}/move?to=in-force")
    assert code == 200 and "<h1>Approve Bars</h1>" in page and "Can&#x27;t" not in page
    dialog = page.split("data-modal-body", 1)[1]
    assert "A second person normally approves this. You may do it alone, as the organization&#x27;s owner, with a reason." in dialog
    assert 'role="alert"' not in dialog and '<button class="primary">Approve alone, as the organization' in dialog
    other, _ = sign_in(hub, server, "liam")   # anybody who may not approve is still refused
    assert "<h1>Can&#x27;t " in other("GET", f"/records/{ref}/move?to=in-force")[1]


def test_the_owner_approves_alone_from_the_page_with_a_reason_and_the_passphrase(hub, server):
    ask_director(hub, "rana")
    owner, words = sign_in(hub, server, "rana")
    assert owner("POST", "/team/liam/approve-roles", {"alone": "", "passphrase": words})[0] == 403
    assert hub.role_request("liam")   # no reason: the plain approval, refused to the one who asked
    assert owner("POST", "/team/liam/approve-roles", {"alone": "the only director", "passphrase": "wrong"})[0] == 403
    assert hub.role_request("liam")
    assert owner("POST", "/team/liam/approve-roles", {"alone": "the only director", "passphrase": words})[0] == 303
    assert hub.is_policy_owner(M(hub, "liam"))
    assert any(e["data"].get("alone_reason") == "the only director" for e in hub.track.list(limit=20))


def test_a_token_call_with_alone_is_refused_even_the_owners_own(hub, server):
    ask_director(hub, "rana")
    code, body = call(server, "POST", "/api/members/liam/approve-roles", token(hub, "rana"),
                      {"alone": "from a token"})
    assert code == 403 and "never with a token" in body
    assert hub.role_request("liam") and not hub.is_policy_owner(M(hub, "liam"))


def test_a_policy_owner_who_is_not_the_owner_posting_alone_is_refused(hub, server):
    ask_director(hub, "amara")
    other, words = sign_in(hub, server, "amara")
    code, body = other("POST", "/team/liam/approve-roles", {"alone": "I asked", "passphrase": words})
    assert code == 403 and hub.role_request("liam")


def test_the_switch_off_and_profile_pages_offer_it_to_the_owner_who_asked(hub, server):
    owner, _ = sign_in(hub, server, "rana")
    hub.request_switch_off(M(hub, "rana"), "liam", "left")
    assert has_button(owner("GET", "/team/liam")[1])
    agent = hub.members("agent")[0]["id"]
    hub.propose_agent_profile(M(hub, "rana"), agent, {"max_risk": "high"})
    assert has_button(owner("GET", f"/team/{agent}")[1])


# ------------------------------------------------------------------------------ phase 3: definitions and policy
WIDGET = 'id = "Widget"\nscheme = "workshop-service"\n[[field]]\nname = "x"\n'


def test_a_type_version_the_owner_proposed_offers_approve_alone_and_a_post_with_a_reason_puts_it_in_force(hub, server):
    owner, words = sign_in(hub, server, "rana")
    p = hub.propose("type", M(hub, "rana"), WIDGET)
    page = owner("GET", "/define/types/Widget")[1]
    assert has_button(page) and "Approve and sign" not in page
    assert owner("POST", f"/define/types/Widget/{p['version']}/approve", {"alone": "", "passphrase": words})[0] == 403
    assert owner("POST", f"/define/types/Widget/{p['version']}/approve", {"alone": "only director", "passphrase": words})[0] == 303
    assert hub.record_type("Widget") is not None


def test_a_type_version_someone_else_proposed_offers_the_owner_the_plain_approve_only(hub, server):
    owner, _ = sign_in(hub, server, "rana")
    hub.propose("type", M(hub, "amara"), WIDGET)
    page = owner("GET", "/define/types/Widget")[1]
    assert "Approve and sign" in page and not has_button(page)


def test_a_token_call_with_alone_on_a_workflow_approval_is_refused(hub, server):
    row = hub.db.workflow_versions.find_one({"workflow_id": "workshop-new-customer-intake", "status": "active"})
    import json
    doc = json.loads(row["source"])
    doc["title"] = "Retitled"
    p = hub.propose_workflow(M(hub, "rana"), json.dumps(doc), "x")
    code, body = call(server, "POST", f"/api/workflows/{doc['id']}/{p['version']}/approve", token(hub, "rana"),
                      {"alone": "from a token"})
    assert code == 403 and "never with a token" in body


# ------------------------------------------------------------------------------- phase 5: lists and the Team page
def test_the_inbox_lists_what_only_the_owner_may_approve_alone_and_other_directors_see_what_was_approved_alone(hub, server):
    ask_director(hub, "rana")
    assert hub.waiting_approvals(M(hub, "rana")) == []                       # nothing a second person could approve
    (mine,) = hub.waiting_approvals(M(hub, "rana"), alone=True)
    assert mine["alone"] is True and "Liam" in mine["what"] and mine["href"] == "/team/liam"
    assert hub.waiting_approvals(M(hub, "amara"), alone=True) == []          # only the owner has the list
    owner, words = sign_in(hub, server, "rana")
    page = owner("GET", "/")[1]
    assert "You may approve these alone, as the organization" in page and "/team/liam" in page
    assert "<td>You, or a second person</td>" in page and "<td>You alone</td>" not in page   # amara has it in the plain list
    hub.approve_roles(M(hub, "rana"), "liam", "no other director")
    assert hub.waiting_approvals(M(hub, "rana"), alone=True) == []
    other, _ = sign_in(hub, server, "amara")
    seen = other("GET", "/")[1]
    assert "Approved alone by the owner" in seen and "no other director" in seen and 'href="/track/' in seen


def test_the_alone_list_holds_the_owners_own_proposals_and_the_plain_list_the_rest(hub):
    hub.propose("type", M(hub, "rana"), 'id = "Widget"\nscheme = "workshop-service"\n[[field]]\nname = "x"\n')
    hub.propose("type", M(hub, "amara"), 'id = "Gadget"\nscheme = "workshop-service"\n[[field]]\nname = "x"\n')
    assert [w["what"] for w in hub.waiting_approvals(M(hub, "rana"), alone=True)] == ["A change to the Widget type"]
    assert [w["what"] for w in hub.waiting_approvals(M(hub, "rana"))] == ["A change to the Gadget type"]


def test_the_team_page_and_the_members_page_say_who_the_owner_is(hub, server):
    owner, _ = sign_in(hub, server, "rana")
    team = owner("GET", "/team")[1]
    assert team.count("organization owner") == 1 and team.index("organization owner") > team.index("Rana Haddad")
    assert "may approve governance changes alone" in owner("GET", "/team/rana")[1]
    assert "may approve governance changes alone" not in owner("GET", "/team/amara")[1]


# ------------------------------------------------------------------------------- walk fixes: history, names, wording
def test_the_member_page_has_a_history_of_what_was_done_to_them_with_the_alone_badge_and_reason(hub, server):
    ask_director(hub, "rana")
    hub.approve_roles(M(hub, "rana"), "liam", "no other director")
    owner, _ = sign_in(hub, server, "rana")
    page = owner("GET", "/team/liam")[1]
    history = page.split('class="member-history"', 1)[1].split("</section>", 1)[0]
    assert "approved alone by the owner" in history and "no other director" in history
    joined = history.split("Member added", 1)[1]                               # and the groups it began with, by name
    assert "Technician" in joined and "workshop-technician" not in joined
    other, _ = sign_in(hub, server, "amara")
    assert "approved alone by the owner" in other("GET", "/team/liam")[1].split('class="member-history"', 1)[1]


def test_the_approved_alone_list_says_the_members_name_not_their_id(hub, server):
    ask_director(hub, "rana")
    hub.approve_roles(M(hub, "rana"), "liam", "no other director")
    owner, _ = sign_in(hub, server, "rana")
    page = owner("GET", "/")[1]
    section = page.split('class="approved-alone"', 1)[1]
    assert "<td>Liam" in section and "member:liam" not in section


def test_the_owners_group_pickers_say_they_may_approve_alone_and_others_keep_the_wording(hub, server):
    from nova.web.assets import CSS
    assert "fieldset.options .role-wait-head{flex:0 0 100%" in CSS   # above the groups it is about, not beside others
    owner, _ = sign_in(hub, server, "rana")
    clause = "may approve alone"
    for path in ("/team/new", "/team/liam"):
        assert clause in owner("GET", path)[1]
    other, _ = sign_in(hub, server, "amara")
    for path in ("/team/liam",):
        page = other("GET", path)[1]
        assert "These wait for a second policy owner:" in page and "may approve alone" not in page


def test_an_ordinary_member_does_not_read_what_was_done_to_somebody_else(hub, server):
    """The history tells why a person was to be switched off and what was asked for them: it is read by the member themselves,
    member admins and policy owners, as "Recent actions" is."""
    hub.request_switch_off(M(hub, "amara"), "liam", "a matter between the directors")
    hub.withdraw_switch_off(M(hub, "amara"), "liam")
    jo, _ = sign_in(hub, server, "jo")
    page = jo("GET", "/team/liam")[1]
    assert "Liam" in page and 'class="member-history"' not in page and "a matter between" not in page
    for who in ("liam", "amara"):
        reads, _ = sign_in(hub, server, who)
        assert "a matter between the directors" in reads("GET", "/team/liam")[1].split('class="member-history"', 1)[1], who


# --------------------------------------------------------------------------- every page and call that approves
def _posts(hub, control):
    """Where ``control`` (test_owner_alone_every_approval) is approved, on a page and by the API, with what the form sends."""
    from test_owner_alone_every_approval import own_action, together
    agent = hub.members("agent")[0]["id"]
    if control is together:
        tid = hub.db.screen_versions.find_one({"screen_id": "loan-short"})["together"]
        return [(f"/define/together/{tid}/approve", {})]
    if control is own_action:
        return [("/actions/tidy-note/1/approve", {})]
    if control.__name__ == "drawing":
        row = hub.db.records.find_one({"type": "Drawing"})["data"]
        return [(f"/records/Drawing/{row['id']}/move", {"to": "in-force", "_screen": "1", "_sign_ok": "1", "_seen": hub._record_digest(row)})]
    newest = lambda table, **at: hub.db[table].find_one(at, sort=[("version", -1)])["version"]  # noqa: E731
    intake, fee = "workshop-new-customer-intake", "workshop-missed-appointment-fee"
    return {
        "groups": lambda: [("/team/liam/approve-roles", {}), ("/api/members/liam/approve-roles", {})],
        "switch_off": lambda: [("/team/liam/approve-disable", {}), ("/api/members/liam/approve-switch-off", {})],
        "profile": lambda: [(p, {"version": newest("agent_profile_versions", agent_id=agent)}) for p in
                            (f"/team/{agent}/approve-profile", f"/api/members/{agent}/approve-profile")],
        "mcp_access": lambda: [("/settings/connections/organization/approve", {})],
        "record_type": lambda: [("/define/types/Widget/1/approve", {})],
        "skill": lambda: [(f"/define/skills/workshop-intake-review/{newest('skill_versions', skill_id='workshop-intake-review')}"
                           "/approve", {})],
        "workflow": lambda: [(f"{p}/{intake}/{newest('workflow_versions', workflow_id=intake)}/approve", {})
                             for p in ("/workflows", "/api/workflows")],
        "block": lambda: [(f"{p}/{fee}/{newest('block_versions', block_id=fee)}/approve", {}) for p in ("/blocks", "/api/blocks")],
        "retirement": lambda: [("/define/types/Widget/approve-retire", {})],
        "setting": lambda: [("/settings/policy/approve", {"kind": "setting", "key": "jurisdiction", "version": 1})],
        "access_list": lambda: [("/settings/policy/approve", {"kind": "access", "key": f"workflow:{intake}", "version": 1})],
        "sign_in_groups": lambda: [("/settings/policy/approve", {"kind": "sign_in", "key": "sign_in_groups", "version": 1})],
        "new_group": lambda: [("/settings/policy/approve", {"kind": "group", "key": "night-shift", "version": 1})],
        "own_access": lambda: [("/settings/policy/approve", {"kind": "own_access", "key": "Reading", "version": 1})],
        "group_chat": lambda: [("/settings/policy/approve", {"kind": "group_chat", "key": "night-shift", "version": 1})],
        "setup_code": lambda: [("/settings/policy/approve", {"kind": "code", "key": "tess", "version": 1})],
    }[control.__name__]()


@pytest.mark.parametrize("control", CONTROLS)
def test_no_token_approves_anything_alone_and_the_page_does_with_a_reason_and_the_passphrase(hub, server, control, monkeypatch):
    if control.__name__ == "own_access":   # (asked for only where Nova keeps Standard in step)
        kept_by_schemes(hub, monkeypatch)
    _, in_force, _ = control(hub, "rana")
    posts, mine = _posts(hub, control), token(hub, "rana")
    refused = 200 if control.__name__ == "mcp_access" else 403   # Connections says a refusal on its own page
    for path, form in posts:
        sent = {"body": {**form, "alone": "from a token"}} if path.startswith("/api/") else \
            {"form": {**form, "alone": "from a token"}}
        code, said = call(server, "POST", path, mine, **sent)
        assert code == refused and "never with a token" in said, (path, code, said[:200])
    assert not in_force() and hub.approved_alone() == []
    path, form = posts[0]
    other, theirs = sign_in(hub, server, "amara")
    code, said = other("POST", path, {**form, "alone": "I may too", "passphrase": theirs})
    assert code == refused and "nly the organization" in said and not in_force(), (code, said[:200])
    owner, words = sign_in(hub, server, "rana")
    (waits,) = hub.waiting_approvals(M(hub, "rana"), alone=True)
    assert f'href="{waits["href"]}"' in owner("GET", "/")[1].split('class="waiting-alone"', 1)[1]
    assert has_button(owner("GET", waits["href"].partition("#")[0])[1]), waits["href"]   # the list leads to the form
    owner("POST", path, {**form, "alone": "nobody else is in", "passphrase": "not these words"})
    assert not in_force()
    owner("POST", path, {**form, "alone": "nobody else is in", "passphrase": words})
    assert in_force()
    listed = owner("GET", "/")[1].split('class="approved-alone"', 1)[1].split("</section>", 1)[0]
    assert "nobody else is in" in listed
    for raw in ("member:", "type:", "view:", "skill:", "workflow:", "block:", "action:", "policy:", "mcp:"):   # named in words
        assert f"<td>{raw}" not in listed, (raw, listed)


def test_a_table_of_versions_says_which_one_the_owner_approved_alone(hub, server):
    """A type's, a workflow's, a block's and an agent's versions: the mark is on the one approved alone, not on the next, which
    a second policy owner approved."""
    from test_owner_alone_every_approval import block, profile, record_type, workflow
    owner, _ = sign_in(hub, server, "rana")
    rana, amara = M(hub, "rana"), M(hub, "amara")
    agent = hub.members("agent")[0]["id"]
    pages = {record_type: "/define/types/Widget", workflow: "/workflows/workshop-new-customer-intake",
             block: "/blocks/workshop-missed-appointment-fee", profile: f"/team/{agent}"}
    mark = '<span class="badge alone">approved alone by the owner</span></td>'

    def marks(page):   # in its table of versions (an agent's page has its History too, which marks the event)
        html = owner("GET", page)[1]
        return html[html.index("Profile versions (" if page.startswith("/team/") else ">Versions<"):].partition("</table>")[0].count(mark)
    for control, page in pages.items():
        approve, _, _ = control(hub, "rana")
        assert marks(page) == 0, page
        approve(rana, alone="nobody else is in")
        assert marks(page) == 1, page
    again = hub.propose("type", rana, WIDGET + "\n[[field]]\nname = \"y\"\n")
    hub.approve(amara, "type", "Widget", again["version"])
    assert marks(pages[record_type]) == 1


def test_a_change_to_a_setting_says_to_its_proposer_who_may_approve_it(hub, server):
    clause = "or you alone, as the organization"
    hub.propose_setting(M(hub, "rana"), "jurisdiction", {"value": "Nova Scotia"})
    owner, _ = sign_in(hub, server, "rana")
    assert clause in owner("GET", "/settings/data-location")[1]
    hub.propose_setting(M(hub, "amara"), "privacy_law", {"value": "PIPEDA"})
    other, _ = sign_in(hub, server, "amara")
    page = other("GET", "/settings/data-location")[1]
    assert "You proposed it: another policy owner approves it." in page and clause not in page


def test_what_an_approval_was_about_reads_as_a_sentence_and_keeps_its_name_when_it_is_gone(hub):
    from nova.web.server import App
    app = App(hub, dev=False)
    # a view that was approved, before views were records
    hub.db.view_versions.insert({"_id": "slip@1", "view_id": "slip", "version": 1, "status": "retired", "author": "rana",
                                 "source": '{"id": "slip", "title": "The slipway", "widget": []}'})
    assert app._subject_words("view:slip", 1) == "The slipway view, version 1"
    assert app._subject_words("type:Task") == f"The {hub.record_type('Task').label} record type"
    assert app._subject_words("member:liam") == M(hub, "liam")["name"] and app._subject_words("member:gone") == "gone"
    assert app._subject_words("policy:setting:nothing", 9) == "A change to the setting"
    assert app._subject_words("connector:mail-bridge") == "The mail bridge connector"
    assert app._subject_words("organization:main") == "The organization's overlay"
