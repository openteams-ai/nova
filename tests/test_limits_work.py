"""What is under way about a record that somebody may no longer open (#682, ``nova/limited_work.py``): their work goes back to its group, the
records they have go to somebody who may open them, and they are told nothing. In the yard of tests/test_limits.py: Sam writes documents, Rana
and Amara control them, and Jo, who is made a controller too, is the one who is kept out (all invented)."""
import json
from datetime import timedelta

import pytest

from conftest import M, item_for, set_access
from dmstree import MIME, doc, folder, in_force, link, open_run, pdf, ref, space
from nova import clock
from nova.hub import Denied, Invalid
from nova.limits import CHANGE, SEE
from test_limits import AUTHORS, groups, yard  # noqa: F401 - yard is a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")   # who limits a record does it on a page of Nova's
CONTROLLERS = "document-controller"
NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}
CHORE = {"id": "Chore", "label": "Chore", "plural": "Chores", "key": "CHR", "scheme": "documents", "title": "{name}", "owner": ["Space", "DocumentFolder"],
         "field": [{"name": "name", "required": True}, {"name": "helper", "label": "Helper", "type": "member"},
                   {"name": "status", "type": "choice", "choices": ["open", "done"]}],
         "lifecycle": {"field": "status", "initial": "open", "terminal": ["done"], "final": ["done"], "transition": [{"from": ["open"], "to": "done"}]}}


@pytest.fixture
def work(yard):  # noqa: F811
    """The yard, with Jo and Liam among its controllers: the bottom document and the top one are in review, and Jo has taken both approvals."""
    h, at = yard
    for who in ("jo", "liam"):
        groups(h, who, *h.member(who)["roles"], CONTROLLERS)
    for name in ("deep", "top"):
        at[f"{name} item"] = in_review(h, at[name])
        h.engine.claim(M(h, "jo"), at[f"{name} item"])
    return h, at


def in_review(h, r: str) -> str:
    """The approval that waits once Sam has sent the document."""
    h.update_record(M(h, "sam"), r, {"file": h.add_file(M(h, "sam"), "Document", pdf(), "Page.pdf", MIME["pdf"])})
    h.update_record(M(h, "sam"), r, {"status": "review", "change_summary": "Written"})
    return item_for(h, open_run(h, "dms-document", r), "approve")


def held_by(h, item: str) -> str | None:
    return h.engine.holder(h.engine.item(item))


def listed(h, who: str) -> set[str]:
    """What is in somebody's work now, by the words each has there."""
    return {i.get("title") or "" for i in h.engine.inbox(M(h, who), include_ineligible=True)}


def notices(h, who: str, about: str = "") -> list[str]:
    """The open notices somebody is shown that have these words."""
    return [i["title"] for i in h.engine.inbox(M(h, who)) if i["kind"] == "notice" and about in i["title"]]


def has(h, r: str) -> str:
    return h.assignee_of(h.records.read(*r.split("/", 1)))


def limit(h, r: str, *people: str, kind: str = SEE, by: str = "sam", **more) -> None:
    h.set_limit(M(h, by), r, kind, people=[by, *people], **more)


# ------------------------------------------------------------------------------------------------ the work goes back
def test_work_about_what_is_under_the_limit_goes_back_to_its_group_and_they_are_told_nothing(work):
    h, at = work
    before = notices(h, "jo")
    limit(h, at["level 2"], "amara")
    left = h.engine.item(at["deep item"])
    assert (left["status"], held_by(h, at["deep item"]), left["note"]) == ("open", None, "may not open it any more")
    assert held_by(h, at["top item"]) == "jo"   # it is under no limit
    back = "Back in the queue: “Approve the document for use” (Jo Tremblay"
    assert notices(h, "amara", back) and not notices(h, "liam", back) and notices(h, "jo") == before
    assert at["deep item"] not in {i["id"] for i in h.engine.inbox(M(h, "jo"), include_ineligible=True)}
    told = h.db.events.find_one({"action": "item.released", "subject": f"item:{at['deep item']}"})["data"]
    assert (told["from"], told["note"]) == ("jo", "may not open it any more")
    with pytest.raises(Denied, match="^this item is not yours to open$"):
        h.engine.claim(M(h, "jo"), at["deep item"])
    h.engine.claim(M(h, "amara"), at["deep item"])   # somebody of the group who may open it goes on
    h.engine.decide(M(h, "amara"), at["deep item"], "approve")


@pytest.mark.parametrize("how", ["taken off it", "another above it", "moved under one", "their group taken off", "they leave the group", "moved to a private space",
                                 "put in one by a workflow", "put in one by itself"])
def test_by_every_way_of_being_kept_out(work, how):
    h, at = work
    rana, sam = M(h, "rana"), M(h, "sam")
    assert held_by(h, at["deep item"]) == "jo"
    if how == "taken off it":
        limit(h, at["level 5"], "jo", "amara")
        assert held_by(h, at["deep item"]) == "jo"
        limit(h, at["level 5"], "amara")
    elif how == "another above it":
        limit(h, at["level 5"], "jo", "amara")
        limit(h, at["level 2"], "amara")
    elif how == "moved under one":
        shut = ref(folder(h, "sam", "A shut one", at["space"]))
        limit(h, shut, "amara")
        assert held_by(h, at["deep item"]) == "jo"
        h.place(sam, at["level 3"], shut)
    elif how == "their group taken off":
        limit(h, at["level 5"], "amara", groups=[CONTROLLERS])
        assert held_by(h, at["deep item"]) == "jo"
        limit(h, at["level 5"], "amara")
    elif how == "they leave the group":
        groups(h, "jo", *h.member("jo")["roles"], AUTHORS)
        limit(h, at["level 5"], "amara", groups=[AUTHORS])
        assert held_by(h, at["deep item"]) == "jo"
        groups(h, "jo", *(set(h.member("jo")["roles"]) - {AUTHORS}))
    else:
        board = ref(h.create_record(rana, "Space", {**h.space_defaults("Space"), "name": "The board", "private": True, "people": ["rana", "sam", "amara"]}))
        if how == "moved to a private space":
            h.place(sam, at["level 1"], board, agreed=True)
        else:
            h.update_record(NOVA, at["level 1" if "workflow" in how else "deep"], {"owned_by": link(board)})
    assert held_by(h, at["deep item"]) is None and held_by(h, at["top item"]) == "jo"


def test_moved_to_another_space_under_a_limit_they_are_told_nothing_of_it(work):
    h, at = work
    pier = ref(space(h, "The pier"))
    shut, before = ref(folder(h, "sam", "A shut one", pier)), notices(h, "jo")
    limit(h, shut, "amara")
    h.assign(M(h, "sam"), at["level 6"], "jo")
    h.engine.take_over(M(h, "amara"), at["deep item"], "Liam decides it", to="liam")
    handed = {"kind": "notice", "hands": True, "assignee": "liam", "status": {"$in": ["open", "claimed"]}}
    assert h.db.items.exists(handed) and len(notices(h, "jo")) > len(before)
    h.place(M(h, "sam"), at["level 1"], shut, agreed=True)
    assert held_by(h, at["deep item"]) is None and has(h, at["level 6"]) == "sam"
    assert not h.db.items.exists(handed) and notices(h, "jo") == before and not notices(h, "liam", "moved")
    assert notices(h, "amara", "Back in the queue")


def test_a_group_on_it_that_is_taken_away_keeps_out_whoever_was_in_it(work):
    h, at = work
    limit(h, at["top"], "amara", groups=[CONTROLLERS])
    h._drop_people(M(h, "rana"), CONTROLLERS, "the group is not used any more")
    assert held_by(h, at["top item"]) is None


def test_one_person_s_own_work_stays_theirs_and_is_raised_with_who_may_open_it(work):
    h, at = work
    in_force(h, CHORE)
    r = ref(h.create_record(M(h, "sam"), "Chore", {"name": "Rake the path", "owned_by": link(at["level 1"]), "helper": "jo"}))
    h.approve_workflow(M(h, "amara"), *_flow(h, "chore-asks", "Chore", {"assign_to": "{{record.helper}}"}))
    set_access(h, "chore-asks", start=[AUTHORS], exits={"finish": ["everyone"]})
    run = h.engine.start(M(h, "sam"), "chore-asks", record=r)
    item = item_for(h, run, "do")
    assert held_by(h, item) == "jo" and item in {i["id"] for i in h.engine.inbox(M(h, "jo"))}
    limit(h, at["level 1"], "amara")
    assert held_by(h, item) == "jo"   # nobody takes it in their place, and it is theirs again if the limit is lifted
    assert item not in {i["id"] for i in h.engine.inbox(M(h, "jo"), include_ineligible=True)}
    assert any("Waiting on Jo Tremblay, who cannot do it now" in x for who in ("sam", "amara") for x in notices(h, who))
    h.lift_limit(M(h, "sam"), at["level 1"], SEE)
    assert item in {i["id"] for i in h.engine.inbox(M(h, "jo"))}


def _flow(h, wid: str, record: str, work: dict) -> tuple[str, int]:
    """A workflow of one step, proposed: ``(id, version)``."""
    flow = {"id": wid, "title": "See to it", "record": record, "start": {"to": "to-do"},
            "state": [{"id": "to-do", "label": "To do", "work": [{"id": "do", "title": "See to it", "kind": "task",
                                                               "fields": [{"name": "note", "type": "text"}], **work}]},
                      {"id": "seen", "label": "Seen to", "terminal": True}],
            "edge": [{"id": "finish", "label": "Finish", "from": "to-do", "to": "seen"}]}
    return wid, h.propose_workflow(M(h, "rana"), json.dumps(flow))["version"]


# ------------------------------------------------------------------------------------------------ the records they have
def test_the_records_they_have_go_to_who_has_what_is_above_and_a_field_that_names_them_stays(work):
    h, at = work
    sam, amara = M(h, "sam"), M(h, "amara")
    in_force(h, CHORE)
    chores = [ref(h.create_record(sam, "Chore", {"name": f"Chore {n}", "owned_by": link(at["level 4"])})) for n in (1, 2)]
    finished = ref(h.create_record(sam, "Chore", {"name": "Chore 3", "owned_by": link(at["level 4"])}))
    for r in (*chores, finished, at["level 4"]):
        h.assign(sam, r, "jo")
    h.update_record(M(h, "jo"), finished, {"status": "done"})
    h.assign(sam, at["level 3"], "amara")
    versions = [h.records.read(*r.split("/", 1))["meta"]["versionId"] for r in chores]
    assert notices(h, "jo", "gave you CHR-1")
    limit(h, at["level 2"], "amara", by="sam")
    assert [has(h, r) for r in (at["level 4"], *chores, finished)] == ["amara"] * 4   # the folder first, and what is in it with it
    assert versions == [h.records.read(*r.split("/", 1))["meta"]["versionId"] for r in chores]
    assert not notices(h, "jo", "CHR-") and not [g for g in h.given.of(M(h, "jo")) if g["ref"] in chores]
    told, = notices(h, "amara", "Jo Tremblay's")
    assert told == "2 open records of Jo Tremblay's are yours now." and {g["ref"] for g in h.given.of(amara)} >= set(chores)
    at_ = h.db.events.find_one({"action": "record.assigned", "subject": chores[0], "data.from": "jo"})
    assert at_["data"]["to"] == "amara" and h.db.events.find_one({"seq": at_["cause"]})["action"] == "limit.set"


def test_a_field_names_only_who_may_open_the_record(work):
    h, at = work
    in_force(h, CHORE)
    sam = M(h, "sam")
    chore = ref(h.create_record(sam, "Chore", {"name": "Rake the path", "owned_by": link(at["level 1"]), "helper": "jo"}))
    limit(h, at["level 1"], "amara")
    assert h.records.read(*chore.split("/", 1))["helper"] == "jo"   # (what the record says is as it was: a limit writes no version)
    h.update_record(sam, chore, {"name": "Rake the long path"})
    with pytest.raises(Invalid) as no:
        h.update_record(sam, chore, {"helper": "liam"})
    assert no.value.problems == ["Helper: Liam Fraser may not open it, so cannot be picked"]
    with pytest.raises(Invalid) as no:
        h.create_record(sam, "Chore", {"name": "Weed it", "owned_by": link(at["level 1"]), "helper": "jo"})
    assert no.value.problems == ["Helper: Jo Tremblay may not open it, so cannot be picked"]
    h.update_record(sam, chore, {"helper": "amara"})
    with pytest.raises(Invalid, match="Jo Tremblay cannot open this record"):
        h.assign(sam, chore, "jo")


# ------------------------------------------------------------------------------------------------ nobody left, and what is said before
def test_where_nobody_of_the_group_may_open_it_the_panel_says_so_first_and_it_is_raised_once(work):
    h, at = work
    sam = M(h, "sam")
    said = h.newly_kept_out(sam, at["level 2"], SEE, people=["sam", "amara"])
    what = f"Approve the document for use ({h.key_of(at['deep'])})"
    assert (said["work"], said["nobody"]) == ([what], [])
    said = h.newly_kept_out(sam, at["level 2"], SEE, people=["sam"])
    assert (said["work"], said["nobody"]) == ([what], [what]) and "Jo Tremblay" in said["loses"]
    assert held_by(h, at["deep item"]) == "jo"   # it only asked
    limit(h, at["level 2"])
    raised, = notices(h, "sam", "Nobody may take")   # Sam has the document: no controller and no policy owner may open it
    assert "Rana" in raised and "Jo Tremblay (they may not open it)" in raised
    assert not notices(h, "rana", "Nobody may take") and not notices(h, "amara", "Nobody may take")
    limit(h, at["level 2"], "liam", why="Liam controls it")
    assert h.newly_kept_out(sam, at["level 2"], SEE, people=["sam", "liam"])["nobody"] == []
    assert len(notices(h, "sam", "Nobody may take")) == 1 and h.engine.could_take(M(h, "liam"), h.engine.item(at["deep item"]))


def test_what_is_said_before_is_only_of_what_whoever_limits_it_may_open_and_lifting_takes_nothing(work):
    h, at = work
    limit(h, at["deep"], "amara", "jo", by="rana")   # Sam can't open it any more, and limits what is above it
    said = h.newly_kept_out(M(h, "sam"), at["level 2"], SEE, people=["sam", "amara"])
    assert (said["work"], said["nobody"]) == ([], [])
    assert h.newly_kept_out(M(h, "rana"), at["deep"], SEE)["work"] == []


def test_the_records_somebody_has_are_said_before_too(work):
    h, at = work
    in_force(h, CHORE)
    chore = ref(h.create_record(M(h, "sam"), "Chore", {"name": "Rake the path", "owned_by": link(at["level 1"])}))
    h.assign(M(h, "sam"), chore, "jo")
    said = h.newly_kept_out(M(h, "sam"), at["level 1"], SEE, people=["sam", "amara"])
    assert said["records"] == [h.key_of(chore)] and h.newly_kept_out(M(h, "sam"), at["level 1"], SEE, people=["sam", "jo"])["records"] == []


# ------------------------------------------------------------------------------------------------ told later
def test_work_that_is_late_is_told_to_who_may_open_it(work):
    h, at = work
    limit(h, at["level 2"], "liam")
    late = clock.real() + timedelta(days=5)
    h.engine.tick(late)
    h.engine.tick(late + timedelta(days=2))
    told = {i["assignee"] or i["role"] for i in h.db.items.find({"kind": "notice", "escalates": at["deep item"]})}
    assert told == {"liam"}   # of the controllers and the policy owners only Liam may open it
    assert {"rana", "amara"} <= {i["assignee"] for i in h.db.items.find({"kind": "notice", "escalates": at["top item"]})}


def test_work_that_is_late_with_the_only_one_who_may_open_it_is_told_to_them_alone(work):
    h, at = work
    limit(h, at["level 2"], "amara")
    h.engine.claim(M(h, "amara"), at["deep item"])
    late = clock.real() + timedelta(days=5)
    h.engine.tick(late)
    h.engine.tick(late + timedelta(days=2))
    assert {i["assignee"] or i["role"] for i in h.db.items.find({"kind": "notice", "escalates": at["deep item"]})} == {"amara"}


def test_new_work_goes_to_who_may_open_it_and_nobody_else_is_offered_or_named_for_it(work):
    h, at = work
    limit(h, at["level 2"], "liam")
    r = ref(doc(h, "sam", "Zephyr, another", at["level 3"]))
    n, = [x for x in h.move_assignments(r, "review", M(h, "sam")) if x["people"]]
    assert {m["id"] for m in n["people"]} == {"liam"} and {u["name"] for u in n["unreached"]} >= {"Jo Tremblay"}
    with pytest.raises(Invalid) as no:
        h.engine.pick_problems([n], {n["key"]: "jo"})
    assert "Jo Tremblay may not open it, so cannot be given this work" in f"{no.value} {no.value.problems}"


def test_a_limit_is_asked_where_no_type_falls_under_a_scope_too(work, monkeypatch):
    h, at = work
    limit(h, at["level 2"], "amara")
    monkeypatch.setattr(h, "scoped_types", lambda: [])
    assert h.anyone_kept_out() and not h.engine.may_be_given(M(h, "jo"), at["deep"]) and h.engine.may_be_given(M(h, "jo"), at["top"])
    step = h.workflow("dms-document")[0].step("approve")
    n = h.engine.assignable("dms-document", "Document", step, run=open_run(h, "dms-document", at["deep"]))
    assert "Jo Tremblay" in {u["name"] for u in n["unreached"]} and "jo" not in {m["id"] for m in n["people"]}


# ------------------------------------------------------------------------------------------------ a limit on changing
def test_a_limit_on_changing_sends_back_only_the_work_that_changes_the_record(work):
    h, at = work
    sam, amara = M(h, "sam"), M(h, "amara")
    groups(h, "liam", *h.member("liam")["roles"], AUTHORS)
    r = ref(doc(h, "sam", "Zephyr, a draft", at["space"]))
    run = open_run(h, "dms-document", r)
    revise = item_for(h, run, "revise")
    h.engine.take_over(amara, revise, "Liam writes it", to="liam")
    under = ref(doc(h, "sam", "Zephyr, below", at["level 1"]))
    other = item_for(h, open_run(h, "dms-document", under), "revise")
    h.engine.take_over(amara, other, "Liam writes it", to="liam")
    limit(h, at["level 1"], kind=CHANGE)
    assert held_by(h, other) == "liam"   # it says nothing of what is under it
    assert h.newly_kept_out(sam, r, CHANGE, people=["sam"])["work"] == [h.engine.what(h.engine.item(revise))]
    limit(h, r, kind=CHANGE)
    assert held_by(h, revise) is None and h.engine.item(revise)["note"] == "may not change it any more"
    ok, why = h.engine.eligibility(M(h, "liam"), h.engine.item(revise))
    assert not ok and why == "you may not change what it is about: who may is limited to some people"
    assert h.engine.eligibility(sam, h.engine.item(revise))[0]
    limit(h, at["top"], kind=CHANGE)   # in review: Jo reads it and decides, which changes nothing by hand
    assert held_by(h, at["top item"]) == "jo" and h.edge_move_refusals(M(h, "jo"), h.record_type("Document"), at["top"], ["released"]) == {}
    h.engine.decide(M(h, "jo"), at["top item"], "approve")
    assert h.records.read(*at["top"].split("/", 1))["status"] == "released"
