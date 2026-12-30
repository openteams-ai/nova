"""Where data goes: what an overlay's ``models.hosted`` and ``internet`` say is the organization's to change under Settings.

A policy owner stops using, or replaces, the model the overlay lists; and, agent by agent, changes what an agent reads the
internet with and whether it answers a mention. A second policy owner approves, the overlay's checks run again on approval, and
the organization's own version stands over an overlay upgrade, which comes as a proposal with a diff. The organization is the
neutral boatyard, copied with its own pack: a read-only agent with internet access and a listed model, a second agent that holds
a group that writes, and a third that can read only.

A model is chosen from a drop-down of those the server's keys reach, never typed. The provider's API is a stand-in (``api``).
"""
import re
import urllib.parse

import pytest

import defs
from conftest import M
from nova import pack as packmod
from nova.hub import Denied, Hub, Invalid
from nova.models import Anthropic, ModelError
from test_core_is_neutral import NEUTRAL
from test_model_choices import GROUP, HAIKU, KEY, NO_KEY, OFF, OPUS, api, gateway  # noqa: F401 - the provider's stand-in

FORM = {"content-type": "application/x-www-form-urlencoded"}
SEARCH = {"provider": "searxng", "url": "http://127.0.0.1:9"}
INTERNET = {"agents": ["scout-agent"], "allow_domains": ["python.org"], "search": SEARCH, "only": {"scout-agent": ["fetch"]},
            "comments": {"agents": ["scout-agent"]}}
HOSTED = [{"provider": "Anthropic", "region": "outside Canada", "models": [OPUS], "agents": ["scout-agent"]}]


def _edit(d):
    d["groups"].append({"id": "scout", "name": "Scout", "description": "Reads berths and nothing else."})
    d["access"]["schemes"]["berths"]["view"].append("scout")
    agent = lambda mid, name, groups, **profile: {"id": mid, "kind": "agent", "name": name, "sponsor": "una", "groups": groups,
                                                  "profile": {"model": "standin", "max_risk": "low", "skills": [], **profile}}
    d["members"] += [agent("scout-agent", "Scout agent", ["scout"], model=OPUS),
                     agent("writer-agent", "Writer agent", ["shipwright"]),
                     agent("later-agent", "Later agent", ["scout"])]
    d["models"] = {"hosted": [dict(e) for e in HOSTED]}
    d["internet"] = {**INTERNET, "only": dict(INTERNET["only"]), "comments": dict(INTERNET["comments"])}


@pytest.fixture
def org(monkeypatch, tmp_path, api):  # noqa: F811
    """``(hub, root)``: the boatyard with its own pack (above), installed; ``root`` is its pack folder, changed by a test that
    upgrades it."""
    import shutil
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "no-modules")
    root = tmp_path / "pack"
    shutil.copytree(NEUTRAL, root)
    defs.edit(root / "pack", _edit)
    hub = Hub(None, pack=str(root))
    hub.install(str(root))
    hub.models = gateway(hub)
    return hub, root


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def _as(mid):
    return {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", **FORM}


def _post(app, mid, path, *pairs):
    return app.handle("POST", path, _as(mid), urllib.parse.urlencode(list(pairs)).encode())


def _approve(hub, row, kind="hosted"):
    return hub.approve_policy(M(hub, "finn"), kind, row["key"], row["version"])


def test_the_model_the_overlay_lists_is_stopped_by_proposal_and_approval(org):
    hub, _ = org
    una = M(hub, "una")
    assert OPUS in hub.hosted_models("scout-agent")
    with pytest.raises(Denied):
        hub.propose_hosted(M(hub, "mel"), "scout-agent", OPUS, stop=True)
    row = hub.propose_hosted(una, "scout-agent", OPUS, stop=True)
    assert OPUS in hub.hosted_models("scout-agent")   # nothing changes before a second owner approves
    assert "Scout agent's profile still names" in " ".join(hub.policy_words(row)["lines"])
    _approve(hub, row)
    assert OPUS not in hub.hosted_models("scout-agent") and hub.hosted_stopped() == {f"scout-agent|{OPUS}"}
    assert not any(OPUS in h["models"] for h in hub.models.policy())   # what a step is run on is read from the same list
    with pytest.raises(Exception, match="has not listed it"):
        hub.models.backend(OPUS, M(hub, "scout-agent"))
    # the agent's profile still names it: said plainly where the profile is shown, never silently
    assert "no longer lists it" in hub.model_unlisted(M(hub, "scout-agent"))
    page = _app(hub).handle("GET", "/team/scout-agent", _as("una"), b"")[2].decode()
    assert 'id="model-unlisted"' in page and "no longer lists it" in page
    # and it can be used again: the overlay's own entry returns, as the overlay says it
    again = hub.propose_hosted(una, "scout-agent", OPUS)
    _approve(hub, again)
    assert OPUS in hub.hosted_models("scout-agent") and hub.hosted_stopped() == set()
    assert hub.model_unlisted(M(hub, "scout-agent")) is None


def test_the_model_the_overlay_lists_is_replaced_by_another_model(org):
    hub, _ = org
    row = hub.propose_hosted(M(hub, "una"), "scout-agent", HAIKU, files=True, replaces=OPUS)
    assert "instead of" in hub.policy_words(row)["title"]
    _approve(hub, row)
    assert OPUS not in hub.hosted_models("scout-agent")
    assert hub.hosted_models("scout-agent")[HAIKU]["files"] is True and hub.files_allowed("scout-agent", HAIKU)
    with pytest.raises(Invalid, match="nothing to replace"):
        hub.propose_hosted(M(hub, "una"), "scout-agent", OPUS, replaces="anthropic/claude-nothing")


def test_an_agent_is_given_the_search_tool_by_proposal(org):
    hub, _ = org
    una = M(hub, "una")
    assert hub.internet_agent("scout-agent")["tools"] == ["fetch"]
    with pytest.raises(Invalid, match="not something"):
        hub.propose_internet_agent(una, "scout-agent", tools=["fetch", "mcp:nothing"])
    row = hub.propose_internet_agent(una, "scout-agent", tools=["fetch", "search"])
    assert hub.pack.internet["only"]["scout-agent"] == ["fetch"]   # not before it is approved
    _approve(hub, row, "internet")
    assert hub.pack.internet["only"]["scout-agent"] == ["fetch", "search"]
    assert hub.internet_agent("scout-agent")["here"] and hub.internet_words("scout-agent").startswith("may read the internet with: search")
    # the hub as another process opens it: the pinned table with this on top
    opened = hub._internet_with_local(hub.db.get_setting("pack_config")["internet"])
    assert opened["only"]["scout-agent"] == ["fetch", "search"] and opened["allow_domains"] == ["python.org"]
    # the addresses are still changed as before, and keep what was approved per agent
    more = hub.propose_internet(una, add=["pypi.org"])
    _approve(hub, more, "internet")
    assert hub.pack.internet["only"]["scout-agent"] == ["fetch", "search"] and "pypi.org" in hub.pack.internet["allow_domains"]


def test_an_agent_with_a_role_that_writes_is_refused_internet_access_in_words(org):
    hub, _ = org
    una = M(hub, "una")
    with pytest.raises(Invalid, match="has internet access, and its groups let it change things"):
        hub.propose_internet_agent(una, "writer-agent", tools=["fetch"])
    # asked while it could only read, then given a role that writes: the approval holds the checks again
    row = hub.propose_internet_agent(una, "later-agent", tools=["fetch"])
    hub.set_roles(una, "later-agent", ["scout", "shipwright"])   # not a web agent yet: nothing refuses
    hub.approve_roles(M(hub, "finn"), "later-agent")
    assert "shipwright" in hub.roles_of("later-agent")
    with pytest.raises(Invalid, match="cannot hold a group that"):
        _approve(hub, row, "internet")
    assert not hub.internet_agent("later-agent")["web"] and "later-agent" not in hub.pack.internet["agents"]
    assert hub.db.get_setting("internet_local") is None
    assert hub.db.policy_changes.get(f"internet|agent:later-agent@{row['version']}")["status"] == "proposed"


def test_an_agent_may_answer_mentions_or_not(org):
    hub, _ = org
    una, scout = M(hub, "una"), M(hub, "scout-agent")
    assert hub.web_comments(scout) and hub.hears_mentions(scout)
    stop = hub.propose_internet_agent(una, "scout-agent", comments=False)
    assert hub.web_comments(scout)
    _approve(hub, stop, "internet")
    assert not hub.web_comments(M(hub, "scout-agent")) and not hub.hears_mentions(M(hub, "scout-agent"))
    assert hub.pack.internet["only"]["scout-agent"] == ["fetch"]   # its tools did not change
    with pytest.raises(Invalid, match="only with internet access"):
        hub.propose_internet_agent(una, "later-agent", comments=True)
    back = hub.propose_internet_agent(una, "scout-agent", comments=True)
    _approve(hub, back, "internet")
    assert hub.web_comments(M(hub, "scout-agent"))
    # taking all its tools away is taking its internet access away, and its answering of mentions with it
    off = hub.propose_internet_agent(una, "scout-agent", tools=[])
    _approve(hub, off, "internet")
    assert not hub.is_web_agent(M(hub, "scout-agent")) and hub.hears_mentions(M(hub, "scout-agent"))


def test_an_upgrade_over_what_the_organization_changed_opens_a_proposal_with_a_diff(org):
    hub, root = org
    una, finn = M(hub, "una"), M(hub, "finn")
    _approve(hub, hub.propose_hosted(una, "scout-agent", OPUS, stop=True))
    _approve(hub, hub.propose_internet_agent(una, "scout-agent", tools=["fetch", "search"]), "internet")

    def upgrade(d):   # the overlay's new version: files on its model, and a different set of tools for the scout
        d["models"]["hosted"][0]["files"] = True
        d["internet"]["only"]["scout-agent"] = ["search"]
        d["organization"]["version"] = "2"
    defs.edit(root / "pack", upgrade)
    hub.review_pack(finn)
    got = hub.upgrade_pack(una)
    assert got["pack"]
    # the organization's own versions stand
    assert OPUS not in hub.hosted_models("scout-agent")
    assert hub.pack.internet["only"]["scout-agent"] == ["fetch", "search"]
    waiting = {r["key"]: r for r in hub.policy_waiting("overlay")}
    assert set(waiting) == {f"hosted:scout-agent|{OPUS}", "internet_agent:scout-agent"}
    lines = " ".join(hub.policy_words(waiting[f"hosted:scout-agent|{OPUS}"])["lines"])
    assert "may be given files" in lines and "stopped here" in lines
    lines = " ".join(hub.policy_words(waiting["internet_agent:scout-agent"])["lines"])
    assert "may read the internet with: search" in lines and "fetch, search" not in lines.split("Here")[0]
    # approving takes the overlay's version, and the organization's own is dropped
    _approve(hub, waiting[f"hosted:scout-agent|{OPUS}"], "overlay")
    _approve(hub, waiting["internet_agent:scout-agent"], "overlay")
    assert hub.hosted_models("scout-agent")[OPUS]["files"] is True and hub.hosted_stopped() == set()
    assert hub.pack.internet["only"]["scout-agent"] == ["search"] and not hub.internet_agent("scout-agent")["here"]


def test_an_upgrade_that_changes_nothing_the_organization_changed_proposes_nothing(org):
    hub, root = org
    una, finn = M(hub, "una"), M(hub, "finn")
    _approve(hub, hub.propose_hosted(una, "scout-agent", OPUS, stop=True))
    defs.edit(root / "pack", lambda d: d["organization"].update(version="2"))
    hub.review_pack(finn)
    hub.upgrade_pack(una)
    assert hub.policy_waiting("overlay") == [] and OPUS not in hub.hosted_models("scout-agent")


def test_the_page_offers_the_changes_to_a_policy_owner_and_to_no_one_else(org):
    hub, _ = org
    app = _app(hub)
    owner = app.handle("GET", "/settings/data-location", _as("una"), b"")[2].decode()
    other = app.handle("GET", "/settings/data-location", _as("mel"), b"")[2].decode()
    for what in ("Stop using it", "Replace it with another model", "/settings/data-location/internet-agent", "Change it"):
        assert what in owner and what not in other
    assert "changes only when" not in owner and "upgraded" not in owner
    assert "Scout agent" in other and "fetch" not in other.lower()   # read-only: what is in force is shown, nothing to change
    assert 'method="post"' not in other.split("<main", 1)[1]   # (each person's own pins are sent from the left panel)
    code, _, page = _post(app, "una", "/settings/data-location/internet-agent", ("agent", "scout-agent"), ("tool", "fetch"),
                          ("tool", "search"), ("note", "needs to look things up"))
    assert code == 200 and b"Proposed" in page and b"Waiting for approval" in page
    assert hub.pack.internet["only"]["scout-agent"] == ["fetch"]
    code, headers, _ = _post(app, "finn", "/settings/policy/approve", ("kind", "internet"), ("key", "agent:scout-agent"),
                             ("version", "1"))
    assert code == 303 and hub.pack.internet["only"]["scout-agent"] == ["fetch", "search"]
    code, _, page = _post(app, "una", "/settings/data-location/internet-agent", ("agent", "writer-agent"), ("tool", "fetch"))
    assert code == 422 and b"its groups let it change things" in page
    code, _, page = _post(app, "una", "/settings/data-location/models", ("agent", "scout-agent"), ("spec", OPUS), ("stop", "1"))
    assert code == 200 and b"Proposed" in page


# ------------------------------------------------------------------------------------------ the model is chosen, never typed
def _page(app, mid="una"):
    return app.handle("GET", "/settings/data-location", _as(mid), b"")[2].decode()


def _forms(page):
    """The Model field, with the button, of the form that replaces the scout's model and of the one that adds a model."""
    out = [f for f in re.findall(r'<form method="post" action="/settings/data-location/models".*?</form>', page, re.S)
           if "<select name=\"spec\"" in f]
    assert ["Propose the replacement" in f for f in out] == [True, False] and "Propose it</button>" in out[1]
    return out


def _choices(form):
    return re.findall(r'<option value="([^"]+)"', re.search(r'<select name="spec".*?</select>', form, re.S).group(0))


def test_both_forms_offer_the_models_the_servers_key_reaches_and_no_page_asks_for_a_typed_id(org):
    """Every hosted model the provider lists for the key is there to propose, under the provider's name, whatever the
    organization allows now; the form that replaces a model leaves that one out; and nothing is chosen for the person."""
    hub, _ = org
    hub.models.backends["ollama"] = type("Never", (), {"external": False, "models": lambda self: pytest.fail("asked")})()
    app = _app(hub)
    page = _page(app)
    replace, add = _forms(page)
    assert _choices(add) == [OPUS, HAIKU] and _choices(replace) == [HAIKU]
    for form in (replace, add):
        assert f'required aria-describedby' in form and '<option value="">Choose a model</option>' in form
        assert f'<optgroup label="{GROUP}">' in form and " selected" not in form.split('name="spec"')[-1]
        assert "disabled" not in form and "The models this server&#x27;s keys reach now." in form
    hub.models.backends["ollama"] = gateway().backends["ollama"]
    profile = app.handle("GET", "/team/scout-agent", _as("una"), b"")[2].decode()
    typed = r'<input(?![^>]*type="hidden")[^>]*name="(?:spec|model|vision_model|reading_model)"'
    assert not re.findall(typed, page + profile) and '<select name="model"' in profile


def _off(gw, api):  # noqa: F811
    gw.allow_external = False


def _keyless(gw, api):  # noqa: F811
    gw.backends["anthropic"] = Anthropic(api_key="")


def _unauthorized(gw, api):  # noqa: F811
    api["fails"] = ModelError('https://api.anthropic.com/v1/models?limit=100 answered 401: {"type":"error","error":'
                              '{"type":"authentication_error","message":"invalid x-api-key"}}')


def _times_out(gw, api):  # noqa: F811
    api["fails"] = ModelError("cannot reach https://api.anthropic.com/v1/models?limit=100: timed out")


def _lists_none(gw, api):  # noqa: F811
    api["says"] = {"data": []}


@pytest.mark.parametrize("how, why", [
    (_off, OFF), (_keyless, NO_KEY), (_unauthorized, "Anthropic did not answer: invalid x-api-key (401)"),
    (_times_out, "Anthropic did not answer: cannot reach the server: timed out"),
    (_lists_none, "Anthropic lists no models for this key")])
def test_the_forms_say_why_when_there_is_no_model_to_choose(org, api, how, why):  # noqa: F811
    hub, _ = org
    how(hub.models, api)
    page = _page(_app(hub))
    for form in _forms(page):
        assert _choices(form) == [] and re.search(r'<select name="spec"[^>]* disabled', form) and f'class="help">{why}.</small>' in form
        assert re.search(r'<button class="primary" disabled>Propose (it|the replacement)</button>', form)
    assert KEY not in page


def test_the_replace_form_says_so_when_the_provider_lists_no_other_model(org, api):  # noqa: F811
    hub, _ = org
    api["says"] = {"data": [{"id": OPUS.partition("/")[2]}]}
    replace, add = _forms(_page(_app(hub)))
    assert "Anthropic lists no other model for this key." in replace and re.search(r'<select name="spec"[^>]* disabled', replace)
    assert _choices(add) == [OPUS] and "disabled" not in add


def test_a_model_the_drop_down_does_not_offer_is_refused_and_a_rows_own_buttons_still_work(org, api):  # noqa: F811
    """A post made by hand gets no further than the list: nothing is proposed. A model the organization lists already may be one
    the provider has since taken off its list: letting it be given files, stopping it and using it again name that model."""
    hub, _ = org
    app, made_up = _app(hub), "anthropic/claude-made-up-1"
    send = lambda *pairs: _post(app, "una", "/settings/data-location/models", ("agent", "scout-agent"), *pairs)
    for pairs, says in (((("spec", made_up),), f"{made_up} is not among the models Anthropic lists for this server&#x27;s key"),
                        ((("spec", made_up), ("replaces", OPUS)), "choose one from the list"),
                        ((("spec", ""),), "choose a model"), ((("spec", "ollama/qwen3:14b"),), "runs on the premises")):
        code, _, page = send(*pairs)
        assert code == 422 and says in page.decode() and hub.policy_waiting("hosted") == []
    code, _, page = _post(app, "una", "/settings/data-location/models", ("agent", "no-one"), ("spec", HAIKU))
    assert code == 422 and f'<option value="{HAIKU}" selected>' in _forms(page.decode())[1]   # refused for something else: kept
    api["says"] = {"data": [{"id": HAIKU.partition("/")[2]}]}   # OPUS is on the provider's list no more
    hub.models._asked.clear()
    assert send(("spec", OPUS), ("files", "1"))[0] == 200
    _approve(hub, hub.policy_waiting("hosted")[0])
    assert hub.files_allowed("scout-agent", OPUS)
    assert send(("spec", OPUS), ("stop", "1"))[0] == 200
    _approve(hub, hub.policy_waiting("hosted")[0])
    assert OPUS not in hub.hosted_models("scout-agent")
    assert send(("spec", OPUS))[0] == 200   # "Use it again"
    _approve(hub, hub.policy_waiting("hosted")[0])
    assert OPUS in hub.hosted_models("scout-agent")
    code, _, page = send(("spec", OPUS), ("replaces", HAIKU))   # put in another's place it is chosen, so it must be offered
    assert code == 422 and "choose one from the list" in page.decode()


def test_a_model_chosen_in_settings_waits_for_a_second_policy_owner_and_is_then_offered_on_the_profile(org):
    """The whole way: not in the agent's own drop-down, proposed from the one in Settings, approved by another owner, and then
    in the agent's."""
    hub, _ = org
    app = _app(hub)
    profile = lambda: re.search(r'<select name="model".*?</select>', app.handle(
        "GET", "/team/writer-agent", _as("una"), b"")[2].decode(), re.S).group(0)
    assert HAIKU not in profile()
    code, _, page = _post(app, "una", "/settings/data-location/models", ("agent", "writer-agent"), ("spec", HAIKU), ("note", "try it"))
    assert code == 200 and b"A second policy owner approves it" in page and hub.hosted_models("writer-agent") == {}
    row = hub.policy_waiting("hosted")[0]
    where = ("kind", "hosted"), ("key", row["key"]), ("version", str(row["version"]))
    assert _post(app, "una", "/settings/policy/approve", *where)[0] == 403 and hub.hosted_models("writer-agent") == {}
    assert _post(app, "finn", "/settings/policy/approve", *where)[0] == 303
    assert list(hub.hosted_models("writer-agent")) == [HAIKU] and not hub.files_allowed("writer-agent", HAIKU)
    assert f'<option value="{HAIKU}">Claude Haiku 5.5 · claude-haiku-5-5</option>' in profile()


@pytest.mark.parametrize("path,pairs", [
    ("/settings/data-location/internet-agent", [("agent", "later-agent"), ("tool", "fetch")]), ("/settings/data-location/internet", [("add", "pypi.org")]),
    ("/settings/data-location/law", [("jurisdiction", "Nova Scotia")])])
def test_what_is_decided_on_the_page_a_proposal_was_made_from_comes_back_to_a_page(org, path, pairs):
    hub, _ = org
    app = _app(hub)
    status, _, body = _post(app, "una", path, *pairs)
    form = re.search(r'<form method="post" action="/settings/policy/withdraw".*?</form>', body.decode(), re.S)[0]
    status, headers, _ = _post(app, "una", "/settings/policy/withdraw", *re.findall(r'name="(\w+)" value="([^"]*)"', form))
    assert status == 303 and headers["Location"].endswith("/settings/data-location?done=withdrawn")
    assert app.handle("GET", headers["Location"].partition("?")[0], _as("una"), b"")[0] == 200
