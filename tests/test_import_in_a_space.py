"""Import from a space's own list of a type: it is offered where the person may make records of that type there, and what it brings in
goes into that space. The yard is invented."""
import html
import json
import urllib.parse

import pytest

from conftest import M
from nova import specifications
from nova.web.server import App
from specs import STD, approve, draft, space
from test_import_state_in_browser import CHOOSE, press as load
from test_specification_in_browser import opened
from test_specification_pick_in_browser import seen
from test_import_state import deals, yard  # noqa: F401 - yard is a fixture
from test_module_added_pages import _at, _get
from test_views_of_workflow_states import shop  # noqa: F401 - shop is a fixture
from test_web import _multipart

PERMS = specifications.PERMISSIONS
FILE = "Title,customer,Value\nRoy,Roy,5\nLee,Lee,6\n"


def listed(where: str) -> str:
    return f"/records/Deal?in={urllib.parse.quote(where, safe='')}"


def link(where: str) -> str:
    return f'href="/records/Deal/import?in={urllib.parse.quote(where, safe="")}"'


def press(d, selector: str, until: str) -> None:
    d.run(f"setTimeout(() => document.querySelector({json.dumps(selector)}).click())")
    d.until(until)


@pytest.fixture
def two(yard):  # noqa: F811
    """The yard, where whoever makes documents makes deals, and the vault, where only document controllers do."""
    hub, open_ = yard
    lines = [{"types": ["Space"], "view": ["everyone"]},
             {"types": ["Deal"], "view": ["everyone"], "create": ["document-controller"], "edit": ["document-controller"]}]
    perms = approve(hub, draft(hub, PERMS, "rana", name="Vault", lines=lines, record_specification={"reference": STD}), "amara", "rana")
    return hub, open_, space(hub, "Vault", permission_specification=perms)


def call(hub, who: str, method: str, path: str, body: bytes = b"", ctype: str = "") -> tuple[int, str]:
    code, _, said = App(hub, dev=False).handle(method, path, _at(hub, who, **({"content-type": ctype} if ctype else {})), body)
    return code, html.unescape(said.decode())


def send(hub, who: str, where: str, text: str = FILE, **fields) -> tuple[int, str]:
    body, ctype = _multipart(fields, ("deals.csv", "text/csv", text.encode()))
    return call(hub, who, "POST", f"/records/Deal/import?in={urllib.parse.quote(where, safe='')}", body, ctype)


def table(owner: str = "", **more) -> dict:
    """The table as the page sends it: the columns matched by name, and ``owner`` picked."""
    return {"step": "table", "col.0": "title", "col.1": "customer", "col.2": "value", "owner": owner, "match": "", **more}


def kept(hub) -> dict:
    return {title: r["owned_by"]["reference"] for title, r in deals(hub).items()}


def test_import_is_on_a_space_s_list_for_who_may_make_records_there(two):
    hub, open_, vault = two
    for who, may in (("rana", (True, True)), ("sam", (True, False)), ("noor", (False, False))):
        for where, offered in zip((open_, vault), may):
            assert (link(where) in _get(hub, who, listed(where))) is offered, (who, where)
            assert call(hub, who, "GET", f"/records/Deal/import?in={urllib.parse.quote(where, safe='')}")[0] == (200 if offered else 403), (who, where)
    assert send(hub, "sam", vault, **table(vault))[0] == 403 and deals(hub) == {}


def test_what_is_imported_from_a_space_s_list_goes_into_that_space(two):
    hub, open_, vault = two
    code, page = send(hub, "rana", vault, step="read")
    assert code == 200 and f'<option value="{vault}" selected' in page and "Nowhere chosen" not in page
    code, page = send(hub, "rana", vault, **table(vault))
    assert code == 200, page
    assert kept(hub) == {"Roy": vault, "Lee": vault} and "Back to deals" in page and f"in={urllib.parse.quote(vault, safe='')}" in page


def test_only_places_the_person_may_make_records_in_are_offered_and_one_picked_there_is_used(two):
    hub, open_, vault = two
    assert f'<option value="{vault}"' not in send(hub, "sam", open_, step="read")[1]
    page = send(hub, "rana", vault, step="read")[1]
    assert f'<option value="{open_}"' in page
    assert send(hub, "rana", vault, **table(open_))[0] == 200   # picked in the drop-down, by who may
    assert kept(hub) == {"Roy": open_, "Lee": open_}


def test_a_file_that_names_another_place_writes_nothing(two):
    hub, open_, vault = two
    text = f"Title,customer,Where\nRoy,Roy,{open_}\nLee,Lee,{vault}\n"
    mapping = '{"type": "Deal", "columns": {"title": "Title", "customer": "customer", "owned_by": "Where"}}'
    code, page = send(hub, "rana", vault, text, step="text", mapping=mapping)
    assert code == 422 and "1 of 2 deals" in page and "would write outside it" in page   # (the one row that names another place)
    assert deals(hub) == {}


def test_a_mapping_written_as_text_that_names_no_place_means_this_one(two):
    hub, open_, vault = two
    mapping = '{"type": "Deal", "columns": {"title": "Title", "customer": "customer"}}'
    code, page = send(hub, "rana", vault, step="text", mapping=mapping)
    assert code == 200, page
    assert kept(hub) == {"Roy": vault, "Lee": vault}


def test_a_row_for_a_record_kept_elsewhere_does_not_change_it_there(two):
    hub, open_, vault = two
    there = hub.create_record(M(hub, "rana"), "Deal", {"title": "Roy", "customer": "Roy", "value": 1, "owned_by": {"reference": open_}})
    mapping = ('{"type": "Deal", "match": "title", "on_match": "update", "columns": {"title": "Title", "customer": "customer", '
               '"value": "Value", "owned_by": "Where"}}')
    code, page = send(hub, "rana", vault, f"Title,customer,Value,Where\nRoy,Roy,9,{open_}\n", step="text", mapping=mapping)
    assert code == 422 and "would write outside it" in page
    assert hub.records.read("Deal", there["id"])["value"] == 1


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("how", ["table", "text"])
def test_after_a_check_one_button_imports_in_two_presses(two, width, how):
    hub, _, vault = two
    with opened(hub, listed(vault), who="rana", window=(width, 900)) as d:
        press(d, f'a[href^="/records/Deal/import"]', "!!document.querySelector('dialog input[type=file]')")
        d.run(CHOOSE.format(json.dumps(FILE)))   # (a form with a file is posted as a page, out of the dialog)
        if how == "table":
            load(d, "dialog button[value=read]")
            assert d.run("document.querySelector('main [name=owner]').value") == vault
            assert d.run("document.querySelector('main [name=dry_run]').checked")
        else:
            d.run("document.querySelector('dialog details').open = true")
            d.run("document.querySelector('dialog [name=mapping]').value = " + json.dumps(
                '{"type": "Deal", "columns": {"title": "Title", "customer": "customer", "value": "Value"}}'))
        load(d, f"{'main' if how == 'table' else 'dialog'} button[value={how}]")
        assert "Every row is in order" in d.run("document.querySelector('main [role=status]').textContent") and deals(hub) == {}
        assert d.run("!document.querySelector('main [name=dry_run]')")
        assert d.run("[...document.querySelectorAll('#import button')].map((b) => b.textContent)") == ["Import 2 records"]
        assert d.run("document.documentElement.scrollWidth <= innerWidth")
        seen(d, f"checked-{how}-{width}.png")
        if d.run("!!document.querySelector('main input[type=file]')"):   # (the text's file is chosen again)
            d.run(CHOOSE.format(json.dumps(FILE)))
        load(d, "#import button")
        assert "2 created" in d.run("document.querySelector('main [role=status]').textContent")
    assert kept(hub) == {"Roy": vault, "Lee": vault}


def test_a_check_with_nothing_to_write_offers_no_import(two):
    hub, _, vault = two
    mapping = '{"type": "Deal", "match": "title", "on_match": "skip", "columns": {"title": "Title", "customer": "customer"}}'
    assert send(hub, "rana", vault, step="text", mapping=mapping)[0] == 200
    code, page = send(hub, "rana", vault, step="text", mapping=mapping, dry_run="1")
    assert code == 200 and "there is nothing to import" in page and 'value="text">Import' not in page
