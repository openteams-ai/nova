"""The list of a type's records in one space (``/records/<Type>?in=<space>``), where the line of a kind in the left panel leads (part of #754)."""
import urllib.parse

import pytest

import panel_yard as py
from conftest import M, private
from test_module_added_pages import _at
from nova.web.server import App


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return py.a_hub(tmp_path_factory, monkeypatch)


@pytest.fixture
def y(hub):
    return py.yard(hub)


def ask(hub, who: str, path: str) -> tuple[int, str]:
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    return code, said.decode()


def test_a_list_may_be_of_what_one_space_holds_at_any_depth(hub, y):
    space = urllib.parse.quote(y["Harbour project"], safe="")
    other = py.task(hub, "Sweep the floor", y["Office manual"])
    plain = py.ref(hub.create_record(M(hub, "una"), "Task", {"title": "Coil the ropes", "owned_by": y["Harbour project"]}))   # (its place kept as text)
    code, page = ask(hub, "una", f"/records/Task?in={space}")
    table = page[page.index("<main"):]
    assert code == 200 and all(f"/records/{x}" in table for x in (y["Dredge"], y["Hire a boat"], y["Paint"], plain)) and f'href="/records/{other}"' not in table
    assert "In Harbour project" in table
    assert f"/records/{other}" in ask(hub, "una", "/records/Task")[1]


def test_the_list_of_a_space_somebody_is_kept_out_of_is_told_as_none(hub, y):
    private(hub, y["Harbour project"], people=["una"])
    assert ask(hub, "bo", f"/records/Task?in={y['Harbour project']}")[0] == 404 == ask(hub, "bo", "/records/Task?in=Space/no-such")[0]
    assert ask(hub, "bo", "/records/Task?in=nonsense")[0] == 404


def test_the_filters_stay_in_the_space_and_what_is_made_there_begins_there(hub, y):
    space = urllib.parse.quote(y["Harbour project"], safe="")
    code, page = ask(hub, "una", f"/records/Task?in={space}&f.status=to-do&q=paint")
    page = page[page.index("<main"):]
    assert code == 200 and f"/records/{y['Paint']}" in page and f'href="/records/{y["Dredge"]}"' not in page
    assert page.count(f'name="in" value="{y["Harbour project"]}"') == 2   # a search and a filter ask of the same space
    assert f"/records/Task/new?owned_by={y['Harbour project']}" in page
