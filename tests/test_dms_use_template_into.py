"""``dms.use-template`` with ``into`` (#770): the released template's documents are made in the package the run is about."""
from types import SimpleNamespace

import pytest

from conftest import private, tree_org
from nova import agent_writes
from dmstree import NOVA, doc, lib, package, proposal_template, read, ref, release, space, target, tree_of
from nova.web.flow_details import _Ctx


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def made_of(h, released=True):
    """A template in its space, and an empty package in another."""
    t = proposal_template(h)
    if released:
        release(h, t["template"])
    return t, ref(package(h, "The bid", space(h, "Bids"))), read(h, t["template"])["owned_by"]["reference"]


def fill(h, pkg, tpl, *, by="sam", record=None, **params):
    run = {"id": "run-1", "record": record or pkg, "started_by": by}
    return lib(h).act_use_template(h.engine, run, None, {"into": pkg, "template": tpl, **params}, NOVA)


def refused(h, pkg, tpl, **how):
    with pytest.raises(ValueError) as e:
        fill(h, pkg, tpl, **how)
    assert not tree_of(h, pkg) and not read(h, pkg).get("made_from")
    return str(e.value)


def test_the_documents_are_made_in_the_package_and_once(dms):
    h = dms
    t, pkg, _ = made_of(h)
    before = len(h.records.search("DocumentPackage", limit=None))
    got = fill(h, pkg, t["template"])
    assert got["documents"] == 5 and got["folders"] == 3 and got["revision"] == 1 and got["package"] == pkg
    assert target(read(h, pkg)["made_from"]) == t["template"] and len(h.records.search("DocumentPackage", limit=None)) == before
    assert all(r["status"] == "draft" and r["keeper"] == "sam" for r in tree_of(h, pkg).values() if r["resourceType"] == "Document")
    made = sorted(tree_of(h, pkg))
    again = fill(h, pkg, t["template"])
    assert again["made"] == [] and sorted(tree_of(h, pkg)) == made


def test_a_package_that_holds_something_already_gets_nothing(dms):
    h = dms
    t, pkg, _ = made_of(h)
    doc(h, "sam", "Written by hand", pkg)
    got = fill(h, pkg, t["template"])
    assert got["made"] == [] and "already" in got["summary"] and list(tree_of(h, pkg)) == [("Written by hand",)]
    assert not read(h, pkg).get("made_from")


def test_what_marks_the_template_itself_marks_the_package(dms):
    h = dms
    t, pkg, _ = made_of(h)
    h.records.mark_kept(*t["template"].split("/"), {"by": "An agent", "at": "2026-03-01T09:00:00Z", "outside": True})
    fill(h, pkg, t["template"])
    assert read(h, pkg)["meta"]["kept"]["outside"] is True


def test_only_a_released_template_is_used(dms):
    h = dms
    t, pkg, _ = made_of(h, released=False)
    assert "no released revision" in refused(h, pkg, t["template"])


def test_only_the_run_s_own_package_and_nothing_a_new_one_is_made_with(dms):
    h = dms
    t, pkg, _ = made_of(h)
    other = ref(package(h, "Another", space(h, "Elsewhere")))
    assert "the run is about" in refused(h, pkg, t["template"], record=other)
    assert "the run is about" in refused(h, pkg, t["template"], record=t["template"])
    assert "title" in refused(h, pkg, t["template"], title="New")


def test_a_package_that_may_not_be_changed_gets_nothing(dms, monkeypatch):
    h = dms
    t, pkg, _ = made_of(h)
    real = h.records.read
    monkeypatch.setattr(h.records, "read", lambda a, b, *x, **k: {**real(a, b, *x, **k), "status": "withdrawn"} if f"{a}/{b}" == pkg
                        else real(a, b, *x, **k))
    with pytest.raises(ValueError, match="not in a state"):
        fill(h, pkg, t["template"])
    assert not tree_of(h, pkg)


def test_the_one_it_runs_for_has_to_be_let_open_the_template(dms):
    h = dms
    t, pkg, templates = made_of(h)
    private(h, templates, ["amara"])
    private(h, read(h, pkg)["owned_by"]["reference"], ["sam", "amara"])
    assert "cannot be read by the one it runs for" in refused(h, pkg, t["template"])


@pytest.mark.parametrize("by", ["sam", None])
@pytest.mark.parametrize("narrowed", ["space", "document"])
def test_what_a_template_says_goes_only_where_all_who_open_the_package_may_open_it(dms, by, narrowed):
    h = dms
    t, pkg, templates = made_of(h)
    private(h, templates if narrowed == "space" else t["tech"], ["sam", "amara"])
    said = refused(h, pkg, t["template"], by=by)
    assert "not everybody who may open this" in said
    assert h.key_of(t["template"]) not in said and "Proposal" not in said and t["template"] not in said
    # limited alike, it is made: the clock's run reads as the package's owner
    private(h, read(h, pkg)["owned_by"]["reference"], ["sam", "amara"])
    assert fill(h, pkg, t["template"], by=by)["documents"] == 5


@pytest.mark.parametrize("mark", [{"outside": True}, {"unread": True}])
def test_the_template_s_marks_go_to_what_is_made(dms, mark):
    h = dms
    t, pkg, _ = made_of(h)
    if "unread" in mark:
        agent_writes.mark(h, t["tech"], by="An agent", step="Write", run="r", fields=[], words=True)
    else:
        h.records.mark_kept(*t["tech"].split("/"), {"by": "An agent", "at": "2026-03-01T09:00:00Z", "outside": True})
    assert bool(agent_writes.mark_of(read(h, t["tech"]))) == ("unread" in mark)
    fill(h, pkg, t["template"])
    tech = tree_of(h, pkg)[("Volume 1", "Technical volume")]
    if "unread" in mark:
        assert agent_writes.mark_of(tech)
    else:
        assert tech["meta"]["kept"]["outside"] is True


def test_the_step_and_the_workflow_say_in_words_that_it_makes_documents(dms):
    assert _Ctx.action_words(SimpleNamespace(hub=dms), "dms.use-template").startswith("Makes documents from a released template")
