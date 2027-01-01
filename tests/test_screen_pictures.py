"""A picture on a record's page (issue #511, ``nova/screen_widgets.py``): ``{"widget": "picture", "picture": "Sketch/<id>"}`` on a screen
that is shown, as on a view. It draws what is kept in its own space. A Plan is read by everyone, a Sketch by Amara and Liam, not by Rana or
Jo: whoever may not open it gets nothing in its place, no text of the screen tells them which it is, and they neither name one nor take it
off by changing the screen otherwise."""
import json
import re

import pytest

import specs
from conftest import M
from nova import mcp_setup, schema
from nova.hub import Invalid
from test_picture_tab import SAID, Tabs, tells
from yard_world import at
from test_screen_canvas import checked, in_force, opened, saves
from test_screens import put, refused
from test_view_records import get, page

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

ORCHARD = {"id": "Orchard", "label": "Orchard", "plural": "Orchards", "key": "ORCH", "scheme": "workshop-visits", "title": "{name}", "owner": ["Space"],
           "field": [{"name": "name", "label": "Name", "type": "string", "required": True}]}


def by_amara(hub, doc) -> None:
    """A screen in force that only somebody who may open its pictures can propose: Amara's, approved by Rana."""
    hub.approve(M(hub, "rana"), "screen", doc["id"], hub.propose("screen", M(hub, "amara"), json.dumps(doc))["version"])


def screen(*entries, sid="orchard-page", **more) -> dict:
    return {"id": sid, "title": "Orchard", "for": "Orchard", "shows": True, "tab": [{"label": "Main", "fields": ["name", *entries]}], **more}


class Orchards(Tabs):
    """The two spaces and their pictures, and an orchard whose page has ``self.ref``, a Sketch of the Spring fair."""

    def __init__(self, hub):
        super().__init__(hub)
        put(hub, "type", ORCHARD)
        self.ref = self.picture(self.fair, "Sketch")
        self.entry = {"widget": "picture", "title": "Our secret plan", "picture": self.ref, "version": 1}

    def shown(self, *entries, under: str = "view") -> str:
        """The screen put in force and given the type under ``under``, and an orchard: its address."""
        by_amara(self.hub, screen(*entries))
        put(self.hub, "type", {**ORCHARD, "screens": {under: "orchard-page"}})
        return f"Orchard/{self.hub.create_record(M(self.hub, 'amara'), 'Orchard', {'name': 'Gagnon Orchard', 'owned_by': at(self.website)})['id']}"

    def seen(self, ref: str, who: str) -> tuple[str, str]:
        """``(the page, its policy)`` of the record for ``who``."""
        code, headers, body = self.app.handle("GET", f"/records/{ref}", {"cookie": f"nova_as={who}"}, b"")
        assert code == 200, body[-2000:]
        return body.decode()[body.decode().index("<main"):], headers.get("Content-Security-Policy", "")

    def stored(self, sid="orchard-page", status="active") -> list:
        row = next(v for v in self.hub.definition_versions("screen", sid) if v["status"] == status)
        return json.loads(row["source"])["tab"][0]["fields"]

    def told(self, who: str, sid="orchard-page") -> dict:
        got = mcp_setup.run(self.hub, M(self.hub, who), "setup_read", {"kind": "screen", "id": sid})
        return json.loads(got["text"])


@pytest.fixture
def orchards(hub):
    return Orchards(hub)


# ------------------------------------------------------------------ drawn
def test_the_page_draws_it_from_its_own_space_for_who_may_open_it_and_nothing_for_others(orchards):
    rec = orchards.shown(orchards.entry)
    mine, policy = orchards.seen(rec, "amara")
    assert f'data-picture="{orchards.ref}"' in mine and f'<a href="/records/{orchards.ref}">Our secret plan</a>' in mine
    assert "Book the hall" in mine and "Write the pages" not in mine   # the Spring fair's, whatever the page is of
    assert mine.count("Some records may not be shown.") == 1   # the picture says it, and the page not once more
    assert "frame-src 'self'" in policy and "/static/viewport.js" in mine
    theirs, policy = orchards.seen(rec, "rana")
    assert "Gagnon Orchard" in theirs and tells(theirs, orchards) == []
    assert "scr-listed" not in theirs and "data-picture" not in theirs and "frame-src 'self'" not in policy


def test_it_is_drawn_on_a_card_beside_the_page_too(orchards):
    hub = orchards.hub
    entry = {k: v for k, v in orchards.entry.items() if k != "version"}
    by_amara(hub, screen(entry, sid="orchard-side", tab=[{"label": "Beside", "fields": [entry]}]))
    spec = f"{specs.SCREENS}/standard"
    rows = hub.records.read(*spec.split("/")).get("screens") or []
    specs.change(hub, spec, screens=[*rows, {"type": "Orchard", "action": schema.BESIDE, "screen": "orchard-side"}])
    specs.approve(hub, spec)
    rec = f"Orchard/{hub.create_record(M(hub, 'amara'), 'Orchard', {'name': 'Gagnon Orchard', 'owned_by': at(orchards.website)})['id']}"
    mine, policy = orchards.seen(rec, "amara")
    assert re.search(r'<section class="side-block">.{0,300}Our secret plan', mine, re.S) and "frame-src 'self'" in policy
    theirs, _ = orchards.seen(rec, "rana")
    assert "side-block" not in theirs and tells(theirs, orchards) == []


# ------------------------------------------------------------------ what the screen's text tells
def test_every_way_to_the_screen_s_text_leaves_out_which_picture_it_is(orchards):
    hub = orchards.hub
    rec = orchards.shown(orchards.entry)
    changed = screen({**orchards.entry, "title": "Our secret plan, again"})
    proposed = hub.propose("screen", M(hub, "amara"), json.dumps(changed))["version"]
    theirs = hub.keep_draft(M(hub, "liam"), "screen", json.dumps(screen(orchards.entry, summary="Liam's")))["version"]
    ref = hub.definition_ref("screen", "orchard-page")
    ways = {
        "its page": lambda who: page(orchards.app, "/define/screens/orchard-page", who),
        "its record": lambda who: page(orchards.app, f"/records/{ref}", who),
        "its history": lambda who: page(orchards.app, f"/records/{ref}?tab=history", who),
        "its text": lambda who: page(orchards.app, "/define/screens/orchard-page/edit?as=json", who),
        "its canvas": lambda who: page(orchards.app, "/define/screens/orchard-page/edit", who),
        "the chat's": lambda who: json.dumps([mcp_setup.run(hub, M(hub, who), "setup_read", {"kind": "screen", "id": "orchard-page", **v})
                                              for v in ({}, {"version": 1}, {"version": proposed})]),
        "another's draft, carried on": lambda who: page(orchards.app, f"/define/screens/orchard-page/edit?as=json&draft={theirs}", who),
        "the record of the page": lambda who: orchards.seen(rec, who)[0]}
    for way, read in ways.items():
        assert tells(read("rana"), orchards) == [], way
    for way in ("its page", "its text", "its canvas", "the chat's", "another's draft, carried on"):
        assert SAID in ways[way]("rana"), way
        assert orchards.ref in ways[way]("amara") and SAID not in ways[way]("amara"), way


def test_a_change_proposed_with_others_tells_each_reader_by_what_they_may_open(orchards):
    hub = orchards.hub
    orchards.shown(orchards.entry)
    items = [{"kind": "screen", "id": "orchard-page", "source": json.dumps(screen({**orchards.entry, "width": 6}))},
             {"kind": "type", "id": "Orchard", "source": json.dumps({**ORCHARD, "label": "Grove", "screens": {"view": "orchard-page"}})}]
    tid = hub.propose_together(M(hub, "amara"), items, "wider")["together"]
    seen = lambda who: page(orchards.app, f"/define/together/{tid}", who)
    assert orchards.ref in seen("amara")
    assert tells(seen("rana"), orchards) == [] and SAID in seen("rana")   # (worked out once for all who may, never handed to one who may not)
    assert orchards.ref in seen("amara")


# ------------------------------------------------------------------ changing the screen
def test_who_may_not_open_it_changes_the_screen_round_it_and_it_stays(orchards):
    hub, rana = orchards.hub, M(orchards.hub, "rana")
    orchards.shown(orchards.entry)
    text = orchards.told("rana")
    name, closed = text["tab"][0]["fields"]
    assert closed == {"widget": "picture", "title": SAID, "closed": closed["closed"]} and re.fullmatch("[0-9a-f]{16}", closed["closed"])
    moved = {**text, "tab": [{"label": "Main", "fields": [{**closed, "width": 6}, name]}]}
    kept = [{**orchards.entry, "width": 6}, "name"]
    assert not mcp_setup.run(hub, rana, "setup_check", {"kind": "screen", "id": "orchard-page", "text": json.dumps(moved)}).get("problems")
    hub.keep_draft(rana, "screen", json.dumps(moved))
    assert orchards.stored(status="draft") == kept
    got = checked(hub, opened(hub, "orchard-page", query="?for=Orchard")["doc"], "orchard-page", "Orchard")   # her draft, on the canvas
    assert got["problems"] == [] and not tells(json.dumps(got), orchards) and "It stays as it is." in json.dumps(got["widgets"])
    code, _, said = saves(hub, screen="orchard-page", **{"for": "Orchard"}, source=got["source"], note="wider")
    assert code == 303, said[:2000]
    assert orchards.stored(status="proposed") == kept
    hub.propose("screen", rana, json.dumps(screen()), note="taken off")
    assert orchards.stored(status="proposed") != kept   # and it is theirs to take off


def test_it_is_kept_when_proposed_with_others(orchards):
    hub, rana = orchards.hub, M(orchards.hub, "rana")
    orchards.shown(orchards.entry)
    items = [{"kind": "screen", "id": "orchard-page", "source": json.dumps(orchards.told("rana"))},
             {"kind": "type", "id": "Orchard", "source": json.dumps({**ORCHARD, "label": "Grove", "screens": {"view": "orchard-page"}})}]
    hub.propose_together(rana, items, "renamed")
    assert orchards.stored(status="proposed") == ["name", orchards.entry]


def test_nobody_names_a_picture_they_may_not_open(orchards):
    hub, rana = orchards.hub, M(orchards.hub, "rana")
    orchards.shown(orchards.entry)
    closed = orchards.told("rana")["tab"][0]["fields"][1]
    new = lambda entry, sid="rana-page": json.dumps(screen(entry, sid=sid))
    nothing = {"widget": "picture", "picture": "Sketch/no-such-one"}
    named = {"widget": "picture", "picture": orchards.ref}   # (the address is known to her, and the version she names is not on any screen)
    wrong = [new(named), new(nothing), new({**closed, "closed": "0" * 16}, "orchard-page"), new({**closed, "title": "Mine"}, "orchard-page"),
             new({**closed, "version": 2}, "orchard-page"), new(closed)]
    said = []
    for text in wrong:
        for write in (lambda t: hub.propose("screen", rana, t), lambda t: hub.keep_draft(rana, "screen", t)):
            with pytest.raises(Invalid) as no:
                write(text)
            said.append(" ".join(no.value.problems))
    assert "there is no picture" in said[0] and said[0].replace(orchards.ref, "?") == said[2].replace("Sketch/no-such-one", "?")
    assert all(SAID in s for s in said[4:])
    assert orchards.stored() == ["name", orchards.entry] and not hub.definition_versions("screen", "rana-page")
    # every other way to a write, or to the check before it
    with pytest.raises(Invalid):
        hub.propose_together(rana, [{"kind": "screen", "id": "rana-page", "source": new(named)},
                                    {"kind": "screen", "id": "rana-too", "source": new(nothing, "rana-too")}], "two")
    got = mcp_setup.run(hub, rana, "setup_check", {"kind": "screen", "id": "rana-page", "text": new(named)})
    assert any("there is no picture" in p for p in got["problems"]), got
    code, _, body = orchards.app.handle("POST", "/api/define/screens/check", {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin",
                                                                              "content-type": "application/json"},
                                        json.dumps({"source": new(named)}).encode())
    assert code == 200 and "there is no picture" in body.decode()
    got = checked(hub, None, "", "Orchard", source=new(named))
    assert any("there is no picture" in p for p in got["problems"]), got
    hub.propose("screen", M(hub, "amara"), new(named, "amara-page"))   # who may open it names it


def test_the_canvas_offers_the_pictures_one_may_open(orchards):
    plan = orchards.picture(orchards.website)
    orchards.shown(orchards.entry)
    offered = lambda who: {p["ref"] for p in opened(orchards.hub, "orchard-page", who, "?for=Orchard")["pictures"]}
    assert offered("amara") == {orchards.ref, plan} and offered("rana") == {plan}
    drawn = checked(orchards.hub, opened(orchards.hub, "orchard-page", "amara", "?for=Orchard")["doc"], "orchard-page", "Orchard", "amara")
    assert "Our secret plan" in json.dumps(drawn["widgets"]) and "Book the hall" in json.dumps(drawn["widgets"])


def test_the_screen_in_force_lists_its_widgets_by_kind_among_its_fields(orchards):
    orchards.shown({**orchards.entry, "title": "Our secret plan"})
    for who in ("amara", "rana"):
        got = page(orchards.app, "/define/screens/orchard-page", who).partition("<h2>In force: v")[2].partition("<h2>Where it is used</h2>")[0]
        assert "<li>Picture" in got and "<li><code>name</code>" in got and "Our secret plan" not in got, who


def test_how_a_picture_is_written(orchards):
    put(orchards.hub, "screen", screen())
    wrong = {"say which picture it shows": {"widget": "picture"},
             "version is which version": {**orchards.entry, "version": "two"},
             "has no key 'type'": {**orchards.entry, "type": "Orchard"},
             "has no key 'where'": {**orchards.entry, "where": "record.name = 'x'"}}
    for words, entry in wrong.items():
        assert any(words in p for p in refused(orchards.hub, "screen", screen(entry))), words
    assert any("shows" in p for p in refused(orchards.hub, "screen", {**screen(orchards.entry), "shows": False}))
