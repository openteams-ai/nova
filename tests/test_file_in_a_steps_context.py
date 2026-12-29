"""``file:<field>`` in a step's context (``Engine._file_context``): the file kept in that attachment field of the run's
record, as the person doing the work is shown it: what it is and its words. A record with no file there, a field that is
not an attachment, or a record of a class the step does not read, gives the step none."""

import pytest

from conftest import M, item_for, give_workflow_to

DOSSIER = '''id = "Dossier"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "file"
type = "attachment"
'''
READ = '''id = "read-dossier"
title = "Read a dossier"
record = "Dossier"
[start]
to = "reading"
[[state]]
id = "reading"
[[state.work]]
id = "read"
title = "Read it"
kind = "task"
context = ["record:%(classes)s", "file:%(field)s"]
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "read-it"
from = "reading"
to = "read"
[[state]]
id = "read"
terminal = true
'''


def _install(hub, src):
    """The workflow in force, which the technicians start and take the work of."""
    wid = src.split('"')[1]
    hub.approve_workflow(M(hub, "rana"), wid, hub.propose_workflow(M(hub, "jo"), src, "dossiers")["version"])
    give_workflow_to(hub, wid, "workshop-technician")
    return wid


def context_of(hub, dossier_file, *, classes="workshop-service", field="file", wid="read-dossier"):
    """What the technician is shown of a dossier (with ``dossier_file`` kept in it, or none) by a step reading ``field``."""
    amara = M(hub, "amara")
    att = hub.add_file(amara, "Dossier", *dossier_file) if dossier_file else None
    rec = hub.create_record(amara, "Dossier", {"title": "Notes", **({"file": att} if att else {})})
    ref = f"Dossier/{rec['id']}"
    src = READ % {"classes": classes, "field": field}
    wid = _install(hub, src.replace('id = "read-dossier"', f'id = "{wid}"', 1))
    run = hub.engine.run(hub.engine.start(amara, wid, record=ref)["id"])
    got = hub.engine.context(amara, item_for(hub, run, "read"))["context"][f"file:{field}"]
    return got, att, ref


@pytest.fixture
def desk(hub):
    hub.approve(M(hub, "amara"), "type", "Dossier", hub.propose("type", M(hub, "rana"), DOSSIER, "dossiers")["version"])
    return hub


def test_a_step_reading_a_file_of_its_record_is_shown_what_it_is_and_its_words(desk):
    got, att, ref = context_of(desk, (b"Two coats of sealant, then cure.", "notes.txt", "text/plain"))
    assert got == {"ref": ref, "field": "file", "blob": att["blob"], "name": "notes.txt", "contentType": "text/plain",
                   "size": 32, "text": "Two coats of sealant, then cure.", "picture": None}
    assert desk.db.events.count({"action": "record.viewed", "subject": ref, "data.how": "file"}) == 1   # and it is on the track


def test_a_step_is_given_no_file_where_the_record_holds_none_or_the_field_is_not_a_file_or_not_its_class(desk):
    assert context_of(desk, None)[0] is None                                       # nothing kept in the field
    assert context_of(desk, (b"x", "a.txt", "text/plain"), field="title", wid="read-title")[0] is None   # not a file field
    assert context_of(desk, (b"x", "a.txt", "text/plain"), field="missing", wid="read-missing")[0] is None
    assert context_of(desk, (b"x", "a.txt", "text/plain"), classes="workshop-billing", wid="read-billing")[0] is None
