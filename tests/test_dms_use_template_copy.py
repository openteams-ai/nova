"""``dms.use-template`` with a kind of Template (#770): a new draft template made as a copy of a released one, for a person."""
from types import SimpleNamespace

import pytest

from conftest import M, private, tree_org
from dmstree import NOVA, lib, proposal_template, read, ref, release, revise_document, space, status, target, tree_of
from nova import agent_writes


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def made_of(h):
    """A released template, and a space to keep a copy in."""
    t = proposal_template(h)
    release(h, t["template"])
    return t, ref(space(h, "Drafts")), read(h, t["template"])["owned_by"]["reference"]


def copy(h, tpl, where, *, by="sam", run=None, step=None, **params):
    return lib(h).act_use_template(h.engine, {"id": "run-1", "record": "", "started_by": by, **(run or {})}, step,
                                   {"template": tpl, "where": where, "title": "A new one", "kind": "Template", "keeper": "sam", **params}, NOVA)


def templates(h):
    return sorted(t["title"] for t in h.records.search("Template", limit=None))


def refused(h, tpl, where, **how):
    before = templates(h)
    with pytest.raises(ValueError) as e:
        copy(h, tpl, where, **how)
    assert templates(h) == before
    return str(e.value)


def test_the_new_one_is_a_draft_copy_that_says_what_it_was_made_from_and_is_offered_to_nobody(dms):
    h = dms
    t, where, _ = made_of(h)
    new = copy(h, t["template"], where)["reference"]
    assert new.startswith("Template/") and status(h, new) == "draft" and target(read(h, new)["made_from"]) == t["template"]
    docs = [r for r in tree_of(h, new).values() if r["resourceType"] == "Document"]
    assert len(docs) == 5 and all(r["status"] == "draft" and r.get("made_from") for r in docs)
    assert lib(h).released_revision(h, None, new)[0] is None


def test_only_a_kind_of_template_or_of_package_is_made(dms):
    h = dms
    t, where, _ = made_of(h)
    assert "is not a kind of" in refused(h, t["template"], where, kind="Document")


def test_it_is_copied_from_the_released_revision_not_from_a_newer_draft(dms):
    h = dms
    t, where, _ = made_of(h)
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    revise_document(h, t["tech"], title="Changed since (invented)")
    new = copy(h, t["template"], where)["reference"]
    assert ("Volume 1", "Technical volume") in tree_of(h, new) and ("Volume 1", "Changed since (invented)") not in tree_of(h, new)


def test_it_is_refused_where_nobody_started_it_and_read_as_the_one_who_moved_it(dms):
    h = dms
    t, where, templates_space = made_of(h)
    assert "nobody's move or start" in refused(h, t["template"], where, by=None)
    private(h, templates_space, ["amara"])
    private(h, where, ["amara"])
    assert "cannot be read" in refused(h, t["template"], where, by="sam")
    moved = {"run": {"steps": {"decide": {"by": "amara"}}}, "step": SimpleNamespace(needs=["decide"])}
    assert copy(h, t["template"], where, by=None, **moved)["reference"].startswith("Template/")


def test_no_more_may_open_the_new_one_than_may_open_the_source(dms):
    h = dms
    t, where, templates_space = made_of(h)
    private(h, templates_space, ["sam", "amara"])
    said = refused(h, t["template"], where)
    assert "more people may open" in said and h.key_of(t["template"]) not in said and "Proposal" not in said
    private(h, where, ["sam", "amara"])
    assert copy(h, t["template"], where)["reference"]


def test_words_an_agent_wrote_that_nobody_has_read_stay_marked(dms):
    h = dms
    t, where, _ = made_of(h)
    agent_writes.mark(h, t["tech"], by="An agent", step="Write", run="r", fields=[], words=True)
    new = copy(h, t["template"], where)["reference"]
    assert agent_writes.mark_of(tree_of(h, new)[("Volume 1", "Technical volume")])


def test_it_is_kept_only_where_the_one_it_is_for_may_make_one(dms, monkeypatch):
    h = dms
    t, where, _ = made_of(h)
    monkeypatch.setattr(h, "places", lambda member: SimpleNamespace(problem=lambda *a, **k: "You may not make one here.", reaches=lambda w: True))
    assert "may not make one here" in refused(h, t["template"], where)
