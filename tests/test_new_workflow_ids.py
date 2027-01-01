"""A workflow made from **Create workflow** (#789): it never becomes a version of one there is, and nobody learns from the editor the
id of a workflow they may not open."""
import json

from conftest import M
from nova import remarks
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)
from test_definition_drafts import in_force, keep, pages  # noqa: F401
from test_definition_records import job


def new(pages, who, source, made="", **more):  # noqa: F811
    """What the editor of "Create workflow" sends."""
    return pages(who, "/workflows/propose", source=source, new="1", made=made, note="new", **more)


def taken(page):
    return json.loads(page.split('id="wf-boot">')[1].split("</script>")[0])["taken"]


def test_the_editor_tells_only_of_workflows_its_reader_may_open(yard, pages, monkeypatch):  # noqa: F811
    hub, _ = yard
    keep(hub, "una", id="quay-job", title="Job at the quay")   # a draft of another's, and of nothing there is yet
    page = pages("mel", "/workflows/new")[2]
    assert "quay-job" not in page and "Job at the quay" not in page and "yard-job" in taken(page)
    assert "quay-job" in taken(pages("una", "/workflows/new")[2])   # their own
    kept = hub.kept_from
    monkeypatch.setattr(hub, "kept_from", lambda m, ref, *a, **k: ref == "WorkflowDefinition/yard-job" or kept(m, ref, *a, **k))
    assert "yard-job" not in taken(pages("mel", "/workflows/new")[2])


def test_two_new_workflows_of_one_title_are_two_workflows(yard, pages):  # noqa: F811
    hub, _ = yard
    text = job(hub, id="tidy", title="Tidy")
    assert new(pages, "bo", text, "tidy", keep="1")[:2] == (303, "/workflows/tidy#v1")
    assert new(pages, "mel", text, "tidy", keep="1")[:2] == (303, "/workflows/tidy-2#v1")
    assert new(pages, "bo", job(hub, id="tidy-2", title="Tidy"), "tidy")[:2] == (303, "/workflows/tidy-3#v1")   # numbered in the editor already
    assert [(v["author"], remarks.raw(v["source"])["id"]) for v in hub.versions("tidy-2")] == [("mel", "tidy-2")]
    assert len(hub.versions("tidy")) == 1 and hub.versions("tidy-3")[0]["status"] == "proposed"
    assert new(pages, "mel", job(hub, id="my-workflow"), keep="1")[1] == "/workflows/my-workflow#v1"   # the id a new text starts with
    assert new(pages, "bo", job(hub, id="my-workflow"), keep="1")[1] == "/workflows/my-workflow-2#v1"


def test_an_id_typed_by_hand_that_is_taken_is_refused_and_no_more_is_said(yard, pages):  # noqa: F811
    hub, _ = yard
    keep(hub, "una", id="quay-job", title="Job at the quay")
    for did, made in (("quay-job", ""), ("yard-job", "something-else")):
        before = hub.versions(did)
        code, _, page = new(pages, "mel", job(hub, id=did, title="Mine"), made)
        assert code == 200 and f"the id {did} is taken, choose another id" in page and hub.versions(did) == before
        assert "Job at the quay" not in page
        assert 'name="new"' in page and "Edit: " not in page   # still a new one
    assert pages("una", "/workflows/propose", source=job(hub, title="Job in the yard"), note="a name")[1] == "/workflows/yard-job#v2"


def test_both_editors_of_a_new_workflow_say_it_is_new(yard, pages):  # noqa: F811
    for at in ("new", "new?plain=1"):
        assert 'name="new" value="1"' in pages("bo", f"/workflows/{at}")[2]
    for at in ("yard-job/edit", "yard-job/edit?plain=1"):
        assert 'name="new"' not in pages("bo", f"/workflows/{at}")[2]


def test_a_file_of_a_workflow_kept_from_its_sender_opens_as_a_new_one(yard):  # noqa: F811
    hub, _ = yard
    from nova.web.server import App
    keep(hub, "una", id="quay-job", title="Job at the quay")
    app = App(hub, dev=True)

    def sent(who, did):
        body = (b'--x\r\nContent-Disposition: form-data; name="file"; filename="w.json"\r\nContent-Type: application/json\r\n\r\n'
                + job(hub, id=did, title="Mine").encode() + b"\r\n--x--\r\n")
        head = {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "multipart/form-data; boundary=x"}
        code, _, page = app.handle("POST", "/workflows/from-file", head, body)
        assert code == 200
        return 'name="new"' in page.decode()
    assert sent("mel", "quay-job") and not sent("una", "quay-job") and not sent("mel", "yard-job")
    from nova import bpmn, workflows
    for did, is_new in (("quay-job", True), ("yard-job", False)):
        xml = bpmn.export_bpmn(workflows.parse(job(hub, id=did, title="Mine")))
        body = (b'--x\r\nContent-Disposition: form-data; name="file"; filename="w.bpmn"\r\nContent-Type: application/xml\r\n\r\n'
                + xml.encode() + b"\r\n--x--\r\n")
        head = {"cookie": "nova_as=mel", "sec-fetch-site": "same-origin", "content-type": "multipart/form-data; boundary=x"}
        code, _, page = app.handle("POST", "/workflows/import-bpmn", head, body)
        assert code == 200 and ('name="new"' in page.decode()) is is_new, did
