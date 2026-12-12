"""A start that asks nothing and leads straight to a form for the person who started it is one click, not an empty "Start"
dialog and then the form: Fill in its fields is offered as a button that starts it, and the form is the first thing that
opens. A start with an input to fill in, or whose first work is not a form for the starter, still opens its dialog."""
import dataclasses
import urllib.parse

import pytest

from conftest import M, snapshot_onto
from dmstree import build_dms, doc, ref, space
from nova.web.server import App
from test_dms_templates import docx, fake, para, sdt  # noqa: F401 - fake: a Collabora that reads and fills
from test_work_handoff import as_

OFFER = 'name="_workflow" value="dms-document-fill"'


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def _fill_in(hub):
    return hub.workflow("dms-document-fill")[0]


def test_a_start_with_no_input_and_a_form_next_for_the_starter_opens_the_form_directly(dms):
    wf, eng = _fill_in(dms), dms.engine
    assert eng.start_opens_form(wf)
    # an input to fill in at the start: it still asks
    assert not eng.start_opens_form(dataclasses.replace(wf, inputs=[{"name": "why", "type": "text", "label": "Why"}]))
    # a first piece of work that is not for the person who started it: there is no form for them to open
    other = [dataclasses.replace(s, assign_to=None) if s.id == "supply" else s for s in wf.steps]
    assert not eng.start_opens_form(dataclasses.replace(wf, steps=other))
    # a first piece of work with no form of its own
    plain = [dataclasses.replace(s, fields_from=None, fields=[]) if s.id == "supply" else s for s in wf.steps]
    assert not eng.start_opens_form(dataclasses.replace(wf, steps=plain))


def test_the_offer_on_a_draft_starts_the_work_in_one_click_and_lands_on_its_form(dms, fake):
    h = dms
    fake()                                                                    # the start reads the draft's fields through it
    one = ref(doc(h, "sam", "Brief", space(h, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    app = App(h, dev=True)
    code, _, body = app.handle("GET", f"/records/{one}", as_("sam"), b"")
    page = body.decode()
    assert code == 200 and OFFER in page and f"/start/dms-document-fill?record=" not in page   # a button, not the dialog's link
    form = urllib.parse.urlencode({"_workflow": "dms-document-fill", "_record": one, "_fixed": "1"}).encode()
    code, head, _ = app.handle("POST", "/start", {**as_("sam"), "content-type": "application/x-www-form-urlencoded"}, form)
    runs = h.db.runs.find({"workflow_id": "dms-document-fill", "record": one})
    assert len(runs) == 1 and runs[0]["started_by"] == "sam"                         # started by that one click
    (supply,) = [i for i in h.db.items.find({"run_id": runs[0]["id"]}) if i["step_id"] == "supply" and i["kind"] == "task"]
    where = urllib.parse.urlsplit(head["Location"])
    assert code in (302, 303) and where.path == f"/items/{supply['id']}/answer"      # the form itself, not the Work tab or a second button
    assert urllib.parse.parse_qs(where.query)["_back"] == [f"/records/{one}"]       # and Cancel or Done come back to the record
    code, _, body = app.handle("GET", head["Location"], as_("sam"), b"")
    assert code == 200 and 'name="client"' in body.decode() and 'action="/items/' in body.decode()   # the field is there to type in


def test_only_a_start_that_asked_nothing_goes_straight_to_the_starters_own_form(dms, fake):
    """Any other start goes where it always did (the record's page, on its Work tab), and the form is only the starter's to
    open. Undo: in ``_own_form_href`` drop the ``start_opens_form`` test."""
    h = dms
    fake()
    one = ref(doc(h, "sam", "Brief", space(h, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    app, wf = App(h, dev=True), h.workflow("dms-document-fill")[0]
    run = h.engine.start(M(h, "sam"), "dms-document-fill", record=one)
    assert app._own_form_href(M(h, "sam"), wf, run).startswith("/items/item-")             # the form, for the person who started it
    with_input = dataclasses.replace(wf, inputs=[{"name": "why", "type": "text", "label": "Why"}])
    assert app._own_form_href(M(h, "sam"), with_input, run) is None                        # it asks something first: its dialog
    assert app._own_form_href(M(h, "rana"), wf, run) is None                               # not their work to open
