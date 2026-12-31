"""The configuration an organization begins with (Nova's, its modules' and its overlay's) works with nothing set up, and one definition goes
back to it as a change like any other, which a second policy owner approves (nova/back_to_default.py)."""
import json
import re

import pytest

import specs
import station
from conftest import M
from nova import approved, drawing_agent, remarks, specifications
from nova.hub import Hub, Invalid
from nova.specifications import RECORDS, STANDARD
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)
from test_definition_records import flow
from test_specifications import yard as lent  # noqa: F401  (a workshop that lends equipment: amara and rana own policy; liam does not)

SPEC = f"{RECORDS}/{STANDARD}"


def in_force(hub, kind: str, did: str) -> str:
    return hub._active_row(kind, did)["source"]


def change(hub, by: str, second: str, kind: str, did: str, **says) -> str:
    """The definition says something else from now on. What it said."""
    was = in_force(hub, kind, did)
    said = json.dumps({**remarks.raw(was), **says})
    row = hub._propose_again(M(hub, by), kind, said, "ours")
    (hub.approve_workflow if kind == "workflow" else lambda m, *a: hub.approve(m, kind, *a))(M(hub, second), did, row["version"])
    assert not remarks.same_meaning(in_force(hub, kind, did), was)
    return was


# ------------------------------------------------------------------------------------------ a definition
def test_a_definition_of_the_overlays_goes_back_by_an_approval(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    assert hub.default_differs("workflow", "yard-job") is None
    shipped = change(hub, "una", "finn", "workflow", "yard-job", title="Our yard job")
    assert hub.default_differs("workflow", "yard-job") == "the organization's overlay"
    n = hub.propose_default(una, "workflow", "yard-job")["version"]
    assert "Our yard job" in in_force(hub, "workflow", "yard-job")   # proposed, and no more
    with pytest.raises(Invalid, match="nothing to go back to"):   # it waits already
        hub.propose_default(una, "workflow", "yard-job")
    hub.approve_workflow(M(hub, "finn"), "yard-job", n)
    assert remarks.same_meaning(in_force(hub, "workflow", "yard-job"), shipped) and hub.default_differs("workflow", "yard-job") is None


def test_a_type_nova_keeps_itself_goes_back_and_what_the_organization_wrote_does_not(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    for kept in (RECORDS, hub.view_type()):
        change(hub, "una", "finn", "type", kept, summary="Our own words.")
        assert hub.default_differs("type", kept) == "Nova"
        hub.propose_default(una, "type", kept)
    n = hub.propose_workflow(una, flow())["version"]
    hub.approve_workflow(M(hub, "finn"), "tidy", n)
    change(hub, "una", "finn", "workflow", "tidy", title="Tidier")
    assert hub.default_text("workflow", "tidy") is None
    with pytest.raises(Invalid, match="the organization wrote it itself"):
        hub.propose_default(una, "workflow", "tidy")


def test_nor_what_somebody_wrote_by_a_name_nova_has_for_its_own_before_nova_made_it(lent):  # noqa: F811
    assert lent.default_text("skill", drawing_agent.SKILL) == (drawing_agent.skill_source(), "Nova")
    lent.db.skill_versions.set(f"{drawing_agent.SKILL}@1", {"author": "amara"})   # as where somebody had one by that name first
    assert lent.default_text("skill", drawing_agent.SKILL) is None


# ------------------------------------------------------------------------------------------ a specification
def test_the_standard_specification_goes_back_as_a_version_that_is_approved(lent):  # noqa: F811
    hub = lent
    assert hub.default_differs(RECORDS, STANDARD) is None
    specs.change(hub, SPEC, name="Ours", offers="listed", types=specs.offers("Sketch"))
    assert hub.default_differs(RECORDS, STANDARD) is None   # that change is being written: it goes back there
    specs.approve(hub, SPEC)
    assert hub.default_differs(RECORDS, STANDARD) == "Nova"
    hub.propose_default(M(hub, "liam"), RECORDS, STANDARD)
    assert specifications.says(hub, SPEC)["offers"] == "listed"   # sent for review, and no more
    hub.approve_record(M(hub, "amara"), SPEC, approved.IN_FORCE)
    now = specifications.says(hub, SPEC)
    assert now["offers"] == "every" and not now.get("types") and now["name"] == "Ours"
    assert hub.default_differs(RECORDS, STANDARD) is None
    other = specs.approve(hub, specs.draft(hub, RECORDS, types=specs.offers("Sketch")))
    assert hub.default_differs(*other.split("/")) is None   # one the organization made came with nothing


# ------------------------------------------------------------------------------------------ on the pages
def test_whoever_may_propose_it_finds_it_on_the_page(yard):  # noqa: F811
    hub, _ = yard
    app = App(hub, dev=True)

    def ask(path, who, method="GET"):
        return app.handle(method, path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    change(hub, "una", "finn", "workflow", "yard-job", title="Our yard job")
    button = '<form method="post" action="/define/default/workflow/yard-job">'
    assert button in ask("/workflows/yard-job", "una")[2].decode() and button not in ask("/workflows/yard-job", "mel")[2].decode()
    code, headers, _ = ask("/define/default/workflow/yard-job", "una", "POST")
    assert code == 303 and dict(headers)["Location"].startswith("/workflows/yard-job")
    assert button not in ask("/workflows/yard-job", "una")[2].decode()   # it waits for approval
    assert ask("/define/default/policy/yard-job", "una", "POST")[0] == 404
    specs.change(hub, SPEC, by="una", offers="listed", types=specs.offers("SpacePicture"))
    specs.approve(hub, SPEC, who="finn", by="una")
    assert f'action="/define/default/{SPEC}"' in ask(f"/records/{SPEC}", "una")[2].decode()
    code, headers, _ = ask(f"/define/default/{SPEC}", "una", "POST")
    assert code == 303 and hub.records.read(RECORDS, STANDARD)["status"] == approved.REVIEW


# ------------------------------------------------------------------------------------------ an organization that begins
def test_the_first_owner_makes_a_space_and_a_document_in_it_with_nothing_set_up(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    hub = Hub(None, pack=station.NAME)
    hub.install(station.NAME)
    owner = hub.make_first_owner("Olivia Owner")
    app, me = App(hub, dev=True), {"cookie": f"nova_as={owner['id']}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    form = app.handle("GET", "/records/Space/new", me, b"")[2].decode()
    kind = "PermissionSpecification"   # the one pick, with Standard chosen; the other two are said beside it
    assert re.search(rf'<option value="{kind}/{STANDARD}"[^>]*selected|value="{kind}/{STANDARD}"', form)
    assert "Workflow specification: " in form and "Screen specification: " in form
    space = hub.create_record(owner, "Space", {**hub.space_defaults("Space"), "name": "Field manual"})
    doc = hub.create_record(owner, "Document", {"title": "How to sample", "owned_by": {"reference": f"Space/{space['id']}"}})
    assert hub.records.read("Document", doc["id"])["owned_by"] == {"reference": f"Space/{space['id']}"}
