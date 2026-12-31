"""A change to a workflow that somebody is still writing (nova/definition_drafts.py, issue #623): it runs nowhere, nobody is asked about it
until it is sent, work under way stays on its version, and what came into force meanwhile is never quietly undone."""
import re

import pytest

from conftest import M
from nova import remarks
from nova.definition_records import standing
from nova.hub import Denied, Invalid
from nova.live import COMMENT_WORKFLOW
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)
from test_definition_records import JOB, flow, job, says, v


def keep(hub, who="bo", version=None, note="clearer", **said):
    return hub.keep_draft(M(hub, who), "workflow", job(hub, **said), note, version)["version"]


def waits(hub):
    return hub.db.items.count({"kind": "notice", "status": "open", "output.waits": {"$regex": "^workflow:"}})


def in_force(hub, who="una", by="finn", **said):
    n = hub.propose_workflow(M(hub, who), job(hub, **said))["version"]
    hub.approve_workflow(M(hub, by), "yard-job", n)
    return n


def test_what_is_still_written_names_a_definition_only_when_nothing_else_does():
    at = lambda *rows: (standing(rows)["status"], standing(rows)["shown"])  # noqa: E731
    assert at(v(1, "draft")) == ("draft", 1)
    assert at(v(1, "active"), v(2, "draft")) == ("in-force", 1)
    assert at(v(1, "retired"), v(2, "draft")) == ("retired", 1)
    assert at(v(1, "proposed"), v(2, "draft")) == ("review", 1)


# ------------------------------------------------------------------------------------------------------------ it moves nothing
def test_a_draft_runs_nowhere_and_asks_nobody(yard):  # noqa: F811
    hub, _ = yard
    was, notices = hub.workflow("yard-job")[1], waits(hub)
    n = keep(hub, title="Job in the yard")
    assert (n, hub.drafts("workflow", "yard-job")[0]["version"]) == (2, 2)
    assert hub.workflow("yard-job")[1] == was and waits(hub) == notices and says(hub) == ("in-force", 1, None, "Yard job")
    for who in ("una", "finn"):   # nor can it be approved, however the approval is asked for
        with pytest.raises(Invalid, match="only a proposed version can be approved"):
            hub.approve_workflow(M(hub, who), "yard-job", n)
    assert not [w for w in hub.waiting_approvals(M(hub, "finn")) if "Job in the yard" in w["what"]]
    fresh = hub.keep_draft(M(hub, "bo"), "workflow", flow())   # one of a workflow there is not yet: in Setup as a draft, and nothing starts it
    assert fresh["version"] == 1 and says(hub, "WorkflowDefinition/tidy")[:3] == ("draft", None, None)
    assert "tidy" not in {w["workflow"].id for w in hub.workflows()} and hub.verify()["ok"]


def test_work_under_way_stays_on_its_version_and_new_work_takes_the_one_approved(yard):  # noqa: F811
    hub, _ = yard

    def a_job(mel=M(hub, "mel")):
        holder = hub.create_record(mel, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
        rec = hub.create_record(mel, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull", "stage": "estimating"})
        return f"Job/{rec['id']}"
    first = a_job()
    n = keep(hub, title="Job in the yard")
    second = a_job()   # begun while the draft is written
    hub.send_draft(M(hub, "bo"), "workflow", "yard-job", n)
    hub.approve_workflow(M(hub, "una"), "yard-job", n)
    third = a_job()
    assert [hub.db.runs.find_one({"record": ref, "workflow_id": "yard-job"})["version"] for ref in (first, second, third)] == [1, 1, n]


# ---------------------------------------------------------------------------------------------------- written, sent and dropped
def test_it_is_changed_in_place_and_sent_under_its_number(yard):  # noqa: F811
    hub, _ = yard
    notices = waits(hub)
    n = keep(hub, title="Job in the yard")
    assert keep(hub, version=n, title="Job at the yard", note="shorter") == n
    out = hub.send_draft(M(hub, "bo"), "workflow", "yard-job", n)
    row = hub.db.workflow_versions.get(f"yard-job@{n}")
    assert out["version"] == n and (row["status"], row["note"], remarks.raw(row["source"])["title"]) == ("proposed", "shorter", "Job at the yard")
    assert says(hub)[:3] == ("review", 1, n) and waits(hub) == notices + 2   # una and finn are asked
    with pytest.raises(Invalid, match="no draft any more"):
        keep(hub, version=n, title="Something else")   # what they read is what they approve
    rows = [r["change"] for r in hub.history_rows(M(hub, "mel"), JOB)]
    assert rows[-2:] == ["Draft begun", "Proposed"]


def test_one_with_mistakes_is_kept_but_not_sent(yard):  # noqa: F811
    hub, _ = yard
    n = keep(hub, record="Nothing")
    with pytest.raises(Invalid, match="the workflow has problems") as e:
        hub.send_draft(M(hub, "bo"), "workflow", "yard-job", n)
    assert any("Nothing" in p for p in e.value.problems) and hub.db.workflow_versions.get(f"yard-job@{n}")["status"] == "draft"
    states = [{k: x for k, x in s.items() if k != "terminal"} for s in remarks.loads(hub.workflow("yard-job")[1]["source"])["state"]]
    hub.keep_draft(M(hub, "bo"), "workflow", job(hub, state=states), version=n)   # refused of a new version alone: one in force may lack it
    with pytest.raises(Invalid, match="the workflow has problems") as e:
        hub.send_draft(M(hub, "bo"), "workflow", "yard-job", n)
    assert any("say that the work is finished there" in p for p in e.value.problems)
    for text in ("{", '["x"]', '{"title": "No id"}', '{"id": "new"}', '{"id": "Yard Job"}'):
        with pytest.raises(Invalid, match="a draft is kept once"):
            hub.keep_draft(M(hub, "bo"), "workflow", text)


def test_each_is_its_authors_and_they_have_one_of_a_workflow(yard):  # noqa: F811
    hub, _ = yard
    n = keep(hub, title="Job in the yard")
    with pytest.raises(Invalid, match=f"you have a draft of it already, version {n}"):
        keep(hub, title="Another")
    for call in (lambda: keep(hub, "una", version=n, title="Mine"), lambda: hub.send_draft(M(hub, "una"), "workflow", "yard-job", n)):
        with pytest.raises(Denied, match="by who began it"):
            call()
    with pytest.raises(Denied, match="dropped by who began it, or by a policy owner"):
        hub.drop_draft(M(hub, "mel"), "workflow", "yard-job", n)
    theirs = keep(hub, "una", title="Job of the yard")
    hub.send_draft(M(hub, "una"), "workflow", "yard-job", theirs)
    with pytest.raises(Denied, match="whoever proposed a change does not approve it"):   # as for any proposal
        hub.approve_workflow(M(hub, "una"), "yard-job", theirs)
    hub.drop_draft(M(hub, "finn"), "workflow", "yard-job", n)
    assert hub.drafts("workflow") == [] and keep(hub, title="Another") > theirs


def test_one_that_something_else_came_into_force_under_is_looked_at_again_first(yard):  # noqa: F811
    hub, _ = yard
    before = hub.propose_workflow(M(hub, "una"), job(hub, summary="One change"))["version"]   # numbered before the draft, approved after it
    n = keep(hub, title="Job in the yard")
    hub.approve_workflow(M(hub, "finn"), "yard-job", before)
    with pytest.raises(Invalid, match=f"version {before} came into force since you last kept this draft"):
        hub.send_draft(M(hub, "bo"), "workflow", "yard-job", n)
    assert keep(hub, version=n, title="Job in the yard") == n   # its author has seen it
    after = in_force(hub, summary="Two changes")
    assert after > n
    later = keep(hub, version=n, title="Job in the yard")   # and this one is numbered after what is in force
    assert later > after and hub.db.workflow_versions.get(f"yard-job@{n}")["status"] == "withdrawn"
    hub.send_draft(M(hub, "bo"), "workflow", "yard-job", later)
    hub.approve_workflow(M(hub, "finn"), "yard-job", later)
    assert hub.workflow("yard-job")[1]["version"] == later


def test_no_drafts_are_kept_of_a_kind_that_has_none_nor_of_novas_own_workflows(yard):  # noqa: F811
    hub, _ = yard
    with pytest.raises(Invalid, match="no drafts are kept of a view"):
        hub.keep_draft(M(hub, "bo"), "view", '{"id": "x"}')
    for own in (next(iter(hub.home_workflows())), COMMENT_WORKFLOW):
        with pytest.raises(Invalid, match="a draft is kept once it has an id"):
            hub.keep_draft(M(hub, "bo"), "workflow", remarks.dumps({**remarks.raw(flow()), "id": own}))
    with pytest.raises(Denied, match="inactive"):
        hub.keep_draft({**M(hub, "bo"), "status": "inactive"}, "workflow", flow())


# ------------------------------------------------------------------------------------------------------------------- the pages
@pytest.fixture
def pages(yard):  # noqa: F811
    from urllib.parse import urlencode
    app = App(yard[0], dev=True)

    def go(who, path, **form):
        return post(who, path, list(form.items()))

    def post(who, path, form):
        head = {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", **({"content-type": "application/x-www-form-urlencoded"} if form else {})}
        code, headers, body = app.handle("POST" if form else "GET", path, head, urlencode(form).encode())
        return code, dict(headers).get("Location", ""), body.decode()
    go.post = post
    return go


def test_a_draft_is_kept_in_the_editor_and_sent_from_the_workflows_page(yard, pages):  # noqa: F811
    hub, _ = yard
    code, where, _ = pages("bo", "/workflows/propose", source=job(hub, title="Job in the yard"), keep="1", note="")
    assert (code, where) == (303, "/workflows/yard-job#v2")
    editor = pages("bo", "/workflows/yard-job/edit?plain=1")[2]
    assert "This is your draft, version 2" in editor and "Job in the yard" in editor
    assert "This is your draft" not in pages("una", "/workflows/yard-job/edit?plain=1")[2]
    assert "Job in the yard" in pages("una", "/workflows/yard-job/edit?plain=1&draft=2")[2]   # to begin one's own from
    mine, theirs, others = (pages(who, "/workflows/yard-job")[2] for who in ("bo", "una", "mel"))
    assert "/workflows/yard-job/2/send" in mine and "/2/drop" in mine and "Approve and sign" not in mine
    assert "/2/send" not in theirs and "/2/drop" in theirs and "edit?draft=2" in theirs and "Approve and sign" not in theirs
    assert "/2/send" not in others and "/2/drop" not in others
    assert 'id="drafts"' in pages("mel", "/records/WorkflowDefinition")[2] and "Nobody has been asked to approve it" in pages("mel", f"/records/{JOB}")[2]
    assert pages("bo", "/workflows/yard-job/2/send", note="A clearer name")[0] == 303
    assert "Approve and sign" in pages("una", "/workflows/yard-job")[2] and 'id="drafts"' not in pages("mel", "/records/WorkflowDefinition")[2]


def test_where_a_draft_is_all_there_is_whoever_opens_it_begins_from_it(yard, pages):  # noqa: F811
    hub, _ = yard
    keep(hub, "una", id="quay-job", title="Job at the quay")
    for at in ("edit?plain=1", "edit"):
        editor = pages("finn", f"/workflows/quay-job/{at}")[2]
        assert 'name="begun_from" value="1"' in editor and "neither of you is the second person" in editor
    pages("finn", "/workflows/propose", source=job(hub, id="quay-job", title="Job on the quay"), note="x", begun_from="1")
    with pytest.raises(Denied, match="you proposed a change this one builds on"):
        hub.approve_workflow(M(hub, "una"), "quay-job", 2)


def test_who_wrote_the_text_a_draft_was_begun_from_is_no_second_person_for_it(yard, pages):  # noqa: F811
    hub, _ = yard
    keep(hub, "finn", title="Job in the yard")
    editor = pages("una", "/workflows/yard-job/edit?plain=1&draft=2")[2]
    assert 'name="begun_from" value="2"' in editor and "neither of you is the second person" in editor
    assert pages("una", "/workflows/propose", source=job(hub, title="Job at the yard"), note="shorter", begun_from="2")[:2] == (303, "/workflows/yard-job#v3")
    with pytest.raises(Denied, match="you proposed a change this one builds on"):
        hub.approve_workflow(M(hub, "finn"), "yard-job", 3)
    assert [v["author"] for v in hub.drafts("workflow")] == ["finn"]   # theirs is still theirs
    una = M(hub, "una")
    n = hub.keep_draft(una, "workflow", job(hub, title="Job"), begun_from=2)["version"]
    in_force(hub, "bo", "una", summary="Another change")
    n = hub.keep_draft(una, "workflow", job(hub, title="Job"), version=n)["version"]   # numbered again: it still says whose text it is
    assert hub.db.workflow_versions.get(f"yard-job@{n}")["based_on"] == 2
    for call, why in ((lambda: hub.keep_draft(una, "workflow", job(hub, title="Job"), version=n, begun_from=1), "the text of one other"),
                      (lambda: hub.keep_draft(M(hub, "bo"), "workflow", job(hub, title="Job"), begun_from=99), "no version 99")):
        with pytest.raises(Invalid, match=why):
            call()
    keep(hub, "finn", id="yard-fast", title="Fast job")   # with its record type's change it would be proposed without saying so: not that way
    code, _, page = pages("una", "/workflows/propose", source=job(hub, id="yard-fast", title="Fast job"), note="x", both="1", begun_from="1",
                         specification="WorkflowSpecification/standard")
    assert code == 200 and "is proposed on its own" in page and [v["status"] for v in hub.versions("yard-fast")] == ["draft"]


def test_proposing_from_the_editor_sends_the_draft_and_leaves_none_behind(yard, pages):  # noqa: F811
    hub, _ = yard
    keep(hub, title="Job in the yard")
    bad = pages("bo", "/workflows/propose", source=job(hub, title="Job", record="Nothing"), note="x")
    assert bad[0] == 200 and "Nothing" in bad[2]
    assert remarks.raw(hub.drafts("workflow", "yard-job")[0]["source"])["title"] == "Job in the yard"   # refused: the draft is as it was
    code, where, _ = pages("bo", "/workflows/propose", source=job(hub, title="Job at the yard"), note="a name")
    row = hub.db.workflow_versions.get("yard-job@2")
    assert (code, where) == (303, "/workflows/yard-job#v2") and hub.drafts("workflow") == []
    assert (row["status"], row["note"], remarks.raw(row["source"])["title"]) == ("proposed", "a name", "Job at the yard")


def test_the_editor_says_what_came_into_force_since(yard, pages):  # noqa: F811
    hub, _ = yard
    n = keep(hub, title="Job in the yard")
    newer = in_force(hub, summary="Another change")
    assert f"Version {newer} came into force since you last kept this draft." in pages("bo", "/workflows/yard-job/edit?plain=1")[2]
    page = pages("bo", "/workflows/yard-job")[2]
    assert f"Version {newer} came into force since it was last kept" in page and f"/{n}/send" not in page
    assert re.search(r'href="/workflows/yard-job/edit">Carry on writing', page)
