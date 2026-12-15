"""An edit saved from an older version of a record cannot overwrite what someone else saved meanwhile: what only one
person changed is kept, what both changed must be chosen, and the form says who changed it and when."""

from builders import dms as dms_data
import pytest

from conftest import M, make_doc, snapshot_onto
from test_module_workflows import install
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    def build(h):
        install(h, "dms")
        dms_data.build(h)
    snapshot_onto(hub, "dms-page", build, modules=["dms"])
    return hub


def _two_people(hub):
    """A draft document, opened for editing by rana and by noor at the same version."""
    doc = make_doc(hub, M(hub, "rana"), {"title": "Sharps", "keeper": "rana"})
    ref = f"Document/{doc['id']}"
    return ref, doc["id"], str(hub.record_version(ref))


def _save(server, hub, who, rid, version, **fields):
    return call(server, "POST", f"/records/Document/{rid}/edit", token(hub, who), form={"_version": version, **fields})


def test_two_edits_of_the_same_field_conflict_and_a_second_save_without_a_choice_is_refused(dms, server):
    hub = dms
    ref, rid, v1 = _two_people(hub)
    assert _save(server, hub, "rana", rid, v1, title="Sharps handling")[0] == 303
    code, page = _save(server, hub, "amara", rid, v1, title="Sharps disposal")  # started from the old version
    assert code == 409 and f"{hub.member('rana')['name']} changed title while you were editing it" in page
    assert "Sharps handling" in page and "Sharps disposal" in page  # theirs beside this person's
    assert 'name="_pick_title" value="theirs"' in page and 'name="_pick_title" value="mine"' in page
    assert hub.records.read("Document", rid)["title"] == "Sharps handling"  # nothing was lost
    now = str(hub.record_version(ref))
    assert f'name="_version" value="{now}"' in page and f'name="_base" value="{v1}"' in page  # the new version, kept base
    # saved again with the new version and no choice: still refused, nothing overwritten
    code, again = _save(server, hub, "amara", rid, now, title="Sharps disposal", _base=v1)
    assert code == 409 and "Sharps handling" in again
    assert hub.records.read("Document", rid)["title"] == "Sharps handling"
    # chosen: theirs keeps theirs, mine saves this person's
    assert _save(server, hub, "amara", rid, now, title="Sharps disposal", _base=v1, _pick_title="theirs")[0] == 303
    assert hub.records.read("Document", rid)["title"] == "Sharps handling"
    now = str(hub.record_version(ref))
    assert _save(server, hub, "amara", rid, now, title="Sharps disposal", _base=v1, _pick_title="mine")[0] == 303
    assert hub.records.read("Document", rid)["title"] == "Sharps disposal"


def test_edits_of_different_fields_both_survive(dms, server):
    hub = dms
    ref, rid, v1 = _two_people(hub)
    assert _save(server, hub, "rana", rid, v1, title="Sharps handling")[0] == 303
    code, _ = _save(server, hub, "amara", rid, v1, title="Sharps", change_summary="Wording tidied")  # title not changed by noor
    assert code == 303
    got = hub.records.read("Document", rid)
    assert got["title"] == "Sharps handling" and got["change_summary"] == "Wording tidied"


def test_the_edit_page_is_titled_with_the_record_s_key_and_cancel_returns_to_where_the_person_was(dms, server):
    hub = dms
    ref, rid, _ = _two_people(hub)
    key = hub.key_of(ref)
    code, page = call(server, "GET", f"/records/{ref}?edit=1", token(hub, "rana"))
    assert code == 200 and f"Editing {key}" in page.split("</title>", 1)[0]
    assert f'class="btn secondary" href="/records/{ref}"' in page  # opened with no other page before it: the record


def test_a_choice_made_on_an_old_card_is_asked_again_when_the_record_was_saved_since(dms, server):
    hub = dms
    ref, rid, v1 = _two_people(hub)
    assert _save(server, hub, "rana", rid, v1, title="Sharps handling")[0] == 303
    code, _ = _save(server, hub, "amara", rid, v1, title="Sharps disposal")
    assert code == 409
    shown = str(hub.record_version(ref))                       # the version the card was shown at
    hub.update_record(M(hub, "rana"), ref, {"title": "Sharps handling, again"})   # saved again before the choice
    code, page = _save(server, hub, "amara", rid, shown, title="Sharps disposal", _base=v1, _pick_title="mine")
    assert code == 409 and "saved again since you were shown the choices" in page
    assert hub.records.read("Document", rid)["title"] == "Sharps handling, again"      # the old choice overwrote nothing
    assert 'value="mine" required checked' not in page         # and none is ticked for them
    now = str(hub.record_version(ref))
    assert _save(server, hub, "amara", rid, now, title="Sharps disposal", _base=v1, _pick_title="mine")[0] == 303
    assert hub.records.read("Document", rid)["title"] == "Sharps disposal"


def test_cancel_goes_back_to_the_page_the_form_was_opened_from_under_a_gateway_too(dms):
    from nova.web.server import App
    app = App(dms, dev=True)
    url = "/records/Document/x"
    cancel = lambda **h: app._cancel_to({"headers": h}, url)  # noqa: E731
    assert cancel(host="nova.test", referer="http://nova.test/records/Document") == "/records/Document"
    assert cancel(host="127.0.0.1:8200", **{"x-forwarded-host": "apps.example.org"},
                  referer="https://apps.example.org/records/Document?tab=work") == "/records/Document?tab=work"
    assert cancel(host="nova.test", referer="https://elsewhere.example/records/Document") == url      # another site
    assert cancel(host="nova.test", referer="http://nova.test/records/Document/x/edit") == url        # the form itself
    assert app._cancel_to({"headers": {}}, url, {"_cancel": "/records/Do\r\ncument\t?x=1\n"}) == "/records/Document?x=1"
    assert app._cancel_to({"headers": {}}, url, {"_cancel": "//elsewhere.example/x"}) == url
    assert "\n" not in cancel(host="nova.test", referer="http://nova.test/records/Do%0d%0acument") and \
        "\r" not in cancel(host="nova.test", referer="http://nova.test/records/Do\r\ncument")
