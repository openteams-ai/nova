"""Pictures in spaces (modules/spaces, issue #511): the type the module ships, and what its form offers. What matters: a private space's
pictures are nobody else's to see, a picture draws what is kept where it is now, and no place is named to who may not open it."""
import html
import json
import re

import pytest

from conftest import M, private
import specs
from nova import acting, data_request, drawing_agent, drawings, mcp, pictures, specifications
from nova.hub import Denied, Invalid, member_ref
from nova.panel import Here
from nova.web.server import App
from test_module_added_pages import _get
from test_pictures import CODE
from yard_world import approved, at

ERRAND = """id = "Errand"
label = "Errand"
plural = "Errands"
key = "ERR"
scheme = "workshop-visits"
owner = ["Space"]
title = "{title}"
[[field]]
name = "title"
required = true
"""
LIST = {"query": "type = Errand ORDER BY title", "columns": "record"}


class Spaces:
    """Rana and Amara make spaces and pictures (the lists of ``spaces``), Liam sees them. Two open spaces with an errand each, one Amara keeps private."""

    def __init__(self, hub):
        self.hub = hub
        hub.authz.write([("group:document-controller", "member", member_ref(m)) for m in ("rana", "amara")])
        approved(hub, ERRAND)
        self.website, self.fair = self.make("Space", name="Website"), self.make("Space", name="Spring fair")
        self.quiet = private(hub, self.make("Space", name="Quiet plans", by="amara"), ["amara"])
        for title, space in (("Write the pages", self.website), ("Book the hall", self.fair), ("Buy the land", self.quiet)):
            self.make("Errand", by="amara", title=title, owned_by=at(space))

    def make(self, kind: str, *, by: str = "rana", **data) -> str:
        r = self.hub.create_record(M(self.hub, by), kind, {**(self.hub.space_defaults(kind) if kind == "Space" else {}), **data})
        return f"{r['resourceType']}/{r['id']}"

    def picture(self, space: str, *, by: str = "rana", **more) -> str:
        return self.make("SpacePicture", by=by, title="Errands", owned_by=at(space), data=[{**LIST, **more}])

    def drawn(self, who: str, ref: str) -> list | str:
        rec = self.hub.read_record(M(self.hub, who), ref)
        got = pictures.look(self.hub, M(self.hub, who), self.hub.record_type("SpacePicture"), rec)
        return got.answers[0].problem or [r["record"] for r in got.answers[0].rows]

    def form(self, who: str, path: str) -> str:
        return html.unescape(_get(self.hub, who, path))


@pytest.fixture
def spaces(hub):
    return Spaces(hub)


def test_a_space_offers_a_new_picture_to_who_may_make_one_and_holds_it(spaces):
    hub, new = spaces.hub, f"/records/SpacePicture/new?owned_by={spaces.website}"
    page = {who: spaces.form(who, f"/records/{spaces.website}") for who in ("rana", "liam")}
    assert new in page["rana"] and "New picture" in page["rana"] and "SpacePicture/new" not in page["liam"]
    assert f'href="/records/{spaces.website}/draw"' in page["rana"] and "/draw" not in page["liam"]
    ref = spaces.picture(spaces.website)
    assert hub.key_of(ref) == "PIC-1" and spaces.drawn("liam", ref) == ["Write the pages"]
    assert f'href="/records/{ref}"' in spaces.form("liam", f"/records/{spaces.website}")
    with pytest.raises(Denied):
        hub.create_record(M(hub, "liam"), "SpacePicture", {"title": "Mine", "owned_by": at(spaces.website), "data": [LIST]})


def test_a_picture_s_path_leads_back_to_its_space_and_names_none_that_is_not_open(spaces):
    """Undo: ``rt.owner and not rt.part_of`` in ``Hub.ancestors``."""
    hub, here, quiet = spaces.hub, spaces.picture(spaces.website), spaces.picture(spaces.quiet, by="amara")
    path = lambda who, ref: re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>',   # noqa: E731
                                       spaces.form(who, f"/records/{ref}").partition('<nav class="crumbs"')[2].partition("</nav>")[0])
    assert path("liam", here) == [(f"/records/{spaces.website}", "Website"), ("/PIC-1", "PIC-1")]
    assert path("amara", quiet)[0] == (f"/records/{spaces.quiet}", "Quiet plans")
    assert [hub.short_title(r) for r in hub.ancestors(M(hub, "rana"), here)] == ["Website"] and hub.ancestors(M(hub, "rana"), quiet) == []


def test_pictures_are_a_line_of_their_space_and_none_of_the_kinds_no_space_holds(spaces):
    """As documents are. One kept in something no space holds is listed by its kind; a drawing is reached from what it draws."""
    hub, rana = spaces.hub, M(spaces.hub, "rana")
    for tid, owner in (("Sketch", "Errand"), ("Poster", "Customer")):   # (an errand is in a space, a customer in none)
        approved(hub, f'id = "{tid}"\nlabel = "{tid}"\nplural = "{tid}s"\nkey = "{tid[:3].upper()}"\nscheme = "workshop-visits"\n'
                      f'extends = "Visualization"\nowner = ["{owner}"]\ntitle = "{{title}}"\n')
    assert {f"base-{x}-list" for x in ("spacepicture", "drawing", "sketch", "poster")} <= {v.id for v in hub.views_for(rana)}
    assert {"SpacePicture", drawings.DRAWING_TYPE, "Sketch", "Poster"} & set(hub.topmost_readable(rana, hub.types_in_no_space())) == {"Poster"}
    under = lambda who, space: [hub.title(n.rec) if n.rec else hub.record_type(n.type).plural for part in hub.panel(M(hub, who), Here(ref=space)).spaces   # noqa: E731
                                if part.id == space for _, lines in part.parts for n in lines if n.what in ("record", "kind")]
    assert under("rana", spaces.website) == ["Write the pages"]   # what there is none of has no line
    ref = spaces.picture(spaces.website)
    assert under("rana", spaces.website) == under("liam", spaces.website) == ["Write the pages", hub.record_type("SpacePicture").plural]
    spaces.picture(spaces.quiet, by="amara")
    assert under("rana", spaces.fair) == ["Book the hall"] and under("rana", spaces.quiet) == [] and len(under("amara", spaces.quiet)) == 2   # only for whom it is
    assert all(f'href="/records/{ref}"' in spaces.form("rana", at) for at in (f"/records/{spaces.website}", "/views/base-spacepicture-list"))


def test_a_space_that_offers_no_pictures_offers_to_draw_none(spaces):
    hub = spaces.hub
    listed = specs.approve(hub, specs.draft(hub, specs.RECORDS, types=specs.offers("Errand")))
    plain = specs.space(hub, "Errands alone", record_specification=listed)
    page = {s: spaces.form("rana", f"/records/{s}").split("<main", 1)[1] for s in (spaces.website, plain)}   # (the left panel offers what each space takes)
    assert [[x in page[s] for x in ("SpacePicture/new", "/draw")] for s in page] == [[True, True], [False, False]]
    may = lambda space: drawing_agent.kinds(hub, M(hub, "rana"), hub.read_record(M(hub, "rana"), space))   # noqa: E731
    assert (may(spaces.website), may(plain)) == (["SpacePicture"], [])
    with pytest.raises(Invalid, match="Errands alone does not offer pictures"):
        spaces.picture(plain)


def started(hub, who: str) -> set[str]:
    """The types Start offers a person a new record of."""
    return set(re.findall(r'href="/records/(\w+)/new\?from=start"', _get(hub, who, "/start")))


def test_start_offers_what_somebody_has_a_list_of_so_no_drawing_until_a_view_lists_them(spaces):
    """Everyone may make a drawing, and it is made for its picture. Undo: ``and side.listed(t)`` in ``RecordPages._start_types``."""
    hub = spaces.hub
    hub._create_member(M(hub, "amara"), {"id": "lee", "kind": "person", "name": "Lee Baker", "roles": []})   # may make a drawing, and nothing else
    apart = {drawings.DRAWING_TYPE, *(k for k in specifications.KINDS if hub.record_type(k))}
    may = lambda who, t: hub.may_create(M(hub, who), t)   # noqa: E731
    assert {t for t in hub.record_types() if may("lee", t)} == {t for t in apart if may("lee", t)} and may("lee", drawings.DRAWING_TYPE)
    assert not App(hub, dev=False).has_start({"me": M(hub, "lee")}) and 'href="/start"' not in _get(hub, "lee", "/")
    assert "There is nothing you may create or start" in _get(hub, "lee", "/start")
    assert {"Space", "SpacePicture"} <= started(hub, "rana") and "Errand" in started(hub, "amara")
    assert may("amara", drawings.DRAWING_TYPE) and not apart & (started(hub, "rana") | started(hub, "amara"))
    assert _get(hub, "lee", "/records/Drawing/new")   # (its own address opens as it did)
    listed = {"id": "drawings", "title": "Drawings", "widget": [{"kind": "table", "type": "Drawing", "columns": [{"path": "title", "label": "Drawing"}]}]}
    hub.save_view(M(hub, "rana"), json.dumps(listed))
    assert "drawings" in {v.id for v in hub.views_for(M(hub, "lee"))}
    assert started(hub, "lee") == {"Drawing"} and App(hub, dev=False).has_start({"me": M(hub, "lee")})


def test_a_private_space_s_picture_is_unseen_outside_it(spaces):
    hub, ref = spaces.hub, spaces.picture(spaces.quiet, by="amara")
    assert spaces.drawn("amara", ref) == ["Buy the land"]
    with pytest.raises(Denied):
        hub.read_record(M(hub, "rana"), ref)
    assert hub.search_records(M(hub, "rana"), "SpacePicture", limit=5) == [] and len(hub.search_records(M(hub, "amara"), "SpacePicture", limit=5)) == 1


def test_a_picture_that_is_moved_draws_what_its_new_space_holds(spaces):
    ref = spaces.picture(spaces.website)
    spaces.hub.update_record(M(spaces.hub, "rana"), ref, {"owned_by": at(spaces.fair)}, agreed=True)   # (what it asks first: tests/test_move_space.py)
    assert spaces.drawn("liam", ref) == ["Book the hall"]


def test_the_form_offers_each_place_its_reader_may_open_and_names_no_other(spaces):
    page = {who: spaces.form(who, f"/records/SpacePicture/new?owned_by={spaces.website}") for who in ("rana", "amara")}
    offered = {who: re.findall(r'<option value="([^"]+)">', p[p.index('<datalist id="data-place">'):].split("</datalist>")[0]) for who, p in page.items()}
    key = spaces.hub.key_of
    assert offered["rana"][:2] == ["here", "everywhere"] and set(offered["rana"][2:]) == {key(spaces.fair), key(spaces.website)}
    assert key(spaces.quiet) in offered["amara"] and key(spaces.quiet) not in page["rana"] and "Quiet plans" not in page["rana"]
    assert 'name="data.0.place"' in page["rana"] and 'list="data-place"' in page["rana"]
    ref = spaces.picture(spaces.website, place=key(spaces.quiet), by="amara")
    assert spaces.drawn("amara", ref) == ["Buy the land"] and spaces.drawn("rana", ref) == data_request.NO_PLACE


def test_the_form_offers_the_drawings_in_force_and_the_reader_s_own_drafts(spaces):
    hub = spaces.hub
    names = {}
    for name, who in (("Boxes", "liam"), ("Rings", "liam"), ("Dots", "rana")):
        names[name] = spaces.make("Drawing", by=who, name=name, code=CODE)
    hub.move_record(M(hub, "liam"), names["Boxes"], "review")
    boss = M(hub, "amara")
    hub.move_record(boss, names["Boxes"], "in-force", signature={"meaning": drawings.APPROVED, "seen": hub.record_digest(boss, names["Boxes"])})
    page = spaces.form("rana", f"/records/SpacePicture/new?owned_by={spaces.website}")
    assert [n for n, ref in names.items() if f'value="{ref}"' in page] == ["Boxes", "Dots"]


def test_a_chat_that_moves_a_picture_is_answered_with_the_question_and_moves_nothing(spaces):
    """A picture is moved by saying where it is kept: no tool of places moves it."""
    hub, ref = spaces.hub, spaces.picture(spaces.website)
    with acting.acting_for(hub, M(hub, "rana"), "desk-model") as me:
        ts = mcp.all_tools(hub, me, ["core", "spaces", "organization"])
        [tool] = [t["name"] for t in ts if t["name"].endswith("__update_spacepicture")]
        change = {"id": ref.split("/")[1], "version": "1", "owned_by": spaces.fair}
        kept = lambda: pictures.home(hub.record_type("SpacePicture"), hub.read_record(M(hub, "rana"), ref))  # noqa: E731
        got = mcp.call_tool(hub, mcp.ALL, me, tool, change, ts=ts)
        said, text = got["structuredContent"], got["content"][0]["text"]
        assert said["moved"] is False and kept() == spaces.website
        assert "It draws what is kept in Spring fair from then on." in text and "ask them" in text
        got = mcp.call_tool(hub, mcp.ALL, me, tool, {**change, "confirm": said["confirm"]}, ts=ts)
        assert not got["isError"], got["content"][0]["text"]
    assert kept() == spaces.fair
