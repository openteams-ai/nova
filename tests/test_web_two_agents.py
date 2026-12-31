"""An organization with two agents that read the web, each in a group of its own (core contract 1.90): it installs whichever of them
is made first, because a step that names ``internet`` counts the groups its web agents are declared with; a group no web agent is in
or declared with is still refused, and an agent without internet access never takes such a step, before the web agent exists or after.
A small invented organization (a chandlery); the stand-in model only, no network."""

import json
import re
from types import SimpleNamespace

import pytest

from conftest import item_for, snapshot_hub
from nova import web_access
from nova import workflows as wfmod
from nova.hub import Denied, Hub, Invalid
from nova.visibility import Viewer
from nova.web.server import App

FLOW = "chandlery-lookup"
SCOUT, SCRIBE, PLAIN = "scout-bot", "scribe-bot", "house-bot"


def bot(aid, group):
    return {"id": aid, "kind": "agent", "name": aid.replace("-", " ").title(), "sponsor": "first-owner", "groups": [group],
            "profile": {"model": "standin", "max_risk": "low", "skills": ["find"]}}


def org(root, agents, web=(SCOUT, SCRIBE), step=None, internet=None):
    """The organization's folder: ``agents`` in the order given, ``web`` those with internet access, ``step`` more of each web step,
    ``internet`` more of the organization's internet table."""
    d = root / "overlays" / "chandlery"
    for sub in ("skills", "workflows", "types"):
        (d / sub).mkdir(parents=True)
    (d / "types" / "Enquiry.json").write_text(json.dumps({
        "id": "Enquiry", "key": "ENQ", "label": "Enquiry", "plural": "Enquiries", "scheme": "desk", "title": "{title}",
        "workflow": {"id": FLOW, "when": "record.stage == 'open'"},
        "field": [{"name": "title", "type": "string", "required": True},
                  {"name": "stage", "type": "choice", "choices": ["open", "closed"], "required": True}],
        "lifecycle": {"field": "stage", "initial": "open", "abandoned": {"open": "open"}}}))
    groups = [{"id": g, "name": g.title(), "description": f"The {g} group."} for g in ("lead", "scout", "scribe", "house")]
    (d / "pack.json").write_text(json.dumps({
        "base": "base", "requires": [],
        "organization": {"requires_core": "1.19", "id": "chandlery", "name": "Chandlery", "escalation_role": "lead",
                         "timezone": "America/Toronto"},
        "schemes": [{"id": "desk", "name": "Desk questions", "description": "The desk's questions.", "record_types": ["Enquiry"]}],
        "groups": groups, "internet": {"agents": list(web), "search": {"provider": "none"}, **(internet or {})},
        "access": {"schemes": {"desk": {"view": ["lead", "scout", "scribe", "house"], "create": ["lead"], "edit": ["lead"],
                                        "delete": ["lead"], "move": ["lead"]}},
                   "workflows": {FLOW: {"start": ["lead"], "exits": {"found": ["scout"], "read": ["lead"], "written": ["scribe"],
                                                                     "agreed": ["lead"]}}},
                   "organization": {"policy_owner": ["lead"], "member_admin": ["lead"]}},
        "members": list(agents)}, indent=1))
    (d / "skills" / "find.json").write_text(json.dumps({
        "id": "find", "title": "Find", "instructions": "Say what you found.",
        "output": [{"name": "summary", "type": "text", "required": True}]}))

    def web_step(wid, title):
        return [{"id": wid, "title": title, "kind": "task", "skill": "find", "risk": "low", "context": ["record:desk"],
                 "internet": ["fetch"], **(step or {})}]

    def person(wid, reads):
        return [{"id": wid, "title": "Read it", "kind": "task", "persons_only": True, "context": [reads],
                 "fields": [{"name": n, "type": "text", "required": False} for n in ("ok", "comment")]}]
    (d / "workflows" / f"{FLOW}.json").write_text(json.dumps({
        "id": FLOW, "title": "Look an enquiry up", "summary": "One agent looks, a person reads, another writes, a person agrees.",
        "record": "Enquiry", "start": {"to": "looking"},
        "state": [{"id": "looking", "label": "Looking", "work": web_step("look", "Look it up")},
                  {"id": "reading", "label": "Reading", "work": person("read-it", "look")},
                  {"id": "writing", "label": "Writing", "work": web_step("write", "Write it")},
                  {"id": "agreeing", "label": "Agreeing", "work": person("agree", "write")},
                  {"id": "over", "label": "Over", "tone": "done", "terminal": True}],
        "edge": [{"id": "found", "from": "looking", "to": "reading"}, {"id": "read", "from": "reading", "to": "writing"},
                 {"id": "written", "from": "writing", "to": "agreeing"}, {"id": "agreed", "from": "agreeing", "to": "over"}]}))
    return str(d)


def installed(tmp_path, agents, **kw):
    h = Hub(tmp_path / "state")
    h.install(org(tmp_path, agents, **kw))   # no people yet: its agents are made with the first owner, one at a time
    h.make_first_owner("Lena Ross")
    return h


def refused(call) -> str:
    with pytest.raises((Invalid, Denied, ValueError)) as got:
        call()
    return f"{got.value} {getattr(got.value, 'problems', '')}"


NOBODY = "names internet, but no agent with internet access is in a group that takes it"


@pytest.mark.parametrize("order", [(SCOUT, SCRIBE), (SCRIBE, SCOUT)])
def test_an_organization_with_two_web_agents_installs_whichever_is_made_first(tmp_path, monkeypatch, order):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    group = {SCOUT: "scout", SCRIBE: "scribe"}
    h = installed(tmp_path, [bot(a, group[a]) for a in order])
    assert h.web_roles() == {"scout", "scribe"}
    assert web_access.checked(h, h.workflow(FLOW)[0]) == []


def test_a_group_no_web_agent_is_in_or_declared_with_is_still_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    said = refused(lambda: installed(tmp_path, [bot(SCOUT, "scout")], web=(SCOUT,)))
    assert "step write" in said and NOBODY in said and "step look" not in said


def test_a_declared_group_counts_for_that_sentence_alone_and_the_answer_kept_follows_the_declaration(tmp_path, monkeypatch):
    """Before its web agent exists a group holds no work of the web but what names ``internet``: what is outside work, and who is
    barred, still goes by the members there are. What was found of a workflow is found again when the declaration changes."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    h = installed(tmp_path, [bot(SCOUT, "scout"), bot(SCRIBE, "scribe")])
    wf = h.workflow(FLOW)[0]
    monkeypatch.setattr(type(h), "web_roles", lambda self: frozenset({"scout"}))   # the second is not made yet
    assert web_access.checked(h, wf) == []
    plain = {"id": PLAIN, "kind": "agent", "roles": ["scribe"]}
    assert "only one with internet access" in web_access.plain_barred(h, plain, wf.step("write"))
    text = SimpleNamespace(kind="task", internet=[], takers=["scribe"], agents_may=True, skill="find", block=None, context=[], reads_fetched=False)
    assert web_access.outside_kind(text, h.web_roles(), {}) is None     # the declared group makes nothing else outside work
    for part in h.pack.all_parts():
        monkeypatch.setattr(part, "members", [m for m in part.members if m["id"] != SCRIBE])
    assert [p for p in web_access.checked(h, wf) if NOBODY in p] == [f"step write: {NOBODY}"]


def test_an_agent_without_internet_access_never_takes_a_step_that_names_it_before_the_web_agent_exists_or_after(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    plain = bot(PLAIN, "scribe")
    said = refused(lambda: installed(tmp_path / "a", [plain, bot(SCOUT, "scout"), bot(SCRIBE, "scribe")]))   # made before it
    assert PLAIN in said and "outside" in said
    h = installed(tmp_path / "b", [bot(SCOUT, "scout"), bot(SCRIBE, "scribe"), bot(PLAIN, "house")])
    said = refused(lambda: h._create_member(
        {"id": "test", "kind": "installer"}, {**plain, "id": "late-bot", "name": "Late bot", "sponsor": "lena-ross", "roles": ["scribe"]}))
    assert "no internet access" in said
    wf = h.workflow(FLOW)[0]
    forced = {**h.member(PLAIN), "roles": ["scout", "scribe"]}
    assert not h.engine._agent_fits(forced, wf.step("write"), "find")
    assert h.engine._agent_fits(h.member(SCRIBE), wf.step("write"), "find")


# ------------------------------------------------------------------------------------------------ a step that can do without the web
def at_first_step(h):
    """The organization's first enquiry, and the item of the step an agent looks it up in."""
    q = h.create_record(h.member("lena-ross"), "Enquiry", {"title": "Which rope?", "stage": "open"})
    run = next(r for r in h.engine.runs(record=f"Enquiry/{q['id']}", limit=5) if r["workflow_id"] == FLOW)
    return run["id"], item_for(h, run, "look")


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return org(tmp_path_factory.mktemp("chandlery"), [bot(SCOUT, "scout"), bot(SCRIBE, "scribe")], step={"internet_optional": True})


@pytest.fixture
def optional(folder, monkeypatch):
    """The organization whose web steps can do without the web; the server's internet access is off."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)

    def build(h):
        h.install(folder)
        h.make_first_owner("Lena Ross")
    return snapshot_hub("web-two-agents:optional", folder, build)


def test_with_the_internet_off_a_step_that_can_do_without_the_web_is_done_by_an_agent_that_is_told_so(optional, monkeypatch):
    h = optional
    run, item = at_first_step(h)
    scout, step = h.member(SCOUT), h.workflow(FLOW)[0].step("look")
    assert h.engine._agent_fits(scout, step, "find") and h.engine.item(item)["status"] == "open"
    h.engine.claim(scout, item)
    view = h.engine.context(scout, item)
    assert view["internet"]["tools"] == [] and view["internet"]["off"] == web_access.WITHOUT_WEB_SAID
    assert view["step"]["instructions"].endswith(web_access.WITHOUT_WEB) and "Never say or suggest that you searched" in web_access.WITHOUT_WEB
    got = h.engine.internet(scout, item, "web_fetch", {"url": "https://example.org/a"})
    assert got["refused"] and "off on this server" in got["body"]
    assert web_access.outside_kind(step, h.web_roles(), {}) == "web"    # still outside work: a person reads the draft first
    assert "only one with internet access" in web_access.plain_barred(h, {"id": PLAIN, "kind": "agent"}, step)
    h.engine.complete(scout, item, {"summary": "Nothing the house holds says which."})
    lena = h.member("lena-ross")
    mark = h.engine.context(lena, item)["context"]["look"]["outside"]
    assert mark == {"web": 0, "kind": "web", "without": True}           # the page it asked for was refused: nothing was read


def test_the_people_on_the_step_and_those_who_read_the_draft_are_told_the_web_was_not_looked_at(optional, monkeypatch):
    h = optional
    run, item = at_first_step(h)
    app, lena = App(h, dev=True), h.member("lena-ross")
    step = h.workflow(FLOW)[0].step("look")
    assert "context-note\">" + web_access.WITHOUT_WEB_SAID in shown(app, {**lena, "roles": [*lena["roles"], "scout"]}, h.engine.item(item), step)
    whole = h.engine.context
    with monkeypatch.context() as m:   # and where the step is given nothing else to read
        m.setattr(h.engine, "context", lambda *a, **kw: {**whole(*a, **kw), "context": {}})
        assert web_access.WITHOUT_WEB_SAID in shown(app, {**lena, "roles": [*lena["roles"], "scout"]}, h.engine.item(item), step)
    h.engine.claim(h.member(SCOUT), item)
    h.engine.complete(h.member(SCOUT), item, {"summary": "Nothing the house holds says which."})
    draft = h.engine.context(lena, item)["context"]["look"]
    assert draft["outside"] == {"web": 0, "kind": "web", "without": True}
    said = App.outside_words(draft["outside"], "Scout Bot agent")
    assert "without the web" in said and "No person has checked it" in said and "after reading" not in said
    assert App.outside_words(draft["outside"], "Scout Bot", said=True) == "Written by Scout Bot without the web: internet access was off."
    page = shown(app, lena, h.engine.item(item), h.workflow(FLOW)[0].step("read-it"))
    assert "wrote this draft without the web" in page and "after reading the web" not in page


def test_the_history_says_of_the_finished_step_that_it_was_done_without_the_web(optional):
    h = optional
    run, item = at_first_step(h)
    h.engine.claim(h.member(SCOUT), item)
    h.engine.complete(h.member(SCOUT), item, {"summary": "Nothing the house holds says which."})
    lena, ref = h.member("lena-ross"), h.engine.run(run)["record"]
    page = App(h, dev=True)._journey_html(lena, h.record_type("Enquiry"), ref, f"/records/{ref}")
    said = re.findall(r'<span class="jr-outside[^>]*>(.*?)</span>', page)
    assert said == ["Written by Scout Bot without the web: internet access was off."]


def shown(app, me, item, step) -> str:
    return "".join(str(x) for w in [app._work_parts(me, item, item["id"], step)] for x in (w["head"], *w["up"], w["tail"]))


def test_with_the_internet_on_the_same_step_reads_the_web_and_says_nothing_of_doing_without(optional, monkeypatch):
    h = optional
    monkeypatch.setenv(web_access.ENV, "1")
    run, item = at_first_step(h)
    scout = h.member(SCOUT)
    h.engine.claim(scout, item)
    view = h.engine.context(scout, item)
    assert [t["name"] for t in view["internet"]["tools"]] == ["web_fetch"] and "off" not in view["internet"]
    assert "no web access" not in (view["step"]["instructions"] or "")
    h.engine.complete(scout, item, {"summary": "It says which."})
    assert h.engine.context(h.member("lena-ross"), item)["context"]["look"]["outside"] == {"web": 0, "kind": "web"}


def test_with_the_internet_off_a_step_that_does_not_say_so_waits_for_a_person_as_before(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    h = installed(tmp_path, [bot(SCOUT, "scout"), bot(SCRIBE, "scribe")])
    run, item = at_first_step(h)
    assert not h.engine._agent_fits(h.member(SCOUT), h.workflow(FLOW)[0].step("look"), "find")
    assert "waits for a person" in refused(lambda: h.engine.claim(h.member(SCOUT), item))


def test_the_option_is_true_beside_internet_and_the_owners_are_told_of_it(optional):
    h = optional
    src = json.loads(h.workflow(FLOW)[0].source)
    work = src["state"][0]["work"][0]

    def problems(**change):
        body = json.loads(json.dumps(src))
        body["state"][0]["work"][0] = {k: v for k, v in {**work, **change}.items() if v is not None}
        with pytest.raises(Exception) as got:
            wfmod.parse(json.dumps(body))
        return f"{got.value} {getattr(got.value, 'problems', '')}"
    for change in ({"internet": None}, {"internet_optional": "yes"}, {"internet_optional": False}):
        assert "internet_optional is true, beside internet" in problems(**change), change
    before = json.loads(json.dumps(src))
    del before["state"][0]["work"][0]["internet_optional"]
    told = h.agent_impact_of(wfmod.parse(json.dumps(before)), wfmod.parse(json.dumps(src)))
    assert [n for n in told if "without the web" in n] == [
        "'Look it up' can be done without the web: while this server's internet access is off, an agent does it with no search and no "
        "page, and its draft says so."]


# ------------------------------------------------------------------------------------------------ a person's Note on the way
WORDS = "It suits our quiet marmalade contract"


def noted(h):
    """The second web agent's step, reached by a person's answer that carried a Note."""
    run, item = at_first_step(h)
    h.engine.claim(h.member(SCOUT), item)
    h.engine.complete(h.member(SCOUT), item, {"summary": "Nothing says which."})
    h.engine.claim(h.member("lena-ross"), item)
    h.engine.complete(h.member("lena-ross"), item, {"ok": "yes", "comment": WORDS})
    assert h.engine.item(item)["step_id"] == "write" and h.engine.item(item)["note"] == f"Note from Lena Ross: {WORDS}"
    return run, item


def given(h, who, item, run) -> str:
    """Everything the agent is handed of the item, over its own token and in its step's view: as the inbox, the queue, the run, the
    track, the claim and the context give it."""
    app = App(h, dev=True)
    token = h.issue_token(h.member("lena-ross"), who)

    def ask(path, body=None):
        code, _, got = app.handle("GET" if body is None else "POST", path, {"authorization": f"Bearer {token}"},
                                  b"" if body is None else json.dumps(body).encode())
        assert code == 200, (path, got[:300])
        return got.decode()
    return "\n".join([ask("/api/inbox"), ask("/api/queue"), ask(f"/api/runs/{run}"), ask(f"/api/events?run={run}"),
                      ask(f"/api/items/{item}/claim", {}), ask(f"/api/items/{item}/context"),
                      json.dumps(h.engine.context(h.member(who), item), default=str)])


def test_a_person_s_note_is_not_handed_to_a_web_agent_whose_step_does_not_name_the_step_it_was_given_on(optional):
    h = optional
    run, item = noted(h)
    assert WORDS not in given(h, SCRIBE, item, run)
    assert h.engine.item_given(h.member("lena-ross"), h.engine.item(item))["note"].endswith(WORDS)      # a person's view is whole


@pytest.mark.parametrize("entry, comes", [("read-it", True), ("read-it.ok", True), ("read-it-too", False), ("record:read-it", False)])
def test_a_web_agent_is_handed_the_note_when_its_step_names_that_step_whole_or_by_a_field(optional, entry, comes):
    h = optional
    run, item = noted(h)
    wf = h.workflow(FLOW)[0]
    kept = list(wf.step("write").context)
    try:
        wf.step("write").context.append(entry)
        assert (WORDS in h.engine.item_given(h.member(SCRIBE), h.engine.item(item))["note"]) is comes
    finally:
        wf.step("write").context[:] = kept


def test_an_agent_without_internet_access_is_handed_people_s_notes_and_a_web_agent_those_on_its_own_kind_of_work(optional, monkeypatch):
    h = optional
    run, item = noted(h)
    wf, scribe = h.workflow(FLOW)[0], h.member(SCRIBE)
    assert Viewer(h, scribe).web_note_given(wf, "write", "write") and not Viewer(h, scribe).web_note_given(wf, "write", "look")
    assert Viewer(h, h.member(SCOUT)).web_note_given(wf, "write", "look")        # work it may take itself
    assert not Viewer(h, scribe).web_note_given(wf, "write", "gone")
    monkeypatch.setattr(h, "is_web_agent", lambda m: False)
    assert h.engine.item_given(scribe, h.engine.item(item))["note"] == f"Note from Lena Ross: {WORDS}"


def test_what_a_person_sends_back_to_the_agent_itself_still_arrives(optional):
    h = optional
    run, item = noted(h)
    scribe = h.member(SCRIBE)
    h.engine.claim(scribe, item)
    h.engine.release(scribe, item, "I cannot tell which rope.", escalate=True)
    h.authz.write([("group:scribe", "member", "member:lena-ross")])     # she takes the work the agent passed up
    h.engine.claim(h.member("lena-ross"), item)
    h.engine.ask_agent_again(h.member("lena-ross"), item, "Say it in one line.")
    h.engine.claim(scribe, item)
    view = h.engine.context(scribe, item)
    assert view["sent_back"]["note"] == "Say it in one line." == view["item"]["note"] and WORDS not in json.dumps(view, default=str)
