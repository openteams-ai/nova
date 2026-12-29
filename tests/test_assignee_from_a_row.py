"""Who has a record, changed from the row that lists it on the page of what it is under (#551)."""
import html as htmllib
import re

import pytest

from nova.web.server import App
from test_action_pages import get, post
from test_under_a_record import WORK, approve, opened, section, yard  # noqa: F401 (yard is a fixture)
from yardspace import make


@pytest.fixture
def app(yard):  # noqa: F811
    return App(yard[0], dev=True)


def at(ids: dict) -> str:
    """The page the change is made from: the harbour's, with the shelf open."""
    return f"/records/{ids['Harbour']}?open={ids['Shelf']}"


def link(got: str, r: str) -> str | None:
    """Where the row's assignee is changed, or None when it only says who."""
    found = re.search(rf'<a class="ip" href="(/records/{r}/assign\?[^"]+)" data-modal>', section(got))
    return htmllib.unescape(found.group(1)) if found else None


def test_a_record_is_given_to_someone_from_its_row_and_the_list_comes_back(yard, app):  # noqa: F811
    hub, ids = yard
    paint = ids["Paint the bollards"]
    code, form = get(app, hub, "una", link(get(app, hub, "una", at(ids))[1], paint))
    back = htmllib.unescape(re.search(r'name="_back" value="([^"]+)"', form).group(1))
    assert code == 200 and back.replace("%2F", "/") == f"{at(ids)}#under"
    code, _, again = post(app, hub, "una", f"/records/{paint}/assign", {"to": "nobody-here", "_back": back})
    assert code == 422 and f'name="_back" value="{htmllib.escape(back)}"' in again.decode()   # refused: it still goes back there
    code, head, _ = post(app, hub, "una", f"/records/{paint}/assign", {"to": "kit", "_back": back})
    assert code == 303 and dict(head)["Location"] == back and hub.assignee_of(hub.records.read(*paint.split("/", 1))) == "kit"
    code, head, _ = post(app, hub, "una", f"/records/{paint}/assign", {"to": "una", "_back": "//elsewhere.example/x"})
    assert code == 303 and dict(head)["Location"] == f"/records/{paint}"   # never on to another site: to the record


def test_a_reader_who_may_not_say_who_has_it_opens_the_person(yard, app):  # noqa: F811
    hub, ids = yard
    got = get(app, hub, "bo", at(ids))[1]   # a shipwright reads claims, and works on chores
    assert "Settle the scrape" in section(got) and link(got, ids["Settle the scrape"]) is None and link(got, ids["Paint the bollards"])
    assert '<a href="/records/Member/una">Una Falk</a>' in section(got)


def test_where_a_field_says_who_has_it_only_who_may_change_that_field_is_offered_to(yard, app):  # noqa: F811
    hub, ids = yard
    approve(hub, {**WORK, "assignee": "helper", "field": [*WORK["field"], {"name": "helper", "label": "Helper", "type": "member",
                                                                           "change_by": {"fields": ["helper"], "roles": ["dock-office"]}}]})
    tar = make(hub, "Chore", "Tar the seams", ids["Harbour"], helper="una")
    assert [who for who in ("una", "bo", "mel") if link(get(app, hub, who, f"/records/{ids['Harbour']}")[1], tar)] == ["una", "mel"]


@pytest.mark.integration   # a browser
def test_in_the_browser_the_dialog_gives_it_and_the_page_is_as_it_was(yard):  # noqa: F811
    hub, ids = yard
    row = f'#under a[href^="/records/{ids["Paint the bollards"]}/assign"]'
    with opened(hub, at(ids)) as d:
        d.click(row)
        d.until("document.querySelector('dialog[open] select[name=to]')")
        d.run("window.before = true; document.querySelector('dialog[open] select[name=to]').value = 'kit'")
        d.click("dialog[open] button.primary")
        d.until(f"!window.before && document.querySelector('{row} .who')?.textContent.endsWith('Kit Boudreau')")
        assert d.run("new URLSearchParams(location.search).get('open')") == ids["Shelf"]
