"""The models an agent's profile may be given, from what the providers' own APIs say.

A hosted model (Claude) is offered when the server allows hosted models and holds the provider's key: every model the
provider's API lists. When it cannot be picked the form says why. One the organization has not listed for the agent may be
picked, and the change is the reviewed decision: a second policy owner approves it, and that lists it for the agent
(beside the pack's ``[[models.hosted]]``). No network: the provider's API is a stand-in, and the key a dummy set in
the test."""

import json
import re

import pytest

from chrome_helper import after_load, app_css, chrome_json
from conftest import M
from nova import models
from nova.hub import Denied, Invalid
from nova.models import Anthropic, ModelError, ModelGateway, NotAllowed
from nova.web import assets
from test_web import call, server, token  # noqa: F401 - the server fixture

KEY = "dummy-key-set-by-the-test"
OPUS, HAIKU = "anthropic/claude-opus-5-5", "anthropic/claude-haiku-5-5"
API = {"data": [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "type": "model"},
                {"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5", "type": "model"}]}
OFF = "Hosted models are not allowed on this server: whoever looks after the server switches them on"
NO_KEY = "No API key for Anthropic on this server (ANTHROPIC_API_KEY)"
GROUP = "Anthropic (hosted, outside the organization)"
ASKS = "This sends the agent&#x27;s work to Anthropic, outside the organization. A second policy owner must approve it."


@pytest.fixture
def api(monkeypatch):
    """Anthropic's models API, as a stand-in: the addresses asked, and whether it answers."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    state = {"asked": [], "says": API, "fails": None}

    def get(url, headers, timeout):
        state["asked"].append(url)
        assert headers["x-api-key"] == KEY  # the key goes to the provider, and nowhere else
        if state["fails"]:
            raise state["fails"]
        return state["says"]

    monkeypatch.setattr(models, "_get", get)
    return state


def gateway(hub=None, allow=True, key=KEY):
    gw = ModelGateway(hub, allow_external=allow)
    gw.backends["anthropic"] = Anthropic(api_key=key)
    gw.backends["ollama"] = type("Here", (), {"external": False, "models": lambda self: []})()
    gw.backends["litellm"] = type("Proxy", (), {"external": False, "models": lambda self: []})()
    return gw


def test_every_model_the_providers_api_lists_is_offered_when_the_server_allows_and_holds_the_key(api, monkeypatch):
    """Rule: with hosted models allowed and the provider's key set, the profile form is offered every model the
    provider's own API names, each with the name the API gives it, and none the organization has listed yet is
    listed for anyone. What the API said is kept for ``OFFERED_FOR`` seconds."""
    class Hub:
        class pack:
            models = {"hosted": [{"provider": "Anthropic", "region": "outside Canada", "agents": ["scribe-agent"],
                                  "models": [OPUS]}]}

    gw = gateway(Hub())
    monkeypatch.setattr(gw, "OFFERED_FOR", 3600)  # kept the whole test: a slow step must not ask again by the clock
    got = gw.offered()
    assert [(m["spec"], m["label"]) for m in got["models"] if m.get("hosted")] == [
        (OPUS, "Claude Opus 5.5"), (HAIKU, "Claude Haiku 5.5")]
    assert got["models"][0]["hosted"] == {"provider": "Anthropic", "region": "outside Canada", "agents": ["scribe-agent"]}
    assert got["models"][1]["hosted"] == {"provider": "Anthropic", "region": "us", "agents": []}
    assert got["hosted"] == [{"backend": "anthropic", "provider": "Anthropic", "why": None}]
    assert got["models"][-1]["spec"] == "standin" and api["asked"] == ["https://api.anthropic.com/v1/models?limit=100"]
    api["says"] = {"data": [{"id": "claude-new-9"}]}
    assert gw.offered() == got and len(api["asked"]) == 1  # kept: a page is not held up asking
    monkeypatch.setattr(gw, "OFFERED_FOR", 0)
    again = gw.offered()["models"]
    assert [m["spec"] for m in again if m.get("hosted")] == ["anthropic/claude-new-9"] and len(api["asked"]) == 2
    assert again[0]["label"] == "claude-new-9"  # an API that names no display name is shown by its id


def test_a_model_in_two_entries_is_offered_to_the_agents_of_both(api):
    """The form reads who a model is listed for: neither entry hides the other's agents."""
    class Hub:
        class pack:
            models = {"hosted": [{"provider": "Anthropic", "region": "outside Canada", "agents": ["scribe-agent"], "models": [OPUS], "files": True},
                                 {"provider": "Anthropic", "region": "outside Canada", "agents": ["scout-agent"], "models": [OPUS]}]}
    got = next(m for m in gateway(Hub()).offered()["models"] if m["spec"] == OPUS)["hosted"]
    assert got == {"provider": "Anthropic", "region": "outside Canada", "agents": ["scribe-agent", "scout-agent"]}


def test_the_form_says_why_no_hosted_model_is_offered(api):
    """Rule: the hosted group is there even when it cannot be used, with a reason: hosted models are off on this
    server, the provider's key is not set, or the provider did not answer (and nothing is asked when it is off or
    keyless)."""
    got = gateway(allow=False).offered()
    assert got["hosted"] == [{"backend": "anthropic", "provider": "Anthropic", "why": OFF}]
    assert [m["spec"] for m in got["models"]] == ["standin"] and not api["asked"]
    got = gateway(key="").offered()
    assert got["hosted"][0]["why"] == NO_KEY and not api["asked"] and got["unreached"] == {}
    api["fails"] = ModelError('https://api.anthropic.com/v1/models?limit=100 answered 401: {"type":"error","error":'
                              '{"type":"authentication_error","message":"invalid x-api-key"}}')
    got = gateway().offered()
    assert got["hosted"][0]["why"] == "Anthropic did not answer: invalid x-api-key (401)"
    assert KEY not in json.dumps(got) and [m["spec"] for m in got["models"]] == ["standin"]
    api["fails"] = ModelError("cannot reach https://api.anthropic.com/v1/models?limit=100: timed out")
    got = gateway().offered()
    assert got["hosted"][0]["why"] == "Anthropic did not answer: cannot reach the server: timed out"
    assert got["unreached"] == {}  # said once, in the hosted group


def _listed_for(hub, agent):
    return hub.hosted_models(agent)


def test_a_hosted_model_the_pack_does_not_list_is_refused_until_a_second_policy_owner_approves_it_for_the_agent(
        hub, api):
    """Rule: a hosted model is used only when the server allows it and the organization approved it for that agent, by its
    pack or by a second policy owner. A profile naming one the pack does not list is a proposal, never in force
    before a second owner approves it; the approval lists the model for that agent (provider and region from the
    backend), the track says who asked and who approved (never the key), and only then may the gateway use it."""
    rana, amara, agent = M(hub, "rana"), M(hub, "amara"), "scheduling-agent"
    gw = hub.models = gateway(hub)
    with pytest.raises(NotAllowed, match="has not listed it for Scheduling agent"):
        gw.backend(OPUS, M(hub, agent))
    out = hub.propose_agent_profile(rana, agent, {"model": OPUS}, "Claude drafts better")
    assert out["status"] == "proposed" and M(hub, agent)["profile"]["model"] != OPUS
    with pytest.raises(NotAllowed, match="has not listed it for Scheduling agent"):
        gw.backend(OPUS, M(hub, agent))  # proposed is not approved
    with pytest.raises(Denied, match="whoever proposed"):
        hub.approve_agent_profile(rana, agent, out["version"])
    assert _listed_for(hub, agent) == {} and not hub.db.events.exists({"action": "agent.hosted_listed"})
    hub.approve_agent_profile(amara, agent, out["version"])
    assert _listed_for(hub, agent) == {OPUS: {"provider": "Anthropic", "region": "us"}}
    assert gw.backend(OPUS, M(hub, agent))[1] == "claude-opus-5-5"
    with pytest.raises(NotAllowed, match="has not listed it for Intake agent"):  # for this agent alone
        gw.backend(OPUS, M(hub, "intake-agent"))
    ev = hub.db.events.find_one({"action": "agent.hosted_listed"})
    assert ev["subject"] == f"member:{agent}" and ev["actor"] == "amara" and ev["data"] == {
        "spec": OPUS, "provider": "Anthropic", "region": "us", "version": out["version"], "asked_by": "rana",
        "approved_by": "amara"}
    assert hub.db.events.count({"action": "agent.hosted_listed"}) == 1 and hub.track.verify()["ok"]
    assert KEY not in json.dumps(list(hub.db.events.find({})), default=str)
    # it is the organization's listing now, and the hub tells a runner away from it
    assert hub.organization_hosted() == [{"provider": "Anthropic", "region": "us", "models": [OPUS], "agents": [agent]}]
    # going back to a model here sends less outside, so it is in force at once; asking for the hosted one again is a change a
    # second owner approves again
    back = hub.propose_agent_profile(rana, agent, {"model": "standin"})
    assert back["status"] == "active" and M(hub, agent)["profile"]["model"] == "standin"
    again = hub.propose_agent_profile(rana, agent, {"model": OPUS})
    assert again["status"] == "proposed" and M(hub, agent)["profile"]["model"] == "standin"


def test_a_model_the_pack_lists_needs_no_listing_and_one_the_server_cannot_use_is_refused_with_the_reason(
        hub, api, monkeypatch):
    """A model the pack lists for the agent is approved as before (no listing of the organization's own); with hosted
    models off, or the key missing, a profile naming an unlisted one is refused, saying what is missing; a model off
    the premises whose provider the gateway does not know is listed by the pack alone."""
    rana, amara, agent = M(hub, "rana"), M(hub, "amara"), "scheduling-agent"
    gw = hub.models = gateway(hub, allow=False)
    with pytest.raises(Invalid, match=r"does not list it for scheduling-agent.*not allowed on this server"):
        hub.propose_agent_profile(rana, agent, {"model": OPUS})
    gw.allow_external, gw.backends["anthropic"].api_key = True, ""
    with pytest.raises(Invalid, match=r"does not list it for scheduling-agent.*ANTHROPIC_API_KEY"):
        hub.propose_agent_profile(rana, agent, {"model": OPUS})
    gw.backends["anthropic"].api_key = KEY
    out = hub.propose_agent_profile(rana, agent, {"model": OPUS})
    gw.allow_external = False  # turned off while it waited
    with pytest.raises(Invalid, match="no longer checks.*not allowed on this server"):
        hub.approve_agent_profile(amara, agent, out["version"])
    gw.allow_external = True
    monkeypatch.setattr(hub.pack, "models", {"hosted": [{"provider": "Anthropic", "region": "outside Canada",
                                                         "agents": [agent], "models": [OPUS]}]})
    hub.approve_agent_profile(amara, agent, out["version"])
    assert not hub.db.events.exists({"action": "agent.hosted_listed"}) and hub.organization_hosted() == []
    assert hub.hosted_models(agent) == {OPUS: {"provider": "Anthropic", "region": "outside Canada"}}
    # another off the premises (an Ollama cloud model): the pack lists it, nobody else
    gw.backends["ollama"] = type("Cloud", (), {"external": False, "is_external": lambda self, m: True,
                                               "models": lambda self: []})()
    with pytest.raises(Invalid, match="only a reviewed upgrade of the pack adds a model there"):
        hub.propose_agent_profile(rana, "intake-agent", {"model": "ollama/gpt-oss:120b-cloud"})


# ------------------------------------------------------------------------------------------------ the form
def _select(page, name="model"):
    return re.search(rf'<select name="{name}".*?</select>', page, re.S).group(0)


def _form(hub, server, api, allow=True, key=KEY):
    hub.models = gateway(hub, allow=allow, key=key)
    return _select(call(server, "GET", "/team/scheduling-agent", token(hub, "rana"))[1])


def test_the_profile_form_groups_the_models_and_says_why_a_hosted_one_cannot_be_picked(hub, server, api):
    """The model select has the local models, the hosted provider's group (each model by its name and id, one the
    organization has not listed marked as needing a second policy owner), and the stand-in; the group is there with one
    disabled line saying why when hosted models are off, the key is missing, or the provider did not answer."""
    sel = _form(hub, server, api)
    labels = re.findall(r'<optgroup label="([^"]*)"', sel)
    assert labels == [GROUP, "No model"]
    assert ('<option value="anthropic/claude-opus-5-5" data-asks="' + ASKS + '">Claude Opus 5.5 · claude-opus-5-5 · a '
            'second policy owner must approve it</option>') in sel
    assert 'value="standin" selected' in sel and "disabled" not in sel
    for allow, key, why in ((False, KEY, OFF), (True, "", NO_KEY)):
        sel = _form(hub, server, api, allow, key)
        assert f'<optgroup label="{GROUP}"><option disabled>{why}</option></optgroup>' in sel
        assert "anthropic/" not in sel.replace(GROUP, "")
    api["fails"] = ModelError("cannot reach https://api.anthropic.com: timed out")
    assert "<option disabled>Anthropic did not answer: cannot reach the server: timed out</option>" in _form(
        hub, server, api)
    # a model the provider lists but the gateway cannot ask the organization to list is shown, not pickable
    api["fails"] = None
    hub.models = gw = gateway(hub)
    gw.hostable = lambda spec: None
    sel = _select(call(server, "GET", "/team/scheduling-agent", token(hub, "rana"))[1])
    assert "Not yet allowed for this agent: the organization must list it among its hosted models" in sel
    assert 'value="anthropic/claude-opus-5-5"' not in sel
    # no picture is shown to a hosted model: it is no choice for the model that sees or reads
    page = call(server, "GET", "/team/scheduling-agent", token(hub, "rana"))[1]
    assert "anthropic/" not in _select(page, "vision_model") + _select(page, "reading_model")


def test_asking_for_a_hosted_model_on_the_form_waits_for_a_second_policy_owner_and_says_where_work_goes(
        hub, server, api):
    """Posting the form with a hosted model proposes it; the page a second policy owner opens says approving lists the
    model for the agent and where its work goes; approving puts it in force and lists it."""
    _form(hub, server, api)
    rana, amara = token(hub, "rana"), token(hub, "amara")
    code, _ = call(server, "POST", "/team/scheduling-agent/profile", rana,
                   form={"model": OPUS, "max_risk": "low", "note": "better drafts"})
    assert code in (200, 303)
    prop = hub.agent_profile_proposal("scheduling-agent")
    assert prop and prop["profile"]["model"] == OPUS
    page = call(server, "GET", "/team/scheduling-agent", amara)[1]
    assert "Approving lists claude-opus-5-5 for" in page and "its work goes to Anthropic, outside the organization" in page
    assert "Approve version" in page and M(hub, "scheduling-agent")["profile"]["model"] != OPUS
    code, _ = call(server, "POST", "/team/scheduling-agent/approve-profile", amara, form={"version": prop["version"]})
    assert code in (200, 303) and M(hub, "scheduling-agent")["profile"]["model"] == OPUS
    sel = _select(call(server, "GET", "/team/scheduling-agent", rana)[1])
    assert f'<option value="{OPUS}" selected>Claude Opus 5.5 · claude-opus-5-5</option>' in sel  # listed for it now
    assert f'<option value="{HAIKU}" data-asks=' in sel  # the other is still to be asked for


# ------------------------------------------------------------------------------------------------ in a browser
def _chrome_page(page: str, script: str, shot: str | None = None, width: int = 900) -> dict:
    """The page in headless Chrome with its own stylesheet (and fonts) and script; ``script`` returns what to read."""
    doc = re.sub(r'<link rel="stylesheet" href="/static/app.css">', lambda m: f"<style>{app_css()}</style>", page)
    doc = re.sub(r"<script[^>]*src=[^>]*></script>", "", doc)  # the page's script runs where the page ends
    doc = doc.replace("</body>", "<pre id=out></pre><script>" + assets.JS.replace("</script", "<\\/script") +
                      "</script><script>" + after_load(
                          "document.getElementById('out').textContent = JSON.stringify((() => {" + script + "})());")
                      + "</script></body>")
    return chrome_json(doc=doc, window=(width, 1100), budget=5000, shot=shot)


READ = """
const sel = document.querySelector('select[name=model]'), note = () => document.querySelector('[id^=ask-]');
const groups = [...sel.querySelectorAll('optgroup')].map((g) => ({label: g.label,
    options: [...g.querySelectorAll('option')].map((o) => ({text: o.textContent, disabled: o.disabled}))}));
const before = {hidden: note().hidden, text: note().textContent};
sel.value = 'anthropic/claude-opus-5-5'; sel.dispatchEvent(new Event('change'));
const asked = {hidden: note().hidden, text: note().textContent};
sel.value = 'standin'; sel.dispatchEvent(new Event('change'));
return {groups, before, asked, after: {hidden: note().hidden}};
"""


def test_in_a_browser_the_select_has_the_hosted_group_and_picking_a_model_to_ask_for_says_where_work_goes(
        hub, server, api):
    hub.models = gateway(hub)
    page = call(server, "GET", "/team/scheduling-agent", token(hub, "rana"))[1].replace(
        "<head>", "<head><base href='http://127.0.0.1/'>")
    got = _chrome_page(page, READ)
    assert [g["label"] for g in got["groups"]] == [GROUP, "No model"]
    assert [o["text"] for o in got["groups"][0]["options"]] == [
        "Claude Opus 5.5 · claude-opus-5-5 · a second policy owner must approve it",
        "Claude Haiku 5.5 · claude-haiku-5-5 · a second policy owner must approve it"]
    assert got["before"]["hidden"] and not got["asked"]["hidden"] and got["after"]["hidden"]
    assert got["asked"]["text"] == ("This sends the agent's work to Anthropic, outside the organization. "
                                    "A second policy owner must approve it.")
    hub.models = gateway(hub, allow=False)
    page = call(server, "GET", "/team/scheduling-agent", token(hub, "rana"))[1].replace(
        "<head>", "<head><base href='http://127.0.0.1/'>")
    got = _chrome_page(page, READ.replace("sel.value = 'anthropic/claude-opus-5-5'", "sel.value = 'standin'"))
    assert got["groups"][0] == {"label": GROUP, "options": [{"text": OFF, "disabled": True}]}
