"""A drawing: the code a picture is drawn with, as a record a policy owner approves (``nova/drawings.py``, issue #511). Which code runs for
whom is what matters here, so most of these ask ``drawings.runs`` what each person is given. The pictures are posters of a workshop's own
(invented); the core's own type for a picture comes with its page."""
import json
import types
from contextlib import nullcontext

import pytest

from conftest import M, notices_told
from nova import acting, drawings, schema
from nova.drawings import APPROVED, DRAWING_TYPE
from nova.hub import Denied, Invalid
from test_owner_alone_pages import has_button, sign_in
from test_web import server  # noqa: F401 - a fixture

POSTER = """id = "Poster"
label = "Poster"
plural = "Posters"
key = "PST"
scheme = "workshop-visits"
title = "{name}"
[members]
field = "people"
restricted = "private"
[[field]]
name = "name"
required = true
[[field]]
name = "drawing"
label = "Drawing"
type = "reference"
target = ["Drawing"]
[[field]]
name = "notes"
type = "markdown"
[[field]]
name = "people"
type = "member"
list = true
[[field]]
name = "private"
type = "boolean"
"""
BARS = "function draw({rows}) { return {tag: 'svg', children: rows.map((r) => ({tag: 'rect', attrs: {width: r.size}}))}; }"
DOTS = BARS.replace("rect", "circle")


class Wall:
    def __init__(self, hub):
        self.hub = hub
        hub.approve(M(hub, "amara"), "type", "Poster", hub.propose("type", M(hub, "rana"), POSTER)["version"])

    def drawing(self, code: str = BARS, by: str = "liam", **data) -> str:
        return f"{DRAWING_TYPE}/{self.hub.create_record(M(self.hub, by), DRAWING_TYPE, {'name': 'Bars', 'code': code, **data})['id']}"

    def move(self, ref: str, to: str, by: str = "liam", **kw) -> None:
        self.hub.move_record(M(self.hub, by), ref, to, **kw)

    def approve(self, ref: str, by: str = "amara") -> None:
        self.move(ref, "in-force", by, signature={"meaning": APPROVED, "seen": self.hub.record_digest(M(self.hub, by), ref)})

    def approved(self, **kw) -> str:
        ref = self.drawing(**kw)
        self.move(ref, "review")
        self.approve(ref)
        return ref

    def runs(self, ref: str, who: str) -> tuple | None:
        got = drawings.runs(self.hub, M(self.hub, who), ref)
        return got and (got.code, got.approved)

    def poster(self, ref: str, name: str, by: str = "liam", **data) -> str:
        return f"Poster/{self.hub.create_record(M(self.hub, by), 'Poster', {'name': name, 'drawing': {'reference': ref}, **data})['id']}"


@pytest.fixture
def wall(hub):
    return Wall(hub)


# ------------------------------------------------------------------------------------------------ the type
def test_the_type_is_made_once_where_something_is_drawn_with_a_drawing_and_nowhere_else(hub):
    walls = {"Wall": schema.parse(json.dumps({"id": "Wall", "scheme": "x", "field": [{"name": "name"}]}))}
    assert drawings.keep(types.SimpleNamespace(pack=hub.pack, db=nullcontext(), record_types=lambda: walls)) is False   # nothing is: nothing is written
    rt = hub.record_type(DRAWING_TYPE)   # a space's pictures are, in every organization
    assert rt.states() == ["draft", "review", "in-force", "retired"] and rt.lifecycle["in_use"] == "in-force"
    table, col = hub.KINDS["type"]
    assert hub.db[table].count({col: DRAWING_TYPE}) == 1
    Wall(hub)   # one more
    hub.keep_own_types()
    assert hub.db[table].count({col: DRAWING_TYPE}) == 1


def test_everyone_may_write_a_drawing_and_no_agent_may(wall):
    hub = wall.hub
    assert all(hub.may_create(m, DRAWING_TYPE) == (m["kind"] == "person") for m in hub.members() if m["status"] == "active")


# ------------------------------------------------------------------------------------------------ which code runs
def test_code_nobody_approved_runs_for_its_writer_alone(wall):
    ref = wall.drawing()
    assert wall.runs(ref, "liam") == (BARS, False)
    assert wall.runs(ref, "sam") is None and wall.runs(ref, "amara") is None   # a policy owner too: the table
    wall.move(ref, "review")
    assert wall.runs(ref, "liam") == (BARS, False) and wall.runs(ref, "amara") is None


def test_a_draft_another_person_changed_is_that_persons_to_run(wall):
    ref = wall.drawing()
    wall.hub.update_record(M(wall.hub, "sam"), ref, {"code": DOTS})
    assert wall.runs(ref, "sam") == (DOTS, False) and wall.runs(ref, "liam") is None
    wall.hub.update_record(M(wall.hub, "liam"), ref, {"about": "A bar for each row"})   # not the code: it is still Sam's
    assert wall.runs(ref, "sam") == (DOTS, False) and wall.runs(ref, "liam") is None


def test_an_approved_version_runs_for_everyone_who_may_read_it(wall):
    ref = wall.approved()
    assert {who: wall.runs(ref, who) for who in ("liam", "sam", "amara")} == dict.fromkeys(("liam", "sam", "amara"), (BARS, True))


def test_a_change_is_a_new_version_and_the_approved_one_runs_until_that_is_approved(wall):
    ref = wall.approved()
    wall.move(ref, "draft")
    wall.hub.update_record(M(wall.hub, "liam"), ref, {"code": DOTS})
    assert wall.runs(ref, "sam") == (BARS, True) and wall.runs(ref, "liam") == (BARS, True)
    assert drawings.draft(wall.hub, M(wall.hub, "liam"), ref).code == DOTS and drawings.draft(wall.hub, M(wall.hub, "sam"), ref) is None
    wall.move(ref, "review")
    assert wall.runs(ref, "sam") == (BARS, True)
    wall.approve(ref)
    assert wall.runs(ref, "sam") == (DOTS, True)


def test_the_code_in_force_cannot_be_changed_where_it_stands(wall):
    ref = wall.approved()
    with pytest.raises((Denied, Invalid)):
        wall.hub.update_record(M(wall.hub, "liam"), ref, {"code": DOTS})
    assert wall.runs(ref, "sam") == (BARS, True)


def test_a_retired_drawing_runs_for_nobody_and_bringing_it_back_asks_again(wall):
    ref = wall.approved()
    wall.move(ref, "retired", comment="Not wanted")   # asked
    assert wall.runs(ref, "sam") == (BARS, True)
    wall.move(ref, "retired", "amara", comment="Not wanted")   # and a second policy owner agrees
    assert wall.runs(ref, "sam") is None and wall.runs(ref, "liam") is None
    wall.move(ref, "draft")
    assert wall.runs(ref, "sam") is None and wall.runs(ref, "liam") == (BARS, False)


def test_a_version_the_signature_does_not_cover_does_not_run(wall):
    """What runs is read from the signature on the track: a version put into force some other way, or altered since, does not."""
    ref = wall.approved()
    rid = ref.split("/")[1]
    wall.hub.db.record_versions.update({"type": DRAWING_TYPE, "id": rid, "data.status": "in-force"}, {"$set": {"data.code": DOTS}})
    assert wall.runs(ref, "sam") is None


def test_a_signature_that_was_no_policy_owners_puts_nothing_into_force(wall):
    """The type's text may be changed by two policy owners; what counts as an approval is not in it."""
    src = drawings.type_source().replace('"power": "policy_owner", ', "").replace('"power": "policy_owner",', "")
    assert "policy_owner" not in src
    hub = wall.hub
    hub.approve(M(hub, "amara"), "type", DRAWING_TYPE, hub.propose("type", M(hub, "rana"), src)["version"])
    ref = wall.drawing()
    wall.move(ref, "review")
    wall.approve(ref, "sam")
    assert hub.records.read(*ref.split("/"))["status"] == "in-force" and wall.runs(ref, "sam") is None


def test_a_deleted_or_unknown_drawing_and_another_kind_of_record_run_nothing(wall):
    ref = wall.drawing()
    assert wall.runs(ref, "liam") and wall.runs(wall.poster(ref, "Plain"), "liam") is None
    wall.hub.records.set_deleted(*ref.split("/"), {"at": "2026-03-02T09:00:00Z", "by": "amara", "why": "Made twice"})
    assert wall.runs(ref, "liam") is None and wall.runs("Drawing/none", "liam") is None


def test_code_a_model_wrote_says_so_until_a_person_writes_it_anew(wall):
    hub, liam = wall.hub, M(wall.hub, "liam")
    with acting.acting_for(hub, liam, "a-chat") as held:
        ref = f"{DRAWING_TYPE}/{hub.create_record(held, DRAWING_TYPE, {'name': 'Bars', 'code': BARS})['id']}"
    assert drawings.draft(hub, liam, ref).by_model
    hub.update_record(liam, ref, {"about": "A bar for each row"})   # not the code
    wall.move(ref, "review")
    wall.approve(ref)
    assert drawings.runs(hub, M(hub, "sam"), ref).by_model
    wall.move(ref, "draft")
    hub.update_record(liam, ref, {"code": DOTS})
    assert not drawings.draft(hub, liam, ref).by_model and drawings.in_force(hub, liam, ref).by_model   # what is in force is still the model's


# ------------------------------------------------------------------------------------------------ who approves
def test_only_a_policy_owner_who_did_not_write_it_approves(wall):
    ref = wall.drawing(by="amara")
    wall.move(ref, "review", "amara")
    for who, why in (("sam", "it is signed by a policy owner"), ("amara", "whoever wrote or changed it does not also approve it")):
        with pytest.raises(Denied, match=why):
            wall.approve(ref, who)
    assert wall.runs(ref, "sam") is None
    wall.approve(ref, "rana")
    assert wall.runs(ref, "sam") == (BARS, True)


def test_whoever_changed_a_draft_does_not_approve_it(wall):
    ref = wall.drawing()
    wall.hub.update_record(M(wall.hub, "amara"), ref, {"code": DOTS})
    wall.move(ref, "review")
    with pytest.raises(Denied, match="whoever wrote or changed it"):
        wall.approve(ref, "amara")


def test_who_could_act_as_its_writer_does_not_approve_it_either(wall):
    """As for a definition: whoever issued the writer a credential has a way in as them."""
    ref = wall.drawing()
    wall.move(ref, "review")
    wall.hub.db.tokens.insert({"_id": "t1", "token_hash": "t1", "member": "liam", "label": "a laptop", "created_at": "2026-03-02T00:00:00", "revoked": 0,
                               "issued_by": "amara", "scope": "api"})
    with pytest.raises(Denied, match="you issued a credential"):
        wall.approve(ref, "amara")
    wall.approve(ref, "rana")   # a policy owner who issued none
    assert wall.runs(ref, "sam") == (BARS, True)


def test_the_signature_is_given_by_the_move_alone_over_what_was_read(wall):
    ref = wall.drawing()
    wall.move(ref, "review")
    hub, amara = wall.hub, M(wall.hub, "amara")
    with pytest.raises(Invalid, match="by the move that names it"):
        hub.sign_record(amara, ref, APPROVED)
    with pytest.raises(Invalid, match="changed since you read it"):
        wall.move(ref, "in-force", "amara", signature={"meaning": APPROVED, "seen": "0" * 64})
    with pytest.raises(Invalid):
        wall.move(ref, "in-force", "amara")   # not signed
    assert wall.runs(ref, "sam") is None


def test_the_owner_may_approve_their_own_alone_with_a_reason_and_it_says_so(wall):
    hub = wall.hub
    ref = wall.drawing(by="rana")
    wall.move(ref, "review", "rana")
    with pytest.raises(Denied, match="whoever wrote or changed it"):
        hub.approve_record(M(hub, "rana"), ref, "in-force")
    ref2 = wall.drawing(by="amara")
    wall.move(ref2, "review", "amara")
    with pytest.raises(Denied, match="only the organization's owner"):
        hub.approve_record(M(hub, "amara"), ref2, "in-force", alone="the only director")   # a policy owner who is not the owner
    hub.approve_record(M(hub, "rana"), ref, "in-force", alone="the only director")
    assert wall.runs(ref, "sam") == (BARS, True)
    (sig,) = hub.signatures(M(hub, "sam"), ref)
    assert sig["meaning"] == f"{APPROVED}, approved alone, as the organization's owner" and sig["valid"] and sig["current"]
    assert [(r["subject"], r["reason"]) for r in hub.approved_alone()] == [(ref, "the only director")]


# ------------------------------------------------------------------------------------------------ told, and waiting
def _notices(hub, who):
    return [i for i in notices_told(hub, {"assignee": who, "kind": "notice"}) if "to approve" in i["title"]]


def test_policy_owners_are_told_and_it_waits_among_the_approvals_until_it_is_decided(wall):
    hub = wall.hub
    ref = wall.drawing(by="amara")
    assert not _notices(hub, "rana") and hub.waiting_approvals(M(hub, "rana")) == []
    wall.move(ref, "review", "amara")
    (told,) = _notices(hub, "rana")
    assert told["title"] == "Drawing to approve: Bars" and told["status"] == "open" and not _notices(hub, "amara")
    assert [(w["what"], w["by"], w["href"]) for w in hub.waiting_approvals(M(hub, "rana"))] == [("The drawing Bars", "amara", f"/records/{ref}/move?to=in-force")]
    assert hub.waiting_approvals(M(hub, "amara")) == []   # its writer has nothing to approve
    wall.move(ref, "draft", "rana", comment="Label the axis")
    assert [n["status"] for n in _notices(hub, "rana")] == ["done"] and hub.waiting_approvals(M(hub, "rana")) == []


NOTICE = """id = "Placard"
label = "Placard"
plural = "Placards"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "stage"
[lifecycle]
field = "stage"
states = ["written", "asked", "up"]
initial = "written"
terminal = ["up"]
[[lifecycle.transition]]
from = ["written"]
to = "asked"
[[lifecycle.transition]]
from = ["asked"]
to = "up"
sign = "Approved to go up"
[[signature]]
meaning = "Approved to go up"
power = "policy_owner"
states = ["asked"]
"""


def test_one_deleted_while_it_waits_is_waited_for_by_nobody_and_waits_again_once_restored(wall):
    """A drawing in review is kept from deletion. A type of the organization's own need not be: its notice goes with it."""
    hub, amara = wall.hub, M(wall.hub, "amara")
    hub.approve(amara, "type", "Placard", hub.propose("type", M(hub, "rana"), NOTICE)["version"])
    asked, written = (f"Placard/{hub.create_record(amara, 'Placard', {'name': n})['id']}" for n in ("Mind the step", "Wet paint"))
    wall.move(asked, "asked", "amara")
    assert [n["status"] for n in _notices(hub, "rana")] == ["open"] and len(hub.waiting_approvals(M(hub, "rana"))) == 1
    hub.delete_record(amara, asked, "written twice")
    assert [n["status"] for n in _notices(hub, "rana")] == ["done"] and hub.waiting_approvals(M(hub, "rana")) == []
    hub.restore_record(amara, asked, "it was the right one")
    first, again = sorted(_notices(hub, "rana"), key=lambda n: n["status"])
    assert (first["status"], again["status"]) == ("done", "open")
    assert "restored a placard that waits for approval" in again["output"]["summary"] and len(hub.waiting_approvals(M(hub, "rana"))) == 1
    hub.delete_record(amara, written, "not needed")   # it waited for nobody: nobody is told of it
    hub.restore_record(amara, written)
    assert len(_notices(hub, "rana")) == 2


def test_what_only_the_owner_may_approve_is_listed_for_them_alone(wall):
    hub = wall.hub
    ref = wall.drawing(by="rana")
    wall.move(ref, "review", "rana")
    assert hub.waiting_approvals(M(hub, "rana")) == []
    assert [w["href"] for w in hub.waiting_approvals(M(hub, "rana"), alone=True)] == [f"/records/{ref}/move?to=in-force"]
    assert [w["href"] for w in hub.waiting_approvals(M(hub, "amara"))] == [f"/records/{ref}/move?to=in-force"]


# ------------------------------------------------------------------------------------------------ what it needs, and what it reaches
def test_a_picture_whose_data_lacks_a_column_is_told_which():
    def col(name, kind):
        return types.SimpleNamespace(name=name, kind=kind)
    needs = [{"column": "size", "kind": "number", "about": "the length of a bar"}, {"column": "when", "kind": "date"}, {"column": "load.who"}]
    good = {"work": [col("size", "number"), col("when", "time")], "load": [col("who", "text")]}
    assert drawings.lacking(needs, good) == []
    assert drawings.lacking(needs, {"work": [col("size", "text")], "load": []}) == [
        "the drawing needs 'size' to be a number, and it is a text", "the drawing needs a column called 'when'",
        "the drawing needs a column called 'load.who'"]
    assert drawings.lacking(needs[:1], {"work": []}) == ["the drawing needs a column called 'size' (the length of a bar)"]


def test_the_approver_is_told_which_pictures_it_reaches_and_those_closed_to_them_are_counted_not_named(wall):
    ref, other = wall.drawing(), wall.drawing()
    wall.poster(ref, "Weekly load")
    wall.poster(ref, "Quiet plan", people=["liam"], private=True)
    wall.poster(other, "Elsewhere", notes=f"See [[{ref}]]")   # names it in its text, and is not drawn with it
    seen, hidden = drawings.pictures(wall.hub, M(wall.hub, "amara"), ref)
    assert ([p["name"] for p in seen], hidden) == (["Weekly load"], 1)
    assert drawings.reach_in_words(seen, hidden) == "It draws 1 picture, and 1 picture you may not open."
    assert len(drawings.pictures(wall.hub, M(wall.hub, "liam"), ref)[0]) == 2
    assert drawings.reach_in_words([], 0) == "No picture is drawn with it yet."


# ------------------------------------------------------------------------------------------------ the page
def test_the_approver_reads_the_code_its_changes_and_its_reach_and_signs(wall, server):  # noqa: F811
    ref = wall.approved(needs=[{"column": "size", "kind": "number", "about": "the length of a bar"}])
    wall.poster(ref, "Weekly load")
    wall.poster(ref, "Quiet plan", people=["liam"], private=True)
    wall.move(ref, "draft")
    wall.hub.update_record(M(wall.hub, "liam"), ref, {"code": DOTS + "\n// <b>round</b>"})
    wall.move(ref, "review")
    page, words = sign_in(wall.hub, server, "amara")
    html = page("GET", f"/records/{ref}/move?to=in-force")[1]
    assert "&lt;b&gt;round&lt;/b&gt;" in html and "<b>round</b>" not in html
    assert "It draws 1 picture, and 1 picture you may not open." in html and "Weekly load" in html and "Quiet plan" not in html
    assert "What it changes" in html and "the length of a bar" in html and APPROVED in html
    form = {"to": "in-force", "_screen": "1", "_sign_ok": "1", "_seen": wall.hub.record_digest(M(wall.hub, "amara"), ref), "passphrase": words}
    assert page("POST", f"/records/{ref}/move", {**form, "passphrase": "wrong"})[0] in (403, 422) and wall.runs(ref, "sam") == (BARS, True)
    assert page("POST", f"/records/{ref}/move", form)[0] == 303
    assert wall.runs(ref, "sam")[1] and "round" in wall.runs(ref, "sam")[0]


def test_its_writer_is_told_why_not_and_only_the_owner_is_offered_to_approve_alone(wall, server):  # noqa: F811
    ref = wall.drawing(by="rana")
    wall.move(ref, "review", "rana")
    page, words = sign_in(wall.hub, server, "rana")
    html = page("GET", f"/records/{ref}/move?to=in-force")[1]
    assert "A second person normally approves this. You may do it alone" in html and has_button(html) and "function draw" in html
    strip = page("GET", f"/records/{ref}")[1].partition('id="strip"')[2].partition("</section>")[0]
    assert f'href="/records/{ref}/move?to=in-force" data-modal>Approve alone…</a>' in strip and "Nothing is waiting for you" not in strip
    form = {"to": "in-force", "_screen": "1", "_sign_ok": "1", "_seen": wall.hub.record_digest(M(wall.hub, "rana"), ref), "passphrase": words}
    assert page("POST", f"/records/{ref}/move", form)[0] == 403 and wall.runs(ref, "sam") is None   # no reason: refused, as it says
    assert page("POST", f"/records/{ref}/move", {**form, "alone": "the only director"})[0] == 303
    assert wall.runs(ref, "sam") == (BARS, True)
    mine = wall.drawing(by="amara")
    wall.move(mine, "review", "amara")
    other, _ = sign_in(wall.hub, server, "amara")
    assert not has_button(other("GET", f"/records/{mine}/move?to=in-force")[1])
    assert "alone…" not in other("GET", f"/records/{mine}")[1]


# ------------------------------------------------------------------------------------------------ a signature that is a power's
@pytest.mark.parametrize("sig, why", [
    ({"power": "member_admin"}, "power is policy_owner, not 'member_admin'"),
    ({"power": "policy_owner", "roles": ["workshop-director"]}, "power says who signs it"),
    ({"power": "policy_owner", "moves_to": "b"}, "power says who signs it"),
    ({"power": "policy_owner", "readers": True}, "power says who signs it")])
def test_a_signature_says_a_power_or_groups_never_both(sig, why):
    from nova import remarks
    doc = {"id": "Thing", "scheme": "x", "field": [{"name": "status"}], "lifecycle": {"states": ["a", "b"], "initial": "a", "transition": [
        {"from": "a", "to": "b", "sign": "Yes"}]}, "signature": [{"meaning": "Yes", **sig}]}
    with pytest.raises(schema.DefinitionError) as exc:
        schema.parse(remarks.dumps(doc))
    assert why in str(exc.value)
