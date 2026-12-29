"""An agent mentioned in a comment edits the document with ``edit_file`` (issue #193, phase P2).

The runner offers the tool only where ``Coedit.offer`` says the mention may be acted on; the model writes a plan (data), Nova's
code checks it and makes the tracked change through ``Coedit.edit``, and the agent tells the mention's thread what it did, in
words Nova writes from the edit's result. Stand-in model, the test Collabora and real Mongo (the fixtures of
``test_coedit.py``); a model never sends a command."""

import json
import re

import pytest

from conftest import M, make_doc, quiet
from dmslib import coedit as ce, of
from nova import office_write
from nova.agents.runner import AgentRunner, LocalClient
from nova.models import ModelGateway
from nova.mentions import mentions_of

from test_coedit import AGENT, DOCX, NEW, OLD, PERSON, TEXT, asked, add_row, docx_parts, events, replace, stage, stage_grid, table_rows, versions  # noqa: F401 - stage, stage_grid are fixtures

pytestmark = pytest.mark.integration   # a real Collabora


@pytest.fixture
def ed(stage):
    """The stage of ``test_coedit`` with Collabora set up on the hub, as the web server does."""
    hub, w, host, ref, row = stage
    hub.editor = w
    yield hub, w, ref, row
    del hub.editor


@pytest.fixture
def ed_grid(stage_grid):
    """The same, on a document with a table of tasks."""
    hub, w, host, ref, row = stage_grid
    hub.editor = w
    yield hub, w, ref, row
    del hub.editor


def file_mention(hub, row):
    """The same mention as made in a comment inside the Word file."""
    hub.db.mentions.set(row["id"], {"file": "Visitors.docx", "field": "file"})
    return hub.db.mentions.get(row["id"])


def thread_of(hub, row):
    return [r["body"] for r in hub.db.live_comments.get(row["anchor"])["replies"] if r["by"] == row["member"]]


def run(hub, plans, seen=None, mention=None):
    """One round of the agent. ``plans``: what the model sends to edit_file, in turn (a plan is the tool's arguments)."""
    seen = [] if seen is None else seen

    def chat(ctx):
        seen.append(ctx)
        assert len(seen) < 8, "the loop does not stop"
        if len(ctx["results"]) < len(plans):
            return {"calls": [{"id": f"e{len(ctx['results'])}", "name": "edit_file", "args": plans[len(ctx["results"])]}]}
        return {"text": "done"}
    gateway = ModelGateway(hub, standins={"chat": chat, "mention": mention or (lambda ctx: {"body": "I only answer."})},
                           scripted=True)
    return AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()


def plan(*steps):
    return {"steps": list(steps)}


def tools_offered(hub, row):
    seen = []
    run(hub, [], seen)
    return seen[0]["tools"] if seen else None


def test_a_file_comment_mention_gives_a_tracked_change_a_version_by_the_agent_and_a_reply_in_the_thread(ed):
    hub, w, ref, row = ed
    row = file_mention(hub, row)
    seen = []
    run(hub, [plan(replace(), {"op": "comment", "on": "Badges", "text": "Same-day, as asked."})], seen)
    assert seen[0]["tools"] == ["mention_search", "mention_read", "edit_file"]
    body = docx_parts(hub, ref)["word/document.xml"]
    assert len(re.findall(r"<w:del\b", body)) == 1 and len(re.findall(r"<w:ins\b", body)) >= 1      # tracked, not rewritten
    last = versions(hub, ref)[-1]
    assert last["actor"] == AGENT and last["version"] == 2 and len(versions(hub, ref)) == 2
    [said] = thread_of(hub, row)
    assert said.startswith("I made 2 of 2 steps as tracked changes and saved them as version 2")
    assert f"Step 1, replace “{OLD}” with “{NEW}”: applied." in said
    assert "Step 2, comment “Same-day, as asked.” on “Badges”: applied." in said
    assert hub.db.mentions.get(row["id"])["answered"] and hub.db.mentions.get(row["id"])["edited"]
    assert [e["data"]["mention"] for e in events(hub, "coedit.saved")] == [row["id"]]


def test_a_mention_on_the_record_does_the_same_on_the_records_file(ed):
    hub, w, ref, row = ed
    assert not row["file"]                                    # made on the record, not in the file
    run(hub, [plan(replace())])
    assert "<w:del" in docx_parts(hub, ref)["word/document.xml"]
    assert versions(hub, ref)[-1]["actor"] == AGENT
    [said] = thread_of(hub, row)
    assert said.startswith("I made 1 of 1 step as tracked changes") and "Step 1, replace" in said
    assert hub.db.mentions.get(row["id"])["answered"]


def test_the_tool_is_not_offered_for_a_document_in_force_a_readers_comment_or_a_web_agent(ed):
    hub, w, ref, row = ed
    assert tools_offered(hub, row) == ["mention_search", "mention_read", "edit_file"]
    # a reader's comment (jo may only comment) cannot assign an edit
    jo = asked(hub, ref, by="jo")
    hub.db.mentions.set(row["id"], {"answered": True})
    assert tools_offered(hub, jo) == ["mention_search", "mention_read"]
    assert thread_of(hub, jo) == ["I only answer."]
    # a document in force
    installer = {"id": "module:dms", "kind": "automation", "name": "Document control", "status": "active"}
    att = hub.add_file(M(hub, PERSON), "Document", office_write.docx("Visitors", [("p", TEXT)]), "Released.docx", DOCX)
    rel = f"Document/{make_doc(hub, installer, {'title': 'Released', 'status': 'released', 'file': att})['id']}"
    released = asked(hub, rel)
    assert tools_offered(hub, released) == ["mention_search", "mention_read"]
    assert not events(hub, "coedit.refused")                  # not offering is quiet: nothing was asked of Collabora
    # a web agent only answers
    fresh = asked(hub, ref)
    hub.is_web_agent = lambda m: m["id"] == AGENT
    try:
        assert "reads outside words" in ce.Coedit(w).offer(fresh["id"])
        assert not mentions_of(hub).may_edit_for(M(hub, AGENT), fresh)
    finally:
        del hub.is_web_agent
    assert mentions_of(hub).may_edit_for(M(hub, AGENT), fresh)


def test_no_collabora_set_up_means_the_tool_is_not_offered(ed):
    hub, w, ref, row = ed
    del hub.editor
    try:
        assert tools_offered(hub, row) == ["mention_search", "mention_read"]
        assert not hub.db.mentions.get(row["id"]).get("edited")
    finally:
        hub.editor = w


def test_a_bad_plan_goes_back_once_in_words_and_the_second_makes_the_agent_say_it_could_not(ed):
    hub, w, ref, row = ed
    bad = plan({"op": "delete", "find": "x"})
    seen = []
    run(hub, [bad, bad], seen)
    assert len(seen) == 2                                      # told once, tried once more, no third round
    assert "the plan has problems" in seen[1]["results"][0]["text"] and "op is one of" in seen[1]["results"][0]["text"]
    [said] = thread_of(hub, row)
    assert said.startswith("I could not change the document: the plan I made did not fit twice") and "op is one of" in said
    assert len(versions(hub, ref)) == 1 and not hub.db.mentions.get(row["id"]).get("edited")
    assert hub.db.mentions.get(row["id"])["answered"]


def test_a_plan_corrected_after_the_first_refusal_is_made(ed):
    hub, w, ref, row = ed
    run(hub, [plan({"op": "delete", "find": "x"}), plan(replace())])
    [said] = thread_of(hub, row)
    assert said.startswith("I made 1 of 1 step") and len(versions(hub, ref)) == 2


def test_steps_that_were_not_applied_are_named_in_the_reply_with_why(ed):
    hub, w, ref, row = ed
    run(hub, [plan(replace("approve every request within a week", "x"), replace(), {"op": "insert", "after": "Visitors", "text": "!"})])
    [said] = thread_of(hub, row)
    lines = said.splitlines()
    assert lines[0].startswith("I made 1 of 3 steps as tracked changes and saved them")
    assert "not applied: " in lines[1] and "Step 1, replace “approve every request within a week”" in lines[1]
    assert lines[2].endswith("applied.") and "not applied" not in lines[2]
    assert "not applied: " in lines[3] and "2 times" in lines[3]


def test_a_plan_that_applies_nothing_says_so_and_makes_no_version(ed):
    hub, w, ref, row = ed
    run(hub, [plan(replace("nowhere in it", "x"))])
    [said] = thread_of(hub, row)
    assert said.startswith("I changed nothing: none of the 1 step could be applied.") and "not applied" in said
    assert len(versions(hub, ref)) == 1


def test_a_refused_edit_is_told_in_words(ed):
    hub, w, ref, row = ed
    mine = of(hub).coedit                      # the copy the agent's round goes through
    real = mine.Coedit.allow

    def allow(self, mid, *, quiet=False):
        if quiet:
            return real(self, mid, quiet=True)
        raise mine.EditRefused("the document was sent to review a moment ago")
    mine.Coedit.allow = allow
    try:
        run(hub, [plan(replace())])
    finally:
        mine.Coedit.allow = real
    assert thread_of(hub, row) == ["I did not change the document: the document was sent to review a moment ago"]
    assert len(versions(hub, ref)) == 1


def test_an_edit_is_made_once_for_a_mention(ed):
    hub, w, ref, row = ed
    mentions_of(hub).read_tool(M(hub, AGENT), row["id"], "edit_file", plan(replace()))
    again = mentions_of(hub).read_tool(M(hub, AGENT), row["id"], "edit_file", plan(replace("Badges", "Passes")))
    assert again["refused"] and again["spent"] and "already" in again["body"]
    assert len(versions(hub, ref)) == 2


def test_a_mention_that_asks_a_question_is_answered_by_the_model_as_before(ed):
    hub, w, ref, row = ed
    run(hub, [], mention=lambda ctx: {"body": "It says two days."})
    assert thread_of(hub, row) == ["It says two days."] and len(versions(hub, ref)) == 1
    assert not hub.db.mentions.get(row["id"]).get("edited")


def test_a_plan_with_add_row_steps_grows_a_table_through_edit_file_and_the_agent_is_told_how(ed_grid):
    hub, w, ref, row = ed_grid
    row = file_mention(hub, row)
    seen = []
    run(hub, [plan(add_row("Test beta", "Docs", "Cy", "July"), add_row("Docs", "Release", "Di", "Aug"))], seen)
    assert [c for c, _ in table_rows(hub, ref)][-3:] == [["Test beta", "Bo", "June"], ["Docs", "Cy", "July"], ["Release", "Di", "Aug"]]
    assert [new for _, new in table_rows(hub, ref)] == [False, False, False, True, True]        # tracked, for a person to accept
    [said] = thread_of(hub, row)
    assert said.startswith("I made 2 of 2 steps as tracked changes") and "Step 2, add a row after \u201cDocs\u201d" in said
    # the model is told the step exists, in the prompt and in the tool's schema, which accepts its cells
    from nova.sources import EDIT_SCHEMA
    item = EDIT_SCHEMA["properties"]["steps"]["items"]
    assert "add_row" in item["properties"]["op"]["enum"] and item["properties"]["cells"]["type"] == "array"
    from nova.agents.runner import MENTION_EDITING, STEP_EDITING
    assert "add_row" in MENTION_EDITING and "add_row" in STEP_EDITING
