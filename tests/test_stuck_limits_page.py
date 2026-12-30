"""The owner's way in, in the browser (#682, question 3): Settings lists the limits that nobody who can sign in is on any more, by kind
of record and key, never by title, and the organization's owner puts one person on one, with a reason."""
import pytest

from conftest import M, notices_told, tree_org
from dmstree import doc, folder, ref, space
from nova import acting
from nova.limits import CHANGE, SEE
from nova.web.server import App
from test_limits import may_limit
from test_record_head import ask, words

PAGE = "/settings/limits"


@pytest.fixture()
def shut(hub):
    """A document that only Sam and Liam may see, neither of whom can sign in now; Rana is the organization's owner: the document."""
    tree_org(hub)
    may_limit(hub, "Document", "document-author")
    at = ref(doc(hub, "sam", "Zephyr", ref(folder(hub, "rana", "Contracts", ref(space(hub, "Website"))))))
    with acting.at_a_page(M(hub, "sam")):
        hub.set_limit(M(hub, "sam"), at, SEE, ["sam", "liam"], why="The Zephyr lease")
    for who in ("sam", "liam"):
        hub.set_status(M(hub, "rana"), who, "disabled", stop="all")
    return at


def put(hub, at, who="rana", **more):
    """What the page's form sends, signed in there as a person is and not with a token."""
    return ask(hub, "POST", PAGE, {"ref": at, "kind": SEE, "person": "jo", "why": "Both have left", **more}, who, authorization="",
               cookie=f"nova_session={hub.start_session(M(hub, who))}", **{"sec-fetch-site": "same-origin"})


def test_the_owner_finds_it_in_settings_by_its_key_and_never_by_its_title(hub, shut):
    code, _, page = ask(hub, "GET", PAGE, who="rana")
    main = page.split("<main", 1)[1]
    said = words(main)
    assert code == 200 and f"Controlled document {hub.key_of(shut)}" in said and "nobody there can sign in any more" in said
    assert all(M(hub, x)["name"] in said for x in ("sam", "liam")) and "Zephyr" not in page
    assert hub.kept_from(M(hub, "rana"), shut)   # and it is still not theirs to open


def test_only_the_owner_has_the_page_and_its_place_in_setup(hub, shut):
    app = App(hub, dev=False)
    places = lambda who: [p["href"] for p in app.setup_pages(M(hub, who)).values()]  # noqa: E731
    assert PAGE in places("rana") and PAGE not in places("amara")   # (who owns policy with Rana, and is not the owner)
    assert ask(hub, "GET", PAGE, who="amara")[0] == 403 and put(hub, shut, "amara")[0] == 403
    assert hub.stuck_limits(M(hub, "rana"))


def test_the_owner_puts_one_person_on_it_and_is_told_so(hub, shut):
    code, to, _ = put(hub, shut)
    assert code == 303 and to == PAGE + "?done=1" and not hub.kept_from(M(hub, "jo"), shut)
    said = words(ask(hub, "GET", to, who="rana")[2].split("<main", 1)[1])
    assert "They are on the limit now" in said and "There is none" in said and hub.key_of(shut) not in said
    assert "Both have left" in words(ask(hub, "GET", f"/records/{shut}?tab=history", who="jo")[2])


def test_the_other_policy_owners_are_told_with_a_link_they_may_open(hub, shut):
    put(hub, shut)
    told, = [i for i in notices_told(hub, {"kind": "notice", "assignee": "amara"}) if "nobody could open any more" in i["title"]]
    code, _, page = ask(hub, "GET", told["output"]["where"], who="amara")
    assert told["output"]["where"] == "/track?actor=rana" and code == 200 and "Zephyr" not in page and shut not in page


@pytest.mark.parametrize("sent, says", [({"why": "  "}, "Say why"), ({"person": "sam"}, "Name one person who can sign in")])
def test_a_refusal_is_said_in_its_own_form_and_keeps_what_was_typed(hub, shut, sent, says):
    code, _, page = put(hub, shut, **sent)
    card = page.split('class="card stack limit-stuck"', 1)[1].split("</section>", 1)[0]
    assert code == 422 and says in words(card.split('role="alert"', 1)[1].split("</div>", 1)[0]) and hub.stuck_limits(M(hub, "rana"))
    if "why" in sent:
        assert '<option value="jo" selected' in card
    else:
        assert 'value="Both have left"' in card


def test_one_that_somebody_can_open_again_is_refused_above_the_list(hub, shut):
    hub.set_status(M(hub, "rana"), "liam", "active")
    code, _, page = put(hub, shut)
    main = page.split("<main", 1)[1]
    assert code == 403 and "There is no such limit that nobody can open any more" in words(main.split('role="alert"', 1)[1]) and "There is none" in words(main)


def test_a_limit_on_changing_says_change(hub, shut):
    with acting.at_a_page(M(hub, "rana")):
        hub.open_limit(M(hub, "rana"), shut, SEE, "jo", "Both have left")
    hub.db.records.update({"_id": shut}, {"$set": {f"limits.{CHANGE}": hub.db.records.get(shut)["limits"][SEE] | {"people": ["sam"]}}})
    said = words(ask(hub, "GET", PAGE, who="rana")[2].split("<main", 1)[1])
    assert "may change it" in said and "Who is to change it" in said and "may see it" not in said
