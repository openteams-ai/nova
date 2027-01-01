"""A file of a record in a viewer widget on its page (#771): ``{"widget": "collabora.viewer", "of": "file"}`` on a screen that is
shown. The part it names shows it while it is installed, and who may open and change it is the record's to say; without it, the
name and a download. Walked on binders of the workshop, a type with two files, one of which some people may not read. Collabora's
discovery is a stand-in: nothing here needs a Collabora."""
import html
import json
import re

import pytest

from conftest import M
from dmslib import collabora as cool
from nova import hooks, schema_export, screens
from nova.hub import Invalid
from nova.web.server import App
from test_collabora_connector import _install, _remove, mock_cool, server  # noqa: F401 - fixtures
from test_screen_canvas import checked, opened, saved_unchanged
from test_office import _page
from test_screens import put, refused

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

BINDER = {"id": "Binder", "label": "Binder", "plural": "Binders", "key": "BND", "scheme": "drawings", "title": "{name}",
          "field": [{"name": "name", "label": "Name", "required": True},
                    {"name": "scan", "label": "Scan", "type": "attachment", "office": True},
                    {"name": "quiet_scan", "label": "Quiet scan", "type": "attachment", "office": True, "scheme": "correspondence"}]}


def viewer(of="scan", **over) -> dict:
    return {"widget": "collabora.viewer", "of": of, **over}


def page_screen(*entries, **over) -> dict:
    return {"id": "binder-page", "title": "Binder", "for": "Binder", "shows": True,
            "tab": [{"label": "Main", "fields": ["name", *entries]}], **over}


def office(hub, screen):
    assert not hub.allowed(M(hub, "rana"), "view", ("scheme", "correspondence"))
    put(hub, "type", BINDER)
    put(hub, "screen", screen)
    put(hub, "type", {**BINDER, "screens": {"view": "binder-page"}})


def scan(hub, name="Scan.odt", who="amara", ctype=None) -> dict:
    data = b"%PDF-1.4" if ctype == "application/pdf" else cool.blank_document("odt")
    return hub.add_file(M(hub, who), "Binder", data, name, ctype or cool.mime_of("odt"))


def binder(hub, **data) -> dict:
    return hub.create_record(M(hub, "amara"), "Binder", {"name": "A", **data})


def page(hub, who, rec, query="") -> str:
    """The record's page as ``who`` is served it."""
    code, _, said = _page(App(hub, dev=True), f"/records/Binder/{rec['id']}{'?' + query if query else ''}", who)
    assert code == 200, (code, said[:300])
    return said.decode()


def parts(got: str) -> tuple[str, str]:
    """(what is above the tabs, the open tab) of a record's page."""
    top, _, under = got.partition('<nav class="tabs"')
    return top.partition('id="content"')[2], under


def frames(got: str) -> list[str]:
    return [html.unescape(s) for s in re.findall(r'<iframe class="doc-frame doc-office" src="([^"]+)"', got)]


def installed(hub):
    _install(hub, "collabora")
    hooks.open_editor(hub)


# ---------------------------------------------------------------------------------------------------- shown
def test_the_file_is_framed_where_the_screen_puts_it_and_not_at_the_top_as_well(hub, server):
    installed(hub)
    office(hub, page_screen(viewer(title="The scan")))
    held = scan(hub)
    rec = binder(hub, scan=held)
    got = page(hub, "amara", rec)
    top, under = parts(got)
    at = f"/records/Binder/{rec['id']}/office/scan/{held['blob']}"
    assert frames(under) == [f"{at}?embed=1"] and not frames(top) and "Scan.odt" not in top
    assert '<h3 class="det-title">The scan</h3>' in under and "data-files-watch" in got
    assert f'href="{at}">Edit document</a>' in got


def test_it_is_on_the_tab_the_screen_says_and_worked_out_only_there(hub, server):
    installed(hub)
    office(hub, page_screen(tab=[{"label": "Main", "fields": ["name"]}, {"label": "Paper", "fields": [viewer()]}]))
    rec = binder(hub, scan=scan(hub))
    assert not frames(page(hub, "amara", rec))
    got = page(hub, "amara", rec, "tab=screen-paper")
    assert len(frames(parts(got)[1])) == 1 and not frames(parts(got)[0])


def test_who_may_not_change_the_record_is_given_it_to_read(hub, server):
    installed(hub)
    put(hub, "type", {**BINDER, "scheme": "workshop-demographics"})
    put(hub, "screen", page_screen(viewer()))
    put(hub, "type", {**BINDER, "scheme": "workshop-demographics", "screens": {"view": "binder-page"}})
    held = hub.add_file(M(hub, "jo"), "Binder", cool.blank_document("odt"), "Scan.odt", cool.mime_of("odt"))
    rec = hub.create_record(M(hub, "jo"), "Binder", {"name": "A", "scan": held})
    got = page(hub, "amara", rec)
    assert not hub.may(M(hub, "amara"), "edit", rec)
    assert frames(got) == [f"/records/Binder/{rec['id']}/office/scan/{held['blob']}?view=1&embed=1"]
    assert "Edit document" not in got and "Full screen" in got


def test_a_file_the_reader_may_not_read_is_nowhere_on_their_page(hub, server):
    installed(hub)
    office(hub, page_screen(viewer("quiet_scan"), viewer()))
    rec = binder(hub, scan=scan(hub), quiet_scan=scan(hub, "Quiet.odt"))
    theirs, ours = page(hub, "rana", rec), page(hub, "amara", rec)
    assert "Quiet.odt" in ours and len(frames(ours)) == 2
    assert "Quiet" not in theirs and len(frames(theirs)) == 1


def test_a_field_with_no_file_says_so_in_its_place(hub, server):
    installed(hub)
    office(hub, page_screen(viewer()))
    got = parts(page(hub, "amara", binder(hub)))[1]
    assert "It is not here yet." in got and "on the Details tab below" in got


def test_without_the_connector_its_place_has_the_name_and_a_download(hub, server):
    office(hub, page_screen(viewer(), viewer("quiet_scan")))
    rec = binder(hub, scan=scan(hub), quiet_scan=scan(hub, "Paper.pdf", ctype="application/pdf"))
    top, under = parts(page(hub, "amara", rec))
    assert "Scan.odt" not in top and "Paper.pdf" not in top and "<iframe" not in under
    for name in ("Scan.odt", "Paper.pdf"):
        assert f"<b>{name}</b>" in under
    assert under.count(" download>Download</a>") == 2 and "office/" not in under


def test_the_screen_outlives_the_connector(hub, server):
    installed(hub)
    office(hub, page_screen(viewer()))
    rec = binder(hub, scan=scan(hub))
    _remove(hub, "collabora")
    got = parts(page(hub, "amara", rec))[1]
    assert "<b>Scan.odt</b>" in got and "download>Download</a>" in got and "<iframe" not in got
    put(hub, "screen", page_screen(viewer(), summary="Still asked about, still in force"))
    installed(hub)
    assert len(frames(page(hub, "amara", rec))) == 1


# ---------------------------------------------------------------------------------------------------- refused
@pytest.mark.parametrize("entry, says", [
    ({"widget": "collabora.viewer"}, "say which field holds the file it shows"),
    (viewer(fields=["scan"]), "has no key 'fields'"),
    ({"widget": "viewer", "of": "scan"}, "there is no widget 'viewer'"),
])
def test_one_that_is_said_wrongly_is_refused_in_words(entry, says):
    with pytest.raises(screens.DefinitionError) as err:
        screens.parse(json.dumps(page_screen(entry)))
    assert says in " ".join(err.value.problems)


@pytest.mark.parametrize("of, says", [("name", "only a field that holds a file"), ("gone", "Binder has no field 'gone'")])
def test_it_is_of_a_field_the_type_holds_a_file_in(hub, of, says):
    put(hub, "type", BINDER)
    assert says in " ".join(refused(hub, "screen", page_screen(viewer(of))))


@pytest.mark.parametrize("name", ["create", "edit"])
def test_a_create_or_edit_screen_refuses_it_in_words(hub, name):
    put(hub, "type", BINDER)
    put(hub, "screen", page_screen(viewer()))
    said = " ".join(refused(hub, "type", {**BINDER, "screens": {name: "binder-page"}}))
    assert "holds a widget, which only a record's page can" in said


def test_the_published_schema_takes_it():
    assert schema_export.validate(schema_export.schemas()["screen.json"], page_screen(viewer(title="Scan", width=12))) == []


# ---------------------------------------------------------------------------------------------------- on the canvas
def test_the_canvas_offers_it_only_while_a_part_shows_files(hub, server):
    office(hub, page_screen("scan"))
    assert opened(hub, "binder-page", "amara")["viewers"] == []
    installed(hub)
    assert opened(hub, "binder-page", "amara")["viewers"] == [{"id": "collabora.viewer", "label": "Document viewer"}]


def test_a_screen_with_one_is_drawn_and_saved_unchanged_keeps_its_text(hub, server):
    installed(hub)
    office(hub, page_screen(viewer(title="The scan", width=8)))
    held = opened(hub, "binder-page", "rana")["doc"]
    assert held["block"][-1] == {"widget": "collabora.viewer", "title": "The scan", "of": "scan", "shows": "scan", "tab": 0,
                                 "width": 8, "entry": viewer(title="The scan", width=8)}
    got = checked(hub, held, "binder-page", "Binder")
    assert not got["problems"] and "The file in Scan is shown here." in got["widgets"][-1]["html"]
    assert json.loads(saved_unchanged(hub, "binder-page", "Binder"))["tab"][0]["fields"][-1] == viewer(title="The scan", width=8)


def test_a_viewer_of_a_file_the_editor_may_not_read_is_not_named_and_stays(hub, server):
    installed(hub)
    office(hub, page_screen(viewer("quiet_scan")))
    got = opened(hub, "binder-page", "rana")
    block = got["doc"]["block"][-1]
    assert "quiet" not in json.dumps(got).lower() and block["locked"]
    doc = {**got["doc"], "block": got["doc"]["block"][:-1]}   # taken off, whatever was sent
    said = checked(hub, doc, "binder-page", "Binder")
    assert "quiet" not in said["source"]
    assert json.loads(saved_source(hub, said["source"]))["tab"][0]["fields"][-1] == viewer("quiet_scan")


def saved_source(hub, source: str) -> str:
    """The text a draft kept of ``source`` (what the canvas wrote) holds."""
    from test_screen_canvas import mine, saves
    code, _, said = saves(hub, screen="binder-page", **{"for": "Binder"}, source=source, keep="1", note="")
    assert code == 303, said[:2000]
    return mine(hub, "binder-page")["source"]


# ---------------------------------------------------------------------------------------------------- on a view
def paper_view(**over) -> dict:
    return {"id": "binder-paper", "title": "Paper", "of": "Binder",
            "widget": [{"kind": "collabora.viewer", "title": "The scan", "of": "scan"}], **over}


def _view(hub, who, rec) -> str:
    code, _, said = _page(App(hub, dev=True), f"/views/binder-paper?of=Binder/{rec['id']}", who)
    assert code == 200, (code, said[:300])
    return said.decode()


def test_a_view_of_one_record_shows_its_file_where_it_names_the_viewer(hub, server):
    installed(hub)
    put(hub, "type", BINDER)
    hub.save_view(M(hub, "amara"), json.dumps(paper_view()))
    held = scan(hub)
    rec = binder(hub, scan=held)
    got = _view(hub, "amara", rec)
    assert frames(got) == [f"/records/Binder/{rec['id']}/office/scan/{held['blob']}?embed=1"]
    assert '<h3 class="det-title">The scan</h3>' in got
    # the editor saves it as it was written
    assert json.loads(hub.view("binder-paper").source)["widget"][0] == paper_view()["widget"][0]


def test_a_view_s_viewer_has_a_name_and_a_download_without_the_connector(hub, server):
    put(hub, "type", BINDER)
    hub.save_view(M(hub, "amara"), json.dumps(paper_view()))
    got = _view(hub, "amara", binder(hub, scan=scan(hub)))
    assert "<b>Scan.odt</b>" in got and " download>Download</a>" in got and not frames(got)


def test_a_view_s_viewer_of_a_file_the_reader_may_not_read_shows_nothing(hub, server):
    installed(hub)
    put(hub, "type", BINDER)
    hub.save_view(M(hub, "amara"), json.dumps(paper_view(widget=[{"kind": "collabora.viewer", "of": "quiet_scan"}])))
    rec = binder(hub, quiet_scan=scan(hub, "Quiet.odt"))
    got = _view(hub, "rana", rec)
    assert "Quiet" not in got and not frames(got) and "nothing here that you may see" in got


@pytest.mark.parametrize("over, says", [
    ({"of": None}, "a file of the record a view is of"),
    ({"widget": [{"kind": "collabora.viewer", "of": "name"}]}, "has no field 'name' that holds a file"),
    ({"widget": [{"kind": "collabora.viewer"}]}, "say which field holds the file"),
    ({"widget": [{"kind": "collabora.viewer", "of": "scan", "columns": ["name"]}]}, "shows a file, so it has no columns"),
    ({"widget": [{"kind": "table", "type": "Binder", "of": "scan"}]}, "of is for a document viewer"),
])
def test_a_view_says_one_wrongly_and_is_refused_in_words(hub, over, says):
    put(hub, "type", BINDER)
    with pytest.raises(Invalid) as exc:
        hub.save_view(M(hub, "amara"), json.dumps({k: v for k, v in paper_view(**over).items() if v is not None}))
    assert says in " / ".join(exc.value.problems), exc.value.problems


def test_the_view_editor_opens_one_with_a_viewer_and_knows_its_kind(hub):
    put(hub, "type", BINDER)
    hub.save_view(M(hub, "amara"), json.dumps(paper_view()))
    got = _page(App(hub, dev=True), "/define/views/binder-paper/edit", "amara")
    assert got[0] == 200 and "Document viewer" in got[2].decode()


def test_in_a_view_of_a_space_it_is_left_as_written(hub):
    assert hub.widget_here(paper_view()["widget"][0]) == paper_view()["widget"][0]
