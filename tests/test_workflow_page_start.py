"""A workflow's own page: "Start now" for whoever may start it by hand, and before approval whom each way will wait for (#792; invented)."""
import json
import re

import pytest
from conftest import M, give_workflow_to, tree_org
from dmstree import space
from test_web import token

from nova.web.server import App



def flow(place: str, **over) -> str:
    return json.dumps({
        "id": "shed-round", "title": "The shed round", "record": "Document", "trigger": {"schedule": "weekly mon 08:00"},
        "start": {"to": "draft", "makes": "make", "do": [{"id": "make", "title": "Make it", "action": "record.create",
                                                          "params": {"type": "Document", "data": {"title": "Round", "owned_by": {"reference": place}}}}]},
        "state": [{"id": "draft", "label": "Draft", "work": [{"id": "write", "title": "Write it", "kind": "task", "default_to": ["mover"],
                                                               "fields": [{"name": "said", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "finish", "label": "Finish", "from": "draft", "to": "done"}], **over})


def page(hub, who: str, path: str) -> str:
    got = App(hub, dev=False).respond("GET", path, {"authorization": f"Bearer {token(hub, who)}"}, b"")
    assert int(got[0]) == 200, got[2].decode()[-1500:]
    return got[2].decode()


def put(hub, approve: bool = True) -> int:
    source = flow(f"Space/{space(hub)['id']}")
    version = hub.propose_workflow(M(hub, "rana"), source, "round")["version"]
    if approve:
        hub.approve_workflow(M(hub, "amara"), "shed-round", version)
    return version


@pytest.fixture
def org(hub):
    tree_org(hub)
    return hub


def test_start_now_is_for_whoever_may_start_it_and_a_policy_owner_is_told_where_the_list_is(org):
    put(org)
    owner = page(org, "amara", "/workflows/shed-round")
    assert "Start now" not in owner and 'Start list, on the <a href="/workflows/shed-round/access">Access tab</a>' in owner
    assert "Start list" not in page(org, "sam", "/workflows/shed-round") and "Start now" not in page(org, "sam", "/workflows/shed-round")

    give_workflow_to(org, "shed-round", "document-author")
    said = page(org, "sam", "/workflows/shed-round")
    assert 'href="/start?workflow=shed-round" data-modal>Start now</a>' in said
    assert "Start list" not in said


def test_a_proposed_version_says_whom_each_way_will_wait_for(org):
    put(org, approve=False)
    said = page(org, "amara", "/workflows/shed-round")
    part = said[said.index("<h3>Who each way will wait for</h3>"):].split("</ul></li></ul>")[0]
    wf = org.workflow("shed-round", 1)[0]
    step = wf.step("write")
    takers = org.work_takers(step, "Document")
    first = org.group_name(org.waits_under(wf, step, "Document"))
    assert takers and f"Draft, “Write it”: waits for {first}" in part
    assert f"Finish: {', '.join(org.group_name(g) for g in takers)} (who may move such records)" in part
    assert not re.search(r"Rana|Amara|Document/\w", part)
