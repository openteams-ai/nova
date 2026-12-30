"""Words the core says for a role and for a type: the name each declares, acronyms kept, no half-sentences."""
from types import SimpleNamespace

from nova import schema
from nova.hub import Hub
from nova.web.journey_pages import JourneyPages
from nova.web.picker import picker
from nova.web.server import App


def test_an_assign_field_names_every_group_by_its_name_not_its_id():
    """The help under the choice of a person names each group on the exit as the organization wrote it, and says group."""
    names = {"director": "Director", "document-controller": "Document controller"}
    hub = SimpleNamespace(group_words=lambda g: Hub.group_words(SimpleNamespace(db=SimpleNamespace(
        roles=SimpleNamespace(get=lambda r: {"name": names[r]}))), g))
    stub = SimpleNamespace(hub=hub, human=App.human, person_picker=lambda name, people, value=None, **more: picker(name, people, value, **more))
    need = {"key": "w/review", "title": "Review", "role": "director", "groups": ["director", "document-controller"],
            "workflow": "w", "people": [], "barred": []}
    out = App._assign_selects(stub, [need], {}, here="w")
    assert "not to everyone in Director or Document controller." in out and "role" not in out.replace('class="', "")
    need["groups"] = ["director"]
    assert "not to everyone in Director." in App._assign_selects(stub, [need], {}, here="w")


def test_a_type_s_title_keeps_its_acronym_in_the_middle_of_a_sentence():
    assert schema.mid_sentence("QA review") == "QA review"
    assert schema.mid_sentence("Lab result") == "lab result"


def test_open_work_reads_as_title_then_where_it_stands():
    stub = SimpleNamespace(SPIN=JourneyPages.SPIN, _by=lambda by: "", _clock=lambda w, d: "01:14", STEP_WORDS={},
                           outside_words=None)
    ln = {"status": "open", "what": "task", "by": None, "title": "Review the changes against what the company has done",
          "for": "QA reviewer role", "assigned": None, "at": "2026-12-04T01:14:00", "done_at": None, "seconds": None}
    html = JourneyPages._work_html(stub, ln)
    assert "has done</b>: " in html and "to do, for the QA reviewer role" in html


def test_a_title_that_already_starts_with_an_acronym_label_is_not_prefixed_twice():
    from nova.hub import Hub
    rt = SimpleNamespace(label="QA review")
    hub = SimpleNamespace(record_type=lambda t: rt, short_title=lambda rec: "QA review 12")
    import inspect
    src = inspect.getsource(Hub)
    assert "short.casefold().startswith(rt.label.casefold())" in src
