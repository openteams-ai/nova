"""The gate "everything under it is finished" (#552, phase 5 of #510): a record is not finished while the work on a record under
it is open, at any level: under it in its tree, owned by it, or under one of those. Finished is what a state's mark says
(``Hub.finished``), and the refusal says how many are left, before anything is written (``nova/gates.py``)."""
import re

import pytest

from conftest import M
from gates_yard import FIELDS, a_yard, job_flow, job_type
from nova import query
from nova.finished import Finished
from nova.hub import Invalid
from nova.limits import SEE
from nova.web.server import App
from test_gates_asked import a_job, do, facts, stored
from test_web import token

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
NOTE = part("Note", "NOT", ()) | {"lifecycle": {"field": "state", "initial": "open", "terminal": ["filed"], "uncounted": ["open", "filed"],
                                               "transition": [{"from": ["open"], "to": "filed"}, {"from": ["filed"], "to": "open"}]},
                                 "field": [{"name": "what", "required": True}, {"name": "state", "type": "choice", "choices": ["open", "filed"]}]}
FILES = {"types/Fitting.json": part("Fitting", "FIT"), "types/Quote.json": part("Quote", "QUO", (), scheme="books", owner=["Job", "Fitting"]), "types/Remark.json": REMARK,
         "types/Note.json": NOTE}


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


def page(hub, who, ref) -> str:
    app, sent, at = App(hub, dev=False), {"authorization": f"Bearer {token(hub, who)}"}, f"/records/{ref}"
    st, headers, body = app.handle("GET", at, sent, b"")
    if st == 303:   # to its address by its key
        st, _, body = app.handle("GET", headers["Location"], sent, b"")
    assert st == 200
    return body.decode()


def waits(said: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", x) for x in re.findall(r'<p class="waits">(.*?)</p>', said)]


def test_the_page_links_them(hub):
    """Only the page names one: the words of the refusal, which work that failed keeps, have the number."""
    top = working(hub, a_job(hub))
    cleat, quote = owned(hub, top), owned(hub, top, "Quote", what="Bronze, by the kilo")
    assert refused(hub, top) == "Can't take 'Finish': 2 records under it are still open."
    seen = page(hub, "una", top)
    assert waits(seen) == [f"Waiting for {hub.key_of(cleat)} A cleat and {hub.key_of(quote)} Bronze, by the kilo."]
    assert all(f'href="/records/{r}"' in seen.split('<p class="waits">')[1].split("</p>")[0] for r in (cleat, quote))


def limited(hub, ref: str) -> str:
    """The record, open to the yard lead alone."""
    with hub.db:
        hub.write_limit(M(hub, "una"), ref, SEE, ["una"], [], "")
    return ref


@pytest.mark.parametrize("kept", [lambda h, top: owned(h, top, "Quote", what="Bronze, by the kilo"),            # of a type he does not read
                                  lambda h, top: limited(h, owned(h, top, what="Bronze, by the kilo"))], ids=["a type", "a limit"])
def test_a_reader_is_told_nothing_of_one_that_is_kept_from_them(hub, kept):
    """Neither that there is another, nor how many there are: only those that are his to open are linked."""
    top = working(hub, a_job(hub))
    cleat, hidden = owned(hub, top), kept(hub, top)
    assert waits(page(hub, "una", top)) == [f"Waiting for {hub.key_of(cleat)} A cleat and {hub.key_of(hidden)} Bronze, by the kilo."]
    said = "Everything under this record has to be finished first"

    def told() -> list[str]:
        seen = page(hub, "bo", top)
        assert refused(hub, top, "bo") == f"Can't take 'Finish': {said}." and said in seen
        assert not [w for w in (hidden, hub.key_of(hidden), "Bronze", "still open", "may not open") if w in seen]
        return waits(seen)
    assert told() == [f"Waiting for {hub.key_of(cleat)} A cleat."]
    hub.move_record(M(hub, "una"), cleat, "fitted")
    assert told() == []


def test_the_page_names_ten_of_them_at_most(hub):
    top = working(hub, a_job(hub))
    refs = [owned(hub, top) for _ in range(12)]
    said, = waits(page(hub, "una", top))
    assert [hub.key_of(r) for r in refs if f"{hub.key_of(r)} " in said] == [hub.key_of(r) for r in refs[:10]] and said.endswith(" and 2 more.")


def test_a_state_there_is_no_work_in_holds_nothing_up(hub):
    """A note is open or put in a file, and neither is work to be done: its states don't count (``uncounted``)."""
    top = working(hub, a_job(hub))
    note = owned(hub, top, "Note")
    rt = hub.record_type("Note")
    assert not hub.given.has_work(rt)
    assert hub.open_under(top) == [] and hub.under(M(hub, "una"), top).total == 0
    assert Finished(hub, M(hub, "una"), {"Note": 1}).of(stored(hub, note)) is None
    for words in ("finished", "finished = false"):
        assert len(query.run(hub, M(hub, "una"), f"type = Note AND {words}").rows) == (0 if words == "finished" else 1)
    hub.assign(M(hub, "una"), note, M(hub, "bo")["id"])
    assert not list(hub.db.events.find({"subject": note, "action": "given.told"}, fields=["seq"]))
    do(hub, "una", top, "finish")
    assert stored(hub, top)["stage"] == "done"
    hub.move_record(M(hub, "una"), note, "filed")
    assert Finished(hub, M(hub, "una"), {"Note": 1}).of(stored(hub, note)) == "finished"
    assert hub.under(M(hub, "una"), top).total == 0
