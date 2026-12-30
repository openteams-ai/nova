"""Marks (#768): what a state means, said on a workflow's state: ``terminal`` (finished), ``in_force``, ``locked``, ``put_aside``.
They are read with what the type's lifecycle says, and ``RecordType.marked`` and ``Hub.marked`` answer for them."""
import json

import pytest

from nova import schema, workflows
from nova.catalog import lifecycle_fit
from nova.schema import parse

TASK = {"kind": "task", "title": "Do it", "fields": [{"name": "said", "type": "text"}]}
WRITTEN = {"id": "Vendor", "scheme": "jobs",
           "field": [{"name": "title"}, {"name": "status", "type": "choice", "choices": ["new", "live", "held", "binned"]}],
           "lifecycle": {"field": "status", "initial": "new", "abandoned": {"new": "new"}}}


def _flow(change=lambda s: None, extra_edges=()) -> str:
    states = {"new": {"id": "new", "work": [{"id": "write", **TASK}]},
              "live": {"id": "live", "in_force": True, "terminal": True},
              "held": {"id": "held", "locked": True, "terminal": True},
              "binned": {"id": "binned", "put_aside": True, "terminal": True}}
    change(states)
    return json.dumps({"id": "vendor-flow", "title": "A vendor", "record": "Vendor", "summary": "A vendor.", "start": {"to": "new"},
                       "state": list(states.values()),
                       "edge": [{"id": "out", "from": "new", "to": "live"}, *extra_edges]})


def _type(**lc) -> schema.RecordType:
    return parse(json.dumps({**WRITTEN, "lifecycle": {**WRITTEN["lifecycle"], **lc}}))


def _refused(change, edges=()) -> str:
    with pytest.raises(workflows.DefinitionError) as bad:
        workflows.parse(_flow(change, edges))
    return " | ".join(bad.value.problems)


def test_the_shape_of_a_workflow_keeps_the_marks_its_states_say():
    shape = {s["id"]: s for s in workflows.parse(_flow()).shape["states"]}
    assert shape["live"]["in_force"] is True and shape["held"]["locked"] is True and shape["binned"]["put_aside"] is True
    assert not {"in_force", "locked", "put_aside"} & set(shape["new"])


@pytest.mark.parametrize("key", ["in_force", "locked", "put_aside"])
def test_a_mark_is_yes_or_no(key):
    assert f"{key} is true or false" in _refused(lambda s: s["new"].update({key: "yes"}))


def test_one_state_is_in_force_and_it_is_not_put_aside():
    assert "one state of a workflow is in force" in _refused(lambda s: s["held"].update(in_force=True))
    assert "not in force" in _refused(lambda s: s["binned"].update(in_force=True))


def test_no_way_leads_out_of_where_a_record_is_put_aside():
    said = _refused(lambda s: None, [{"id": "back", "from": "binned", "to": "new"}])
    assert "no way leads out of it" in said


def test_a_workflow_s_marks_are_read_into_the_type_that_follows_it(hub):
    wf, plain = workflows.parse(_flow()), _type()
    rt = hub._with_workflow_moves(plain, None, wf=wf)
    assert plain.marked("in_force") == () == plain.marked("locked") == plain.marked("put_aside")
    assert rt.marked("in_force") == ("live",)
    assert rt.marked("locked") == ("held", "binned")     # what is put aside is locked too
    assert rt.marked("put_aside") == ("binned",)
    assert rt.marked("finished") == ("live", "held", "binned")
    assert rt.is_marked("live", "in_force") and not rt.is_marked("new", "in_force") and not rt.is_marked(None, "locked")


def test_a_workflow_that_says_no_mark_leaves_the_type_s_and_never_takes_a_lock_away(hub):
    def bare(s):
        for st in s.values():
            for k in ("in_force", "locked", "put_aside"):
                st.pop(k, None)
    typed = _type(in_use="live", locked=["live"], gone=["binned"])
    rt = hub._with_workflow_moves(typed, None, wf=workflows.parse(_flow(bare)))
    assert (rt.marked("in_force"), rt.marked("locked"), rt.marked("put_aside")) == (("live",), ("live", "binned"), ("binned",))
    rt = hub._with_workflow_moves(typed, None, wf=workflows.parse(_flow()))
    assert rt.marked("locked") == ("live", "binned", "held")


def test_a_mark_agrees_with_the_type():
    wf = workflows.parse(_flow())
    assert lifecycle_fit(_type(in_use="live"), wf) == []
    said = " | ".join(lifecycle_fit(_type(in_use="held"), wf))
    assert "lifecycle.in_use: 'held' is in use" in said
    said = " | ".join(lifecycle_fit(_type(transition=[{"from": ["binned"], "to": "new", "label": "Back"}]), wf))
    assert "puts a record aside there" in said
    stop = workflows.parse(_flow(lambda s: s.update(waiting={"id": "waiting", "locked": True, "terminal": True})))
    own = parse(json.dumps({**WRITTEN, "workflow": {"id": "vendor-flow"}}))   # the one the type names keeps to its states
    assert "'waiting' locked, and it is not one of the type's states" in " | ".join(lifecycle_fit(own, stop))
    assert lifecycle_fit(_type(), stop) == []   # another one has its own states, all of them


def test_the_shipped_document_workflow_says_what_the_document_s_states_mean(dms):
    rt = dms.record_type("Document")
    assert rt.marked("in_force") == ("released",)
    assert set(rt.marked("locked")) == {"review", "released", "retiring", "superseded", "discarded"}
    assert rt.marked("put_aside") == ("discarded",)
    shape = {s["id"]: s for s in dms._active_workflow("dms-document").shape["states"]}
    assert shape["released"]["in_force"] and shape["review"]["locked"] and shape["discarded"]["put_aside"]
    rec = {"resourceType": "Document", "id": "x", "status": "released"}
    assert dms.marked(rec, "in_force") and dms.marked(rec, "locked") and not dms.at_start(rec)
    assert dms.at_start({**rec, "status": "draft"}) and not dms.marked({**rec, "status": "draft"}, "locked")


@pytest.fixture
def dms(hub):
    from conftest import tree_org
    tree_org(hub)
    return hub
