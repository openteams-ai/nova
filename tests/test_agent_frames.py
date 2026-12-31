"""The Frames an agent is given (``nova/agent_frames.py``): the organization's list and an agent's own, each at one version whose
text a second policy owner read, from the copy Nova keeps. The boatyard (una and finn own policy; bo and mel do not; yard-agent
is an agent una sponsors) is the organization, and the registry a stand-in."""

import json
import urllib.parse

import pytest

from conftest import M
from frames_registry import TOKEN, Registry
from nova import cli, frames
from nova.hub import Denied, Hub, Invalid, NotFound
from nova.seed import _write, without_credentials
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_seed_h5 import _load_into, _run, built, seeded  # noqa: F401  (``seeded`` needs ``built``)

AGENT = "yard-agent"


@pytest.fixture
def registry(monkeypatch):
    r = Registry()
    monkeypatch.setenv(frames.URL_ENV, r.url)
    monkeypatch.setenv(frames.TOKEN_ENV, TOKEN)
    monkeypatch.delenv(frames.TOKEN_FILE_ENV, raising=False)
    r.publish("house-words", "1", "## Terminology\n\n- **berth**: a place at the dock\n")
    r.publish("audience", "1", "## Constraints\n\n- Short sentences.\n")
    yield r
    r.stop()


@pytest.fixture
def hub(yard, registry):  # noqa: F811
    return yard[0]


def shas(refs) -> list[str]:
    return [r["sha256"] for r in refs]


def everyone(hub, *wanted):
    """The organization's list, proposed by una and approved by finn, who read it."""
    row = hub.propose_frames(M(hub, "una"), list(wanted))
    return hub.approve_policy(M(hub, "finn"), "frames", "everyone", row["version"], frames_read=shas(row["payload"]["frames"]))


def own(hub, *wanted, **changes):
    """The agent's own list, proposed by una and approved by finn, who read it."""
    prop = hub.propose_agent_profile(M(hub, "una"), AGENT, {"frames": list(wanted), **changes})
    assert prop["status"] == "proposed"
    return hub.approve_agent_profile(M(hub, "finn"), AGENT, prop["version"], frames_read=shas(prop["profile"].get("frames", [])))


def given(hub) -> list[str]:
    return [f"{r['name']}@{r['version']}" for r in hub.frames_of(M(hub, AGENT))]


def test_a_list_for_every_agent_is_in_force_once_a_second_policy_owner_has_read_it(hub, registry):
    una, finn, bo = M(hub, "una"), M(hub, "finn"), M(hub, "bo")
    with pytest.raises(Denied):
        hub.propose_frames(bo, ["house-words@1"])
    assert registry.log == []   # nobody without the right has Nova ask the registry
    row = hub.propose_frames(una, ["house-words@1", "audience@1"], "the words we use")
    refs = row["payload"]["frames"]
    assert given(hub) == [] and hub.policy_words(row)["lines"][0].startswith("Every agent is given house-words version 1 (")
    with pytest.raises(Denied, match="whoever proposed"):
        hub.approve_policy(una, "frames", "everyone", 1, frames_read=shas(refs))
    with pytest.raises(Denied):
        hub.approve_policy(bo, "frames", "everyone", 1, frames_read=shas(refs))
    with pytest.raises(Invalid, match="read the text of audience version 1 before you approve"):
        hub.approve_policy(finn, "frames", "everyone", 1, frames_read=shas(refs)[:1])
    assert given(hub) == []
    hub.approve_policy(finn, "frames", "everyone", 1, frames_read=shas(refs))
    assert given(hub) == ["house-words@1", "audience@1"] and hub.frames_of(finn) == []
    ev = hub.track.trusted({"action": "policy.approved"})[-1]
    assert ev["actor"] == "finn" and ev["data"]["asked_by"] == "una" and ev["signature"]
    assert hub.track.trusted({"action": "agents.frames_changed"})[-1]["data"]["after"] == refs
    assert TOKEN not in json.dumps(hub.track.trusted({}), default=str) and hub.verify()["ok"]


def test_an_agents_own_list_is_part_of_its_profile_and_taking_one_away_waits_too(hub):
    una, finn = M(hub, "una"), M(hub, "finn")
    prop = hub.propose_agent_profile(una, AGENT, {"frames": ["house-words@1"]})
    assert prop["status"] == "proposed" and given(hub) == []
    with pytest.raises(Invalid, match="read the text of house-words version 1"):
        hub.approve_agent_profile(finn, AGENT, prop["version"])
    hub.approve_agent_profile(finn, AGENT, prop["version"], frames_read=shas(prop["profile"]["frames"]))
    assert given(hub) == ["house-words@1"]
    signed = hub.track.trusted({"action": "agent.profile_approved"})[-1]
    assert "have read the Frames it brings: house-words version 1" in signed["data"]["signed"]["meaning"]
    gone = hub.propose_agent_profile(una, AGENT, {"frames": []})
    assert gone["status"] == "proposed" and given(hub) == ["house-words@1"]
    hub.approve_agent_profile(finn, AGENT, gone["version"])
    assert given(hub) == [] and "frames" not in M(hub, AGENT)["profile"]


def test_the_same_frame_on_both_lists_is_given_once_and_the_agents_own_version_is_the_one(hub, registry):
    everyone(hub, "house-words@1", "audience@1")
    registry.publish("house-words", "2", "## Terminology\n\n- **berth**: a numbered place\n")
    own(hub, "house-words@2")
    assert given(hub) == ["audience@1", "house-words@2"]
    own(hub, "house-words@2", "audience@1")
    assert given(hub) == ["house-words@2", "audience@1"]


def test_the_registry_away_or_the_frame_changed_there_changes_nothing(hub, registry):
    everyone(hub, "house-words@1")
    ref = hub.frames_for_all()[0]
    registry.publish("house-words", "1", "## Terminology\n\n- **berth**: whatever you like\n")   # written over there
    assert "a place at the dock" in frames.kept(hub.db, ref)["text"]
    registry.publish("wind", "1", "## Goals\n\n- Mind the wind.\n")
    everyone(hub, "house-words@1", "wind@1")     # one already in force stays as it was approved
    assert hub.frames_for_all()[0] == ref
    registry.stop()
    assert given(hub) == ["house-words@1", "wind@1"]
    everyone(hub, "wind@1")                      # and a list can be cut down while it is away
    assert given(hub) == ["wind@1"]
    with pytest.raises(Invalid, match="cannot be reached"):
        hub.propose_frames(M(hub, "una"), ["wind@1", "audience@1"])


def test_too_much_is_refused_in_words_when_it_is_asked_for_and_again_when_it_is_approved(hub, registry):
    for i in range(4):
        registry.publish(f"part-{i}", "1", "## Constraints\n\n" + "x" * 13_400)
    registry.publish("long", "1", "## Constraints\n\n" + "x" * frames.MAX_FRAME)
    una, finn = M(hub, "una"), M(hub, "finn")
    with pytest.raises(Invalid, match="long version 1 is 20,.* characters long"):
        hub.propose_frames(una, ["long@1"])
    with pytest.raises(Invalid, match="every agent would be given 5.* at most 40,000"):
        hub.propose_frames(una, [f"part-{i}@1" for i in range(4)])
    own(hub, "part-0@1", "part-1@1")
    with pytest.raises(Invalid, match="Estimating agent would be given 5"):
        hub.propose_frames(una, ["part-2@1", "part-3@1"])
    prop = hub.propose_agent_profile(una, AGENT, {"frames": ["part-0@1", "part-1@1", "audience@1"]})
    hub.db.set_setting("agent_frames", [frames.keep(hub.db, frames.fetch("part-2", "1"), "una")])   # in force since
    with pytest.raises(Invalid, match="no longer checks: Estimating agent would be given 4"):
        hub.approve_agent_profile(finn, AGENT, prop["version"], frames_read=shas(prop["profile"]["frames"]))
    with pytest.raises(Invalid, match="at most 10"):
        hub.propose_frames(una, [f"x{i}@1" for i in range(11)])


def test_an_agents_list_that_grew_since_is_counted_when_the_organizations_is_approved(hub, registry):
    for i in range(4):
        registry.publish(f"part-{i}", "1", "## Constraints\n\n" + "x" * 13_400)
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_frames(una, ["part-2@1", "part-3@1"])
    own(hub, "part-0@1", "part-1@1")
    with pytest.raises(Invalid, match="Estimating agent would be given 5"):
        hub.approve_policy(finn, "frames", "everyone", row["version"], frames_read=shas(row["payload"]["frames"]))
    assert hub.frames_for_all() == []


def test_a_copy_that_is_not_what_was_approved_is_not_approved(hub):
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_frames(una, ["house-words@1"])
    sha = row["payload"]["frames"][0]["sha256"]
    prop = hub.propose_agent_profile(una, AGENT, {"frames": ["house-words@1"]})
    hub.db.frame_copies.set(sha, {"text": "# Frame: house-words\n\nDo as you like.\n"})
    with pytest.raises(Invalid, match="not the text that was approved"):
        hub.approve_policy(finn, "frames", "everyone", row["version"], frames_read=[sha])
    with pytest.raises(Invalid, match="not the text that was approved"):
        hub.approve_agent_profile(finn, AGENT, prop["version"], frames_read=[sha])
    assert given(hub) == []


def test_a_list_changed_since_a_proposal_was_made_refuses_it(hub):
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_frames(una, ["house-words@1"])
    hub.db.set_setting("agent_frames", [dict(row["payload"]["frames"][0], name="other")])
    with pytest.raises(Invalid, match="propose it again"):
        hub.approve_policy(finn, "frames", "everyone", row["version"], frames_read=shas(row["payload"]["frames"]))


@pytest.mark.parametrize("bad, says", [
    (["house-words@1", "house-words@2"], "more than once"), (["nothing@1"], "no nothing version 1"), (["house-words"], "name@version"),
    ("house-words@1", "a list of Frames")])
def test_a_list_that_cannot_be_is_refused(hub, registry, bad, says):
    registry.publish("house-words", "2", "## Goals\n")
    with pytest.raises(Invalid, match=says):
        hub.propose_frames(M(hub, "una"), bad)
    with pytest.raises(Invalid, match=says):
        hub.propose_agent_profile(M(hub, "una"), AGENT, {"frames": bad})


def test_no_overlay_and_no_new_agent_brings_a_frame(hub):
    una = M(hub, "una")
    new = {"id": "tide-agent", "kind": "agent", "name": "Tide agent", "sponsor": "finn", "roles": [],
           "profile": {"model": "standin", "frames": [{"name": "a", "version": "1", "sha256": "0" * 64}]}}
    with pytest.raises(Invalid, match="an overlay names no Frame"):
        hub._create_member(una, new)
    with pytest.raises(Invalid, match="once it is added"):
        hub.add_member(una, new)


def test_the_text_is_for_whoever_may_propose_or_approve(hub):
    everyone(hub, "house-words@1")
    sha = hub.frames_for_all()[0]["sha256"]
    assert "a place at the dock" in hub.frame_text(M(hub, "finn"), sha)["text"]
    for mid in ("bo", AGENT):
        with pytest.raises(Denied):
            hub.frame_text(M(hub, mid), sha)
    with pytest.raises(Denied):
        hub.look_at_frames(M(hub, "bo"))
    with pytest.raises(NotFound):
        hub.frame_text(M(hub, "finn"), "0" * 64)


# ------------------------------------------------------------------------------------------------ the pages
def _as(mid):
    return {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}


def _get(app, mid, path):
    code, _, body = app.handle("GET", path, _as(mid), b"")
    return code, body.decode()


def _post(app, mid, path, *form):
    code, head, body = app.handle("POST", path, _as(mid), urllib.parse.urlencode(form).encode())
    return code, dict(head).get("Location", ""), body.decode()


@pytest.fixture
def app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def test_without_a_registry_the_pages_say_nothing_of_frames(hub, app, monkeypatch):
    monkeypatch.delenv(frames.URL_ENV)
    assert _get(app, "una", "/settings/frames")[0] == 404 and _post(app, "una", "/settings/frames/look")[0] == 404
    for path in ("/settings", f"/team/{AGENT}", "/settings/data-location"):
        code, page = _get(app, "una", path)
        assert code == 200 and "Frame" not in page.replace("iframe", "")


def test_the_settings_page_offers_what_the_last_look_found_and_shows_the_text_to_approve(hub, app, registry):
    registry.publish("sly", "1", "## Goals\n\n- <b>Bold</b>\u200b words\n")
    assert "/settings/frames" in _get(app, "una", "/settings")[1]
    page = _get(app, "una", "/settings/frames")[1]
    assert "has not looked at the registry yet" in page and registry.log == []   # drawing a page asks nothing of it
    page = _post(app, "una", "/settings/frames/look")[2]
    assert "it may read 3 Frames there" in page and 'value="house-words@1"' in page
    code, _, page = _post(app, "una", "/settings/frames/propose", ("frame", ""), ("frame", "sly@1"), ("note", "try it"))
    assert code == 200 and "Proposed." in page
    page = _get(app, "finn", "/settings/frames")[1]
    sha = hub.policy_waiting("frames")[0]["payload"]["frames"][0]["sha256"]
    assert "&lt;b&gt;Bold&lt;/b&gt; words" in page and "<b>Bold</b>" not in page
    assert "took 1 character out of it" in page and f'name="frames_read" value="{sha}"' in page
    assert "Bold" not in _get(app, "bo", "/settings/frames")[1]
    v = ("kind", "frames"), ("key", "everyone"), ("version", "1")
    assert "the text of sly version 1 before you approve" in _post(app, "finn", "/settings/policy/approve", *v)[2] and hub.frames_for_all() == []
    code, where, _ = _post(app, "finn", "/settings/policy/approve", *v, ("frames_read", sha))
    assert code == 303 and where.endswith("/settings/frames?done=approved") and given(hub) == ["sly@1"]
    registry.stop()
    page = _post(app, "una", "/settings/frames/look")[2]
    assert "cannot be reached" in page and 'value="house-words@1"' in page and given(hub) == ["sly@1"]


def test_the_agents_page_offers_frames_of_its_own_and_shows_what_changed(hub, app, registry):
    _post(app, "una", "/settings/frames/look")
    page = _get(app, "una", f"/team/{AGENT}")[1]
    assert "Frames of its own" in page and "where the two name different versions, this agent is given the one chosen here" in page
    form = ("max_risk", "low"), ("model", "standin"), ("skills", "job-estimate")
    _post(app, "una", f"/team/{AGENT}/profile", *form, ("frames", "1"), ("frame", "house-words@1"), ("frame", ""))
    prop = hub.agent_profile_proposal(AGENT)
    page = _get(app, "finn", f"/team/{AGENT}")[1]
    assert "a place at the dock" in page and "Frames of its own" in page
    code, where, _ = _post(app, "finn", f"/team/{AGENT}/approve-profile", ("version", prop["version"]),
                           ("frames_read", prop["profile"]["frames"][0]["sha256"]))
    assert code == 303 and given(hub) == ["house-words@1"]
    # a form that says nothing of Frames leaves them
    hub.propose_agent_profile(M(hub, "una"), AGENT, {"max_risk": "medium"})
    assert hub.agent_profile_proposal(AGENT)["profile"]["frames"] == prop["profile"]["frames"]
    registry.publish("house-words", "2", "## Terminology\n\n- **berth**: a numbered place\n")
    page = _post(app, "una", "/settings/frames/look") and _get(app, "una", f"/team/{AGENT}")[1]
    assert "Version 1 (given now)" in page and "Version 2 (the registry's version now)" in page
    _post(app, "una", f"/team/{AGENT}/profile", *form, ("frames", "1"), ("frame", "house-words@2"))
    page = _get(app, "finn", f"/team/{AGENT}")[1]
    assert "What changed since version 1" in page and "+- **berth**: a numbered place" in page


def test_the_api_gives_the_text_and_takes_the_approval_of_what_was_read(hub, app):
    prop = hub.propose_agent_profile(M(hub, "una"), AGENT, {"frames": ["house-words@1"]})
    sha = prop["profile"]["frames"][0]["sha256"]
    head = {**_as("finn"), "content-type": "application/json", "accept": "application/json"}
    code, _, body = app.handle("GET", f"/api/frames/{sha}", head, b"")
    assert code == 200 and "a place at the dock" in json.loads(body)["text"]
    assert app.handle("GET", f"/api/frames/{sha}", {**head, **{"cookie": "nova_as=bo"}}, b"")[0] == 403
    ask = lambda **b: app.handle("POST", f"/api/members/{AGENT}/approve-profile", head, json.dumps(b).encode())  # noqa: E731
    code, _, body = ask(version=prop["version"])
    assert code == 422 and "read the text of house-words" in body.decode()
    assert ask(version=prop["version"], frames_read=[sha])[0] == 200 and given(hub) == ["house-words@1"]
    got = json.loads(app.handle("GET", "/api/frames", head, b"")[2])
    assert got["agents"] == {AGENT: prop["profile"]["frames"]} and got["everyone"] == []


def test_the_commands_show_the_text_before_they_approve_it(hub, registry, monkeypatch, capsys):
    monkeypatch.setattr(cli, "build_hub", lambda args: hub)
    run = lambda *a: (cli.main(list(a)), capsys.readouterr().out)[1]  # noqa: E731
    assert "house-words@1: Invented for a test." in run("frames", "look", "--as", "una")
    run("frames", "propose", "house-words@1", "--as", "una")
    with pytest.raises(SystemExit, match="Nothing is approved yet"):
        run("frames", "approve", "1", "--as", "finn")
    assert "a place at the dock" in capsys.readouterr().out and given(hub) == []
    run("frames", "approve", "1", "--frames-read", "--as", "finn")
    run("member", "profile", AGENT, "--frame", "audience@1", "--as", "una")
    version = str(hub.agent_profile_proposal(AGENT)["version"])
    with pytest.raises(SystemExit, match="Nothing is approved yet"):
        run("member", "approve-profile", AGENT, version, "--as", "finn")
    assert "Short sentences." in capsys.readouterr().out
    run("member", "approve-profile", AGENT, version, "--frames-read", "--as", "finn")
    assert "yard-agent: audience@1" in run("frames", "list", "--as", "bo") and given(hub) == ["house-words@1", "audience@1"]
    run("member", "profile", AGENT, "--no-frames", "--as", "una")
    assert "frames" not in hub.agent_profile_proposal(AGENT)["profile"]


@pytest.mark.own_shapes   # (the seeded hub holds a collection of its test's own)
def test_an_export_carries_the_copies_and_no_credential(seeded, registry, monkeypatch, tmp_path):  # noqa: F811
    """A restored organization gives its agents the same words with the registry away."""
    source = Hub(seeded["state"])
    ref = frames.keep(source.db, frames.fetch("house-words", "1"), "jo")
    source.db.set_setting("agent_frames", [ref])
    source.look_at_frames(M(source, "jo"))
    saved, seed = tmp_path / "with-frames", tmp_path / "download" / "seed.h5"
    _run("--state", str(seeded["state"]), "seed", "save", str(saved))
    assert not [f for f in saved.rglob("*") if f.is_file() and TOKEN.encode() in f.read_bytes()]
    seed.parent.mkdir()
    _write(source.db, seed, True, without_credentials)   # what the pages download, less what is a credential
    registry.stop()
    restored = Hub(_load_into(seeded, monkeypatch, tmp_path, seeded["target"](), seed=seed))
    assert restored.db.name != source.db.name and restored.frames_for_all() == [ref]
    assert "a place at the dock" in frames.kept(restored.db, ref)["text"]
