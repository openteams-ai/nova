"""A record saved by somebody who was not shown all of it keeps what they were not shown, in its place (#763, ``visibility.put_back``): a row of a table, an
item of a list, a reference, a link in a text, whoever saves it and however: on a page, by the API, with a tool, an agent that gives a whole table back.
They are told that something was kept, and nothing about it. In a yard where Jo may not open one document (a limit) nor any quote (its type); all invented."""
import json
import urllib.parse
from types import SimpleNamespace

import pytest

from conftest import M, snapshot_onto, tree_org
from dmstree import doc, in_force, link, ref, space
from nova import acting, mcp, visibility
from nova.engine import act_record_update
from nova.limits import SEE
from nova.web.server import App
from test_kept_in_a_place import QUOTE
from test_limits import AUTHORS, groups, may_limit

NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
TO = ["Document", "Quote"]
SHEET = {"id": "Sheet", "label": "Sheet", "plural": "Sheets", "key": "SHT", "scheme": "documents", "title": "{name}",
         "field": [{"name": "name", "required": True}, {"name": "about", "type": "reference", "target": TO, "label": "About"},
                   {"name": "also", "type": "reference", "target": TO, "list": True, "label": "See also"}, {"name": "words", "type": "markdown", "label": "Words"},
                   {"name": "facts", "type": "object", "label": "Facts"},
                   {"name": "lines", "type": "table", "label": "Lines", "column": [{"name": "item", "type": "reference", "target": TO}, {"name": "said"},
                                                                                  {"name": "see", "type": "reference", "target": TO, "row_link": True}]}],
         "link": [{"rel": "beside", "label": "Beside", "to": TO}]}
SAID_ROW, SAID_ABOUT = "A row you can't see was kept in “Lines”.", "What “About” holds that you can't see was kept."

# ------------------------------------------------------------------------------------------------ the rule itself, on plain values
LINES = {"type": "table", "columns": [{"name": "item", "path": "item", "type": "reference"}, {"name": "said", "path": "said", "type": "string"},
                                      {"name": "see", "path": "see", "type": "reference", "row_link": True}]}


def row(item: str, said: str, **more) -> dict:
    return {"item": {"reference": item}, "said": said, **more}


A, B, C = row("Leaf/a", "The first"), row("Leaf/b", "The second"), row("Leaf/c", "A new one")
S, T = row("Shut/s", "Not theirs"), row("Shut/t", "Nor this")
LINKS = {**row("Leaf/d", "Links"), "see": {"reference": "Shut/s"}}
D = row("Leaf/d", "Links")


def back(was, sent):
    shut = lambda r: r.startswith("Shut/")   # noqa: E731
    return visibility._back(was, sent, lambda v: visibility._less(LINES, v, shut), lambda x: visibility._less_item(LINES, x, shut))


@pytest.mark.parametrize("was, sent, kept", [
    ([S, A, T, B], [A, B], [S, A, T, B]),                                     # as it was read
    ([S, A, T, B], [{**A, "said": "Anew"}, B], [S, {**A, "said": "Anew"}, T, B]),
    ([S, A, T, B], [{**A, "said": "Anew"}, {**B, "said": "Too"}], [S, {**A, "said": "Anew"}, T, {**B, "said": "Too"}]),
    ([S, A, T, B], [A, B, C], [S, A, T, B, C]),
    ([S, A, T, B], [C, A, B], [S, C, A, T, B]),
    ([S, A, T, B], [B], [S, T, B]),                                           # one they took out
    ([S, A, T, B], [{**B, "said": "Anew"}], [S, T, {**B, "said": "Anew"}]),     # and changed the other
    ([A, B, S], [{**B, "said": "Anew"}], [{**B, "said": "Anew"}, S]),
    ([S, A, T, B], [B, A], [S, B, A, T]),                                     # each after the one it stood after
    ([S, A, T, B], [], [S, T]),
    ([S, A, T, B], None, [S, T]),
    ([A, S, A], [A, A], [A, S, A]),                                           # two alike
    ([S], [A], [S, A]),
    ([S], None, [S]),
    ([A, LINKS], [A, {**D, "said": "Anew"}], [A, {**LINKS, "said": "Anew"}]),   # a cell that only links to such a record
    ([A, LINKS], [A, {**D, "see": {"reference": "Leaf/a"}}], [A, {**D, "see": {"reference": "Leaf/a"}}]),
    ([S, {**A, "n": 1}, T, B], [{"item": "Leaf/b", "said": "The second"}, {"item": "Leaf/a", "said": "Anew", "n": 1}],
     [S, {"item": "Leaf/b", "said": "The second"}, {"item": "Leaf/a", "said": "Anew", "n": 1}, T]),   # as a form or a tool sends a reference
    ([A, B], [B], [B]),                                                       # nothing was kept from them
])
def test_a_table_given_back_keeps_each_row_that_was_not_shown_in_its_place(was, sent, kept):
    """Undo: ``out + [those not shown]`` for the last line of ``_rows_back``; its ``_shared``; the cells put beside a row that stayed."""
    assert back(was, sent) == kept


@pytest.mark.parametrize("sent, kept", [
    ("As [[Not shown]] has it, and [[Leaf/a]]. See [[Not shown]].", "As [[Shut/s]] has it, and [[Leaf/a]]. See [[Shut/t|the other]]."),
    ("First: as [[Not shown]] has it. See [[Not shown]].", "First: as [[Shut/s]] has it. See [[Shut/t|the other]]."),
    ("As it has it, and [[Leaf/a]]. See [[Not shown]].", "As it has it, and [[Leaf/a]]. See [[Shut/t|the other]]."),   # the first one was taken out
    ("As [[Not shown]] has it, and [[Leaf/a]].", "As [[Shut/s]] has it, and [[Leaf/a]]."),
    ("Nothing of it.", "Nothing of it."),
])
def test_a_text_given_back_has_the_links_it_had(sent, kept):
    """Undo: the words around a link (the ``if`` of ``_links_back``)."""
    was, told = "As [[Shut/s]] has it, and [[Leaf/a]]. See [[Shut/t|the other]].", "As [[Not shown]] has it, and [[Leaf/a]]. See [[Not shown]]."
    assert visibility._links_back(was, told, sent) == kept


# ------------------------------------------------------------------------------------------------ whoever saves it, and however
def _build(hub) -> dict:
    tree_org(hub)
    in_force(hub, QUOTE, SHEET)
    may_limit(hub, "Document", AUTHORS, "document-controller")
    groups(hub, "jo", AUTHORS)
    top = space(hub, "The yard")
    at = {"open": ref(doc(hub, "sam", "A plan of the yard", top)), "limited": ref(doc(hub, "sam", "Zephyr overhaul", top)),
          "unread": ref(hub.create_record(NOVA, "Quote", {"title": "Quasar refit", "owned_by": link(top)}))}
    hub.write_limit(M(hub, "sam"), at["limited"], SEE, ["sam", "rana"], [])
    return at


@pytest.fixture(params=["limited", "unread"])
def sheet(hub, frozen_clock, request):
    """``(hub, the open document, the other record, the sheet)``: Jo may open the one and not the other, for either reason."""
    at = snapshot_onto(hub, "unshown-is-kept", _build, modules=["dms"])
    ours, shut = at["open"], at[request.param]
    lines = [{"item": link(shut), "said": "The Zephyr first"}, {"item": link(ours), "said": "Then the plan", "see": link(shut)}]
    made = ref(hub.create_record(NOVA, "Sheet", {"name": "A sheet", "about": link(shut), "also": [link(shut), link(ours)], "lines": lines,
                                                 "words": f"As [[{shut}]] has it, and [[{ours}]].", "facts": {"on": shut, "in": [{"on": shut, "n": 1}, {"on": ours, "n": 2}]}}))
    assert not hub.may(M(hub, "jo"), "view", shut) and hub.may(M(hub, "jo"), "edit", made)
    return hub, ours, shut, made


NAMES = ("about", "also", "lines", "words", "facts")


def held(hub, r: str) -> dict:
    return {k: v for k, v in hub.records.read(*r.split("/", 1)).items() if k in NAMES}


def asks(hub, who: str, method: str, path: str, body: bytes = b"", **headers) -> tuple[int, dict, str]:
    code, sent, got = App(hub, dev=True).handle(method, path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", **headers}, body)
    return code, sent, got.decode()


def patched(hub, r: str, data: dict) -> dict:
    code, _, got = asks(hub, "jo", "PATCH", f"/api/records/{r}", json.dumps(data).encode(), **{
        "content-type": "application/json", "if-match": hub.records.read(*r.split("/", 1))["meta"]["versionId"]})
    assert code == 200, got
    return json.loads(got)


def test_a_record_read_over_the_api_and_sent_back_whole_keeps_all_of_it(sheet):
    """Undo: ``put_back`` out of ``Hub.update_record``."""
    hub, ours, shut, made = sheet
    before = held(hub, made)
    got = json.loads(asks(hub, "jo", "GET", f"/api/records/{made}")[2])
    assert {k: got.get(k) for k in NAMES} == {"about": None, "also": [link(ours)], "lines": [{"item": link(ours), "said": "Then the plan"}],
                                             "words": f"As [[Not shown]] has it, and [[{ours}]].", "facts": {"in": [{"on": ours, "n": 2}]}}
    data = {k: v for k, v in got.items() if k in (*NAMES, "name")}
    said = patched(hub, made, {**data, "name": "By Jo", "words": data["words"] + " More.", "about": None})
    assert held(hub, made) == {**before, "words": before["words"] + " More."}
    assert SAID_ROW in said["meta"]["kept_unseen"] and shut not in json.dumps(said) and shut.partition("/")[2] not in json.dumps(said)
    # of the rest they are told only where a page says that there is something: what a limit keeps from them is not there
    assert (SAID_ABOUT in said["meta"]["kept_unseen"]) == shut.startswith("Quote/")
    assert "kept_unseen" not in patched(hub, made, {"name": "By Jo again"})["meta"]


def test_a_changed_table_keeps_the_row_in_its_place_and_a_reference_they_choose_is_theirs(sheet):
    hub, ours, shut, made = sheet
    first, second = held(hub, made)["lines"]
    more = {"item": link(ours), "said": "And last"}
    said = patched(hub, made, {"lines": [{"item": link(ours), "said": "The plan, then"}, more], "about": link(ours), "also": []})
    now = held(hub, made)
    assert now["lines"] == [first, {**second, "said": "The plan, then"}, more] and now["about"] == link(ours) and now["also"] == [link(shut)]
    assert said["lines"] == [{"item": link(ours), "said": "The plan, then"}, more] and said["meta"]["kept_unseen"][0] == SAID_ROW
    patched(hub, made, {"lines": None})
    assert held(hub, made)["lines"] == [first]


@pytest.mark.parametrize("chat", ["", "a-chat"], ids=["the person", "their chat"])
def test_a_tool_that_writes_the_table_back_keeps_the_row_and_its_answer_says_so(sheet, chat):
    """Undo: ``saver_told`` out of ``mcp.run_tool``."""
    hub, ours, shut, made = sheet
    before = held(hub, made)
    with acting.acting_for(hub, M(hub, "jo"), chat) if chat else acting.at_a_page(M(hub, "jo")) as me:
        me = me or M(hub, "jo")
        read = mcp.call_tool(hub, "organization", me, "read_sheet", {"id": made.partition("/")[2]})
        rec = read["structuredContent"]["record"]
        assert shut not in json.dumps(read) and rec["lines"] == [{"item": link(ours), "said": "Then the plan"}]
        out = mcp.call_tool(hub, "organization", me, "update_sheet", {"id": rec["id"], "version": rec["meta"]["versionId"], "lines": [{"item": ours, "said": "Anew"}]})
    assert not out["isError"], out
    assert held(hub, made) == {**before, "lines": [before["lines"][0], {**before["lines"][1], "said": "Anew"}]}
    assert out["structuredContent"]["kept"] == [SAID_ROW] and SAID_ROW in out["content"][0]["text"] and shut not in json.dumps(out)


def test_the_page_saves_it_beside_the_row_and_says_so_where_it_leads(sheet):
    """Undo: ``kept`` in the address a save leads to."""
    hub, ours, shut, made = sheet
    before, version = held(hub, made), hub.records.read(*made.split("/", 1))["meta"]["versionId"]
    page = asks(hub, "jo", "GET", f"/records/{made}?edit=1")[2]
    assert 'name="lines.0.said"' in page and shut not in page and shut.partition("/")[2] not in page
    form = {"_version": version, "name": "By Jo", "lines": "rows", "lines.0.item": ours, "lines.0.said": "Anew", "about": "", "words": "As [[Not shown]] has it."}
    code, sent, got = asks(hub, "jo", "POST", f"/records/{made}/edit", urllib.parse.urlencode(form).encode(), **{"content-type": "application/x-www-form-urlencoded"})
    assert code == 303, got[:400]
    now = held(hub, made)
    assert now == {**before, "words": f"As [[{shut}]] has it.", "lines": [before["lines"][0], {**before["lines"][1], "item": ours, "said": "Anew"}]}
    after = asks(hub, "jo", "GET", sent["Location"])[2]
    assert after.count("A row you can&#x27;t see was kept in “Lines”.") == 1 and shut not in after
    assert "was kept in" not in asks(hub, "jo", "GET", f"/records/{made}")[2]
    assert "was kept" not in asks(hub, "jo", "GET", f"/records/{made}?kept=Quote.title,Nothing.x,Sheet.nothing")[2]   # words somebody else put in an address


@pytest.mark.parametrize("shown", [True, False], ids=["a step that shows it", "a step that does not"])
def test_a_table_that_a_workflow_writes_from_somebodys_answer_keeps_the_row_they_were_not_shown(sheet, monkeypatch, shown):
    """An agent's answer is written by its workflow (``record.update``). Undo: ``_as_given_back`` out of ``act_record_update``."""
    hub, ours, shut, made = sheet
    before, given = held(hub, made), [{"item": link(ours), "said": "Anew"}]
    asks_ = SimpleNamespace(id="revise", kind="task", context=["record:documents"] if shown else [])
    monkeypatch.setattr(hub, "workflow_of", lambda run, reach=None: (SimpleNamespace(steps=[asks_]), None))
    run, step = {"id": "a-run", "record": made, "ctx": {"revise": {"lines": given, "by": "jo"}}}, SimpleNamespace(params={"set": {"lines": "{{revise.lines}}"}})
    act_record_update(hub.engine, run, step, {"set": {"lines": given}}, NOVA)
    assert held(hub, made)["lines"] == ([before["lines"][0], {**before["lines"][1], "said": "Anew"}] if shown else given)


def test_whoever_was_shown_all_of_it_takes_out_what_they_like(sheet):
    hub, ours, shut, made = sheet
    hub.update_record(NOVA, made, {"lines": [], "about": None, "also": [], "words": "Nothing."})
    assert {k: v for k, v in held(hub, made).items() if v} == {"words": "Nothing.", "facts": held(hub, made)["facts"]}
