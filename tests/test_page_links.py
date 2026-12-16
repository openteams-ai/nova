"""A page's text links records by title, key or number (``[[On-call guide]]``, ``[[sop-014]]``) and the record names the page on its
Linked tab. Tried on the test ``Note`` type, a page with text (a controlled document has none: its words are its file)."""
import pytest

from conftest import M
from notes import notes  # noqa: F401 - a fixture: dms and a few notes
from test_web import server  # noqa: F401 - a fixture the notes use


def _note(hub, title, body, notebook=None, **more):
    book = notebook or hub.records.search("Notebook", limit=1)[0]
    return hub.create_record(M(hub, "rana"), "Note", {"title": title, "body": body, "keeper": "rana",
                                                      "owned_by": {"reference": f"Notebook/{book['id']}"}, **more})


def _sop(hub):
    return next(r for r in hub.records.search("Document") if r.get("number") == "SOP-014")


def test_a_page_links_another_by_title_even_before_the_page_exists(notes):  # noqa: F811
    hub, _ = notes
    amara = M(hub, "amara")
    home = _note(hub, "A handbook", "Start with the [[A guide]] and [[SOP-014]].")
    sop = _sop(hub)
    note_type = hub.record_type("Note")
    assert hub.mention_links(note_type, home) == [("mentions", f"Document/{sop['id']}")]
    guide = _note(hub, "A guide", "Who is on call this week.")
    assert ("mentions", f"Note/{guide['id']}") in hub.mention_links(note_type, home)   # made when the guide is created
    assert {"rel": "mentions", "ref": f"Note/{home['id']}", "hand": False} in hub.linked(amara, f"Note/{guide['id']}")
    assert {"rel": "mentions", "ref": f"Note/{home['id']}", "hand": False} in hub.linked(amara, f"Document/{sop['id']}")


def test_a_page_links_a_record_by_its_key_or_the_number_people_call_it_and_only_its_readers_are_told_which(notes):  # noqa: F811
    """[[DOC-7]] or [[SOP-014]] in a page's text links the record people name so, in any case: its key, or the value of
    a field marked ``identifier`` (a document's number). A page naming a number no record has yet links the record given
    it, and no longer one that gives it up. Which record a number names is told only to who may read its type."""
    from nova import schema
    from nova.workflows import DefinitionError
    hub, _ = notes
    amara = M(hub, "amara")
    sop = _sop(hub)
    sref = f"Document/{sop['id']}"
    key = hub.key_of(sref)
    assert hub.find_key(amara, " sop-014 ") == {"key": key, "ref": sref, "identifier": "SOP-014"}
    outsider = M(hub, "scribe-agent")
    assert not hub.may_read(outsider, "Document") and hub.find_key(outsider, "SOP-014") is None
    page = _note(hub, "Critical results", f"Follow [[sop-014]] (or [[{key.lower()}|the procedure]]); the form is [[FRM-900]].")
    pref = f"Note/{page['id']}"
    assert hub.mention_links(hub.record_type("Note"), page) == [("mentions", sref)]
    assert {"rel": "mentions", "ref": pref, "hand": False} in hub.linked(amara, sref)
    form = hub.create_record(M(hub, "rana"), "Document", {"title": "Critical result form", "number": "FRM-900", "keeper": "amara",
                                                          "owned_by": sop["owned_by"]})
    fref = f"Document/{form['id']}"
    assert {"rel": "mentions", "ref": pref, "hand": False} in hub.linked(amara, fref)  # named before it had the number
    hub.update_record(M(hub, "rana"), fref, {"number": "FRM-901"})
    assert {"rel": "mentions", "ref": pref, "hand": False} not in hub.linked(amara, fref)
    assert hub.mention_links(hub.record_type("Note"), hub.records.read("Note", page["id"])) == [("mentions", sref)]
    for bad in ('type = "number"\nidentifier = true\n', 'type = "list"\nidentifier = true\n'):
        with pytest.raises(DefinitionError, match="identifier is for a string field of one value"):
            schema.parse('id = "X"\nscheme = "documents"\n[[field]]\nname = "n"\n' + bad)
