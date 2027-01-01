"""A screen a type of an organization draws in its own text is a screen of its own too, named in the screen specifications (#766):
the text stays what is read, and every form and page is drawn as it was."""
import json
from pathlib import Path

import pytest

import specs
from conftest import M, snapshot_hub, workshop_overlay
from nova import screen_rows
from nova.hub import Hub
from nova.schema import move_row
from nova.screens import row_asked
from nova.store import Store
from test_check_together import in_force
from test_module_added_pages import _get
from test_store_batch import WRITES, Trips

PACKS = Path(__file__).resolve().parent / "packs"
STANDARD = "ScreenSpecification/standard"
DRAWING = {"id": "Drill", "label": "Drill", "plural": "Drills", "scheme": "workshop-service", "title": "{words}", "owner": ["Space"],
           "field": [{"name": "words", "label": "Words", "required": True}, {"name": "size", "label": "Size"},
                     {"name": "colour", "label": "Colour"}],
           "screen": [{"id": "drill", "on": ["create", "edit"], "fields": ["words", "size", "owned_by"]}]}
WIDER = {**DRAWING, "field": [*DRAWING["field"], {"name": "maker", "label": "Maker", "required": True}],
         "screen": [{"id": "drill", "on": ["create", "edit"], "fields": ["words", "maker", "owned_by"]}]}


def shown(hub) -> dict:
    """Every screen and every move's questions of every type, as they are shown."""
    out = {}
    for tid, rt in sorted(hub.record_types().items()):
        for name in hub.screen_names(rt):
            out[tid, name] = (sc := hub.screen_for(rt, name)) and [t for t in sc.tabs if t["fields"] or t.get("widgets")]
        for n, t in enumerate((rt.lifecycle or {}).get("transition") or ()):
            out[tid, "move", n] = {k: t.get(k) for k in ("asks", "tabs", "fill", "edits")}
    return out


def named(hub, ref=STANDARD, tid="Drill") -> list[tuple]:
    return sorted((r["action"], r["screen"]) for r in hub.records.read(*ref.split("/")).get("screens") or () if r["type"] == tid)


def words(hub, name: str, rec=None) -> list[str]:
    sc = hub.screen_for(hub.record_type("Drill"), name, rec)
    return sc and sc.fields


@pytest.mark.parametrize("pack, drawn", [("flows", False), ("neutral", False), ("office", False), ("sailing-school", True),
                                         ("station", False), ("workshop", True)])
def test_every_form_and_page_of_the_test_organizations_is_drawn_as_before(monkeypatch, pack, drawn):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    path = workshop_overlay() if pack == "workshop" else str(PACKS / pack)
    real = screen_rows.follow
    monkeypatch.setattr(screen_rows, "follow", lambda hub: None)
    hub = snapshot_hub(f"drawn-{pack}", path, lambda h: h.install(path))
    before = shown(hub)
    assert hub.db.get_setting(screen_rows.MADE) is None
    monkeypatch.setattr(screen_rows, "follow", real)
    hub.keep_own_types()
    assert bool(hub.db.get_setting(screen_rows.MADE)) is drawn and not hub.db.get_setting(screen_rows.LEFT)
    assert shown(hub) == before
    track = hub.track.head()
    hub.keep_own_types()
    assert hub.track.head() == track


@pytest.fixture
def shop(hub):
    specs.lending(hub)
    in_force(hub, ("type", DRAWING))
    return hub


def test_the_screen_is_named_in_standard_and_follows_what_the_type_draws(shop):
    assert named(shop) == [("create", "drill-create"), ("edit", "drill-edit")]
    in_force(shop, ("type", WIDER))   # (a required field more: the old screen would not do, and isn't in the way)
    assert words(shop, "create") == ["words", "maker", "owned_by"] == shop.screen("drill-create").fields


def test_a_screen_somebody_edited_is_shown_as_they_left_it_and_is_not_written_again(shop):
    mine = {**json.loads(shop.screen("drill-create").source), "tab": [{"fields": ["words", "colour", "owned_by"]}]}
    shop.approve(M(shop, "amara"), "screen", "drill-create", shop.propose("screen", M(shop, "rana"), json.dumps(mine))["version"])
    assert words(shop, "create") == ["words", "colour", "owned_by"] and words(shop, "edit") == ["words", "size", "owned_by"]
    in_force(shop, ("type", {**DRAWING, "screen": [{"id": "drill", "on": ["create", "edit"], "fields": ["words", "owned_by"]}]}))
    assert words(shop, "create") == ["words", "colour", "owned_by"] and words(shop, "edit") == ["words", "owned_by"]


def test_a_screen_that_a_line_gives_to_something_else_is_not_written_again(shop):
    own = specs.approve(shop, specs.draft(shop, specs.SCREENS, name="Shed screens", screens=[
        {"type": "Drill", "action": "edit", "screen": "drill-create"}], record_specification={"reference": specs.STD}))
    in_force(shop, ("type", {**DRAWING, "screen": [{"id": "drill", "on": ["create", "edit"], "fields": ["words", "owned_by"]}]}))
    assert shop.screen("drill-create").fields == ["words", "size", "owned_by"] and words(shop, "create") == ["words", "owned_by"]
    assert ("edit", "drill-create") in named(shop, own)


def test_other_specifications_are_given_what_is_shown_there_today(hub):
    specs.lending(hub)
    records = specs.approve(hub, specs.draft(hub, specs.RECORDS, name="Shed's own"))
    own = specs.approve(hub, specs.draft(hub, specs.SCREENS, name="Shed screens", record_specification={"reference": records}))
    in_force(hub, ("type", DRAWING))
    assert named(hub, own) == [("create", "drill-create"), ("edit", "drill-edit")] == named(hub)


def test_what_the_text_takes_off_the_type_is_off_its_forms_unless_somebody_edited_the_screen(shop):
    mine = {**json.loads(shop.screen("drill-edit").source), "tab": [{"fields": ["words", "colour", "owned_by"]}]}
    shop.approve(M(shop, "amara"), "screen", "drill-edit", shop.propose("screen", M(shop, "rana"), json.dumps(mine))["version"])
    in_force(shop, ("type", {k: v for k, v in DRAWING.items() if k != "screen"}))
    assert named(shop) == [("edit", "drill-edit")] and words(shop, "create") is None
    assert words(shop, "edit") == ["words", "colour", "owned_by"]


def noted(hub) -> None:
    """A drill draws its forms and a screen no action has, Standard gives that one name and a change to a screen a person wrote,
    and a space's own specification says neither."""
    specs.lending(hub)
    records = specs.approve(hub, specs.draft(hub, specs.RECORDS, name="Shed's own"))
    own = specs.approve(hub, specs.draft(hub, specs.SCREENS, name="Shed screens", record_specification={"reference": records}))
    drawing = {**DRAWING, "screen": [*DRAWING["screen"], {"id": "note", "fields": ["words"]}]}
    theirs = {"id": "theirs", "title": "Theirs", "for": "Drill", "tab": [{"fields": ["words", "colour", "owned_by"]}]}
    return own, drawing, theirs


def say(hub, own_screen, *rows) -> None:
    hub.approve(M(hub, "amara"), "screen", own_screen["id"], hub.propose("screen", M(hub, "rana"), json.dumps(own_screen))["version"])
    specs.change(hub, STANDARD, screens=[*(hub.records.read(*STANDARD.split("/")).get("screens") or ()),
                                   *({"type": "Drill", "action": a, "screen": own_screen["id"]} for a in rows)])
    specs.approve(hub, STANDARD)


@pytest.mark.parametrize("when", ["the screens are made", "the type draws them no more"])
def test_a_specification_that_says_nothing_is_given_what_is_shown_there(hub, monkeypatch, when):
    own, drawing, theirs = noted(hub)
    real = screen_rows.follow
    monkeypatch.setattr(screen_rows, "follow", lambda hub: None)
    in_force(hub, ("type", drawing))
    say(hub, theirs, "edit", "note")
    if when == "the screens are made":
        monkeypatch.setattr(screen_rows, "follow", real)
        hub.keep_own_types()
        made = "drill-note"
    else:
        was = screen_rows.drawn(hub)
        in_force(hub, ("type", {k: v for k, v in drawing.items() if k != "screen"}))
        with hub._definitions_change():
            screen_rows.carry(hub, was)
        made = None
    # a change is drawn there as the type drew it, whatever Standard says; another name is Standard's there
    got = dict(named(hub, own))
    assert got["note"] == "theirs" and got["edit"] != "theirs" and got["create"] != "theirs"
    assert made is None or got["edit"] == "drill-edit"
    assert hub.screen(got["edit"]).fields == ["words", "size", "owned_by"]
    assert dict(named(hub)) == {"create": got["create"], "edit": "theirs", "note": "theirs"}


def test_a_move_with_two_screens_the_type_drew_keeps_its_tabs_without_a_label(hub):
    specs.lending(hub)
    two = {**DRAWING, "screen": [*DRAWING["screen"], {"id": "one", "fields": ["size"]}, {"id": "two", "fields": ["colour"]}]}
    in_force(hub, ("type", two))

    def labels():
        rt = hub.record_type("Drill")
        got = {n: hub.screen(f"drill-{n}") for n in ("one", "two")}
        row = row_asked(rt, move_row([], "", by="anyone", label="", screens=["one", "two"]), got)
        return [(t["label"], t["fields"]) for t in row["tabs"]]
    assert labels() == [("", ["size"]), ("", ["colour"])]


def test_one_that_can_t_be_carried_exactly_is_left_as_it_is_and_said(shop, monkeypatch):
    monkeypatch.setattr(screen_rows.screensmod, "misfits", lambda rt, name, sc: ["it will not do"] if sc.id == "made" else [])
    made = shop.db.get_setting(screen_rows.MADE)
    shop.db.set_setting(screen_rows.MADE, {})
    shop.keep_own_types()
    assert not [k for k in shop.db.get_setting(screen_rows.MADE) if k.startswith("Drill ")]
    assert {k: v for k, v in shop.db.get_setting(screen_rows.LEFT).items() if k.startswith("Drill ")} == {"Drill create": "it will not do", "Drill edit": "it will not do"}
    assert made


def test_whoever_edits_the_text_reads_where_its_screens_are(shop):
    for address in ("/define/types/Drill", "/define/types/Drill/edit", "/define/types/Drill/edit?as=json"):
        page = _get(shop, "amara", address)
        assert "Where the screens in this text are now" in page and 'href="/define/screens/drill-create"' in page
        assert 'href="/define/screens/drill-create/edit"' in page and "make-screen" not in page
    mine = {**json.loads(shop.screen("drill-create").source), "tab": [{"fields": ["words", "colour", "owned_by"]}]}
    shop.approve(M(shop, "amara"), "screen", "drill-create", shop.propose("screen", M(shop, "rana"), json.dumps(mine))["version"])
    page = _get(shop, "amara", "/define/types/Drill")
    assert "edited since" in page and page.count("A change here is written into it") == 1
    assert "Where the screens in this text are now" not in _get(shop, "amara", "/define/types/LoanNote")


def test_the_id_of_a_screen_in_the_text_is_not_listed_as_a_screen_anybody_is_shown(shop):
    assert "drill" in shop.screen_names(shop.record_type("Drill"))   # (the text draws it for a new one and a change)
    for address in ("/define/types/Drill", f"/records/{STANDARD}"):
        page = _get(shop, "amara", address)
        assert "New screen for drill: new" in page or "New screen for drill: a new one" in page, address
        assert "New screen for drill: drill" not in page, address


def test_a_second_opening_of_a_converted_organization_writes_nothing_of_it_and_reads_a_few_rows(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    path = workshop_overlay()
    hub = snapshot_hub("drawn-again", path, lambda h: h.install(path))
    again = lambda: Hub(None, database=Store(hub.db.uri, hub.db.name))   # as a server that starts: what is installed is read
    again()
    made = hub.db.get_setting(screen_rows.MADE)
    assert len(made) > 10
    trips, real, during = Trips(monkeypatch), screen_rows.follow, []

    def follow(h):
        n = len(trips.log)
        real(h)
        during.append(trips.log[n:])
    monkeypatch.setattr(screen_rows, "follow", follow)
    kept = lambda: (hub.track.head(), len(list(hub.db.screen_versions.find({}))), len(list(hub.db.record_versions.find({}))),
                    hub.db.get_setting(screen_rows.MADE))
    before = kept()
    again()
    assert kept() == before
    # however many screens were made: which they are (twice), their texts in one query, and the modules' types in one
    assert during and all(len(log) <= 4 and not [o for o, _ in log if o in WRITES] for log in during), during
