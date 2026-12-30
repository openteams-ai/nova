"""Drafts of blocks and own actions (nova/definition_drafts.py, issue #623): code that is still being written is kept as it is, is never run
or signed, and passes every check one proposed at once passes when it is sent."""
import json

import pytest

from conftest import M
from nova import typecheck
from nova.definition_drafts import DRAFTED
from nova.hub import Denied, Hub, Invalid
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)
from test_definition_drafts import pages  # noqa: F401
from test_definition_records import says

BLOCK = {"id": "berth-days", "title": "Days in a berth", "runtime": "python", "summary": "How long a boat stays.",
         "code": "def run(input):\n    return {'days': 7}\n", "input": [{"name": "boat", "type": "string"}],
         "output": [{"name": "days", "type": "number"}]}
ACTION = {"id": "tidy-job", "title": "Tidy a job", "summary": "", "record": "Job", "params": [], "reads": ["what"], "writes": {"set": ["what"]},
          "output": [], "code": "def run(input):\n    return {'set': {'what': 'Tidy up'}}\n"}
NEW = {"block": BLOCK, "action": ACTION}
HALF = "def run(input:\n    what is it to do\n"


def do(hub, kind, verb):
    return getattr(hub, f"{verb}_{kind}")


def read(hub, kind, version=None):
    return getattr(hub, kind)(NEW[kind]["id"], version)[0]


def approved(hub, kind, **said):
    n = do(hub, kind, "propose")(M(hub, "una"), json.dumps({**NEW[kind], **said}))["version"]
    do(hub, kind, "approve")(M(hub, "finn"), NEW[kind]["id"], n)
    return n


def form(kind, **said):
    """What the kind's editor sends, for the definition above with something else in it."""
    doc = {**NEW[kind], **said}
    lists = {k: json.dumps(doc[k]) for k in (("input", "output") if kind == "block" else ("params", "output"))}
    more = {"record": "Job", "reads": "what", "set": "what", "create": ""} if kind == "action" else {}
    return {**{k: doc[k] for k in ("id", "title", "summary", "code")}, **lists, **more, "base": "1", "note": ""}


def test_only_views_have_no_drafts():
    assert set(DRAFTED) == set(Hub.KINDS) - {"view"}


@pytest.mark.parametrize("kind", NEW)
def test_a_draft_of_code_runs_nowhere_and_is_approved_as_any(yard, kind):  # noqa: F811
    hub, _ = yard
    approved(hub, kind)
    bo, did, ref = M(hub, "bo"), NEW[kind]["id"], f"{kind.title()}Definition/{NEW[kind]['id']}"
    n = hub.keep_draft(bo, kind, json.dumps({**NEW[kind], "code": HALF}))["version"]
    assert read(hub, kind).code == NEW[kind]["code"] and says(hub, ref)[:3] == ("in-force", 1, None) and hub.verify()["ok"]
    with pytest.raises(Invalid, match="has problems") as e:
        hub.send_draft(bo, kind, did, n)
    assert any("line 1" in p for p in e.value.problems)
    code = NEW[kind]["code"].replace("return", "# said\n    return")
    assert hub.keep_draft(bo, kind, json.dumps({**NEW[kind], "code": code}), version=n)["version"] == n
    hub.send_draft(bo, kind, did, n)
    do(hub, kind, "approve")(M(hub, "una"), did, n)
    assert read(hub, kind).code == code and says(hub, ref)[:3] == ("in-force", n, None)


def test_a_block_whose_types_do_not_hold_is_not_sent(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    n = hub.keep_draft(M(hub, "bo"), "block", json.dumps(BLOCK))["version"]
    monkeypatch.setattr(typecheck, "check", lambda *a: typecheck.Found(((2, "a text is added to a number"),)))
    with pytest.raises(Invalid, match="the block has problems") as e:
        hub.send_draft(M(hub, "bo"), "block", BLOCK["id"], n)
    assert e.value.problems == ["code: line 2: a text is added to a number"]


def test_an_agent_keeps_no_code_either(yard):  # noqa: F811
    hub, _ = yard
    agent = {**M(hub, "bo"), "kind": "agent"}
    for kind, why in (("block", "only a person may propose a python block"), ("action", "an agent never proposes an action")):
        with pytest.raises(Denied, match=why):
            hub.keep_draft(agent, kind, json.dumps(NEW[kind]))
        assert hub.drafts(kind) == []


@pytest.mark.parametrize("kind", NEW)
def test_the_code_editor_keeps_what_is_not_finished_and_opens_it_again(yard, pages, kind):  # noqa: F811
    hub, _ = yard
    approved(hub, kind, remark="Asked for by the yard.")
    at, did = f"/{kind}s", NEW[kind]["id"]
    assert "Keep as a draft" in pages("bo", f"{at}/{did}/edit")[2]
    assert pages("bo", f"{at}/propose", **form(kind, title="Half of it", code=HALF), keep="1")[:2] == (303, f"{at}/{did}#v2")
    assert hub.drafts(kind)[0]["note"] == "" and "Asked for by the yard." in hub.drafts(kind)[0]["source"]   # what the form has no field for
    mine, theirs = (pages(who, f"{at}/{did}/edit")[2] for who in ("bo", "una"))
    assert "This is your draft, version 2" in mine and "what is it to do" in mine and 'value="Half of it"' in mine and 'name="base" value="2"' in mine
    assert "your draft" not in theirs and "what is it to do" not in theirs
    begun = pages("una", f"{at}/{did}/edit?draft=2")[2]
    assert "what is it to do" in begun and 'name="begun_from" value="2"' in begun and "neither of you is the second person" in begun
    mine, theirs, other = (pages(who, f"{at}/{did}")[2] for who in ("bo", "una", "mel"))
    assert f"{at}/{did}/2/send" in mine and f"{at}/{did}/2/drop" in theirs and "/2/send" not in theirs and "/2/" not in other
    assert 'id="drafts"' in pages("mel", f"/records/{kind.title()}Definition")[2]
    assert pages("una", f"{at}/{did}/2/drop", x="1")[0] == 303 and hub.drafts(kind) == []


@pytest.mark.parametrize("kind", NEW)
def test_what_the_editor_proposes_is_the_draft_sent(yard, pages, kind):  # noqa: F811
    hub, _ = yard
    approved(hub, kind)
    at, did = f"/{kind}s", NEW[kind]["id"]
    pages("bo", f"{at}/propose", **form(kind, code=HALF), keep="1")
    refused = pages("bo", f"{at}/propose", **{**form(kind, code=HALF), "note": "x"})
    assert refused[0] == 200 and "line 1" in refused[2]
    assert pages("bo", f"{at}/propose", **{**form(kind, title="All of it"), "note": "x"})[:2] == (303, f"{at}/{did}#v2")
    assert hub.drafts(kind) == [] and says(hub, f"{kind.title()}Definition/{did}")[:3] == ("review", 1, 2)
    pages("bo", f"{at}/propose", **form(kind, title="More of it"), keep="1")
    assert pages("bo", f"{at}/{did}/3/send", note="more")[0] == 303 and hub.drafts(kind) == []


@pytest.mark.parametrize("kind", NEW)
def test_where_a_draft_of_code_is_all_there_is_whoever_opens_it_begins_from_it(yard, pages, kind):  # noqa: F811
    hub, _ = yard
    did = NEW[kind]["id"]
    hub.keep_draft(M(hub, "una"), kind, json.dumps({**NEW[kind], "code": HALF}))
    editor = pages("finn", f"/{kind}s/{did}/edit")[2]
    assert 'name="begun_from" value="1"' in editor and "what is it to do" in editor and "neither of you is the second person" in editor
    assert pages("finn", f"/{kind}s/propose", **{**form(kind), "note": "x", "begun_from": "1"})[:2] == (303, f"/{kind}s/{did}#v2")
    with pytest.raises(Denied, match="you proposed a change this one builds on"):
        do(hub, kind, "approve")(M(hub, "una"), did, 2)
