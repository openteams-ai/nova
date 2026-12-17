"""The pages that offer "approve alone, as the organization's owner" (issue 121, phase 2): the button shows to the owner only
where the plain approval is refused to them, the form needs a reason and the signer's passphrase, and a call made with a token
never approves alone."""

from conftest import M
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
