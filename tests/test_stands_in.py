"""A kind's own workflow says which one it runs in place of (#783, ``stands_in``), as the kind's type said it before
(``instead_of``): the invented notices and by-laws of ``tests/test_instead_of.py``."""
import json

import pytest

from conftest import M
from nova.web.server import App
from test_instead_of import (  # noqa: F401 - a fixture
    BYLAW, BYLAW_CHANGED, change, make, problems_of, started, town, with_bylaws,
)

SILENT = {k: v for k, v in BYLAW.items() if k != "instead_of"}
SAYING = {**BYLAW_CHANGED, "stands_in": {"Bylaw": "notice-changed"}}


def propose(hub, doc):
    return hub.propose_workflow(M(hub, "rana"), json.dumps(doc), "a change")


def approve(hub, doc):
    hub.approve_workflow(M(hub, "amara"), doc["id"], propose(hub, doc)["version"])


def test_the_workflow_that_says_it_runs_in_place_of_the_other_until_a_version_says_nothing(town):
    with_bylaws(town, SILENT, flows=(SAYING,))
    rt = town.record_type("Bylaw")
    assert rt.instead_of == {"notice-changed": "bylaw-changed"}
    bylaw, notice = make(town, "Bylaw"), make(town, "Notice")
    for ref in (bylaw, notice):
        change(town, ref)
    assert started(town, bylaw) == ["bylaw-changed"] and started(town, notice) == ["notice-changed"]
    approve(town, BYLAW_CHANGED)
    again = make(town, "Bylaw", "Signs")
    change(town, again)
    assert started(town, again) == ["bylaw-changed", "notice-changed"]


def test_two_workflows_do_not_run_in_place_of_the_same_one_and_one_fits_its_event(town):
    with_bylaws(town, SILENT, flows=(SAYING,))
    second = {**SAYING, "id": "bylaw-again", "title": "Again"}
    assert "the bylaw-changed workflow already runs in place of notice-changed" in problems_of(lambda: propose(town, second))
    elsewhere = {**second, "stands_in": {"Bylaw": "notice-posted"}}
    assert "it starts on record.updated:Bylaw" in problems_of(lambda: propose(town, elsewhere))
    nowhere = {**second, "stands_in": {"Ordinance": "notice-changed"}}
    assert "there is no record type 'Ordinance'" in problems_of(lambda: propose(town, nowhere))


def test_a_type_that_says_it_itself_keeps_a_second_one_out(town):
    with_bylaws(town)
    second = {**SAYING, "id": "bylaw-again", "title": "Again"}
    assert "the bylaw-changed workflow already runs in place" in problems_of(lambda: propose(town, second))


def test_the_pages_of_the_workflow_and_the_type_say_which_runs(town):
    with_bylaws(town, SILENT, flows=(SAYING,))
    app = App(town, dev=True)
    head = {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin"}
    page = app.handle("GET", "/define/types/Bylaw", head, b"")[2].decode()
    assert "runs for its records in place of" in page
