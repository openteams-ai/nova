"""The gate "everything under it is finished" (#552, phase 5 of #510): a record is not finished while the work on a record under
it is open, at any level: under it in its tree, owned by it, or under one of those. Finished is what a state's mark says
(``Hub.finished``), and the refusal says how many are left, before anything is written (``nova/gates.py``)."""
import pytest

from conftest import M
from gates_yard import FIELDS, a_yard, job_flow, job_type
from nova.hub import Invalid
from test_gates_asked import a_job, do, facts, stored

BELOW = {"gate": "under-finished"}
UNDER = {"name": "under", "label": "Under", "type": "reference", "target": ["Job"], "rel": "under"}


def part(tid, key, gone=("off",), **more):
    """Something a job has: a fitting, a quote only the yard lead reads, a remark there is no work in."""
    return {"id": tid, "key": key, "label": tid, "plural": f"{tid}s", "scheme": "yardwork", "owner": ["Job"], "title": "{what}",
            "field": [{"name": "what", "required": True}, {"name": "state", "type": "choice", "choices": ["open", "fitted", "off"]}],
            "lifecycle": {"field": "state", "initial": "open", "terminal": ["fitted", "off"], "gone": gone,
                          "transition": [{"from": ["open"], "to": "fitted"}, {"from": ["open"], "to": "off"}, {"from": ["fitted"], "to": "open"}]},
            **more}


def the_yard(doc):
    doc["schemes"].append({"id": "books", "name": "Books", "record_types": []})
    doc["access"]["schemes"]["books"] = {k: ["yard-lead"] for k in ("view", "create", "edit", "delete", "move")}


REMARK = {k: v for k, v in part("Remark", "RMK").items() if k != "lifecycle"} | {"field": [{"name": "what", "required": True}]}
FILES = {"types/Fitting.json": part("Fitting", "FIT"), "types/Quote.json": part("Quote", "QUO", (), scheme="books", owner=["Job", "Fitting"]), "types/Remark.json": REMARK}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "below", monkeypatch, key="under-finished", files=FILES, edit=the_yard,
                  job=job_type(field=[*FIELDS, UNDER], parent="under"), flow=job_flow([BELOW], on="finish"))


def under(hub, ref) -> str:
    return a_job(hub, under={"reference": ref})


def owned(hub, ref, rtype="Fitting", **data) -> str:
    return f"{rtype}/{hub.create_record(M(hub, 'una'), rtype, {'what': 'A cleat', 'owned_by': {'reference': ref}, **data})['id']}"


def working(hub, ref) -> str:
    do(hub, "bo", ref)
    do(hub, "una", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"
    return ref


def refused(hub, ref, who="una") -> str:
    """What whoever finishes the job is told; nothing is written."""
    before = facts(hub, ref)
    with pytest.raises(Invalid) as e:
        do(hub, who, ref, "finish")
    assert facts(hub, ref) == before
    return str(e.value)


def test_it_waits_for_what_is_under_it_at_every_level(hub):
    top = working(hub, a_job(hub))
    child = working(hub, under(hub, top))
    fitting = owned(hub, deep := under(hub, child))
    assert refused(hub, top) == "Can't take 'Finish': 3 records under it are still open."
    working(hub, deep)
    hub.move_record(M(hub, "una"), fitting, "fitted")
    assert refused(hub, top) == "Can't take 'Finish': 2 records under it are still open."
    do(hub, "una", deep, "drop")                                                   # dropped is finished too: its state is marked
    assert refused(hub, top) == "Can't take 'Finish': 1 record under it is still open."
    hub.move_record(M(hub, "una"), fitting, "open", comment="It came loose")       # taken up again: open again
    assert refused(hub, top).endswith("2 records under it are still open.")
    hub.move_record(M(hub, "una"), fitting, "fitted")
    do(hub, "una", child, "finish")                                                # everything under the child is finished
    do(hub, "una", top, "finish")
    assert stored(hub, top)["stage"] == "done"


def test_what_is_put_aside_and_what_holds_no_work_is_not_counted(hub):
    top = working(hub, a_job(hub))
    gone, off = owned(hub, top, "Quote"), owned(hub, top)
    owned(hub, off, "Quote")                                                       # what is under one put aside goes with it
    owned(hub, top, "Remark")
    working(hub, a_job(hub))                                                       # and one beside it is not under it
    assert "3 records" in refused(hub, top)
    hub.delete_record(M(hub, "una"), gone, "made twice")
    hub.move_record(M(hub, "una"), off, "off", comment="Not wanted")
    do(hub, "una", top, "finish")
    assert stored(hub, top)["stage"] == "done"


def test_whoever_may_not_read_all_of_it_is_not_told_how_many(hub):
    top = working(hub, a_job(hub))
    owned(hub, top)
    owned(hub, top, "Quote")                                                       # bo may not read a quote
    assert refused(hub, top, "bo") == "Can't take 'Finish': Everything under this record has to be finished first."
    assert "2 records" in refused(hub, top, "una")
