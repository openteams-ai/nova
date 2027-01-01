"""Having work about a record gives no right to see it: a step gives only the records whoever does it may open. A related record they may
not open is left out of what the step reads, with words that say something is missing. Whoever has work about a record they may not open,
or may take it, still gets it with the record not named (``visibility.of_kind_unread``), and a notice names nothing of it (all names
invented)."""
import html
import json

import pytest

from conftest import M, item_for, say_line, set_access, tree_org
from nova import visibility, work_access
from nova.engine import UNOPENED, act_notice_send
from nova.web.server import App
from test_by_space import all_of, space, specification
from test_check_together import in_force
from test_mcp import call, enable
from test_module_workflows import open_run

DEAL = {"id": "Deal", "extends": "Page", "scheme": "documents", "owner": ["Space"], "key": "DEAL", "label": "Deal", "plural": "Deals", "subject": True,
        "field": [{"name": "customer", "type": "string", "required": True}]}
MEMO = {"id": "Memo", "extends": "Page", "scheme": "documents", "owner": ["Space"], "key": "MEMO", "label": "Memo", "plural": "Memos",
        "field": [{"name": "words", "type": "string"}, {"name": "deal", "type": "reference", "target": ["Deal"], "rel": "subject"}]}
CONTROL = ["document-controller"]
SELLERS = "workshop-intake-coordinator"   # Jo's and the intake agent's


def _flow() -> dict:
    def work(wid, context):
        return {"id": wid, "title": "Follow it" if wid == "follow" else "Ring them", "kind": "task", "context": context, "default_to": ["mover"],
                "fields": [{"name": "note", "label": "Note", "type": "text"}]}
    return {"id": "deal-way", "title": "Sell", "record": "Deal", "summary": "A deal.", "start": {"to": "lead"},
            "state": [{"id": "lead", "label": "Lead", "work": [work("follow", ["record:documents"]), work("bare", ["record.customer", "record"])]},
                      {"id": "won", "label": "Won", "terminal": True}],
            "edge": [{"id": "lead-won", "from": "lead", "to": "won", "label": "Win"}]}


@pytest.fixture
def org(hub):
    tree_org(hub)
    in_force(hub, ("type", DEAL), ("type", MEMO), ("workflow", _flow()))
    in_force(hub, ("type", {**DEAL, "workflow": "deal-way"}))
    set_access(hub, "deal-way", start=["everyone"], exits={"lead-won": [SELLERS, *CONTROL]})
    enable(hub, "core")
    return hub


def _close(hub, rtype: str) -> None:
    """Standard lets document control alone at records of the type."""
    say_line(hub, rtype, **all_of(CONTROL))
    hub._request_forgets()


def _make(hub, rtype: str, at: str, **said) -> str:
    rec = hub.create_record(M(hub, "amara"), rtype, {"title": "One", "owned_by": {"reference": at}, **said})
    return f"{rtype}/{rec['id']}"


def _deal(hub, at: str) -> str:
    return _make(hub, "Deal", at, customer="SECRETCUST")


def _item(hub, ref: str, step: str) -> tuple[dict, str]:
    run = open_run(hub, "deal-way", ref)
    return run, item_for(hub, run, step)


def test_the_work_is_still_theirs_to_take_with_the_record_not_named(org):
    hub = org
    at = space(hub, "Board", specification(hub, "Board", Deal=all_of(CONTROL)))
    _close(hub, "Deal")
    _, item = _item(hub, _make(hub, "Deal", at, customer="SECRETCUST", title="SECRETTITLE"), "bare")
    assert not hub.may_read(M(hub, "jo"), "Deal")
    listed = json.dumps([hub.engine.inbox(M(hub, "jo")), call(hub, "core", "jo", "list_inbox", {})], default=str)
    assert item in listed and "SECRETTITLE" not in listed
    got = json.dumps(hub.engine.context(M(hub, "jo"), item), default=str)   # theirs to take: opened, and the record not named
    assert "SECRETTITLE" not in got


def test_a_related_record_they_may_not_open_is_left_out_and_said_to_be_missing(org):
    hub = org
    work = space(hub, "Work", specification(hub, "Work", Deal=all_of([*CONTROL, SELLERS]), Memo=None))   # holds no memos
    other = space(hub, "Other", specification(hub, "Other", Memo=all_of(CONTROL)))
    ref = _deal(hub, work)
    _make(hub, "Memo", other, words="SECRETWORDS", deal={"reference": ref})
    _close(hub, "Memo")   # nowhere open to Jo now
    run, item = _item(hub, ref, "follow")
    got = hub.engine.context(M(hub, "jo"), item)["context"]
    assert [r["resourceType"] for r in got["record:documents"]] == ["Deal"] and got["withheld"] == UNOPENED
    chat = json.dumps(call(hub, "core", "jo", "read_item", {"item": item}), default=str)
    assert "SECRETCUST" in chat and "SECRETWORDS" not in chat and UNOPENED in chat
    wf = hub.workflow_of(hub.engine.run(run["id"]))[0]
    args = (hub.engine.item(item), hub.engine.run(run["id"]), wf, wf.step("follow"))
    agent = hub.engine._build_step_view(M(hub, "intake-agent"), *args)["context"]
    assert "SECRETWORDS" not in json.dumps(agent, default=str) and agent["withheld"] == UNOPENED
    own = hub.engine._build_step_view(hub.engine.automation_actor(hub.engine.run(run["id"])), *args)["context"]
    assert "SECRETWORDS" in json.dumps(own, default=str) and "withheld" not in own   # the workflow itself reads all of it


@pytest.mark.parametrize("when", ["before it is sent", "after it was read"])
def test_a_notice_names_nothing_of_a_record_its_reader_may_not_open(org, when):
    """A workflow's own words, with a value of the record in them: told while the reader may open it, and not while they may not."""
    hub = org
    at = "Space/" + hub.create_record(M(hub, "amara"), "Space", {**hub.space_defaults("Space"), "name": "Open"})["id"]
    ref = _make(hub, "Deal", at, customer="SECRETCUST", title="SECRETTITLE")
    say_line(hub, "Deal", **all_of([*CONTROL, SELLERS]))
    hub._request_forgets()
    if when == "before it is sent":
        _close(hub, "Deal")
    run, _ = _item(hub, ref, "bare")
    run = hub.engine.run(run["id"])
    wf = hub.workflow_of(run)[0]
    with hub.db:
        act_notice_send(hub.engine, run, wf.step("bare"), {"to": "member:jo", "text": "SECRETCUST waits"}, hub.engine.automation_actor(run))
    told = lambda: json.dumps([[i for i in hub.engine.inbox(M(hub, "jo")) if i["kind"] == "notice"], call(hub, "core", "jo", "list_inbox", {})],  # noqa: E731
                              default=str)
    if when == "after it was read":
        assert "SECRETCUST waits" in told()
        _close(hub, "Deal")
    assert [i for i in hub.engine.inbox(M(hub, "jo")) if i["kind"] == "notice"]   # the notice is not refused
    assert "SECRETCUST" not in told() and "SECRETTITLE" not in told()


def test_whoever_approves_and_the_policy_owners_read_which_group_may_not_open_what_a_step_reads(org):
    hub = org
    wf = hub.workflow("deal-way")[0]
    group = hub.group_words(SELLERS)
    words = lambda kind, where: (f"The step “Follow it” goes to the group {group}, which may not open {kind} in {where}: "  # noqa: E731
                                 f"they are not given what the step reads of them")
    named = "the permission specification Standard"
    owner = next(m for m in hub.members("person") if hub.is_policy_owner(m))
    setup = lambda who: html.unescape(App(hub, dev=True).setup_contents(who))  # noqa: E731
    say_line(hub, "Deal", **all_of([*CONTROL, SELLERS]))
    say_line(hub, "Memo", **all_of([*CONTROL, SELLERS]))
    hub._request_forgets()
    assert not work_access.in_use(hub, [wf]) and words("deals", named) not in setup(owner)
    _close(hub, "Deal")
    said = work_access.in_use(hub, [wf])
    assert said == [words("deals", named)]   # "bare" reads no record by a record: entry, and is no warning
    assert f"Warning: {words('deals', named)}." in hub.agent_impact_of(None, wf)
    assert words("deals", named) in setup(owner) and 'id="unopened-work"' not in setup(M(hub, "jo"))
    ref = specification(hub, "Board", Deal=all_of(CONTROL), Memo=all_of(CONTROL))
    rtype, rid = ref.split("/", 1)
    page = html.unescape(App(hub, dev=True).specification_over(owner, hub.record_type(rtype), ref, hub.records.read(rtype, rid)))
    assert words("deals", "this specification") in page and words("memos", "this specification") in page
