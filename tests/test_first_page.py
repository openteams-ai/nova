"""What the first person of an organization that starts with nothing sees: Setup, and what to do next on it (#753)."""

import html
import re

import pytest

import station
from nova import cli
from nova.hub import Hub
from nova.setup_space import SETUP_REF
from nova.web.server import App
from test_office import _page


def _open(app, path: str, who: str) -> tuple[int, dict, str]:
    code, head, page = _page(app, path, who)
    return code, dict(head), page if isinstance(page, str) else page.decode()


def _words(markup: str) -> list[str]:
    text = re.sub(r"<(script|style|svg)\b.*?</\1>", "", markup, flags=re.S)
    return [w for x in re.split(r"<[^>]+>", text) if (w := " ".join(html.unescape(x).split()))]


def _part(page: str, tag: str) -> list[str]:
    return _words(re.search(rf"<{tag}\b.*?</{tag}>", page, re.S)[0])


@pytest.fixture
def start(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)

    def made(*args):
        cli.main(["--state", str(tmp_path / "state"), "init", *args, "--owner", "Olivia Owner"])
        hub = Hub(tmp_path / "state")
        return hub, App(hub, dev=True)
    return made


NAMED = ("--name", "Northside Station", "--timezone", "America/Halifax")


def test_the_first_page_is_setup_and_the_sidebar_holds_nothing_else(start):
    _hub, app = start(*NAMED)
    code, head, _ = _open(app, "/", "olivia-owner")
    assert (code, head["Location"]) == (303, f"/records/{SETUP_REF}")
    code, _h, page = _open(app, f"/records/{SETUP_REF}", "olivia-owner")
    assert code == 200 and _part(page, "aside") == ["Work", "Your work", "Spaces", "Setup"]
    assert 'class="nav on" href="/records/Setup/setup"' in page
    code, _h, page = _open(app, "/your-work", "olivia-owner")   # still there, for what waits for them
    assert code == 200 and _part(page, "aside") == ["Work", "Your work", "Spaces", "Setup"] and "Your board" not in page


def test_setup_says_what_to_do_next_until_it_is_done(start):
    hub, app = start(*NAMED)

    def steps():
        page = _open(app, f"/records/{SETUP_REF}", "olivia-owner")[2]
        card = re.search(r'<section class="card get-set-up".*?</section>', page, re.S)
        return re.findall(r'<li><a href="([^"]+)">', card[0]) if card else []
    assert steps() == ["/modules", "/team/new", "/records/Space/new"]
    hub.db.set_setting("modules", ["spaces", "tasks"])
    assert steps() == ["/team/new", "/records/Space/new"]
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    assert steps() == ["/records/Space/new"]
    assert 'class="card get-set-up"' not in _open(app, f"/records/{SETUP_REF}", "sam")[2]
    hub.records.create("Space", {"name": "North field"})
    assert steps() == []


def test_board_work_and_records_come_with_the_first_record(start):
    hub, app = start(*NAMED)
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    assert _part(_open(app, "/", "sam")[2], "aside") == ["Work", "Your work", "Spaces", "Setup"]   # who sets nothing up starts at their work
    (space,) = [t for t in hub.space_types() if t not in hub.setup_types()]
    hub.records.create(space, {"name": "North field"})
    code, _h, page = _open(app, "/", "olivia-owner")
    assert code == 200 and _part(page, "aside")[:4] == ["Work", "Your work", "Board", "All work"] and "All records" in _part(page, "aside")


def test_an_organization_from_an_overlay_keeps_its_sidebar_with_setup_added(start):
    _hub, app = start("--overlay", station.NAME)
    code, _h, page = _open(app, "/", "olivia-owner")
    side = _part(page, "aside")
    assert code == 200 and side[:4] == ["Work", "Your work", "Board", "All work"] and "All records" in side
    assert side.count("Setup") == 1 and side[side.index("Setup") - 2] == "Spaces"   # beside the list of the other spaces ("S" between is its mark)
    assert 'class="card get-set-up"' not in _open(app, f"/records/{SETUP_REF}", "olivia-owner")[2]
