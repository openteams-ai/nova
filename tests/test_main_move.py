"""One filled button on a record's page, at most: the main move. It is the way on the workflow's (or the type's) author marks
with ``main``, or the only one that goes forward; where several go forward and none is marked, none is filled, as Nova does not
guess which is meant (#610).

The made-up type is a kite: it is planned, built, and then flown or shown; it may be torn and mended, or given up."""
import json
import re

import pytest

from conftest import M, item_for, set_access
from nova import schema, states, workflows
from nova.web.server import App


# ---- the rule, on a shape
def shape(*edges, tones=(), start="planned"):
    ids = list(dict.fromkeys(x for e in edges for x in e[:2]))
    return {"start": {"to": start}, "states": [{"id": s, "tone": dict(tones).get(s)} for s in ids],
            "edges": [{"id": f"{a}-{b}", "from": a, "to": b, **(more[0] if more else {})} for a, b, *more in edges]}


def main(s, at, **kw):
    way = states.main_way(s, at, **kw)
    return way and way["id"]


def test_the_only_way_forward_is_the_main_one_and_ways_back_or_aside_are_not_forward():
    s = shape(("planned", "built"), ("planned", "given-up"), ("built", "planned"), ("built", "flown"))
    assert main(s, "planned", aside={"given-up"}) == "planned-built"            # giving it up is no way forward
    assert main(s, "built") == "built-flown"                # nor is sending it back
    assert main(s, "flown") is None and main(s, "nowhere") is None


def test_where_several_go_forward_the_marked_one_is_the_main_one_and_with_no_mark_none_is():
    ways = [("planned", "built"), ("built", "flown"), ("built", "shown")]
    assert main(shape(*ways), "built") is None
    assert main(shape(*ways[:2], ("built", "shown", {"main": True})), "built") == "built-shown"
    # the mark is the author's word, even on a way back
    assert main(shape(*ways[:2], ("built", "planned", {"main": True})), "built") == "built-planned"


def test_a_side_step_is_not_forward_but_a_finished_state_that_may_be_opened_again_is():
    ways = [("planned", "built"), ("built", "torn"), ("torn", "built"), ("built", "flown"), ("flown", "built")]
    assert main(shape(*ways), "built", finished={"flown"}) == "built-flown"
    assert main(shape(*ways, tones={"flown": "done"}), "built") is None      # its colour alone does not say it is finished
    assert main(shape(*ways[:3]), "built") is None          # torn leads only back: nothing goes forward


def test_a_finished_record_has_no_main_move_and_a_stop_of_no_known_kind_does_not_hide_the_way_that_goes_on():
    ways = [("planned", "built"), ("built", "flown"), ("flown", "packed"), ("packed", "sold")]
    assert main(shape(*ways), "flown", finished={"flown"}) is None        # what else may be done to it is not the way on
    assert main(shape(*ways, tones={"flown": "done"}), "flown") == "flown-packed"
    assert main(shape(*ways), "packed", finished={"flown"}) == "packed-sold"
    lost = shape(*ways, ("planned", "lost"))                                    # nothing says whether Lost is a good end
    assert main(lost, "planned") == "planned-built" and main(shape(("planned", "lost")), "planned") == "planned-lost"
    assert main(shape(("planned", "lost")), "planned", aside={"lost"}) is None


def test_a_way_on_that_only_sometimes_holds_counts_while_it_is_on_offer():
    s = shape(("planned", "built"), ("built", "flown"), ("built", "shown", {"when": "record.big"}))
    assert main(s, "built") == "built-flown" and main(s, "built", offered=["built-flown", "built-shown"]) is None
    both = shape(("built", "flown", {"when": "a", "main": True}), ("built", "shown", {"when": "b", "main": True}), start="built")
    assert main(both, "built", offered=["built-shown"]) == "built-shown" and main(both, "built", offered=["built-shown", "built-flown"]) is None


# ---- writing the mark
def flow(**marks):
    """The kite's workflow; ``marks``: what is added to the edge of each id."""
    edge = lambda i, label, a, b: {"id": i, "label": label, "from": a, "to": b, **marks.get(i, {})}  # noqa: E731
    return {"id": "kite-flow", "title": "Kite", "record": "Kite", "start": {"to": "planned"},
            "state": [{"id": "planned", "label": "Planned", "work": [{"id": "build", "title": "Build it", "kind": "task", "persons_only": True}]},
                      {"id": "built", "label": "Built", "work": [{"id": "use", "title": "Use it", "kind": "task", "persons_only": True}]},
                      {"id": "flown", "label": "Flown", "terminal": True}, {"id": "shown", "label": "Shown", "terminal": True}],
            "edge": [edge("done", "It is built", "planned", "built"), edge("fly", "Fly it", "built", "flown"),
                     edge("show", "Show it", "built", "shown"), edge("again", "Plan it again", "built", "planned")]}


def test_a_workflow_says_the_main_way_once_for_each_state_and_as_true_or_false():
    edges = {e["id"]: e.get("main") for e in workflows.parse(json.dumps(flow(fly={"main": True}, done={"main": True}))).shape["edges"]}
    assert edges == {"done": True, "fly": True, "show": None, "again": None}
    for marks, said in (({"fly": {"main": True}, "show": {"main": True}}, "one way out of a state, and 'fly' has it already"),
                        ({"fly": {"main": "yes"}}, "main is true or false")):
        with pytest.raises(workflows.DefinitionError) as bad:
            workflows.parse(json.dumps(flow(**marks)))
        assert any(said in p for p in bad.value.problems), bad.value.problems


KITE = {"id": "Kite", "scheme": "workshop-visits", "title": "{title}",
        "field": [{"name": "title", "required": True}, {"name": "status", "type": "choice", "choices": ["planned", "built", "flown", "shown", "torn", "aside"]}],
        "lifecycle": {"field": "status", "initial": "planned", "gone": ["aside"], "terminal": ["flown", "shown", "aside"], "transition": []}}


def kite(moves, **top):
    return {**KITE, **top, "lifecycle": {**KITE["lifecycle"], **top.get("lifecycle", {}), "transition": moves}}


def move(frm, to, label, **more):
    return {"from": [frm], "to": to, "label": label, **more}


BY_HAND = [move("planned", "built", "Build it"), move("built", "flown", "Fly it"), move("built", "shown", "Show it"),
           move("built", "torn", "It tore"), move("torn", "built", "Mend it"), move("built", "aside", "Put it aside")]


def test_a_type_says_the_main_move_once_for_each_state_and_as_true_or_false():
    marked = [{**t, "main": True} if t["label"] == "Fly it" else t for t in BY_HAND]
    assert [t["label"] for t in schema.parse(json.dumps(kite(marked))).lifecycle["transition"] if t.get("main")] == ["Fly it"]
    twice = [{**t, "main": True} if t["label"] in ("Fly it", "Show it") else t for t in BY_HAND]
    for moves, said in ((twice, "one move out of a state, and 'Fly it' has it already"),
                        ([{**BY_HAND[0], "main": "yes"}], "main is true or false")):
        with pytest.raises((schema.SchemaError, workflows.DefinitionError)) as bad:
            schema.parse(json.dumps(kite(moves)))
        assert any(said in p for p in bad.value.problems), bad.value.problems


# ---- the page
def in_force(hub, doc, **marks):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Kite", hub.propose("type", rana, json.dumps(doc), "kites")["version"])
    return amara


def page(hub, ref, who="amara"):
    got = App(hub, dev=False).page_record({"me": M(hub, who), "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1))
    return str(got).split('id="main"', 1)[1]


def filled(html):
    """The labels of the page's filled buttons."""
    return [re.sub(r"<[^>]+>|…", "", x).strip() for x in re.findall(r'class="(?:btn )?primary"[^>]*>(.*?)</(?:a|button)>', html, re.S)]


def test_a_record_moved_by_hand_has_its_main_move_filled_and_no_other(hub):
    me = in_force(hub, kite(BY_HAND))
    ref = f"Kite/{hub.create_record(me, 'Kite', {'title': 'Red'})['id']}"
    assert filled(page(hub, ref)) == ["Build it"]                                  # one way forward: Edit is not filled beside it
    hub.update_record(me, ref, {"status": "built"})
    html = page(hub, ref)
    assert filled(html) == [] and all(f">{x}<" in html for x in ("Fly it", "Show it", "It tore"))   # two, and none marked
    in_force(hub, kite([{**t, "main": True} if t["label"] == "Show it" else t for t in BY_HAND]))
    assert filled(page(hub, ref)) == ["Show it"]
    hub.update_record(me, ref, {"status": "flown"})
    assert filled(page(hub, ref)) == []                                            # nothing leads on


def test_what_sets_a_record_aside_is_never_the_main_way_whatever_tone_it_is_given(hub):
    app = App(hub, dev=False)
    rt = schema.parse(json.dumps(kite(BY_HAND)))
    tones = {"aside": "done", "sold-back": "done", "flown": "done"}             # (a workflow draws them as finished)
    for to, label in (("aside", "Put it aside"), ("withdrawn", "Take it out"), ("sold-back", "Withdraw it")):
        s = shape(("planned", "built", {"label": "Build it"}), ("built", "flown", {"label": "Fly it"}), ("built", to, {"label": label}), tones=tones)
        assert app.main_way(rt, s, "built")["id"] == "built-flown", to


def test_a_types_own_moves_have_a_main_one_beside_a_workflow_that_goes_another_way(hub):
    app = App(hub, dev=False)
    visit = hub.record_type("Visit")                                           # its workflow goes from planned to in progress
    own = [t for t in visit.lifecycle["transition"] if "planned" in t["from"] and not t.get("edge")]
    assert app.main_move(visit, "planned", "planned", own)["label"] == "Check in"
    way = app.main_way(visit, app._stage_shape(visit)[0], "planned", ["started"])
    assert way["to"] == "in-progress"
    assert app.main_move(visit, "planned", "planned", own, offered=[way["id"]]) is None   # its open step has the way on: one is enough


@pytest.mark.parametrize("marks,want", [({}, []), ({"show": {"main": True}}, ["Show it"])], ids=["no mark", "marked"])
def test_a_step_with_several_ways_on_has_the_marked_one_filled(hub, marks, want):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    walked = kite([], lifecycle={"abandoned": {"planned": "planned", "built": "built"}})
    in_force(hub, walked)
    hub.approve_workflow(amara, "kite-flow", hub.propose_workflow(rana, json.dumps(flow(**marks)), "kites")["version"])
    set_access(hub, "kite-flow", exits={x: ["workshop-technician"] for x in ("done", "fly", "show", "again")})
    in_force(hub, {**walked, "workflow": {"id": "kite-flow", "when": "record.status in ['planned', 'built']"}})
    ref = f"Kite/{hub.create_record(amara, 'Kite', {'title': 'Red'})['id']}"
    assert filled(page(hub, ref)) == ["It is built"]                               # one way on
    assert filled(page(hub, ref, "noor")) == []                                    # who may do nothing here
    run = hub.db.runs.find_one({"workflow_id": "kite-flow", "record": ref, "status": "running"})
    hub.engine.complete(amara, item_for(hub, run, "build"), {})
    html = page(hub, ref)
    assert all(f">{x}" in html for x in ("Fly it", "Show it", "Plan it again")) and filled(html) == want
