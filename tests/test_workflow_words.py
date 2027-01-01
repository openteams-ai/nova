"""A name in what a step reads that nothing of the workflow has is refused when the workflow is proposed (#792): it would read
nothing there. One in force since before goes on running, and its page says so."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import M
from nova import named_keys, remarks, workflows as wfmod
from nova.hub import Invalid
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy)
from test_definition_drafts import pages  # noqa: F401
from test_definition_records import job

ROOT = Path(__file__).parent.parent
SHIPPED = sorted([*ROOT.glob("modules/*/workflows/*.json"), *ROOT.glob("modules/*/own/*.json"), *ROOT.glob("overlays/*/workflows/*.json")])


def reading(hub, *names, **more) -> str:
    """The yard's workflow with ``names`` as what "Agree the estimate" reads."""
    said = remarks.loads(job(hub, **more))
    said["state"][1]["work"][0]["context"] = list(names)
    return remarks.dumps(said)


def refused(hub, *names) -> list[str]:
    with pytest.raises(Invalid) as bad:
        hub.propose_workflow(M(hub, "una"), reading(hub, *names), "reads")
    return bad.value.problems


@pytest.mark.parametrize("name, says", [
    ("estimte", "no start field or step of this workflow is called that (did you mean 'estimate'?)"),
    ("job", "no start field or step of this workflow is called that (did you mean 'input.job'?)"),
    ("zzz", "no start field or step of this workflow is called that"),
    ("work.hour", "and the step 'work' gives no 'hour' (did you mean 'work.hours'?)"),
    ("record", "which gives it nothing: to read the record the work is about, name 'record:yardwork'"),
    ("record.what", "which gives it nothing: to read the record the work is about, name 'record:yardwork'"),
    ("event.by", "no start field or step of this workflow is called that"),
])
def test_a_name_nothing_has_is_refused_when_proposed(yard, name, says):  # noqa: F811
    hub, _ = yard
    (line,) = refused(hub, name)
    assert line.startswith(f"step agree: it reads {name!r}") and says in line, line


@pytest.mark.parametrize("name", ["input", "input.job", "run", "run.today", "estimate", "work", "work.hours", "work.by",
                                  "estimate.anything", "record:yardwork"])
def test_a_name_something_has_or_nova_fills_is_taken(yard, name):  # noqa: F811
    hub, _ = yard
    assert hub.propose_workflow(M(hub, "una"), reading(hub, name), "reads")["version"]


def in_force_with_the_slip(hub, monkeypatch) -> None:
    with monkeypatch.context() as before:   # approved while nothing looked at the name
        before.setattr(named_keys, "unread", lambda hub, wf: [])
        n = hub.propose_workflow(M(hub, "una"), reading(hub, "estimte"), "a slip")["version"]
    hub.approve_workflow(M(hub, "finn"), "yard-job", n)


def test_one_in_force_goes_on_and_its_page_says_so(yard, pages, monkeypatch):  # noqa: F811
    hub, ids = yard
    in_force_with_the_slip(hub, monkeypatch)
    assert hub.workflow("yard-job")[1]["version"] == 2
    run = hub.engine.start(M(hub, "mel"), "yard-job", inputs={"job": "engine"}, record=f"Holder/{ids['Holder']}")
    assert hub.db.runs.find_one({"_id": run if isinstance(run, str) else run["id"]})["status"] == "running"
    page = pages("mel", "/workflows/yard-job")[2]
    assert "Step agree: it reads &#x27;estimte&#x27;" in page and "did you mean &#x27;estimate&#x27;?" in page
    (line,) = refused(hub, "estimte")
    assert line.endswith("; the version in force names it too")


def test_a_page_with_nothing_unread_has_no_warning(yard, pages):  # noqa: F811
    assert "it reads" not in pages("mel", "/workflows/yard-job")[2]


def test_every_shipped_workflow_passes():
    """The names alone, as their text says them: a step whose answer only code or a block says is taken on trust."""
    hub = SimpleNamespace(pack=None, record_type=lambda t: None, block=lambda b: 1 / 0, action_is_written=lambda a: False)
    read = 0
    for path in SHIPPED:
        doc = json.loads(path.read_text())
        if "state" not in doc and "start" not in doc:
            continue
        wf = wfmod.parse(path.read_text())
        assert named_keys.unread(hub, wf) == [], path.name
        read += sum(len(s.context) for s in wf.steps)
    assert len(SHIPPED) > 25 and read > 40


# ------------------------------------------------------------------------------------------ start from a copy of a workflow
def copy(pages, who, wid, name):  # noqa: F811
    """The editor a copy opens in: ``(code, page, the text it holds, its problems)``."""
    code, _where, page = pages(who, f"/workflows/new?copy={wid}&name={name.replace(' ', '+')}")
    if code != 200:
        return code, page, None, None
    boot = json.loads(page.split('id="wf-boot">')[1].split("</script>")[0])
    return code, page, boot["data"], boot["problems"]


def test_a_copy_is_a_workflow_of_its_own_and_carries_nothing_that_gives_rights(yard, pages):  # noqa: F811
    hub, _ = yard
    said = remarks.loads(job(hub, remark="of the yard", agent_drafts=True, usual=True, title="Yard job"))
    n = hub.propose_workflow(M(hub, "una"), remarks.dumps(said), "usual")["version"]
    hub.approve_workflow(M(hub, "finn"), "yard-job", n)
    assert '<option value="yard-job">Yard job</option>' in pages("mel", "/workflows/new")[2]
    code, page, data, problems = copy(pages, "mel", "yard-job", "Quay job")
    assert (code, problems, data["id"], data["title"]) == (200, [], "quay-job", "Quay job")
    assert not {"usual", "agent_drafts", "remark"} & set(data)
    assert [s["id"] for s in data["state"]] == [s["id"] for s in said["state"]] and data["edge"] == said["edge"]
    assert "that records of its type usually follow it, whether an agent may be asked for a draft" in page
    assert "Start from a copy of" not in page and "quay-job" not in [w["workflow"].id for w in hub.workflows()]
    assert pages("mel", "/workflows/propose", source=remarks.dumps(data), new="1", made="", note="copy")[1] == "/workflows/quay-job#v1"
    assert hub.start_groups("quay-job") == []
    assert copy(pages, "mel", "yard-job", "Quay job")[2]["id"] == "quay-job-2"
    assert copy(pages, "mel", "yard-job", "Yard job")[2]["id"] == "yard-job-2"
    assert len(hub.versions("yard-job")) == 2


def test_only_a_workflow_in_force_that_the_person_may_open_is_copied(yard, pages, monkeypatch):  # noqa: F811
    hub, _ = yard
    kept = hub.kept_from
    monkeypatch.setattr(hub, "kept_from", lambda m, ref, *a, **k: ref == "WorkflowDefinition/yard-job" or kept(m, ref, *a, **k))
    assert 'value="yard-job"' not in pages("mel", "/workflows/new")[2]
    code, page, *_ = copy(pages, "mel", "yard-job", "Quay job")
    assert code == 404 and "Estimate the job" not in page
    assert copy(pages, "mel", "nothing-there", "Quay job")[0] == 404


def test_what_cannot_come_along_is_said(yard, pages, monkeypatch):  # noqa: F811
    hub, _ = yard
    in_force_with_the_slip(hub, monkeypatch)
    _code, page, _data, problems = copy(pages, "mel", "yard-job", "Quay job")
    (line,) = problems
    assert line.startswith("step agree: it reads 'estimte'") and "what cannot come along as it is" in page
