"""``dms.write-words`` into a file field of the run's own record (``into``) and with the words kept in one (``keep_as``), through an action
that changes nothing (#770). Invented: the sheets of ``tests/builders/agent_writes.py``."""
import json

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, drafted, rec
from conftest import M
from nova import acting, agent_writes, web_access
from nova.engine import Engine
from nova.hub import Invalid
from nova.limits import SEE
from test_dms_required_fields import dlib, dms  # noqa: F401 - dms is a fixture
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)
from test_limits import may_limit
from test_own_actions import approved

CODE = "def run(input):\n    return {'output': {'words': input['params']['body']}}\n"
OPENED = "https://example.org/opened"
WORDS = "The bay is shallow. See https://example.org/opened and https://example.org/never."
FIELDS = [{"name": "dossier", "label": "Research notes", "type": "attachment", "by": "workflow", "accept": ["docx"]},
          {"name": "notes", "label": "Notes kept", "type": "attachment", "by": "workflow", "accept": ["md"]},
          {"name": "by_hand", "label": "A file by hand", "type": "attachment"}]


@pytest.fixture
def sheets(dms, monkeypatch, internet_on):
    hub = dms
    monkeypatch.setattr(hub.pack, "internet", world.OUTSIDE, raising=False)
    monkeypatch.setattr(web_access, "states_for", lambda *a: frozenset())
    monkeypatch.setattr(Engine, "web_opened", lambda self, run, sid: [{"url": OPENED, "final": OPENED}] if sid == "write" else [])
    monkeypatch.setattr(world, "SHEET", {**world.SHEET, "field": [*world.SHEET["field"], *FIELDS]})
    refs = world.build(hub)
    approved(hub, json.dumps({"id": "work-out", "title": "Work out the words", "record": "Sheet",
                              "params": [{"name": "body", "type": "string"}], "output": [{"name": "words", "type": "text"}], "code": CODE}))
    return hub, refs


def writing(**params) -> dict:
    way = {"action": "own.work-out", "params": {"body": "{{write.body}}"}, "as": "workflow"}
    return {"action": "dms.write-words", "unread": True, "through": way,
            "params": {"words": "{{through.words}}", "title": "The bay", **params}}


def drafting(step) -> str:
    return world.drafting(step, web=True)


def run_(h, refs, step, body=WORDS):
    try:
        world.in_force(h, drafting(step))
    except Invalid as e:
        raise AssertionError(e.problems) from None
    return drafted(h, "drafting", refs["sheet"], body)


def refused(h, step) -> str:
    with pytest.raises(Invalid) as e:
        h.propose_workflow(M(h, "jo"), drafting(step), "x")
    return " ".join(e.value.problems)


def held(h, ref, field):
    att = rec(h, ref).get(field)
    return None if not att else (att["name"], h.db.get_file(att["blob"])[0])


def word_text(h, data) -> str:
    from nova import filetext
    return "\n".join(b["text"] for b in filetext.blocks_of(data, "a.docx", dlib(h).word_write.DOCX)["blocks"])


def test_the_words_go_into_the_field_as_a_word_file_and_the_record_is_marked(sheets):
    h, refs = sheets
    run, st = run_(h, refs, writing(into="dossier"))
    assert st["state"] == "done", st
    name, data = held(h, refs["sheet"], "dossier")
    text = word_text(h, data)
    assert name == "The bay.docx" and "The bay is shallow." in text and "No person has checked it yet." in text
    assert OPENED in text and "example.org/never" not in text
    assert held(h, refs["sheet"], "notes") is None and held(h, refs["sheet"], "extract") is None
    mark = agent_writes.mark_of(rec(h, refs["sheet"]))
    assert mark["by"] == M(h, AGENT)["name"] and mark["fields"] == ["dossier"] and mark["words"] is True
    assert rec(h, refs["sheet"])["meta"]["kept"]["outside"] is True
    assert "bay is shallow" not in json.dumps(h.engine.run(run["id"])["ctx"]["keep"])
    with acting.at_a_page(M(h, "amara")):
        h.mark_read(M(h, "amara"), refs["sheet"])
    assert agent_writes.mark_of(rec(h, refs["sheet"])) is None


def test_the_same_words_are_kept_as_markdown_with_what_was_taken_out_gone(sheets):
    h, refs = sheets
    run, st = run_(h, refs, writing(into="dossier", keep_as="notes"))
    assert st["state"] == "done", st
    name, data = held(h, refs["sheet"], "notes")
    text = data.decode()
    assert name == "The bay.md" and text.startswith("The bay is shallow.") and OPENED in text and "example.org/never" not in text
    assert "No person" not in text and held(h, refs["sheet"], "dossier")
    assert agent_writes.mark_of(rec(h, refs["sheet"]))["fields"] == ["dossier", "notes"]
    assert "nova" not in text.lower()


@pytest.mark.parametrize("params, words", [
    ({"into": "{{write.body}}"}, "never from an answer"),
    ({"into": "by_hand"}, "can be changed by hand"),
    ({"into": "summary"}, "is not a field that holds one file"),
    ({"into": "nothing"}, "has no field called nothing"),
    ({"into": "notes"}, "does not take a Word file"),
    ({"into": "dossier", "keep_as": "dossier"}, "name one field"),
    ({"keep_as": "dossier"}, "does not take Markdown"),
    ({"into": "dossier", "document": "Document/none"}, "is not also given a document"),
])
def test_what_the_step_names_is_asked_as_the_workflow_is_proposed(sheets, params, words):
    h, refs = sheets
    said = refused(h, writing(**params))
    assert words in said, said


def test_a_field_is_named_only_with_through(sheets):
    h, refs = sheets
    step = {"action": "dms.write-words", "params": {"into": "dossier", "words": "x"}}
    assert "goes with through" in refused(h, step)


def test_any_other_action_still_writes_no_file_unread(sheets):
    h, refs = sheets
    approved(h, json.dumps({"id": "file-it", "title": "File it", "record": "Sheet", "params": [{"name": "body", "type": "string"}],
                            "writes": {"set": ["dossier"]},
                            "code": "def run(input):\n    return {'set': {'dossier': {'name': 'a.docx', 'text': input['params']['body']}}}\n"}))
    run, st = run_(h, refs, {"action": "own.file-it", "unread": True, "params": {"body": "{{write.body}}"}})
    assert st["state"] == "failed" and "the action writes a file" in st["error"], st
    assert held(h, refs["sheet"], "dossier") is None


def test_the_approver_reads_where_it_goes(sheets):
    h, refs = sheets
    version = h.propose_workflow(M(h, "jo"), drafting(writing(into="dossier", keep_as="notes")), "x")["version"]
    said = " ".join(agent_writes.told(h, h.workflow("drafting", version)[0]))
    assert "into the research notes of sheets, as a Word file, and the same words into the notes kept of sheets, as Markdown" in said, said


@pytest.mark.parametrize("why", ["not a draft", "read by fewer", "the kept file fails"])
def test_nothing_is_written_when_either_may_not_be(sheets, monkeypatch, why):
    h, refs = sheets
    world.in_force(h, drafting(writing(into="dossier", keep_as="notes")))
    run = h.engine.start(M(h, "rana"), "drafting", record=refs["sheet"])
    if why == "not a draft":
        h.move_record(M(h, "amara"), refs["sheet"], "held")
    if why == "read by fewer":   # (what the action was given is not for everybody who reads the fields)
        monkeypatch.setattr(Engine, "_own_carries", lambda self, run, block, target, fields=(): False)
    if why == "the kept file fails":
        real = h.add_file

        def add(actor, rtype, data, name, *a, **kw):
            if name.endswith(".md"):
                raise Invalid("no room")
            return real(actor, rtype, data, name, *a, **kw)
        monkeypatch.setattr(h, "add_file", add)
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": WORDS})
    st = h.engine.run(run["id"])["steps"]["keep"]
    assert st["state"] == "failed", st
    assert held(h, refs["sheet"], "dossier") is None and held(h, refs["sheet"], "notes") is None
    assert agent_writes.mark_of(rec(h, refs["sheet"])) is None


def test_the_field_is_asked_again_at_the_write(sheets, monkeypatch):
    h, refs = sheets
    world.in_force(h, drafting(writing(into="dossier")))
    run = h.engine.start(M(h, "rana"), "drafting", record=refs["sheet"])
    monkeypatch.setattr("nova.through.field_problem", lambda rt, name, how: "It is not one a workflow alone writes")
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": WORDS})
    st = h.engine.run(run["id"])["steps"]["keep"]
    assert st["state"] == "failed" and held(h, refs["sheet"], "dossier") is None, st


def test_nothing_is_written_when_the_agent_was_shown_what_fewer_may_read(sheets, monkeypatch):
    """By a limit itself, not a stand-in for one: the agent was shown a batch that only some people may open."""
    h, refs = sheets
    may_limit(h, "Batch", *M(h, "amara")["roles"])
    amara = M(h, "amara")
    with acting.at_a_page(amara):
        h.set_limit(amara, refs["other"], SEE, people=["amara", "rana"], why="Not for everybody")
    monkeypatch.setattr(Engine, "sources_shown", lambda self, run, sid: [{"ref": refs["other"]}] if sid == "write" else [])
    run, st = run_(h, refs, writing(into="dossier"))
    assert st["state"] == "failed" and held(h, refs["sheet"], "dossier") is None, st
    assert agent_writes.mark_of(rec(h, refs["sheet"])) is None
