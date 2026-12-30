"""A way in is given as a code the person sets their own passphrase with (#756, ``nova/credentials.py``): once, for a while; for whoever owns
policy or manages members it does nothing until a second policy owner approves it; and the person is told who gave it and when."""
import json
import re
import urllib.parse
from datetime import timedelta

import pytest

from conftest import FROZEN_AT, M, notices_told
from nova import acting, cli, clock
from nova.credentials import CODE, THE_SERVER
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn manage members and own policy; bo and mel do not)
from test_org_key import OWNER, SECOND, desk, org, sent  # noqa: F401  (an organization of two, one with its key)

WORDS, OTHERS = "kettle orchard lantern", "seven amber kites drifting"
SERVER = {"id": "cli:finn", "kind": "installer", "name": "Finn Corkum (command line)"}
FORM = {"sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def hub(yard):  # noqa: F811
    return yard[0]


def later(monkeypatch, **by):
    monkeypatch.setattr(clock, "real", lambda: FROZEN_AT + timedelta(**by))


def ask(app, who, method, path, **form):
    code, head, body = app.handle(method, path, {"cookie": f"nova_as={who}", **FORM}, urllib.parse.urlencode(form).encode())
    return code, dict(head), body.decode()


def told(hub, mid) -> list[str]:
    return [i["output"]["summary"] for i in hub.account_notices(mid)]


def waiting(hub, mid) -> dict:
    return hub.policy_pending(CODE, mid)


def approve(hub, who, mid, **kw):
    return hub.approve_policy(M(hub, who), CODE, mid, waiting(hub, mid)["version"], **kw)


def events(hub, action, mid) -> list[dict]:
    return hub.db.events.find({"action": action, "subject": f"member:{mid}"}, sort="seq")


# ------------------------------------------------------------------------------------------------ an ordinary member's
def test_a_code_for_a_member_works_once_and_runs_out(hub, frozen_clock, monkeypatch):
    una = M(hub, "una")
    given = hub.issue_setup_code(una, "bo")
    assert given["waits"] is False and waiting(hub, "bo") is None
    later(monkeypatch, hours=72)
    with pytest.raises(Denied, match="not valid"):
        hub.redeem_setup_code("bo", given["code"], WORDS)
    given = hub.issue_setup_code(una, "bo")
    later(monkeypatch, hours=143)
    hub.redeem_setup_code("bo", given["code"], WORDS)
    assert hub.sign_in("bo", WORDS)["id"] == "bo"
    with pytest.raises(Denied, match="not valid"):
        hub.redeem_setup_code("bo", given["code"], OTHERS)


def test_nobody_hands_out_a_finished_passphrase(hub):
    assert not hasattr(hub, "issue_passphrase")
    assert ask(App(hub, dev=True), "una", "POST", "/team/bo/issue-passphrase")[0] == 404
    assert "Issue a passphrase" not in ask(App(hub, dev=True), "una", "GET", "/team/bo")[2]


# ------------------------------------------------------------------------------------------------ theirs who decide here
def test_a_code_for_a_policy_owner_does_nothing_until_a_second_one_approves_it(hub, frozen_clock, monkeypatch):
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])   # a third, so that somebody is left to approve
    given = hub.issue_setup_code(M(hub, "una"), "finn")
    assert given["waits"] is True and given["expires_at"] is None
    with pytest.raises(Denied, match="waits for a second policy owner"):
        hub.redeem_setup_code("finn", given["code"], WORDS)
    with pytest.raises(Denied, match="whoever proposed"):
        approve(hub, "una", "finn")                              # not by who asked,
    with pytest.raises(Denied, match="your own account"):
        approve(hub, "finn", "finn")                             # nor by whom it is for,
    with pytest.raises(Denied):
        approve(hub, "mel", "finn")                              # nor by who owns no policy
    assert not hub.has_passphrase("finn") and not hub.db.signin_failures.get("finn")
    assert [w["href"] for w in hub.waiting_approvals(M(hub, "bo"))] == ["/team/finn"]
    assert not hub.waiting_approvals(M(hub, "una")) and not hub.waiting_approvals(M(hub, "finn"))
    later(monkeypatch, hours=100)
    approve(hub, "bo", "finn")
    later(monkeypatch, hours=171)                                 # 72 hours from the approval
    hub.redeem_setup_code("finn", given["code"], WORDS)
    assert hub.sign_in("finn", WORDS)["id"] == "finn"
    with pytest.raises(Denied, match="not valid"):
        hub.redeem_setup_code("finn", given["code"], OTHERS)
    (issued,) = events(hub, "credential.setup_issued", "finn")
    assert (issued["actor"], issued["data"]["asked_by"], issued["data"]["approved_by"]) == ("bo", "una", "bo")
    kept = json.dumps([hub.db.events.find({}), hub.db.setup_codes.find({}), hub.db.items.find({}), hub.db.policy_changes.find({})], default=str)
    assert given["code"] not in kept and given["code"].replace("-", "") not in kept


def test_an_approved_code_runs_out_too(hub, frozen_clock, monkeypatch):
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])
    given = hub.issue_setup_code(M(hub, "una"), "finn")
    approve(hub, "bo", "finn")
    later(monkeypatch, hours=72)
    with pytest.raises(Denied, match="not valid"):
        hub.redeem_setup_code("finn", given["code"], WORDS)


@pytest.mark.parametrize("how", ("declined", "withdrawn", "another took its place", "an ordinary one took its place"))
def test_a_code_that_was_not_approved_never_works(hub, how):
    una = M(hub, "una")
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])
    given = hub.issue_setup_code(una, "finn")
    version = waiting(hub, "finn")["version"]
    if how in ("declined", "withdrawn"):
        hub.withdraw_policy(M(hub, "bo" if how == "declined" else "una"), CODE, "finn", version)
        assert waiting(hub, "finn") is None
    else:
        hub.issue_setup_code(una if how.startswith("another") else SERVER, "finn")
    with pytest.raises(Invalid, match="only a proposed change"):
        hub.approve_policy(M(hub, "bo"), CODE, "finn", version)
    with pytest.raises(Denied, match="not valid"):
        hub.redeem_setup_code("finn", given["code"], WORDS)
    assert len([i for i in hub.account_notices("finn") if "waits" in i["output"]]) == (how == "another took its place")   # (that one waits)


def _manager(h):
    h.authz.write([("organization:main", "member_admin", "member:mel")])


def _asked_for(h):
    h.set_roles(M(h, "una"), "mel", ["dock-office", "yard-lead"])


@pytest.mark.parametrize("becomes", (_manager, _asked_for))
def test_whoever_manages_members_or_is_to_decide_here_waits_as_well(hub, becomes):
    becomes(hub)
    given = hub.issue_setup_code(M(hub, "una"), "mel")
    assert given["waits"] and waiting(hub, "mel")["author"] == "una"
    approve(hub, "finn", "mel")
    assert hub.redeem_setup_code("mel", given["code"], WORDS)


def test_a_member_admin_who_owns_no_policy_asks_and_may_take_it_back_but_approves_nothing(hub):
    hub.authz.write([("organization:main", "member_admin", "member:mel"), ("organization:main", "member_admin", "member:bo"),
                     ("group:dock-office", "member", "member:bo"), ("group:shipwright", "member", "member:mel")])   # (as far as the other)
    app = App(hub, dev=True)
    code, _, page = ask(app, "mel", "POST", "/team/bo/setup-code")
    assert code == 200 and "does nothing until a second policy owner approves it" in page
    with pytest.raises(Denied):
        approve(hub, "mel", "bo")
    row = waiting(hub, "bo")
    page = ask(app, "mel", "GET", "/team/bo")[2]
    assert "Withdraw it" in page and "Approve and sign" not in page
    code, head, _ = ask(app, "mel", "POST", "/settings/policy/withdraw", kind=CODE, key="bo", version=row["version"])
    assert code == 303 and head["Location"] == "/team/bo?done=withdrawn" and waiting(hub, "bo") is None


def test_what_holds_when_it_is_approved_counts(hub):
    hub.authz.write([("organization:main", "member_admin", "member:mel"), ("organization:main", "member_admin", "member:bo"),
                     ("group:dock-office", "member", "member:bo"), ("group:shipwright", "member", "member:mel")])
    given = hub.issue_setup_code(M(hub, "mel"), "bo")
    hub.authz.delete([("organization:main", "member_admin", "member:mel")])
    with pytest.raises(Denied, match="may no longer give"):
        approve(hub, "una", "bo")
    with pytest.raises(Denied, match="waits"):
        hub.redeem_setup_code("bo", given["code"], WORDS)


# ------------------------------------------------------------------------------------------------ alone
def test_the_holder_of_the_key_approves_one_alone_with_a_reason_on_a_page_only(org):  # noqa: F811
    org.give_key(SECOND)
    page = sent(org, SECOND, "POST", f"/team/{OWNER}/setup-code", form={})[1]
    given = re.search(r"<pre>([A-Z2-9-]{23})</pre>", page).group(1)
    row, me = waiting(org, OWNER), M(org, SECOND)
    form = {"kind": CODE, "key": OWNER, "version": row["version"]}
    assert "Approve alone, with the organization" in sent(org, SECOND, "GET", f"/team/{OWNER}")[1]
    org.set_passphrase(me, SECOND, OTHERS)
    tok = org.issue_token(me, SECOND)
    assert sent(org, SECOND, "POST", "/settings/policy/approve", form=form)[0] == 403                       # not without a reason
    assert sent(org, SECOND, "POST", "/settings/policy/approve", form={**form, "alone": "Olivia is locked out"}, tok=tok)[0] == 403
    with pytest.raises(Denied):
        org.approve_policy(me, CODE, OWNER, row["version"], alone="Olivia is locked out")                  # nobody at a page
    with pytest.raises(Denied, match="waits"):
        org.redeem_setup_code(OWNER, given, WORDS)
    code, page = sent(org, SECOND, "POST", "/settings/policy/approve", form={**form, "alone": "Olivia is locked out", "passphrase": OTHERS})
    assert code == 303, page
    ev = org.db.events.find_one({"action": "policy.approved", "subject": f"policy:{CODE}:{OWNER}"})
    assert (ev["data"]["alone"], ev["data"]["alone_reason"]) == ("key", "Olivia is locked out") and ev["signature"]
    assert "approved it alone" in told(org, OWNER)[0]
    assert org.redeem_setup_code(OWNER, given, WORDS)


def test_the_holder_of_the_key_who_is_on_no_list_may_ask_too(hub):
    hub.authz.write([("organization:main", "member_admin", "member:bo"),
                     ("group:dock-office", "member", "member:bo"), ("group:shipwright", "member", "member:mel")])   # (as far as the other)
    hub.give_key("mel")
    mel = M(hub, "mel")
    assert "needs a member admin" in hub.setup_code_refusal(mel, "bo")["why"]                  # not away from a page
    with acting.at_a_page(mel):
        assert hub.setup_code_refusal(mel, "bo") is None and hub.issue_setup_code(mel, "bo")["waits"]
        approve(hub, "mel", "bo", alone="Bo is locked out")
        given = hub.issue_setup_code(mel, "bo")["code"]
    approve(hub, "una", "bo")                                    # or another policy owner, wherever the key's holder is by then
    assert hub.redeem_setup_code("bo", given, WORDS)


# ------------------------------------------------------------------------------------------------ whoever runs the server
def test_whoever_runs_the_server_makes_one_for_anybody_and_it_says_so(hub, monkeypatch, capsys, frozen_clock):
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    cli.main(["member", "passphrase-link", "finn", "--as", "finn"])
    given = capsys.readouterr().out.split("\n  ", 1)[1].split("\n", 1)[0].strip()
    (ev,) = events(hub, "credential.setup_issued", "finn")
    assert ev["data"]["by"] == THE_SERVER and ev["actor"] == "cli:finn"
    assert hub.redeem_setup_code("finn", given, WORDS)
    assert told(hub, "finn")[0].startswith("Whoever runs the server, on its command line gave a code that sets your passphrase, on 2026-12-08 at 13:00")


def test_the_command_line_asks_approves_and_withdraws(hub, monkeypatch, capsys):
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])
    cli.main(["member", "passphrase-link", "finn", "--as", "una"])
    said = capsys.readouterr().out
    assert "does nothing until a second policy owner approves it" in said and "nova member approve-code finn" in said
    cli.main(["member", "withdraw-code", "finn", "--as", "una"])
    assert waiting(hub, "finn") is None
    cli.main(["member", "passphrase-link", "finn", "--as", "una"])
    given = capsys.readouterr().out.split("\n  ", 1)[1].split("\n", 1)[0].strip()
    cli.main(["member", "approve-code", "finn", "--as", "bo"])
    assert hub.redeem_setup_code("finn", given, WORDS)
    with pytest.raises(SystemExit, match="no setup code"):
        cli.main(["member", "approve-code", "finn", "--as", "bo"])


# ------------------------------------------------------------------------------------------------ whoever comes to decide here later
def _by_group(h):
    h.set_roles(M(h, "una"), "mel", ["dock-office", "yard-lead"])
    h.approve_roles(M(h, "finn"), "mel")


def _by_list(h):
    row = h.propose_access(M(h, "una"), ("organization",), {"member_admin": ["yard-lead", "dock-office"]})
    h.approve_policy(M(h, "finn"), "access", row["key"], row["version"])


def _by_recovery(h):
    h.authz.delete([("organization:main", "owner", "member:finn"), ("group:yard-lead", "member", "member:finn")])
    h.recover_policy_owner("mel", "finn left")


def _by_the_key(h):
    h.give_key("mel")


def _by_the_key_handed_on(h):
    h.give_key("una")
    with acting.at_a_page(M(h, "una")):
        h.hand_over_key(M(h, "una"), "mel")


def _while_off(h):
    h.set_status(M(h, "una"), "mel", "disabled", "away")
    _by_list(h)
    h.set_status(M(h, "una"), "mel", "active")


WAYS = (_by_group, _by_list, _by_recovery, _by_the_key, _by_the_key_handed_on, _while_off)


@pytest.mark.parametrize("comes", WAYS)
def test_whoever_comes_to_decide_here_sets_a_passphrase_anew_where_one_person_gave_the_code(hub, comes):
    given = hub.issue_setup_code(M(hub, "una"), "mel")["code"]
    hub.redeem_setup_code("mel", given, WORDS)
    hub.set_passphrase(M(hub, "mel"), "mel", OTHERS, current=WORDS)
    token, session = hub.issue_token(M(hub, "mel"), "mel"), hub.start_session(M(hub, "mel"))
    comes(hub)
    assert hub.decides_here(M(hub, "mel")) and not hub.has_passphrase("mel")
    assert hub.authenticate(token) is None and hub.session_member(session) is None


@pytest.mark.parametrize("comes", WAYS)
def test_a_code_one_person_gave_before_they_came_to_decide_here_does_not_work(hub, comes):
    given = hub.issue_setup_code(M(hub, "una"), "mel")["code"]
    comes(hub)
    assert hub.codes_given("mel")[0]["used_at"].startswith("superseded")
    with pytest.raises(Denied, match="not valid"):
        hub.redeem_setup_code("mel", given, WORDS)


def test_the_check_is_made_when_the_code_is_used_as_well(hub):
    given = hub.issue_setup_code(M(hub, "una"), "mel")["code"]
    hub.authz.write([("organization:main", "policy_owner", "member:mel")])   # by whatever way
    with pytest.raises(Denied, match="not valid"):
        hub.redeem_setup_code("mel", given, WORDS)


def _approved(h):
    h.set_roles(M(h, "una"), "mel", ["dock-office", "yard-lead"])
    code = h.issue_setup_code(M(h, "una"), "mel")["code"]
    approve(h, "finn", "mel")
    h.redeem_setup_code("mel", code, OTHERS)
    h.set_passphrase(M(h, "mel"), "mel", WORDS, current=OTHERS)     # (and one they set after it)


def _their_own(h):
    h.set_passphrase(M(h, "mel"), "mel", WORDS)


def _the_servers(h):
    h.redeem_setup_code("mel", h.issue_setup_code(SERVER, "mel")["code"], WORDS)


@pytest.mark.parametrize("sets", (_approved, _their_own, _the_servers))
def test_a_passphrase_no_one_person_gave_the_code_for_stays(hub, sets):
    sets(hub)
    _by_group(hub)
    assert hub.sign_in("mel", WORDS)["id"] == "mel"


def test_one_set_before_codes_were_approved_stays_where_nova_starts(hub):
    hub.db.passphrases.replace({"_id": "finn", "member": "finn", "hash": "scrypt$x", "set_at": "2026-01-01T00:00:00Z", "set_by": "finn",
                                "issued_by": "una"})
    assert hub.reach_sweep(None, "Nova started")["credentials_ended"] == [] and hub.has_passphrase("finn")


def test_whoever_approves_groups_reads_that_the_passphrase_ends(hub):
    hub.redeem_setup_code("mel", hub.issue_setup_code(M(hub, "una"), "mel")["code"], WORDS)
    hub.set_roles(M(hub, "una"), "mel", ["dock-office", "yard-lead"])
    assert "It ends when they get these groups" in ask(App(hub, dev=True), "finn", "GET", "/team/mel")[2]


def test_whoever_hands_the_key_on_reads_it_too(hub):
    hub.give_key("una")
    assert "that passphrase ends" in ask(App(hub, dev=True), "una", "GET", "/settings/organization")[2]


def test_a_new_code_ends_the_tokens_made_since_somebody_elses(hub):
    una = M(hub, "una")
    own = hub.issue_token(M(hub, "bo"), "bo")
    hub.redeem_setup_code("bo", hub.issue_setup_code(una, "bo")["code"], WORDS)
    assert hub.authenticate(own)                                                    # made while nobody else had given a code
    hub.redeem_setup_code("bo", hub.issue_setup_code(M(hub, "finn"), "bo")["code"], OTHERS)
    assert hub.authenticate(own) is None


# ------------------------------------------------------------------------------------------------ the person is told
def test_the_next_sign_in_opens_on_who_gave_the_code_and_when(hub, frozen_clock):
    app = App(hub, dev=False)

    def go(method, path, cookie="", **form):
        code, head, body = app.handle(method, path, {**FORM, **({"cookie": cookie} if cookie else {})}, urllib.parse.urlencode(form).encode())
        return code, dict(head), body.decode()
    given = hub.issue_setup_code(M(hub, "una"), "bo")["code"]
    code, head, _ = go("POST", "/setup", member="bo", code=given, new=WORDS, again=WORDS)
    (notice,) = hub.account_notices("bo")
    assert code == 303 and head["Location"] == f"/items/{notice['id']}"
    code, head, _ = go("POST", "/login", member="bo", passphrase=WORDS)
    assert head["Location"] == f"/items/{notice['id']}"                             # until they say they read it
    cookie = head["Set-Cookie"].split(";")[0]
    page = go("GET", head["Location"], cookie)[2]
    assert "Una Falk gave a code that sets your passphrase, on 2026-12-08 at 13:00" in page
    assert go("POST", f"/items/{notice['id']}/ack", cookie)[1]["Location"] == "/"
    assert go("POST", "/login", member="bo", passphrase=WORDS)[1]["Location"] == "/"
    own = go("GET", "/team/bo", cookie)[2]                                          # and it stays on their own page
    assert "Setup codes given for your account" in own and re.search(r"2026-12-08 13:00, by .*Una Falk.*: used 2026-12-08 13:00", own)


def test_whoever_decides_here_is_told_when_it_is_asked_for_and_by_whom_it_was_approved(hub, frozen_clock, monkeypatch):
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])
    hub.issue_setup_code(M(hub, "una"), "finn")
    assert told(hub, "finn") == ["Una Falk asked for a code that sets your passphrase, on 2026-12-08 at 13:00. It does nothing until a second policy "
                                 "owner approves it. If you did not ask for it, tell a policy owner now."]
    asked = "A setup code for Finn Corkum waits for your approval"
    assert [i["assignee"] for i in notices_told(hub, {"title": asked, "status": "open"}, who="each")] == ["bo"]      # not finn, who may not approve it
    later(monkeypatch, hours=1)
    approve(hub, "bo", "finn")
    assert not notices_told(hub, {"title": asked, "status": "open"}, who="each")
    (said,) = told(hub, "finn")
    assert said.startswith("Una Falk gave a code that sets your passphrase, on 2026-12-08 at 13:00; Bo Zwicker approved it, on 2026-12-08 at 14:00.")


def test_the_notice_stays_on_their_work_beside_what_waits_for_them(hub):
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])
    hub.issue_setup_code(M(hub, "una"), "finn")
    hub.set_roles(M(hub, "una"), "mel", ["dock-office", "yard-lead"])     # another thing finn is to approve
    assert "A setup code for your account was asked for by Una Falk" in ask(App(hub, dev=True), "finn", "GET", "/your-work")[2]


# ------------------------------------------------------------------------------------------------ the page
def test_the_page_asks_shows_the_code_once_and_a_second_policy_owner_approves_it_there(hub):
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])
    app = App(hub, dev=True)
    assert "Ask for a setup code" in ask(app, "una", "GET", "/team/finn")[2]
    page = ask(app, "una", "POST", "/team/finn/setup-code")[2]
    given = re.search(r"<pre>([A-Z2-9-]{23})</pre>", page).group(1)
    assert "It does nothing until a second policy owner approves it" in page
    again = ask(app, "una", "GET", "/team/finn")[2]
    assert given not in again and "Withdraw it" in again and "Approve and sign" not in again
    shown = ask(app, "bo", "GET", "/team/finn")[2]
    assert "Let a setup code set Finn Corkum" in shown and "Approve and sign" in shown and given not in shown
    assert "Let a setup code set" not in ask(app, "mel", "GET", "/team/finn")[2]     # nobody else reads of it
    code, head, _ = ask(app, "bo", "POST", "/settings/policy/approve", kind=CODE, key="finn", version=waiting(hub, "finn")["version"])
    assert code == 303 and "The setup code works now, once." in ask(app, "bo", "GET", head["Location"])[2]
    assert hub.redeem_setup_code("finn", given, WORDS)


def test_with_nobody_to_approve_it_the_page_says_who_can_make_one(hub):
    hub.authz.delete([("organization:main", "owner", "member:una"), ("organization:main", "owner", "member:finn")])
    page = ask(App(hub, dev=True), "una", "GET", "/team/finn")[2]
    assert "nova member passphrase-link finn --as finn" in page and 'action="/team/finn/setup-code"' not in page


def test_where_somebody_else_signs_people_in_none_is_given(hub, monkeypatch):
    monkeypatch.setattr("nova.integrations.gateway.signs_people_in", lambda env=None: "Keycloak")
    hub.authz.write([("organization:main", "policy_owner", "member:bo")])
    for actor in (M(hub, "una"), SERVER):
        for mid in ("mel", "finn"):
            with pytest.raises(Invalid, match="Keycloak signs people in here"):
                hub.issue_setup_code(actor, mid)
    assert not hub.db.setup_codes.count({}) and waiting(hub, "finn") is None
