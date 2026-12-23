"""An organization with two agents that read the web, each in a group of its own (core contract 1.90): it installs whichever of them
is made first, because a step that names ``internet`` counts the groups its web agents are declared with; a group no web agent is in
or declared with is still refused, and an agent without internet access never takes such a step, before the web agent exists or after.
A small invented organization (a chandlery); the stand-in model only, no network."""

import json
from types import SimpleNamespace

import pytest

from nova import web_access
from nova.hub import Denied, Hub, Invalid

FLOW = "chandlery-lookup"
SCOUT, SCRIBE, PLAIN = "scout-bot", "scribe-bot", "house-bot"


def bot(aid, group):
    return {"id": aid, "kind": "agent", "name": aid.replace("-", " ").title(), "sponsor": "first-owner", "groups": [group],
            "profile": {"model": "standin", "max_risk": "low", "skills": ["find"]}}


def org(root, agents, web=(SCOUT, SCRIBE), step=None):
    """The organization's folder: ``agents`` in the order given, ``web`` those with internet access, ``step`` more of each web step."""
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
        "groups": groups, "internet": {"agents": list(web), "search": {"provider": "none"}},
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
                 "fields": [{"name": "ok", "type": "text", "required": False}]}]
    (d / "workflows" / f"{FLOW}.json").write_text(json.dumps({
        "id": FLOW, "title": "Look an enquiry up", "summary": "One agent looks, a person reads, another writes, a person agrees.",
        "record": "Enquiry", "start": {"to": "looking"},
        "state": [{"id": "looking", "label": "Looking", "work": web_step("look", "Look it up")},
                  {"id": "reading", "label": "Reading", "work": person("read-it", "look")},
                  {"id": "writing", "label": "Writing", "work": web_step("write", "Write it")},
                  {"id": "agreeing", "label": "Agreeing", "work": person("agree", "write")},
                  {"id": "over", "label": "Over", "tone": "done"}],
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
    text = SimpleNamespace(kind="task", internet=[], takers=["scribe"], agents_may=True, skill="find", block=None, context=[])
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
