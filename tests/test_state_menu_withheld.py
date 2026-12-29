"""The state a list shows as a link, and the menu it opens (``nova/web/state_menu.py``), say nothing of where a record is to a reader it is
withheld from: whoever draws the link gets back what they drew, and the menu's own address offers nothing. Liam writes visits; the
customer of one asked that it be kept from everyone but Amara. (A state's field has no access scheme of its own, so nothing narrower
than the record keeps a state from someone who may read its type.)"""
import html as htmllib
import json
import re

import pytest

from conftest import M
from nova import acting, mcp_moves, schema
from nova.hub import Denied
from nova.web.server import App
from test_rules import _lockbox
from test_state_menu import _links
from test_web import call, server, token  # noqa: F401 - server is a fixture
from yardspace import html, shown

LIST = {"type": "Visit", "columns": ["plannedStartDate", "status"], "edit": True, "limit": 200}


def arrived(hub) -> tuple[str, str]:
    """A visit that waits to be seen (put in as it is: no workflow walks it), and its customer."""
    customer = f"Customer/{hub.records.search('Customer')[0]['id']}"
    made = hub.records.create("Visit", {"status": "arrived", "class": {"code": "AMB"}, "subject": {"reference": customer},
                                        "plannedStartDate": "2026-03-03T09:00", "participant": [{"individual": {"reference": "Practitioner/amara"}}]})
    return f"Visit/{made['id']}", customer


def keep_from_liam(hub, customer) -> None:
    _lockbox(hub, customer, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    hub.restrictions.reset()


def drawn(hub, who, kind="table") -> str:
    d = shown(hub, who, **{**LIST, "kind": kind})
    assert d["total"] <= 200, d["total"]
    return html(hub, who, d)


def words(page: str) -> str:
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", page)).lower()


@pytest.mark.parametrize("kind", ["table", "list"])
def test_a_list_that_changes_in_place_leaves_out_a_record_withheld_from_its_reader(hub, kind):
    ref, customer = arrived(hub)
    assert dict(_links(drawn(hub, "liam", kind)))[ref] == "Checked in"
    keep_from_liam(hub, customer)
    assert ref not in drawn(hub, "liam", kind)
    assert dict(_links(drawn(hub, "amara", kind)))[ref] == "Checked in"                      # Amara is shown it as before


def test_whoever_draws_the_link_from_the_record_as_it_is_kept_says_nothing_of_it(hub):
    """A page of records that hands over the kept record and no words of its own."""
    ref, customer = arrived(hub)
    app, rt = App(hub, dev=False), hub.record_type("Visit")
    link = lambda who, words_: app.state_link(M(hub, who), rt, ref, hub.records.read(*ref.split("/")), words_, "/")  # noqa: E731
    assert "Checked in" in link("liam", "")
    keep_from_liam(hub, customer)
    assert link("liam", "") == "" and link("liam", "<b>Withheld</b>") == "<b>Withheld</b>"
    assert "Checked in" in link("amara", "")


def test_the_menu_of_a_withheld_record_offers_nothing_and_says_it_is_withheld(hub, server):  # noqa: F811
    ref, customer = arrived(hub)
    menu = lambda who: call(server, "GET", f"/records/{ref}/moves", token(hub, who))  # noqa: E731
    code, page = menu("liam")
    assert code == 200 and "Start the visit" in page
    keep_from_liam(hub, customer)
    code, page = menu("liam")
    main = page.split("<main", 1)[-1]
    ways = {t["label"] for t in hub.record_type("Visit").lifecycle["transition"] if t.get("label")}
    assert code == 200 and "withheld at the customer's request" in htmllib.unescape(main).lower()
    assert not [w for w in ways if w in main] and "checked in" not in words(main) and "restricted" in words(page)
    assert "Start the visit" in menu("amara")[1]


TOLD = ("checked in", "arrived", "start the visit", "mark triaged", "completed")


@pytest.mark.parametrize("to", ["in-progress", "triaged", "finished", "nowhere"])
def test_its_moves_own_dialog_says_only_that_it_is_withheld(hub, server, to):  # noqa: F811
    ref, customer = arrived(hub)
    keep_from_liam(hub, customer)
    code, page = call(server, "GET", f"/records/{ref}/move?to={to}", token(hub, "liam"))
    main = words(page.split("<main", 1)[-1])
    assert code == 200 and "information withheld at the customer's request" in main and not [w for w in TOLD if w in main], main
    code, page = call(server, "POST", f"/records/{ref}/move", token(hub, "liam"), form={"to": to, "_ask": "1", "_back": "/"})
    main = words(page.split("<main", 1)[-1])
    assert code == 403 and "information withheld at the customer's request" in main and not [w for w in TOLD if w in main], main
    assert hub.records.read(*ref.split("/"))["status"] == "arrived"


@pytest.mark.parametrize("to", ["in-progress", "finished"])
def test_a_chat_is_told_no_more(hub, to):
    ref, customer = arrived(hub)
    keep_from_liam(hub, customer)
    with acting.acting_for(hub, M(hub, "liam"), "desk") as me, pytest.raises(Denied) as no:
        mcp_moves.move(hub, me, hub.record_type("Visit"), ref, hub.records.read(*ref.split("/")), {"to": to}, 1)
    assert str(no.value).endswith("may not move this visit: information withheld at the customer's request")
    with pytest.raises(Denied, match="information withheld"):
        hub.move_record(M(hub, "liam"), ref, to)
    assert hub.transition_screen(M(hub, "amara"), ref)["state"] == "arrived" and not hub.transition_screen(M(hub, "liam"), ref)["may_not"]


@pytest.mark.parametrize("had", ["amara", "liam"])
def test_who_can_open_it_is_not_told_either(hub, server, had):  # noqa: F811
    """The dialog that gives a record to someone lists the people who can open it, whoever has it now."""
    ref, customer = arrived(hub)
    hub.assign(M(hub, "liam"), ref, had)
    offered = lambda who: re.findall(r'<option value="([^"]+)"', call(server, "GET", f"/records/{ref}/assign", token(hub, who))[1])  # noqa: E731
    assert {"amara", "liam"} <= set(offered("liam"))
    keep_from_liam(hub, customer)
    code, page = call(server, "GET", f"/records/{ref}/assign", token(hub, "liam"))
    main = words(page.split("<main", 1)[-1])
    assert code == 200 and offered("liam") == [] and "you cannot say who has this: information withheld at the customer's request" in main
    assert "amara" in offered("amara") and "liam" not in offered("amara")
    code, page = call(server, "POST", f"/records/{ref}/assign", token(hub, "liam"), form={"to": "amara"})
    assert code == 403 and "<option" not in page.split("<main", 1)[-1]
    assert f"/records/{ref}/assign" not in call(server, "GET", f"/records/{ref}", token(hub, "liam"))[1]
    assert hub.assignee_of(hub.records.read(*ref.split("/"))) == had


def test_a_state_is_never_kept_in_a_scheme_of_its_own():
    doc = {"id": "Repair", "label": "Repair", "scheme": "yardwork", "title": "{name}",
           "field": [{"name": "name", "required": True}, {"name": "status", "type": "choice", "choices": ["a", "b"], "scheme": "berths"}],
           "lifecycle": {"field": "status", "initial": "a", "transition": [{"from": ["a"], "to": "b"}]}}
    with pytest.raises(schema.DefinitionError) as no:
        schema.parse(json.dumps(doc))
    assert "it keeps the type's data class" in str(no.value)
