"""The test of #789: somebody who has only taken the lessons sets their example up in an empty Nova, and it works.

The organization is one ``nova init`` makes with nothing in it but its first owner. Each lesson of "Set up Nova" is then done in it in
headless Chrome, its own steps on Nova's own pages, by the names and words the lessons say (``scripts/lessons/record.py``,
``do_steps``); "Make groups and people" twice, as it says to, for the caretakers and then the coordinators. Between the lessons the owner
does what the lessons say in words: they approve each change on its page, alone, as nobody else here can. The lesson "Approve a change"
is not walked: it is a second approver's, and an empty Nova has none."""
import html
import json
import re
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest

from chrome_helper import chrome_tab, find_chrome
from live_page import _serving
from nova import cli, learn
from nova.hub import Hub
from nova.web.server import App, make_handler
from test_lessons import record

pytestmark = pytest.mark.integration
OWNER = "david-wilson"
GROUPS_LESSON = "make-groups-and-people"
# "Make a group for the coordinators the same way": the lesson's own steps, with their names in place of the caretakers'
COORDINATORS = (("Caretakers", "Coordinator"), ("Michael Roy", "Sarah Martin"), ("Repairs what is broken.", "Runs the centre."))

class Nova:
    """The organization as a person has it: its pages in Chrome for the lessons' steps, and the same pages' forms."""

    def __init__(self, hub, url: str, app: App, last: list):
        self.hub, self.url, self.app, self.last = hub, url, app, last
        self.lessons = {x.id: x for x in learn.in_folder(learn.HERE)}

    def ask(self, path: str, form: dict | None = None, who: str = OWNER) -> tuple[int, dict, str]:
        head = {"cookie": f"nova_as={who}", "host": "nova", "sec-fetch-site": "same-origin"}
        if form is not None:
            head["content-type"] = "application/x-www-form-urlencoded"
        code, got, body = self.app.handle("POST" if form is not None else "GET", path, head, urlencode(form or {}, doseq=True).encode())
        return code, got, body.decode()

    def send(self, path: str, form: dict, who: str = OWNER) -> str:
        """A form sent, and taken: the page it leads to."""
        code, got, body = self.ask(path, form, who)
        assert code == 303, (path, code, re.sub("<[^>]+>", " ", body.partition("<main")[2])[:600])
        return got["Location"]

    def approve_alone(self, path: str) -> None:
        """On a change's page, what the lessons say for whoever is the only one who can approve: say why, press "Approve alone"."""
        page = self.ask(path)[2]
        found = re.search(r'<form method="post" action="([^"]*)" class="card alone-form">(.*?)</form>', page, re.S)
        assert found and "Approve alone" in found[2], f"no Approve alone on {path}"
        hidden = {k: html.unescape(v) for k, v in re.findall(r'type="hidden" name="([^"]*)" value="([^"]*)"', found[2])}
        self.send(found[1], {**hidden, "alone": "I am the only one here who may approve."})

    def take(self, lid: str, instead: tuple = ()) -> None:
        """The lesson done; ``instead``: ``(as written, as done)`` of what its steps type and press."""
        it = self.lessons[lid]
        for old, new in instead:
            it = replace(it, steps=tuple(json.loads(json.dumps(x).replace(old, new)) for x in it.steps))
        with chrome_tab(self.url + "/", cookie=("nova_as", OWNER), window=record.WIDE) as (_chrome, _tab, run):
            record.do_steps(it, run, [0], self.last)
            run("new Promise((go) => setTimeout(go, 700))")   # what the last step sent has arrived

    def named(self, rtype: str, name: str) -> str:
        return next(r["id"] for r in self.hub.search_records(self.hub.member(OWNER), rtype, limit=None) if r.get("name") == name)


@pytest.fixture
def nova(tmp_path, monkeypatch):
    if not find_chrome():
        pytest.skip("no headless Chrome found")
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "init", "--name", "Maple Street Community Centre", "--timezone", "America/Toronto",
              "--owner", "David Wilson"])
    hub = Hub(tmp_path / "state")
    app, last = App(hub, dev=True), [0.0]
    answer = app.handle

    def noted(method, path, headers, body, **kw):
        got = answer(method, path, headers, body, **kw)
        if not record.NOW_AND_THEN.match(path):
            last[0] = time.monotonic()
        return got
    app.handle = noted
    with _serving(make_handler(app)) as url:
        yield Nova(hub, url, app, last)


def test_the_lessons_set_up_their_example_in_an_empty_nova(nova):
    hub = nova.hub
    assert [m["id"] for m in hub.members()] == [OWNER] and not hub.record_type("Repair")
    nova.take("how-nova-fits")
    nova.take(GROUPS_LESSON)
    nova.take(GROUPS_LESSON, instead=COORDINATORS)
    groups = {m["id"]: m["roles"] for m in hub.members("person")}
    assert groups["michael-roy"] == ["caretakers"] and groups["sarah-martin"] == ["coordinator"]

    nova.take("make-a-record-type")
    nova.approve_alone("/define/types/Repair")
    kept = lambda: {r["workflow_id"] for r in hub.db.workflow_versions.find({}, fields=["workflow_id"])}  # noqa: E731
    before = kept()
    nova.take("make-a-workflow")
    (flow,) = kept() - before
    assert flow == "repair"   # made from the title the lesson gives it
    nova.approve_alone(f"/workflows/{flow}")
    nova.take("make-a-screen")
    nova.approve_alone("/define/screens/repair-screen")
    for lid in ("say-what-a-space-holds", "say-how-it-works", "say-what-people-fill-in", "say-who-may", "put-them-together"):
        nova.take(lid)
    nova.approve_alone(f"/specification-sets/{nova.named('SpaceSpecification', 'Repairs')}")
    nova.take("make-a-space")
    nova.take("start-the-work")
    # "Whoever approves it first says what happens to the repairs that are there already"
    nova.send(f"/workflows/{flow}/2/records", {"records": "leave"})
    nova.approve_alone(f"/workflows/{flow}")
    nova.take("make-a-dashboard")

    def repairs() -> dict:
        return {r["what"]: r for r in hub.search_records(hub.member(OWNER), "Repair", limit=None)}
    assert set(repairs()) == {"The back door does not close"}
    monday = datetime(2030, 10, 7, 12, 5, tzinfo=timezone.utc)   # 8:05 at the centre
    hub.engine.tick(monday - timedelta(days=1))
    hub.engine.tick(monday)
    assert set(repairs()) == {"The back door does not close", "Weekly safety check"}

    door = repairs()["The back door does not close"]

    def state() -> str:
        return hub.records.read("Repair", door["id"])["status"].rpartition("/")[2]

    def press(who: str, button: str) -> None:
        """The button of that name on the repair's page, as ``who``, and "Michael" wherever the dialog it opens asks who."""
        page = nova.ask(f"/records/Repair/{door['id']}", who=who)[2]
        if link := re.search(rf'href="([^"]*)"[^>]*data-modal[^>]*>\s*{button}', page):
            page = nova.ask(html.unescape(link[1]), who=who)[2]
        for action, inside in re.findall(r'<form method="post" action="([^"]*)"[^>]*>(.*?)</form>', page.partition("<main")[2], re.S):
            if re.search(rf">\s*{button}", inside):
                given = {k: html.unescape(v) for k, v in re.findall(r'type="hidden" name="([^"]*)" value="([^"]*)"', inside)}
                given |= {k: "michael-roy" for k in re.findall(r'<select name="(assign:[^"]*)"', inside)}
                given |= {k: "The door still sticks." for k in re.findall(r'<textarea name="([^"]*)"', inside)}   # why, where it asks
                nova.send(action, given, who)
                return
        raise AssertionError(f"{who} has no button {button}: {re.sub('<[^>]+>', ' ', page.partition('<main')[2])[:900]}")
    assert state() == "reported"
    press("michael-roy", "I have it")
    assert state() == "being-repaired"
    press("michael-roy", "Repaired")
    assert state() == "checked"
    press("sarah-martin", "Not fixed yet")
    assert state() == "being-repaired"

    space = nova.named("Space", "Repairs")
    view = nova.ask(f"/records/Space/{space}?tab=view-repairs")[2]
    shown = re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", view.partition("<main")[2]))
    assert "Open repairs 2 Where they stand" in shown and "Being repaired 1" in shown and "Reported 1" in shown, shown[shown.find("Open repairs") - 100:][:600]
