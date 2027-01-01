"""What a type says before its records go to another space, in the one question that is asked then (``nova/move_words.py``; #510, #511).
Two open spaces with a document each; everyone reads a Plan, and Rana, who may edit the spaces, reads no Sketch."""
import pytest

from conftest import M, private
from nova import drawings, move_words, pictures
from nova.hub import MoveAsks
from test_picture_tab import DOCS, tabs  # noqa: F401 - a fixture
from test_pictures import CODE
from yard_world import at

ABOUT = "Every document that is written here"
SEES = "Whoever may open the picture “What is written” in Spring fair sees its title"
HERE = "It draws what is kept in Spring fair from then on."


def asked(tabs, *refs, who="amara", space=""):   # noqa: F811
    return move_words.before_a_move(tabs.hub, M(tabs.hub, who), list(refs), space or tabs.fair)


def drawing(tabs, approve: bool) -> str:   # noqa: F811
    hub, ref = tabs.hub, tabs.make("Drawing", by="liam", name="Boxes", code=CODE)
    if approve:
        hub.move_record(M(hub, "liam"), ref, "review")
        hub.move_record(M(hub, "amara"), ref, "in-force", signature={"meaning": drawings.APPROVED, "seen": hub.record_digest(M(hub, "amara"), ref)})
    return ref


def drawn(tabs, who: str, ref: str) -> pictures.Look:   # noqa: F811
    me = M(tabs.hub, who)
    return pictures.look(tabs.hub, me, tabs.hub.record_type("Plan"), tabs.hub.read_record(me, ref))


@pytest.mark.parametrize("approve", [True, False])
def test_a_picture_says_what_is_seen_of_it_what_it_draws_and_for_whom_its_code_runs(tabs, approve):  # noqa: F811
    """And it is so once it has moved."""
    ref = tabs.picture(about=ABOUT, drawing=at(drawing(tabs, approve)))
    code = "The code is approved for the whole organization, so it runs there at once." if approve else \
        "The code is not approved: until a policy owner approves it, only its writer has the drawing, and others see the data alone."
    assert asked(tabs, ref) == [f"{SEES}, the words that say what it should show and the code that draws it.", HERE, code]
    tabs.hub.update_record(M(tabs.hub, "amara"), ref, {"owned_by": at(tabs.fair)}, agreed=True)
    seen = {who: drawn(tabs, who, ref) for who in ("liam", "sam")}   # Liam wrote the code
    assert [[r["record"] for r in x.answers[0].rows] for x in seen.values()] == [["Book the hall"]] * 2
    assert {who: x.code is not None for who, x in seen.items()} == {"liam": True, "sam": approve}


def test_only_what_is_so_of_the_picture_is_said(tabs):  # noqa: F811
    assert asked(tabs, tabs.picture()) == [f"{SEES}.", HERE]
    everywhere = tabs.make("Plan", title="What is written", owned_by=at(tabs.website), data=[{**DOCS, "place": "everywhere"}])
    assert asked(tabs, everywhere) == [f"{SEES}."]


def test_several_that_go_along_are_said_together(tabs):  # noqa: F811
    several = [tabs.picture(about=ABOUT, drawing=at(drawing(tabs, True))), tabs.picture(drawing=at(drawing(tabs, False))),
               tabs.make("Plan", title="All", owned_by=at(tabs.website), data=[{**DOCS, "place": "everywhere"}])]
    assert asked(tabs, tabs.make("DocumentFolder", title="Drafts", owned_by=at(tabs.website)), *several) == [
        "3 pictures go there. Whoever may open them in Spring fair sees their titles, the words that say what they should show and the code that draws them.",
        "Some of them draw what is kept in Spring fair from then on.",
        "Some of the code is approved for the whole organization, so it runs there at once.",
        "The other code is not approved: until a policy owner approves it, only its writer has the drawing, and others see the data alone."]


def test_nothing_is_said_of_what_whoever_moves_it_may_not_open(tabs):  # noqa: F811
    plan, sketch = tabs.picture(), tabs.picture(kind="Sketch")
    assert asked(tabs, sketch, who="rana") == [] and asked(tabs, plan, sketch, who="rana") == [f"{SEES}.", HERE]
    assert asked(tabs, plan, sketch)[0].startswith("2 pictures go there.")
    shut = private(tabs.hub, tabs.make("Space", **tabs.hub.space_defaults("Space"), name="Quiet plans"), ["amara"])
    assert asked(tabs, plan, who="rana", space=shut) == [] and asked(tabs, plan, space=shut) != []


def test_a_type_answers_for_its_own_records_and_one_that_has_nothing_to_say_does_not(tabs, monkeypatch):  # noqa: F811
    doc = next(f"Document/{d['id']}" for d in tabs.hub.search_records(M(tabs.hub, "amara"), "Document") if d["title"] == "Write the pages")
    assert asked(tabs, doc) == []
    monkeypatch.setitem(move_words.ANSWERS, "Document", lambda hub, member, recs, space: [f"{hub.title(r)} to {hub.title(space)} by {member['id']}." for r in recs])
    assert asked(tabs, tabs.picture(), doc) == [f"{SEES}.", HERE, "Write the pages to Spring fair by amara."]


def said_at_the_move(tabs, ref, space) -> list[str]:  # noqa: F811
    """The question as the move asks it, when the record is there already."""
    with pytest.raises(MoveAsks) as ask:
        tabs.hub.update_record(M(tabs.hub, "amara"), ref, {"owned_by": at(space)})
    return ask.value.ask["says"]


def test_each_other_space_that_lists_it_or_has_it_on_a_tab_is_said_to_who_may_open_that_space(tabs):  # noqa: F811
    hub, amara, ref = tabs.hub, M(tabs.hub, "amara"), tabs.picture()
    summer = tabs.make("Space", **hub.space_defaults("Space"), name="Summer")
    tabs.tab(ref)
    hub.add_to_space(amara, ref, tabs.fair)
    said = said_at_the_move(tabs, ref, summer)
    assert said[-2:] == ["“Spring fair” lists it too, and goes on showing it, to those alone who may open it in Summer.",
                       "It is on a tab of “Website”, which shows it only while “Website” lists it."]
    hub.update_record(amara, ref, {"owned_by": at(summer)}, agreed=True)   # and it is so
    assert tabs.own("amara", tabs.website) == []
    hub.add_to_space(amara, ref, tabs.website)
    assert tabs.own("amara", tabs.website) == ["written"]
    assert said_at_the_move(tabs, ref, tabs.fair)[-1] == "“Website” lists it too, and goes on showing it, to those alone who may open it in Spring fair."


def test_a_space_that_whoever_moves_it_may_not_open_is_not_named(tabs):  # noqa: F811
    """Neither as one that lists it nor as one that has it on a tab."""
    hub, amara, ref = tabs.hub, M(tabs.hub, "amara"), tabs.picture()
    shut = private(hub, tabs.make("Space", **hub.space_defaults("Space"), name="Quiet plans"), ["amara"])
    hub.add_to_space(amara, ref, shut)
    assert tabs.tab(ref, name="Between us", space=shut)[0] == 303
    assert "Quiet plans" not in " ".join(asked(tabs, ref, who="rana"))
    assert "“Quiet plans” lists it too" in " ".join(said_at_the_move(tabs, ref, tabs.fair))
    hub.take_out_of_space(amara, ref, shut)
    theirs = " ".join(asked(tabs, ref, who="rana"))
    assert "Quiet plans" not in theirs and "on a tab" not in theirs
    assert "“Quiet plans”, which shows it only while" in " ".join(said_at_the_move(tabs, ref, tabs.fair))
