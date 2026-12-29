"""Why can't someone open this? (#682, ``nova/why.py``, ``nova/web/why_pages.py``): a person who may limit a record, or a policy owner who may
open it, asks what somebody else may do with it, and reads the reason. What it answers is ``Hub.may``'s own; what is closed to whoever asks
is said to be there, and isn't named (all invented)."""
import json
import re
from pathlib import Path

import pytest

import access_records
from conftest import M
from dmstree import doc, folder, link, ref
from nova import acting
from nova.hub import Denied, NotFound
from nova.limits import CHANGE, SEE
from nova.permission_lines import ACTS, STANDARD
from nova.visibility import Viewer
from test_access_same import BEFORE, world
from test_by_space import DESK, all_of, joins, quote, space, specification, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places, words  # noqa: F401 - places is a fixture
from test_web import call, server, token  # noqa: F401 - server is a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")   # who limits a record does it on a page of Nova's


def asked(h, base, who: str, ref_: str, person: str = "", status: int = 200) -> str:
    """What the page says to ``who`` of what ``person`` may do with the record, as words."""
    got = call(base, "GET", f"/records/{ref_}/why" + (f"?person={person}" if person else ""), token(h, who))
    assert got[0] == status, got[1]
    return text(re.search(r"<main.*</main>", got[1], re.S)[0])


def text(html: str) -> str:
    return re.sub(r" ([,.])", r"\1", words(html))


def row(said: str, act: str) -> str:
    """The words of one of the seven things: "no Only the ...", up to the next."""
    names = [a.capitalize() for a in ACTS]
    end = names[names.index(act.capitalize()) + 1:][:1] or ["What would have to change", "This says who may"]
    return re.split("|".join(f"(?:{re.escape(x)}{':' if x in names else ''})" for x in end), said.split(f"{act.capitalize()}: ", 1)[1])[0].strip()


def office(h) -> str:
    """A private space, of Rana and Sam."""
    return ref(h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": "The office", "private": True, "people": ["rana", "sam"]}))


def limiting(h, rtype: str, groups: list[str]) -> None:
    """Put these groups on the Limit list that Standard has for a type."""
    lists = h.lists_for(rtype)
    h.authz.write([(lists, "limiter", f"group:{g}#member") for g in groups])
    with h._definitions_change():
        pass


def questions(h) -> list[dict]:
    return h.db.events.find({"action": "access.asked"}, sort="seq")


# ------------------------------------------------------------------------------------------------ the answer is the real one
def test_for_everybody_and_every_record_it_answers_what_they_could_do_when_it_was_tried(hub):
    """Held against the table of what each member could do, found out by trying: who may open each record to the letter, and nobody told no to
    what they could change, move, comment on, delete or make."""
    records, _ = world(hub)
    before, rana, seen = json.loads(BEFORE.read_text()), M(hub, "rana"), 0
    makes = {"open document": "a document in the open space", "private document": "a document in the private space", "open folder": "a folder in the open folder",
             "private folder": "a folder in the private folder", "view of the open space": "a view of the open space",
             "view of the private space": "a view of the private space", "open space": "a space", "private space": "a space"}
    for name, member, chat in access_records.members_of(hub):
        if chat or member["kind"] != "person":
            continue
        could = lambda act, what, how="yes": what in (before[name].get(act) or {}).get(how, [])  # noqa: B023, E731
        for what, at in records.items():
            if not hub.may(rana, "view", at):   # (what who asks may not open is not told of at all)
                with pytest.raises(Denied):
                    hub.why(rana, at, name)
                continue
            got, seen = {act: bool(x) for act, x in hub.why(rana, at, name).items()}, seen + 1
            assert tuple(got) == ACTS and got["view"] == could("view", what), (name, what)
            assert not [act for act in access_records.ACTS if could(act, what) and not got[act]], (name, what)
            if what in makes:
                assert got["create"] == (could("create", makes[what]) or could("create", makes[what], "not now")), (name, what)
            real = {act: bool(hub.may(member, act, at)) for act in ACTS if act != "create" and not (act == "edit" and at.startswith("Member/"))}
            assert {act: got[act] for act in real} == real, (name, what)
    assert seen > 100


def test_the_page_says_yes_and_no_as_the_answer_does(hub, server):  # noqa: F811
    """For a record of every type there is, each of the seven with a reason."""
    records, _ = world(hub)
    rana, told = M(hub, "rana"), set()
    for what, at in records.items():
        for who in ("liam", "jo", "sam") if hub.may(rana, "view", at) else ():
            may, said = hub.why(rana, at, who), asked(hub, server, "rana", at, who)
            rows = {act: row(said, act) for act in ACTS}
            assert {act: x.split(" ")[0] for act, x in rows.items()} == {act: "yes" if x else "no" for act, x in may.items()}, (what, who)
            assert all(re.fullmatch(r"(yes|no) [A-Z].*\.", x) and "None" not in x for x in rows.values()), (what, who, rows)
            assert (f"{M(hub, who)['name']} may open this" in said) == bool(may["view"]), (what, who)
            told |= {(act, bool(x)) for act, x in may.items()}
    assert {(act, x) for act in ACTS for x in (True, False)} - told <= {("limit", True)}   # (nobody is on a Limit list but a space's yet)


# ------------------------------------------------------------------------------------------------ the reasons
def test_a_group_that_is_not_on_the_list_is_said_with_who_can_change_it(two, server):  # noqa: F811
    h, yard, _ = two
    there = quote(h, "sam", yard, "New tyres")
    said = asked(h, server, "rana", there, "jo")
    assert "Jo Tremblay can’t open this quote" in said
    assert row(said, "view") == "no Only the Billing, Technician or Workshop manager groups may open quotes in The yard, and Jo Tremblay is in none of them."
    assert row(said, "comment") == "no Whoever may open it may comment on it, and Jo Tremblay can’t open it."
    assert h.may_create(M(h, "jo"), "Quote") and row(said, "create").startswith("no Only the ") and "may make quotes in The yard" in row(said, "create")
    ways = said.split("What would have to change")[1]
    assert re.search(r"View(, \w+)*: Rana Haddad can put Jo Tremblay in one of the Billing, Technician or Workshop manager groups, on the page of Jo Tremblay\.", ways)
    assert "Which groups may do what with quotes in The yard is said by the permission specification Standard. A policy owner" in ways
    assert "and a second one approves it" in ways and "there is more" not in ways
    # and why somebody may: the group of theirs that is on the list
    may = asked(h, server, "rana", there, "sam")
    assert "Sam Comeau may open this quote" in may 
    assert row(may, "view") == "yes Sam Comeau is in the Billing group, which may open quotes in The yard."
    joins(h, "jo", ["workshop-billing"])
    assert row(asked(h, server, "rana", there, "jo"), "view") == "yes Jo Tremblay is in the Billing group, which may open quotes in The yard."


def test_another_spaces_specification_gives_its_own_reason(two, server):  # noqa: F811
    h, _, shed = two
    h.authz.write([(f"group:{DESK[0]}", "member", "member:rana")])
    here = quote(h, "jo", shed, "Old tyres")
    said = asked(h, server, "rana", here, "sam")
    assert row(said, "view") == "no Only the Front desk group may open quotes in The shed, and Sam Comeau is not in it."
    assert "quotes in The shed is said by the permission specification Shed." in said and "there is more" not in said   # one thing, said once


def test_a_comment_with_a_list_of_its_own_and_who_makes_a_space(places, server):  # noqa: F811
    h, _ = places
    by = specification(h, "Desk", Quote={**all_of([*DESK, "workshop-billing", "workshop-manager"]), "comment": DESK}, Space={**all_of(["workshop-manager"]), "view": ["everyone"]})
    desk = space(h, "The desk", by)
    q = quote(h, "jo", desk, "New hinges")
    said = asked(h, server, "rana", q, "sam")
    assert row(said, "view").startswith("yes") and row(said, "comment") == "no Only the Front desk group may comment on quotes in The desk, and Sam Comeau is not in it."
    assert re.search(r"Comment: Rana Haddad can put Sam Comeau in the Front desk group, on the page of Sam Comeau\.", said)
    assert row(asked(h, server, "rana", q, "jo"), "comment") == "yes Jo Tremblay is in the Front desk group, which may comment on quotes in The desk."
    # what is done with a space goes by the one it follows, and making another by the one for records in no space
    assert not h.may(M(h, "liam"), "create", "Space") and not h.may(M(h, "liam"), "edit", desk)
    ways = asked(h, server, "rana", desk, "liam").split("What would have to change")[1]
    assert re.search(r"Create: Which groups may do what with spaces is said by the permission specification Standard\.", ways), ways
    assert re.search(r"Edit(, \w+)*: Which groups may do what with this space is said by the permission specification Desk\.", ways), ways


def test_who_may_say_who_may_do_what_is_no_list_of_groups(places, server):  # noqa: F811
    """A permission specification itself: policy owners write it, whoever manages members reads it, and Standard is Nova's to write."""
    h, _ = places
    desk = specification(h, "Desk", Quote=all_of(DESK))
    said, may = asked(h, server, "rana", desk, "liam"), asked(h, server, "rana", desk, "rana")
    assert row(said, "view") == "no Policy owners and whoever manages members may open permission specifications, and Liam Fraser is neither."
    assert row(may, "view") == "yes Policy owners and whoever manages members may open permission specifications, and Rana Haddad is one of them."
    assert row(said, "edit") == "no Only policy owners may edit permission specifications, themselves, and Liam Fraser is not one of them."
    assert row(may, "edit").endswith("and Rana Haddad is one of them.") and "nobody may" not in said and "propose another list" not in said
    assert row(may, "limit") == "no It is part of how the organization works, which nobody limits."
    standard = asked(h, server, "rana", STANDARD, "rana")
    for act in ("edit", "move", "delete"):
        assert row(standard, act).startswith("no Nova keeps it in step with the access lists"), row(standard, act)


def test_a_private_space_an_account_that_is_off_and_a_type_with_nobody_on_its_list(places, server):  # noqa: F811
    h, _ = places
    shut = office(h)
    plan = ref(doc(h, "sam", "Rent", shut))
    said = asked(h, server, "rana", plan, "liam")
    assert "Liam Fraser can’t open this" in said and "The office is private, and Liam Fraser is not one of its members." in row(said, "view")
    assert "can put Liam Fraser in it." in said
    assert "The office is private, and Sam Comeau is one of those it lets in." in row(asked(h, server, "rana", plan, "sam"), "view")
    own = asked(h, server, "rana", shut, "liam")
    assert "This space is private, and Liam Fraser is not one of its members." in row(own, "view")
    h.set_status(M(h, "rana"), "noor", "disabled", "Left for another job")
    off = asked(h, server, "rana", plan, "noor")
    assert all(row(off, act).startswith("no Noor Siddiqui’s account is not switched on.") for act in ACTS if act != "comment")
    assert "can switch it on, on the page of Noor Siddiqui." in off
    nobody = asked(h, server, "rana", plan, "sam")
    assert row(nobody, "limit").startswith("no No group is on the list of who may limit") and row(nobody, "limit").endswith("so nobody may.")


def test_a_view_of_a_space_goes_by_the_space_and_says_so(places, server):  # noqa: F811
    h, _ = places
    shut = office(h)
    view = ref(h.create_record(M(h, "rana"), "View", {"name": "Papers", "space": link(shut), "widgets": [
        {"title": "Documents", "kind": "table", "type": "Document", "columns": ["title"]}]}))
    said = asked(h, server, "rana", view, "liam")
    assert "Liam Fraser can’t open this view" in said and "by whoever may edit the space, and Liam Fraser may not edit" in row(said, "edit")
    assert "why Liam Fraser may not edit the space" in said   # the way to the same question about the space


def test_what_nova_keeps_itself_and_a_persons_record_say_who_changes_them(places, server):  # noqa: F811
    h, _ = places
    person = asked(h, server, "rana", "Member/liam", "jo")
    assert row(person, "edit").startswith("no Each field of a person’s record says who changes it: that person, or whoever manages members.")
    assert row(asked(h, server, "rana", "Member/liam", "liam"), "edit").startswith("yes Each field of a person’s record says who changes it")
    assert row(person, "delete").startswith("no A member's record is not deleted by hand")
    kind = next(f"{t}/{r['id']}" for t in h.definition_types() for r in h.records.search(t, limit=1) if h.may(M(h, "rana"), "view", f"{t}/{r['id']}"))
    assert "Nova keeps it as the definition's versions say" in row(asked(h, server, "rana", kind, "rana"), "delete")


# ------------------------------------------------------------------------------------------------ limits
@pytest.fixture
def limited(places):  # noqa: F811
    """``(hub, the space, a folder in it, a document in the folder)``; Sam may limit documents and folders."""
    h, at = places
    for t in ("Document", "DocumentFolder"):
        limiting(h, t, ["document-author", "workshop-manager"])
    contracts = ref(folder(h, "sam", "Contracts", at["space"]))
    return h, at["space"], contracts, ref(doc(h, "sam", "Lease", contracts))


def test_a_limit_above_is_said_by_what_it_is_on_and_who_is_on_it(limited, server):  # noqa: F811
    h, _, contracts, lease = limited
    assert "yes" == row(asked(h, server, "sam", lease, "liam"), "view").split(" ")[0]
    h.set_limit(M(h, "sam"), contracts, SEE, ["sam", "rana"], ["workshop-billing"], "Prices are in them")
    said = asked(h, server, "sam", lease, "liam")
    assert re.fullmatch(r"no The document folder (\S+ )?Contracts is limited to Billing, Rana Haddad and Sam Comeau, and Liam Fraser is not one of them\.", row(said, "view")), row(said, "view")
    assert re.search(r"Whoever may limit the document folder (\S+ )?Contracts can put Liam Fraser on that limit\.", said)
    assert re.search(r"The document folder (\S+ )?Contracts is limited to .* and Rana Haddad is one of them\.$", row(asked(h, server, "sam", lease, "rana"), "view"))
    # its own limit is the first thing that stops them, and it isn't the only one
    h.set_limit(M(h, "sam"), lease, SEE, ["sam"])
    own = asked(h, server, "sam", lease, "liam")
    assert row(own, "view").startswith("no This ") and "is limited to Sam Comeau, and Liam Fraser is not one of them." in row(own, "view") and "there is more" in own


def test_a_limit_on_changing_stops_the_changes_and_nothing_else(limited, server):  # noqa: F811
    h, _, _, lease = limited
    h.set_limit(M(h, "sam"), lease, CHANGE, ["sam"])
    joins(h, "liam", ["document-author"])
    said = asked(h, server, "sam", lease, "liam")
    assert row(said, "view").startswith("yes") and row(said, "comment").startswith("yes")
    for act in ("edit", "move", "delete", "limit"):
        assert re.match(r"no Changes to this .* are limited to Sam Comeau, and Liam Fraser is not one of them\.", row(said, act)), (act, row(said, act))
    assert "on the limit on who may change it" in said


# ------------------------------------------------------------------------------------------------ what is closed to whoever asks
@pytest.fixture
def closed(places):  # noqa: F811
    """``(hub, the vault, a quote in it)``: Rana reads the quote and may not open the space it is in, nor who is in it: its own specification
    shows spaces to the front desk alone."""
    h, _ = places
    by = specification(h, "Vault", Quote=all_of([*DESK, "workshop-manager"]), Space={**all_of(DESK), "limit": DESK})
    vault = space(h, "The vault", by)
    q = quote(h, "jo", vault, "Safe hinges")
    rana = M(h, "rana")
    assert h.may(rana, "view", q) and not h.may(rana, "view", vault) and h.may(M(h, "jo"), "view", vault)
    return h, vault, q


def told_nothing(h, base, q: str, vault: str, person: str) -> str:
    page = call(base, "GET", f"/records/{q}/why?person={person}", token(h, "rana"))[1]
    main = re.search(r"<main.*</main>", page, re.S)[0]
    for hidden in ("The vault", vault, vault.split("/")[1], h.key_of(vault) or "The vault", "Vault"):
        assert hidden not in main, hidden
    return text(main)


def test_a_space_closed_to_whoever_asks_is_there_and_not_named(closed, server):  # noqa: F811
    h, vault, q = closed
    said = told_nothing(h, server, q, vault, "sam")
    assert "may open quotes in the space it is kept in, which you may not open, and Sam Comeau is" in row(said, "view")
    assert "is said by a permission specification" in said
    h.update_record({"id": "hub", "kind": "automation", "name": "Nova"}, vault, {"private": True, "people": ["rana", "jo"]})
    joins(h, "noor", DESK)
    assert h.may(M(h, "rana"), "view", q)
    said = told_nothing(h, server, q, vault, "noor")
    assert "It is kept in a private space, which you may not open, and Noor Siddiqui is not one of its members." in row(said, "view")


def test_a_limit_on_something_closed_to_whoever_asks_is_there_and_names_nobody(closed, server):  # noqa: F811
    h, vault, q = closed
    h.set_limit(M(h, "jo"), vault, SEE, ["jo", "rana", "amara"])
    joins(h, "noor", DESK)
    said = told_nothing(h, server, q, vault, "noor")
    assert "Something it is kept in, which you may not open, is limited to some people, and Noor Siddiqui is not one of them." in row(said, "view")
    assert "Whoever may limit that can put Noor Siddiqui on it. You may not open it, so this page doesn’t say what it is." in said
    main = said.split("Someone else")[0]   # (who is on it isn't said either; the form under it lists everybody)
    assert "Amara Okafor" not in main.split("What would have to change")[0] and "Jo Tremblay" not in main


# ------------------------------------------------------------------------------------------------ who may ask, and what is kept of it
def test_who_may_limit_it_and_the_policy_owners_ask_and_nobody_else(limited, server):  # noqa: F811
    h, _, _, lease = limited
    menu = lambda who: f'href="/records/{lease}/why" data-modal' in call(server, "GET", f"/records/{lease}", token(h, who))[1]  # noqa: E731
    assert h.is_policy_owner(M(h, "rana")) and not h.is_policy_owner(M(h, "sam"))
    assert menu("rana") and menu("sam") and not menu("liam")
    panel = lambda who: f'href="/records/{lease}/why" data-modal' in call(server, "GET", f"/records/{lease}/limits", token(h, who))[1]  # noqa: E731
    assert panel("rana") and panel("sam") and not panel("liam")   # and beside its limits
    assert "Who" in asked(h, server, "sam", lease)
    assert "That is for whoever may limit the record, and for a policy owner" in asked(h, server, "liam", lease)
    with pytest.raises(Denied, match="whoever may limit"):
        h.why(M(h, "liam"), lease, "jo")
    assert call(server, "GET", f"/records/{lease}/why?person=jo", token(h, "liam"))[0] == 200 and not questions(h)   # refused in words, and nothing was asked
    with acting.acting_for(h, M(h, "rana"), "a-chat") as held, pytest.raises(Denied, match="only a person"):
        h.why(held, lease, "jo")
    with pytest.raises(Denied):
        h.why({"id": "hub", "kind": "automation", "name": "Nova"}, lease, "jo")
    for nobody in ("no-such-person", "scribe-agent"):
        with pytest.raises(NotFound, match="there is no person"):
            h.why(M(h, "rana"), lease, nobody)
    # being a policy owner opens nothing: kept out, they are told nothing and offered nothing
    h.set_limit(M(h, "sam"), lease, SEE, ["sam"])
    with pytest.raises((Denied, NotFound)):
        h.why(M(h, "rana"), lease, "jo")


def test_each_question_is_on_the_track_for_the_policy_owners_and_picking_somebody_is_none(limited, server):  # noqa: F811
    h, _, _, lease = limited
    asked(h, server, "sam", lease)
    assert not questions(h)
    asked(h, server, "sam", lease, "liam")
    asked(h, server, "rana", lease, "jo")
    got = questions(h)
    assert [(x["actor"], x["subject"], x["data"]["about"]) for x in got] == [("sam", lease, "liam"), ("rana", lease, "jo")]
    assert len(Viewer(h, M(h, "rana")).events(got)) == 2 and Viewer(h, M(h, "sam")).events(got) == [] == Viewer(h, M(h, "liam")).events(got)


def test_no_tool_and_no_automation_asks_it():
    """Only the page does: a person reads it, and a chat acting for one has no way to it."""
    nova = Path(__file__).parent.parent / "nova"
    assert [str(p.relative_to(nova)) for p in sorted(nova.rglob("*.py")) if re.search(r"\bhub\.why\(|self\.why\(", p.read_text())] == ["web/why_pages.py"]
