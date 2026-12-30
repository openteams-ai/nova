"""What the 2026-12-10 panels asked of views, notices and prompt blocks, held on the boatyard (tests/packs/neutral):
a choice sorts in its own order, headings are field labels, a condition on a reference reads a key or a title, a board
card is headed by the record's title and an empty lane says Not set, a board is columned by stage, the view designer
writes "the reader" and not the text 'me', a workflow tells people in the app, and a prompt block's parameters read the
record."""

import dataclasses
import json
import re

import pytest

from conftest import notices_told
from nova import blocks as blockmod
from nova import engine as engmod
from nova import views as viewmod
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401 - the boatyard, built once


def _jobs(hub, ids, *kinds, holder=None, who="mel"):
    """One job for each ``asked_for`` kind, on the boatyard's berth holder (or ``holder``'s reference)."""
    mel = hub.member(who)
    ref = holder or f"Holder/{ids['Holder']}"
    return [hub.create_record(mel, "Job", {"holder": {"reference": ref}, "what": f"Do {kind}", "asked": "2026-11-03",
                                           "asked_for": kind, "stage": "estimating"}) for kind in kinds]


def _computed(hub, who="mel", **w):
    one, wrong = viewmod.widget({"type": "Job", **w}, 0)
    assert not wrong, wrong
    return viewmod.compute(hub, hub.member(who), viewmod.View(id="t", title="T", widgets=[one]))[0]


# ------------------------------------------------------------------------------------------ views
def test_a_choice_sorts_in_its_own_order_not_the_alphabet(yard):  # noqa: F811
    """The job kinds are listed haul-out, antifoul, engine: a table sorted by it, a board of it and a chart of it keep
    that order (the alphabet would put antifoul first); the jobs with none come last."""
    hub, ids = yard
    _jobs(hub, ids, "engine", "antifoul", "haul-out")
    table = _computed(hub, kind="table", sort="asked_for", columns=["what", "asked_for"])
    said = [table["value"](r, "asked_for") for r in table["rows"]]
    assert said[:3] == ["Haul out", "Antifoul", "Engine"] and said[3:] == [None, None]
    assert [table["value"](r, "asked_for") for r in _computed(
        hub, kind="table", sort="asked_for", descending=True, columns=["what"])["rows"]][:3] == ["Engine", "Antifoul", "Haul out"]
    board = _computed(hub, kind="board", group_by="asked_for")
    assert list(board["groups"]) == ["haul-out", "antifoul", "engine", "none"]
    chart = _computed(hub, kind="chart", group_by="asked_for")
    assert [k.lower().replace(" ", "-") for k in list(chart["counts"])[:3]] == ["haul-out", "antifoul", "engine"]


def test_a_heading_is_the_field_s_label_and_a_label_written_stays(yard):  # noqa: F811
    hub, ids = yard
    got = _computed(hub, kind="table", columns=["asked_for", "holder", {"path": "stage", "label": "Where it is"}])
    assert [c["label"] for c in got["columns"]] == ["Asked for online", "Berth holder", "Where it is"]


def test_a_condition_on_a_reference_reads_a_title_not_only_the_address(yard):  # noqa: F811
    """``record.holder == 'Ida Rafuse · berth C14'`` matches the berth holder it names, in a list and in a number that is
    worked out in the database; an address still matches; a text that names no one matches nothing; ``!=`` leaves the
    ones named out; a title that is only upper or lower case is the same title."""
    hub, ids = yard
    dan = hub.create_record(hub.member("mel"), "Holder", {"name": "Dan Hiltz", "berth": "D3", "phone": "902 555 0199"})
    _jobs(hub, ids, "engine", holder=f"Holder/{dan['id']}")
    ida = hub.title(hub.records.read("Holder", ids["Holder"]))
    assert ida == "Ida Rafuse · berth C14"
    for how in ("table", "chart"):    # a list reads the rows; a chart over a followed reference is worked out in the database
        def n(where):
            d = _computed(hub, kind=how, where=where, **({"group_by": "holder.name"} if how == "chart" else {}))
            assert d.get("computed", False) == (how == "chart")
            return sum(d["counts"].values()) if how == "chart" else len(d["rows"])
        assert n(f"record.holder == '{ida}'") == 2
        assert n(f"record.holder == '{ida.upper()}'") == 2
        assert n(f"record.holder == 'Dan Hiltz · berth D3'") == 1
        assert n(f"record.holder == 'Holder/{ids['Holder']}'") == 2
        assert n("record.holder == 'Nobody Atall'") == 0
        assert n(f"record.holder != '{ida}'") == 1
        assert n(f"record.holder in ['{ida}', 'Dan Hiltz · berth D3']") == 3


def test_a_board_card_is_headed_by_the_title_and_an_empty_lane_says_not_set(yard):  # noqa: F811
    hub, ids = yard
    me = hub.member("mel")
    one, wrong = viewmod.widget({"kind": "board", "type": "Job", "group_by": "stage",
                                 "columns": ["stage", "asked", "what"], "lanes": "asked_for"}, 0)
    assert not wrong, wrong
    got = viewmod.compute(hub, me, viewmod.View(id="t", title="T", widgets=[one]))[0]
    page = App(hub, dev=False).view_widget({"me": me, "query": {}, "path": "/views/t"}, me, got)
    heads = re.findall(r'<div class="t">(?:<[^>]*>[^<]*</[^>]*>)?\s*([^<]*)</div>', page)
    assert "Replace the bilge pump" in heads and "Antifoul the hull" in heads   # not "Estimating", the first column
    assert "Estimating" not in heads
    assert "aria-label='Not set'" in page and "aria-label='None'" not in page    # the jobs that name no kind


def test_stage_of_says_where_a_record_is_and_a_board_columns_by_it(yard):  # noqa: F811
    """``Hub.stage_of`` is the one place that says where a record is, in the strip's words (a status, then the stop its own
    work waits at, when it is at one); a board's columns are those stages."""
    hub, ids = yard
    me = hub.member("mel")
    rec = hub.records.read("Job", ids["Job"])
    assert hub.stage_of(me, [rec]) == {f"Job/{ids['Job']}": "Estimating"}  # its status, which its own stage is
    one, _ = viewmod.widget({"kind": "board", "type": "Job", "group_by": "stage"}, 0)
    got = viewmod.compute(hub, me, viewmod.View(id="t", title="T", widgets=[one]))[0]
    assert list(got["groups"]) == ["estimating", "agreeing"]      # a lifecycle's order, not the alphabet's
    assert got["counts"] == {"estimating": 1, "agreeing": 1}


def test_all_work_says_where_each_run_is(yard):  # noqa: F811
    """"Now at" is filled for every run on the list, as the record's page says where it is."""
    hub, ids = yard
    app = App(hub, dev=True)
    code, _, body = app.handle("GET", "/runs?status=any", {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")
    page = body.decode()
    rows = re.findall(r"<tr><td><a [^>]*>.*?</tr>", page, re.S)
    assert code == 200 and rows
    for row in rows:
        assert re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[2].strip(), row


def test_the_item_status_a_view_can_ask_for_includes_waiting():
    assert "waiting" in viewmod.ITEM_STATUS
    one, wrong = viewmod.widget({"kind": "table", "source": "items", "status": ["open", "claimed", "waiting"]}, 0)
    assert not wrong and one["status"] == ["open", "claimed", "waiting"]


def test_a_mine_filter_writes_the_member_not_the_text_me():
    f = {"match": "all", "rules": [{"path": "sme", "op": "==", "me": True}]}
    assert viewmod.where_of(f) == "record.sme == me"                      # the reader, not the string 'me'
    assert viewmod.where_parts("record.sme == me") == f
    assert viewmod.where_parts("record.sme == 'me'") == {"match": "all", "rules": [{"path": "sme", "op": "==", "value": "me"}]}
    assert viewmod.where_of({"rules": [{"path": "sme", "op": "!=", "me": True}]}) == "record.sme != me"


# ------------------------------------------------------------------------------------------ notices from a workflow
def test_a_workflow_tells_members_and_a_role_in_the_app(yard):  # noqa: F811
    """``notice.send`` puts a notice on the board of each person on duty holding the role and each member named, once
    each, on the run (so it reads as the workflow's), and leaves an agent out; it refuses no one to tell and no words."""
    hub, ids = yard
    run = hub.engine.run(ids["run"])
    mel, bo = hub.member("mel"), hub.member("bo")
    send = engmod.CORE_ACTIONS["notice.send"]
    out = send(hub.engine, run, None, {"to": ["role:shipwright", "member:mel", "bo", "yard-agent"],
                                       "text": "The estimate was agreed", "link": f"Job/{ids['Job']}"}, mel)
    assert out["told"] == ["Bo Zwicker", "Mel Tanner"]
    rows = notices_told(hub, {"run_id": run["id"], "kind": "notice", "title": "The estimate was agreed"})
    assert sorted(r["assignee"] for r in rows) == ["bo", "mel"]
    assert all(r["status"] == "open" and r["output"]["visit"] == f"Job/{ids['Job']}" for r in rows)
    with pytest.raises(ValueError, match="no one to tell"):
        send(hub.engine, run, None, {"to": [], "text": "Hello"}, mel)
    with pytest.raises(ValueError, match="needs its words"):
        send(hub.engine, run, None, {"to": ["bo"], "text": "  "}, mel)
    with pytest.raises(ValueError, match="no one called"):
        send(hub.engine, run, None, {"to": ["nobody-here"], "text": "Hello"}, mel)


def test_a_notice_to_a_role_nobody_on_duty_holds_goes_to_the_next_in_line(yard):  # noqa: F811
    hub, ids = yard
    run = hub.engine.run(ids["run"])
    out = engmod.CORE_ACTIONS["notice.send"](hub.engine, run, None, {"to": "role:online-desk", "text": "Look at this"},
                                             hub.member("mel"))
    assert out["told"] == [] and "next in line" in out["summary"]
    assert notices_told(hub, {"run_id": run["id"], "title": "Look at this"})


# ------------------------------------------------------------------------------------------ prompt blocks
BLOCK = json.dumps({"id": "yard-note", "title": "Write a note", "runtime": "prompt",
                    "prompt": "Write a short note about {{input.what}}.",
                    "input": [{"name": "what", "type": "string", "required": True}],
                    "output": [{"name": "note", "type": "text", "required": True}]})


def _step(hub, ids):
    eng = hub.engine
    item = eng.item(ids["items"][0])
    run, wf, step = eng.step_of(item)
    return item, run, wf, step


def test_a_prompt_block_parameter_reads_the_record_when_the_step_reads_its_class(yard, monkeypatch):  # noqa: F811
    hub, ids = yard
    item, run, wf, step = _step(hub, ids)
    block = blockmod.parse(BLOCK)
    monkeypatch.setattr(hub, "block", lambda bid, version=None: (block, 1))
    plain = dataclasses.replace(step, block="yard-note", kind="task", params={"what": "{{record.what}}"}, context=[])
    said = hub._block_problems(type("W", (), {"steps": [plain], "record": "Job"})(), approving=True)
    assert len(said) == 1 and "record.what" in said[0] and "record:yardwork" in said[0]   # the class must be read
    reads = dataclasses.replace(plain, context=["record:yardwork"])
    assert hub._block_problems(type("W", (), {"steps": [reads], "record": "Job"})(), approving=True) == []
    nope = dataclasses.replace(reads, params={"what": "{{record.colour}}"})
    said = hub._block_problems(type("W", (), {"steps": [nope], "record": "Job"})(), approving=True)
    assert len(said) == 1 and "no field 'colour'" in said[0]


def test_a_prompt_block_parameter_from_the_record_reaches_the_agent_as_data(yard, monkeypatch):  # noqa: F811
    """The record's words fill the block's input and travel as data (``block-input.what``), never into the prompt."""
    hub, ids = yard
    item, run, wf, step = _step(hub, ids)
    block = blockmod.parse(BLOCK)
    monkeypatch.setattr(hub.engine, "block_of", lambda r, s: block if s.block else None)
    reads = dataclasses.replace(step, block="yard-note", kind="task", params={"what": "{{record.what}}"},
                                context=["record:yardwork"])
    out = hub.engine._step_view(hub.member("bo"), item, run, wf, reads)
    what = hub.records.read("Job", run["record"].split("/", 1)[1])["what"]
    assert out["context"]["block-input.what"] == what
    assert what not in out["step"]["instructions"] and "short note" in out["step"]["instructions"]
