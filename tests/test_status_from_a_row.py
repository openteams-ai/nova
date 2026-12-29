"""A record moved on from the row that lists it on the page of what it is under (#551), by the menu every list moves one with (#510)."""
import html as htmllib
import json
import re

import pytest

from nova.web.server import App
from test_action_pages import get, post
from test_assignee_from_a_row import at
from test_under_a_record import opened, section, yard  # noqa: F401 (yard is a fixture)


@pytest.fixture
def app(yard):  # noqa: F811
    return App(yard[0], dev=True)


def link(got: str, r: str) -> str | None:
    """Where the row's status opens its moves, or None when it only says it."""
    found = re.search(rf'<a class="sm-link" href="(/records/{r}/moves\?[^"]+)"', section(got))
    return htmllib.unescape(found.group(1)) if found else None


def test_a_record_is_moved_on_from_its_row_and_the_list_comes_back_as_it_was_open(yard, app):  # noqa: F811
    hub, ids = yard
    paint = ids["Paint the bollards"]
    code, menu = get(app, hub, "una", link(get(app, hub, "una", at(ids))[1], paint))
    form = next(f for f in re.findall(r"<form.*?</form>", menu, re.S) if 'name="to" value="done"' in f)
    sent = {k: htmllib.unescape(v) for k, v in re.findall(r'name="([^"]+)" value="([^"]*)"', form)}
    assert code == 200 and sent["_back"].replace("%2F", "/") == f"{at(ids)}#under"
    code, head, _ = post(app, hub, "una", re.search(r'action="([^"]+)"', form).group(1), sent)
    assert code == 303 and dict(head)["Location"] == sent["_back"] and hub.records.read(*paint.split("/", 1))["status"] == "done"


def test_only_who_may_move_one_and_only_while_something_leads_on_is_it_a_link(yard, app):  # noqa: F811
    hub, ids = yard
    claim, paint = ids["Settle the scrape"], ids["Paint the bollards"]
    bo, una = (get(app, hub, who, at(ids))[1] for who in ("bo", "una"))   # a shipwright reads claims, and works on chores
    assert "Settle the scrape" in section(bo) and link(bo, claim) is None and link(bo, paint) and link(una, claim)
    hub.move_record(hub.member("una"), claim, "settled")
    assert link(get(app, hub, "una", at(ids))[1], claim) is None


@pytest.mark.integration   # a browser
def test_in_the_browser_the_status_opens_its_moves_and_the_count_above_follows(yard):  # noqa: F811
    hub, ids = yard
    row = f'#under a[data-moves-of="{ids["Paint the bollards"]}"]'
    with opened(hub, at(ids)) as d:
        d.run("window.stayed = true")
        d.click(row)
        d.until("document.querySelector('.sm-open')")
        d.run("[...document.querySelectorAll('.sm-open button')].find((b) => b.textContent === 'Make it done').setAttribute('data-press', '')")
        d.click(".sm-open [data-press]")
        d.until("document.querySelector('#under .under-far b')?.textContent === '1 of 4 done'")
        assert d.run(f"[document.querySelector({json.dumps(row)}).firstChild.textContent, new URLSearchParams(location.search).get('open'), window.stayed]") == [
            "Done", ids["Shelf"], True]
