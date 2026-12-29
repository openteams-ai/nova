"""The page of a definition is its record's (nova/web/definitions_pages.py ``page_of_definition``, issue #623): what it says, its versions and
its approval are the content, and who looks after it, its comments, its links and its history are where every record has them. The address a
definition had shows the same page."""
import html
import json
import re

import pytest

from conftest import M
from nova import gates
from nova.definition_records import type_of
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)
from test_definition_drafts import pages  # noqa: F401
from test_definition_records import JOB
from test_drafts_of_code import NEW as CODE
from test_drafts_of_each_kind import AT, NEW


def at_of(kind, did):
    return f"{AT[kind] if kind in AT else f'/{kind}s'}/{did}"


def put(hub, kind):
    """One of the kind, in force: its id."""
    if kind == "workflow":
        return "yard-job"
    una, finn = M(hub, "una"), M(hub, "finn")
    if kind in CODE:
        did = CODE[kind]["id"]
        n = getattr(hub, f"propose_{kind}")(una, json.dumps(CODE[kind]))["version"]
        getattr(hub, f"approve_{kind}")(finn, did, n)
    else:
        did = NEW[kind][0]["id"]
        hub.approve(finn, kind, did, hub.propose(kind, una, json.dumps(NEW[kind][0]))["version"])
    return did


def content(page):
    page = re.sub(r"(=\"f-[a-z0-9_-]*?)-?\d+\"", r'\1"', page)   # a field's id counts on from page to page
    return page.partition('id="definition"')[2].partition('<nav class="tabs" id="tabs"')[0]


@pytest.mark.parametrize("kind", ["workflow", *NEW, *CODE])
def test_a_definition_has_one_page_at_both_addresses(yard, pages, kind):  # noqa: F811
    hub, _ = yard
    did = put(hub, kind)
    was, record = (pages("una", at)[2] for at in (at_of(kind, did), f"/records/{type_of(kind)}/{did}"))
    for page in (was, record):
        assert page.count("<h1") == 1 and "Versions</h2>" in content(page) and ">In force<" in page   # where it stands, and what it says
        assert f'href="{at_of(kind, did)}/edit"' in page.partition('id="definition"')[0]              # a change to it, beside its title
        assert f'action="/records/{type_of(kind)}/{did}/comments"' in page and 'href="?tab=history#tabs"' in page
        assert "You may read this record but not change it" not in page
        assert page.partition('class="crumbs"')[2].partition("</nav>")[0].count("<a ") == 2 and f'<li><a href="/records/{type_of(kind)}">' in page   # in Setup
    assert content(was) == content(record)


def test_a_change_is_read_and_approved_where_it_is_talked_about(yard, pages):  # noqa: F811
    hub, _ = yard
    hub.propose_workflow(M(hub, "bo"), json.dumps({**json.loads(hub._active_row("workflow", "yard-job")["source"]), "title": "Work on a boat"}))
    assert pages("mel", f"/records/{JOB}/comments", body="Is that clearer to the yard?")[0] == 303
    page, wrote = (pages(who, "/workflows/yard-job")[2] for who in ("una", "bo"))
    assert ">In review<" in page and "Is that clearer to the yard?" in page
    assert '<a href="#v2">Version 2</a> waits for you to approve it.' in page and "Nothing is waiting for you" not in page
    assert "waits for a policy owner who did not write it to approve it." in wrote and "Nothing is waiting for you" in wrote
    assert "/workflows/yard-job/2/approve" in content(page) and "/2/approve" not in content(pages("bo", "/workflows/yard-job")[2])
    assert pages("una", "/workflows/yard-job/2/approve", x="1")[:2] == (303, "/workflows/yard-job")
    page = pages("mel", f"/records/{JOB}")[2]
    assert "to approve it" not in page and ">In force<" in page and "Work on a boat</h1>" in page and "Is that clearer to the yard?" in page


def test_the_workflows_picture_has_its_script_at_both_addresses(yard, pages):  # noqa: F811
    for at in ("/workflows/yard-job", f"/records/{JOB}"):
        page = pages("una", at)[2]
        assert ("data-wf-view" in page) == bool(re.search(r'<script src="/static/[^"]*nodegraph\.js', page)) is True


def test_what_has_no_definition_record_is_read_by_itself(yard, pages):  # noqa: F811
    hub, _ = yard
    view = pages("una", "/define/views/yard-board")
    assert view[0] == 200 and "Versions</h2>" in view[2] and 'id="definition"' not in view[2] and "Change this view" in view[2]
    hub.db.records.delete({"_id": JOB})
    page = pages("una", "/workflows/yard-job")
    assert page[0] == 200 and "Versions</h2>" in page[2] and 'id="definition"' not in page[2] and "Edit workflow" in page[2]


def test_a_record_left_of_a_definition_that_is_gone_is_still_read(yard, pages):  # noqa: F811
    hub, _ = yard
    did = put(hub, "skill")
    hub.db.skill_versions.delete({"skill_id": did})
    code, _, page = pages("una", f"/records/SkillDefinition/{did}")
    assert code == 200 and "Write a tide note" in page and 'id="definition"' not in page


def test_a_gate_nova_brings_has_a_page_and_no_record(yard, pages):  # noqa: F811
    g = next(iter(gates.stock().values()))
    code, _, page = pages("mel", f"/define/gates/{g.id}")
    assert code == 200 and html.escape(g.title) in page and 'id="definition"' not in page
