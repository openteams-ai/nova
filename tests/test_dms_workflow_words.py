"""What approving says in document control (#792): no warning about a template's own empty fields, and one about a workflow that
never numbers a new revision."""
from nova import remarks
from nova.web.server import App

from conftest import M
from test_dms_templates import dms, fake, release, worksheet  # noqa: F401 - dms, fake are fixtures


def warned(hub, ref: str) -> list[str]:
    return hub.pack.providers["dms-still-to-fill"](hub.engine, {"record": ref}, None, M(hub, "amara"))


def test_approving_a_template_warns_nothing_of_its_own_empty_fields(dms, fake):  # noqa: F811
    hub = dms
    template = release(hub, "Project brief", worksheet(), approve=False)
    other = release(hub, "Brief for the move", worksheet(), template=False, approve=False)
    assert warned(hub, template) == []
    (line,) = warned(hub, other)
    assert "still has fields to fill" in line


WARNING = "This workflow never changes the revision of controlled documents, so one that is revised under it keeps the number it had"


def own(hub, **replace) -> str:
    """The shipped document workflow under an id of the organization's own; ``numbered=False``: its steps that add a revision
    left out of what they write."""
    said = remarks.loads(hub.workflow("dms-document")[1]["source"])
    said.update(id="sharps-control", title="Sharps control")
    for key in ("usual", "stands_in", "only_makes", "change_kind_by", "agent_drafts"):
        said.pop(key, None)
    if not replace.pop("numbered", True):
        for each in [said["start"], *said["edge"]]:
            for step in each.get("do") or []:
                (step.get("params") or {}).pop("increment", None)
    return remarks.dumps(said)


def test_a_workflow_that_never_numbers_a_new_revision_says_so_to_its_approver(dms):  # noqa: F811
    hub = dms
    for w in hub.workflows():   # none of what is shipped is warned of, the companions that only run beside one among them
        assert hub.revision_unmoved(w["workflow"]) == [], w["workflow"].id
    assert hub.revision_unmoved(hub.check_workflow(own(hub))) == []
    assert hub.revision_unmoved(hub.check_workflow(own(hub, numbered=False))) == [WARNING]
    n = hub.propose_workflow(M(hub, "rana"), own(hub, numbered=False), "our own")["version"]
    app = App(hub, dev=True)
    _code, _headers, body = app.handle("GET", "/workflows/sharps-control", {"cookie": "nova_as=amara"}, b"")
    assert f'<p class="flash warning">{WARNING}.</p>' in body.decode()
    assert app._draft_warnings(own(hub, numbered=False)).count(WARNING + ".") == 1
    hub.approve_workflow(M(hub, "amara"), "sharps-control", n)   # a warning: nothing is refused
    assert hub.workflow("sharps-control")[1]["version"] == n
