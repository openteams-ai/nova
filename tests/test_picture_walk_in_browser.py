"""A picture from the words that ask for it to its move to another space (#511), walked in headless Chrome over the running app, wide and on a
phone: asked for in words and saved, its code and what it reads looked at, approved, made a tab of its space and of one that lists it, and
moved, with the question asked first. Liam, who may open neither the space it begins in nor the one it ends in, is shown nothing of it. The
agent's model is a scripted stand-in."""
import json
import os

import pytest

from conftest import M, private
from nova import drawing_agent, models, pictures, schema
from nova.agents.runner import AgentRunner, LocalClient
from sealed_world import inside
from test_change_in_place_in_browser import sideways
from test_pictures import CODE
from test_space_pictures import Spaces
from test_space_views_in_browser import opened

pytestmark = pytest.mark.integration   # it needs a browser

AGENT = "scribe-agent"
TITLE = "Errands at a glance"
DRAWN = {"title": TITLE, "data": [{"query": "type = Errand ORDER BY title", "columns": "record"}], "chart": "", "code": CODE}
FRAME = "document.querySelector('.picture iframe') && !document.querySelector('.picture [data-box] button')"
SHOWN = "[...document.querySelectorAll('.picture [data-pane]')].filter((p) => !p.hidden).map((p) => p.dataset.pane)"
PANE = "document.querySelector('.picture [data-pane={0}]').innerText"


def draws(hub) -> None:
    """The agent gets the skill, and does what it was asked to draw."""
    row = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"skills": [*M(hub, AGENT)["profile"]["skills"], drawing_agent.SKILL]})
    hub.approve_agent_profile(M(hub, "amara"), AGENT, row["version"])


def work(hub) -> None:
    client = LocalClient(hub, AGENT)
    whole = client.inbox
    client.inbox = lambda: [i for i in whole() if (i.get("output") or {}).get("drawing_for")]
    assert AgentRunner(client, models.ModelGateway(hub, standins={drawing_agent.SKILL: lambda ctx: dict(DRAWN)}), lambda *a: None).work_once()


def loaded(d, click: str) -> None:
    d.click(click)
    d.chrome.event("Page.loadEventFired")


def shot(d, window, name: str) -> None:
    """A picture of the page, where NOVA_TEST_SHOTS names a folder for them. Nothing of the page runs off its side."""
    assert sideways(d) <= 0, name
    if shots := os.environ.get("NOVA_TEST_SHOTS"):
        d.screenshot(f"{shots}/walk-{window[0]}-{name}.png")


def rectangles(d) -> int:
    d.until(FRAME)
    d.until("document.querySelector('.picture iframe').getBoundingClientRect().height > 0")
    return sum(n["nodeName"] == "rect" for n in inside(d.chrome, d.tab))


@pytest.mark.parametrize("window", [(1440, 900), (390, 844)], ids=["wide", "phone"])
def test_a_picture_from_words_to_its_move(hub, window):
    world = Spaces(hub)
    draws(hub)
    website, fair = world.website, world.fair
    private(hub, website, ["rana", "amara"])
    summer = private(hub, world.make("Space", name="Summer"), ["rana", "amara"])
    rana = M(hub, "rana")

    # it is described, drawn for whoever asked, and saved
    with opened(hub, f"/records/{website}/draw", window, who="rana") as d:
        d.until("document.querySelector('textarea[name=words]')")
        d.run("document.querySelector('textarea[name=words]').value = 'Each errand as a box'")
        loaded(d, "button[value=ask]")
        d.until("document.querySelector('[data-asked]')")
        shot(d, window, "1-asked")
        work(hub)
        d.until("document.querySelector('button[value=save]')")   # the page asks by itself, and opens again
        assert rectangles(d) == 1   # one errand is kept in Website
        shot(d, window, "2-drawn")
        loaded(d, "button[value=save]")
        ref = d.run("location.pathname").removeprefix("/records/")
        assert hub.read_record(rana, ref)["title"] == TITLE and rectangles(d) == 1

        # its code and what it reads are there to be seen
        d.click(".pic-tabs [value=code]")
        assert d.run(SHOWN) == ["code"] and "function draw" in d.run(PANE.format("code"))
        shot(d, window, "3-code")
        d.click(".pic-tabs [value=data]")
        assert d.run(SHOWN) == ["data"] and "Write the pages" in d.run(PANE.format("data"))
        shot(d, window, "4-data")
    drawing = schema.ref_of(hub.read_record(rana, ref)["drawing"])

    # its writer sends the code for approval, and a policy owner reads it and signs
    with opened(hub, f"/records/{drawing}", window, who="rana") as d:
        d.click(f"form[action='/records/{drawing}/move'] button.primary")
        d.until("!document.querySelector('input[name=to][value=review]')")
    with opened(hub, f"/records/{drawing}/move?to=in-force", window, who="amara") as d:
        d.until("document.querySelector('form button.primary')")
        assert "function draw" in d.run("document.querySelector('main').textContent")
        shot(d, window, "5-approve")
        d.click("input[name=_sign_ok]")
        loaded(d, "form[action$='/move'] button.primary")
    assert hub.read_record(rana, drawing)["status"] == "in-force"

    # a tab of its space, then listed by another one and a tab there too
    with opened(hub, f"/records/{ref}", window, who="rana") as d:
        d.click(".rec-menu > summary")
        d.click(f".rec-menu a[href='/records/{ref}/tab']")
        d.until("document.querySelector('dialog[open] input[name=name]')")
        loaded(d, "dialog[open] button.primary")
        assert rectangles(d) == 1
        shot(d, window, "6-tab")
    with opened(hub, f"/records/{ref}", window, who="rana") as d:
        d.click(f"a[href='/records/{ref}/spaces']")
        d.until("document.querySelector('dialog[open] select[name=space]')")
        d.run(f"document.querySelector('dialog[open] select[name=space]').value = '{fair}'")
        loaded(d, "dialog[open] button.primary")
        d.click(".rec-menu > summary")
        d.click(f".rec-menu a[href='/records/{ref}/tab']")
        d.until("document.querySelector('dialog[open] input[name=name]')")
        d.run("document.querySelector('dialog[open] input[name=name]').value = 'Errands next door'")
        loaded(d, "dialog[open] button.primary")
        assert d.run("location.pathname") == f"/records/{fair}" and rectangles(d) == 1
        shot(d, window, "7-listed-tab")

    def nothing_for_liam(step: str) -> None:
        with opened(hub, f"/records/{fair}", window, who="liam") as d:
            d.until("document.querySelector('main h1')")
            page = d.run("document.documentElement.innerHTML")
            assert not [x for x in (TITLE, "Errands next door", ref, "Write the pages") if x in page], step
            shot(d, window, step)
        with opened(hub, f"/records/{ref}", window, who="liam") as d:
            page = d.run("document.documentElement.innerHTML")
            assert TITLE not in page and "function draw" not in page, step

    nothing_for_liam("8-liam-before")

    # moved: the question first, and nothing has moved until it is answered
    with opened(hub, f"/records/{ref}?edit=1", window, who="rana") as d:
        d.until("document.querySelector('[name=owned_by]')")
        d.run(f"(() => {{ const f = document.querySelector('[name=owned_by]'); f.value = '{summer}'; f.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()")
        d.run("document.querySelector('[name=owned_by]').form.requestSubmit()")
        d.until("document.querySelector('.move-asks')")
        said = d.run("document.querySelector('.move-asks').innerText")
        for line in ("Whoever may open the picture “Errands at a glance” in Summer sees", "It draws what is kept in Summer from then on.",
                     "“Spring fair” lists it too, and goes on showing it, to those alone who may open it in Summer.",
                     "It is on a tab of “Website”, which shows it only while “Website” lists it.", "can open it"):
            assert line in said, said
        assert pictures.home(hub.record_type("SpacePicture"), hub.read_record(rana, ref)) == website
        d.run("document.querySelector('.move-asks').scrollIntoView()")
        shot(d, window, "9-asked")
        loaded(d, "form:has(.move-asks) button.primary")
    assert pictures.home(hub.record_type("SpacePicture"), hub.read_record(rana, ref)) == summer
    assert [v.title for v in hub.views_of_space(rana, website) if not v.generated] == []

    # it draws what Summer holds, there and where it is listed, and Liam still has nothing of it
    with opened(hub, f"/records/{fair}?tab=view-errands-next-door", window, who="rana") as d:
        d.until("document.querySelector('main .picture')")
        d.run("document.querySelector('.picture .pic-tabs [value=data]').click()")
        assert "Write the pages" not in d.run("document.querySelector('main .picture').textContent")
        shot(d, window, "10-moved")
    nothing_for_liam("11-liam-after")
    assert json.dumps([v.id for v in hub.views_of_space(M(hub, "liam"), fair)]).count("errands") == 0
