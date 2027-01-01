"""A view as a file, out and in (``nova/view_files.py``, #554): what is saved as one is what a module ships, one read in is a new view with the
checks every view has, and a file that names a record or a person is refused with the place said."""

import json
import re
from types import SimpleNamespace

import pytest

from conftest import M
from nova import schema, view_records
from nova.hub import Invalid
from nova.view_files import named
from nova.web.server import App
from test_shipped_records import modules, upgrade  # noqa: F401 - modules: a fixture
from test_view_records import BOARD, LEADS, folder, get, hub  # noqa: F401 - folder, hub: fixtures

pytestmark = pytest.mark.usefixtures("at_a_page")   # who sets a limit does it on a page

TASK = schema.parse(json.dumps({"id": "Task", "key": "TSK", "label": "Task", "plural": "Tasks", "scheme": "work", "title": "{name}", "field": [
    {"name": "name", "type": "string"}, {"name": "status", "type": "string"}, {"name": "of", "type": "reference", "target": ["Task"]},
    {"name": "who", "type": "member"}, {"name": "code", "type": "string"}]}))
MEMBER = schema.parse(json.dumps({"id": "Member", "extends": "OrganizationMember", "label": "Member", "plural": "Members", "scheme": "work"}))
TYPES = {"Task": TASK, "Member": MEMBER}
HERE = SimpleNamespace(record_type=TYPES.get, record_type_for_reading=TYPES.get, record_types=lambda: TYPES)


def _view(**widget) -> str:
    return json.dumps({"id": "mine", "title": "Mine", "widget": [{"kind": "table", "title": "Due soon", "type": "Task", **widget}]})


@pytest.mark.parametrize("widget, says", [
    ({"where": "record.status == 'open' and record.of == 'Pour the slab'"}, "where: it names 'Pour the slab'"),   # a reference, by its name
    ({"where": "record.who in ['ada', 'kai']"}, "where: it names 'ada'"),                                          # a person
    ({"where": "record.who.manager == 'ada'"}, "where: it names 'ada'"),                                           # a person one names
    ({"type": "Record", "where": "record.reporter.manager == 'ada'"}, "where: it names 'ada'"),
    ({"kind": "picture", "picture": "Chart/a1b2", "version": 2}, "it shows the picture 'Chart/a1b2'"),
    ({"type": "Record", "where": "record.place under 'SITE-4'"}, "where: it names 'SITE-4'"),                      # a place, whatever its key
    ({"where": "record.code == 'tsk-12'"}, "where: it names 'tsk-12'"),                                            # a key, whatever it is compared with
    ({"where": "not (record.name == 'Task/a1b2')"}, "where: it names 'Task/a1b2'"),                                # an address
    ({"quick": [{"label": "Mine", "where": "record.who == 'ada'"}]}, "where: it names 'ada'"),                     # a quick filter's too
    ({"progress": {"type": "Task", "via": "of", "done": "record.of == 'TSK-3'"}}, "done: it names 'TSK-3'"),
    ({"type": "Record", "query": "type = Task AND who = ada"}, "query: it names 'ada'"),                           # a search's: a person,
    ({"type": "Record", "query": 'type in (Task) AND status = open AND under "The slab"'}, "query: it names 'The slab'"),   # and a place
    ({"links": [{"label": "The slab", "href": "/records/Task/a1b2?tab=work"}]}, "a link leads to '/records/Task/a1b2?tab=work'"),
])
def test_each_record_or_person_a_view_names_is_found_with_its_place(widget, says):
    said = named(HERE, _view(**widget))
    assert said and all(x.startswith("widget Due soon: ") for x in said) and says in said[0]


def test_what_names_no_record_is_left_alone():
    assert named(HERE, _view(type="Record", query='type = Task AND status = open AND text ~ "the slab" AND who = me ORDER BY key')) == []
    assert named(HERE, _view(where="record.status in ['open', 'A-1'] and record.who == me and record.of == null and record.code == 'x/y' and record.assignee.title == 'Welder'",
                             links=[{"label": "All", "href": "/records/Task?f.status=open"}, {"label": "Site", "href": "https://example.com/records/a/b"}])) == []


def test_a_view_saved_as_a_file_and_read_back_is_the_same(hub):  # noqa: F811
    app, kai = App(hub, dev=True), M(hub, "kai")
    code, text = get(app, "/define/views/for-leads/file", "kai")
    assert code == 200 and view_records.data_of(text) == view_records.data_of(json.dumps(LEADS)) and '"id": "for-leads"' in text
    assert get(app, "/define/views/for-leads/file", "ada")[0] == 404   # not on its limit
    made = hub.read_view(kai, text, name="for-leads.json")
    assert made["view_id"] == "for-leads-2" and made["made"]   # a new view: the one it came from stays as it is
    assert hub.view("for-leads-2").widgets == hub.view("for-leads").widgets and hub.db.record_versions.get("View/for-leads-2@1")["actor"] == "kai"
    upgrade(hub, "paint")   # another module adds a widget: that is the module's, not in the file
    assert "Coats" in hub.view(BOARD).source and "Coats" not in hub.view_file(kai, BOARD) and "How many" in hub.view_file(kai, BOARD)


def test_a_views_file_chosen_on_a_page_is_opened_in_the_editor_and_saves_nothing(hub):  # noqa: F811
    n = hub.db.records.count({"type": "View"})
    body = (b'--xx\r\nContent-Disposition: form-data; name="file"; filename="for-leads.json"\r\nContent-Type: application/json\r\n\r\n'
            + json.dumps(LEADS).encode() + b"\r\n--xx--\r\n")
    code, _, out = App(hub, dev=True).handle("POST", "/define/views/from-file", {
        "cookie": "nova_as=kai", "sec-fetch-site": "same-origin", "content-type": "multipart/form-data; boundary=xx"}, body)
    assert code == 200 and "Read from the file for-leads.json" in out.decode() and hub.db.records.count({"type": "View"}) == n


def test_a_view_that_may_not_be_opened_is_answered_as_one_that_is_not_there_whatever_the_file_says(hub):  # noqa: F811
    def sent(did: str, data: bytes):
        body = (f'--xx\r\nContent-Disposition: form-data; name="did"\r\n\r\n{did}\r\n--xx\r\nContent-Disposition: form-data; name="file"; '
                f'filename="a.json"\r\nContent-Type: application/json\r\n\r\n').encode() + data + b"\r\n--xx--\r\n"
        code, _, out = App(hub, dev=True).handle("POST", "/define/views/from-file", {
            "cookie": "nova_as=ada", "sec-fetch-site": "same-origin", "content-type": "multipart/form-data; boundary=xx"}, body)
        return code, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out.decode().split('id="main"', 1)[-1].replace(did, "X")))
    assert get(App(hub, dev=True), "/define/views/for-leads/file", "ada")[0] == 404   # not on its limit
    for data in (json.dumps(LEADS).encode(), json.dumps({**LEADS, "id": "another"}).encode(), b"\x00", b'{"state": []}', b""):
        closed, missing = sent("for-leads", data), sent("not-here", data)
        assert closed[0] == 404 and closed == missing, data


def test_a_file_that_names_a_record_or_is_no_view_is_refused(hub):  # noqa: F811
    lee, n = M(hub, "lee"), hub.db.records.count({"type": "View"})
    row = {"kind": "table", "title": "One", "type": "Checklist"}
    for text, says in ((json.dumps({**LEADS, "widget": [{**row, "where": "record.see == 'Before a launch'"}]}), "widget One: where: it names 'Before a launch'"),
                       ("[1, 2]", ""), ("{", ""), (json.dumps({**LEADS, "widget": [{**row, "type": "Nothing"}]}), "Nothing")):
        with pytest.raises(Invalid) as no:
            hub.read_view(lee, text)
        assert says in str(no.value.problems)
    assert hub.db.records.count({"type": "View"}) == n
    hub.save_view(lee, json.dumps({"id": "ours", "title": "Ours", "widget": [{**row, "where": "record.see == 'Before a launch'"}]}))
    with pytest.raises(Invalid) as no:
        hub.view_file(lee, "ours")
    assert "widget One: where: it names 'Before a launch'" in str(no.value.problems)
