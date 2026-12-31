"""A space that is there is given another permission specification (#682, ``nova/space_choice.py``): one policy owner proposes it, a second one
approves it, and Nova writes it on the space. Rana and Amara are policy owners; Sam and Jo are not (all invented)."""
import pytest

from conftest import M, private
from nova import acting, approved, chat_asks, specifications
from nova import permission_lines as lines
from nova.hub import Denied, HubError, Invalid
from nova.space_choice import KIND, ORGANIZATION
from nova.web.server import App
from specs import retire, space_specification
from test_by_space import DESK, all_of, link, no_space, quote, ref, space, specification, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _at, _get
from test_doable import ok
from test_permission_pages import draft, may_now, post, section

SHED = f"{lines.TYPE}/shed"


def of(h, permissions: str) -> str:
    """The space specification that a space with the permission specification ``permissions`` names."""
    return space_specification(h, permission_specification=permissions)


def follows(h, ref: str) -> str:
    return specifications.followed(h, lines.TYPE, h.records.read(*ref.split("/")))


def approve(h, at: str, who: str = "amara", **how):
    return h.approve_policy(M(h, who), KIND, at, h.policy_pending(KIND, at)["version"], **how)


def test_two_policy_owners_change_what_holds_in_a_space_and_everything_kept_in_it_at_once(two):  # noqa: F811
    h, yard, shed = two
    here, there = quote(h, "sam", yard, "In the yard"), quote(h, "jo", shed, "In the shed")
    was, others = may_now(h, [here, yard]), may_now(h, [there, shed])
    signed = h.records.read(*yard.split("/"))["meta"]["versionId"]
    h.propose_space_permissions(M(h, "rana"), yard, of(h, SHED), "The desk takes it over")
    assert may_now(h, [here, yard]) == was and follows(h, yard) == lines.STANDARD   # it waits
    with pytest.raises(Denied):
        approve(h, yard, "rana")   # who proposed it does not approve it
    approve(h, yard)
    now = may_now(h, [here, yard])
    assert follows(h, yard) == SHED and now != was and may_now(h, [there, shed]) == others
    said = lines.compare(h, specifications.says(h, lines.STANDARD)["lines"], specifications.says(h, SHED)["lines"])
    gains = {(m, a, rt.id) for a, more, _, rts in said for m in more for rt in rts if rt.id in ("Quote", "Space")}
    loses = {(m, a, rt.id) for a, _, less, rts in said for m in less for rt in rts if rt.id in ("Quote", "Space")}
    assert (now - was, was - now) == (gains, loses) and gains and loses
    assert h.may(M(h, "jo"), "view", here) and not h.may(M(h, "sam"), "view", here)
    history = h.records.read(*yard.split("/"))
    assert history["meta"]["versionId"] != signed and history["name"] == "The yard"   # a version of the space, written by Nova, and nothing else of it changed
    h.propose_space_permissions(M(h, "amara"), yard, of(h, lines.STANDARD))
    approve(h, yard, "rana")
    assert may_now(h, [here, yard]) == was   # and back


def test_who_may_ask_for_it(two):  # noqa: F811
    h, yard, shed = two
    for who in ("sam", "jo", "intake-agent"):
        with pytest.raises(Denied):
            h.propose_space_permissions(M(h, who), yard, SHED)
    with acting.acting_for(h, M(h, "rana"), "a chat"), pytest.raises(Denied):
        h.propose_space_permissions(M(h, "rana"), yard, of(h, SHED))
    private(h, shed, ["amara"])
    for at in (shed, "Space/not-there"):   # refused as opening it is
        said = []
        for asks in (lambda: h.propose_space_permissions(M(h, "rana"), at, lines.STANDARD), lambda: h.read_record(M(h, "rana"), at)):   # noqa: B023
            with pytest.raises(HubError) as no:
                asks()
            said.append((type(no.value), str(no.value)))
        assert said[0] == said[1] and "The shed" not in said[0][1]
    assert not h.policy_waiting(KIND)


@pytest.mark.parametrize("to, why", [(f"{specifications.SPACE}/standard", "nothing to propose"), (f"{specifications.SPACE}/not-there", "in force"), (SHED, "in force"), ("Space/x", "in force"), ("", "in force")])
def test_what_is_refused(two, to, why):  # noqa: F811
    h, yard, _ = two
    with pytest.raises(Invalid, match=why):
        h.propose_space_permissions(M(h, "rana"), yard, to)
    assert not h.policy_waiting(KIND)


def test_one_that_lets_nobody_open_the_space_is_refused_and_so_is_a_draft(two):  # noqa: F811
    h, yard, _ = two
    closed = specification(h, "Closed", **{t: None for t in h.space_types()})
    for to, why in ((of(h, closed), "nobody could open the space"), (draft(h), "in force")):
        with pytest.raises(Invalid, match=why):
            h.propose_space_permissions(M(h, "rana"), yard, to)


def test_what_changed_meanwhile_is_proposed_again(two):  # noqa: F811
    h, yard, shed = two
    other = of(h, specification(h, "Other", Quote=all_of(["workshop-billing", *DESK])))
    h.propose_space_permissions(M(h, "rana"), yard, other)
    retire(h, other, "rana", comment="Not that one")
    with pytest.raises(Invalid, match="in force"):
        approve(h, yard)
    assert follows(h, yard) == lines.STANDARD and h.policy_pending(KIND, yard)
    h.propose_space_permissions(M(h, "rana"), yard, of(h, SHED))   # it takes the place of the one that waited
    assert len(h.policy_waiting(KIND)) == 1
    empty = space(h, "The attic", lines.STANDARD)
    h.propose_space_permissions(M(h, "rana"), empty, of(h, SHED))
    h.delete_record(M(h, "rana"), empty, "Closed for good")
    with pytest.raises(Invalid, match="no such space"):
        approve(h, empty)


def test_a_credential_that_would_reach_further_than_who_gave_it_ends(two):  # noqa: F811
    """As after any other change to who may do what (``Hub.reach_sweep``)."""
    h, yard, _ = two
    swept = []
    h.reach_sweep = lambda actor, why: swept.append(why)
    h.propose_space_permissions(M(h, "rana"), yard, of(h, SHED))
    approve(h, yard)
    assert "who may do what in a space was changed" in swept


def test_the_pages_say_who_gains_and_who_loses_and_name_the_space_to_who_may_open_it(two):  # noqa: F811
    h, yard, shed = two
    for_shed, standard = of(h, SHED), f"{specifications.SPACE}/standard"
    at = f"/settings/permissions/of/{yard}"
    assert f'href="{at}"' in _get(h, "rana", f"/records/{yard}") and f'href="{at}"' not in _get(h, "sam", f"/records/{yard}")
    form = _get(h, "rana", at)
    assert "The yard" in form and f'value="{for_shed}"' in form and f'value="{standard}"' not in form and "no longer may" in form
    assert post(h, "sam", at, to=for_shed)[0] == App(h, dev=False).handle("GET", at, _at(h, "sam"), b"")[0] == 403
    code, _, said = post(h, "rana", at, to=standard)
    assert code == 422 and "nothing to propose" in said
    code, to, _ = post(h, "rana", at, to=for_shed, note="The desk takes it over")
    assert (code, to) == (303, f"/records/{yard}")
    assert "The desk takes it over" in section(_get(h, "rana", f"/records/{yard}"), "specifications")
    assert "The desk takes it over" not in _get(h, "sam", f"/records/{yard}")
    page = _get(h, "amara", f"/records/{for_shed}")
    assert "The desk takes it over" in page and "Approve and sign" in page and f'href="/records/{yard}"' in page and "no longer may" in page
    assert any(x["href"] == f"/records/{for_shed}" and "The yard" not in x["what"] for x in h.waiting_approvals(M(h, "amara")))
    private(h, yard, ["rana"])
    page = _get(h, "amara", f"/records/{for_shed}")
    assert "It is a space you may not open." in page and "The yard" not in page and yard not in page.replace(f'name="key" value="{yard}"', "")
    code, _, _ = post(h, "amara", "/settings/policy/approve", kind=KIND, key=yard, version=str(h.policy_pending(KIND, yard)["version"]))
    assert code == 303 and follows(h, yard) == SHED


# ------------------------------------------------------------------------------------------------ records in no space
def test_the_organization_chooses_what_records_in_no_space_go_by_and_who_makes_a_space(two):  # noqa: F811
    h, yard, shed = two
    here, there = quote(h, "sam", yard, "In the yard"), quote(h, "jo", shed, "In the shed")
    free = ref(h.create_record(M(h, "sam"), "Chit", {"title": "On the tally", "owned_by": link(no_space(h))}))
    h.create_record(M(h, "sam"), "Chit", {"title": "In the yard", "owned_by": link(yard)})
    others = may_now(h, [here, yard]), may_now(h, [there, shed])
    apart = [t for t, rt in h.record_types().items() if t not in lines.held(h) and rt.data_class and t != h.view_type()]   # (a view goes by its space)
    elsewhere = lambda: {(m["id"], a, t) for m in h.members() for t in apart for a in ("view", "edit") if h.may(m, a, t)}   # noqa: E731
    was = elsewhere()
    assert h.may(M(h, "sam"), "view", free) and not h.may(M(h, "jo"), "view", free) and h.may_create(M(h, "rana"), "Space") and not h.may_create(M(h, "jo"), "Space")
    specification(h, "Open yard", Quote=all_of(DESK), Chit=all_of(DESK), Space={**all_of(["document-controller"]), "view": ["everyone"], "create": DESK, "edit": DESK})
    to = f"{lines.TYPE}/open-yard"
    h.propose_space_permissions(M(h, "rana"), ORGANIZATION, to, "The desk has them")
    assert h.may(M(h, "sam"), "view", free) and lines.usual(h) == lines.STANDARD   # it waits
    approve(h, ORGANIZATION)
    assert h.may(M(h, "jo"), "view", free) and h.may(M(h, "jo"), "edit", free) and not h.may(M(h, "sam"), "view", free)
    said = _get(h, "rana", "/records/Setup/setup").split('id="records-h"', 1)[1].split("</section>", 1)[0]
    assert f'records kept in no space is said by <a href="/records/{to}">Open yard</a>.' in said
    assert f'which no space can hold, it is always <a href="/records/{lines.STANDARD}">Standard</a>.' in said
    assert (may_now(h, [here, yard]), may_now(h, [there, shed])) == others   # each space goes on as it did
    seen = lambda who: {r["title"] for r in h.search_records(M(h, who), "Chit", limit=None)}   # noqa: E731
    assert seen("sam") == {"In the yard"} and seen("jo") == {"On the tally"} and h.count_records(M(h, "jo"), "Chit") == 1
    assert not [r for r in h.search_records(M(h, "sam"), None, text="tally") if r["resourceType"] == "Chit"]
    assert elsewhere() == was and was   # what no space holds: Standard's
    made = h.create_record(M(h, "jo"), "Space", {**h.space_defaults("Space"), "name": "The attic"})
    assert follows(h, f"Space/{made['id']}") == lines.STANDARD
    for who, what in (("sam", to), ("rana", lines.STANDARD)):   # it stays while records in no space go by it, and Standard always does
        with pytest.raises((Denied, Invalid)):
            h.move_record(M(h, who), what, approved.RETIRED, comment="Done with it")
    h.propose_space_permissions(M(h, "amara"), ORGANIZATION, lines.STANDARD)
    approve(h, ORGANIZATION, "rana")
    assert h.may(M(h, "sam"), "view", free) and not h.may(M(h, "jo"), "view", free)


def test_another_process_goes_by_the_choice_at_once(two):  # noqa: F811
    """What a process worked out of the lists is worked out anew once another one changed them (``Hub._definitions_followed``)."""
    h = two[0]
    seen = h._definitions_mark(h.db.write_counters())
    h.propose_space_permissions(M(h, "rana"), ORGANIZATION, SHED)
    approve(h, ORGANIZATION)
    assert h._definitions_mark(h.db.write_counters()) != seen


def test_one_that_would_let_nobody_open_a_new_space_is_not_chosen_for_them(two):  # noqa: F811
    h = two[0]
    closed = specification(h, "Closed", **{t: None for t in h.space_types()})
    with pytest.raises(Invalid, match="nobody could make a space"):
        h.propose_space_permissions(M(h, "rana"), ORGANIZATION, closed)
    with pytest.raises(Denied):
        h.propose_space_permissions(M(h, "sam"), ORGANIZATION, SHED)


def test_the_choice_for_records_in_no_space_on_the_pages(two):  # noqa: F811
    h = two[0]
    at = f"/settings/permissions/of/{ORGANIZATION}"
    assert at in _get(h, "rana", f"/records/{lines.STANDARD}") and at not in _get(h, "rana", f"/records/{SHED}")
    assert "Records in no space" in (form := _get(h, "rana", at)) and f'value="{SHED}"' in form
    assert post(h, "rana", at, to=SHED, note="The desk has them")[:2] == (303, f"/records/{SHED}")
    page = _get(h, "amara", f"/records/{SHED}")
    assert "The desk has them" in page and "Records in no space, and whoever makes a space, follow Shed from then on (now Standard)" in page
    approve(h, ORGANIZATION)
    assert "Records in no space follow it too." in _get(h, "rana", f"/records/{SHED}") and at in _get(h, "rana", f"/records/{SHED}")
    said = section(_get(h, "rana", f"/records/{lines.STANDARD}"), "who-may")
    assert "of a type that no space holds" in said and "A new space starts with it." in _get(h, "rana", f"/records/{lines.STANDARD}")


def test_a_chat_asks_for_it_and_a_yes_on_the_page_makes_the_proposal(two):  # noqa: F811
    import test_doable_everyday as chat
    h, yard, shed = two
    before, to = follows(h, yard), of(h, SHED)
    for who in ("sam", "jo"):   # nor is it offered to who may not do it at a page
        assert "space.permissions" not in chat.offered(h, who, yard) and chat.do(h, who, "space.permissions", yard, to=to)["isError"]
    out = ok(chat.do(h, "rana", "space.permissions", yard, to=to, why="The desk takes it over <em>hence</em>"))
    assert out["done"] is False and out["link"] == f"/records/{yard}"
    assert follows(h, yard) == before and not h.policy_pending(KIND, yard)
    page = _get(h, "rana", f"/records/{yard}")
    assert "asked in" in page and "The chat’s words, not Nova’s (a model wrote them):" in page
    raw = App(h, dev=True).handle("GET", f"/records/{yard}", {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    assert "<em>hence</em>" not in raw and "&lt;em&gt;hence&lt;/em&gt;" in raw and "no longer may" in page   # who gains and who loses
    with acting.at_a_page(M(h, "rana")):
        aid, = [r["_id"] for r in chat_asks.waiting(h, M(h, "rana"), f"/records/{yard}")]
        chat_asks.answer(h, M(h, "rana"), aid, True)
    assert h.policy_pending(KIND, yard)["author"] == "rana" and follows(h, yard) == before
    with pytest.raises(Denied):
        approve(h, yard, "rana")   # the yes is no approval
    approve(h, yard)
    assert follows(h, yard) == SHED


def test_a_chat_asks_nothing_of_a_specification_it_cannot_open(two, monkeypatch):  # noqa: F811
    import test_doable_everyday as chat
    h, yard, shed = two
    to, real = of(h, SHED), h.read_record
    def read(member, ref, *a, **k):
        if ref == to and acting.is_model(member):
            raise Denied("you may not open it")
        return real(member, ref, *a, **k)
    monkeypatch.setattr(h, "read_record", read)
    assert chat.do(h, "rana", "space.permissions", yard, to=to)["isError"] and not list(h.db.chat_asks.find({}))
