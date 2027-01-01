"""``own.fill-document`` through ``dms.fill-document`` in place of ``sbir.fill-document`` (#770, ``modules/sbir/REBUILD.md``): an organization
that fills that way, and where what it leaves differs from the module. The module's own tests run on it in ``test_sbir_fill_own_words.py``,
``_figures``, ``_rows`` and ``_blank``, each a file so that they run side by side."""
import json

import pytest

from conftest import prepared  # noqa: F401
from test_dms_templates import document_xml, fake  # noqa: F401 - fake is a fixture
from builders.sbir_own import APPROVER
from test_sbir import MODULE, firm as theirs  # noqa: F401
from test_sbir_rw_fill import SHOWN, citing, file_comments, figure_template  # noqa: F401
from test_sbir_submission import accepted, analyst_leaving, comments_on, fill_loop  # noqa: F401
from test_sbir_setup_own import ALONE, own_action

WF = "sbir-submission"
PARAMS = ("fields", "rows", "notes", "gaps", "figures", "left_blank", "by_kind")
OUT = ("values", "notes", "table_rows", "sources", "said", "left_blank", "figures")


def swapped(wf):
    count = 0
    for state in wf["state"]:
        for step in state.get("work") or []:
            if (step.get("save") or {}).get("action") == "sbir.fill-document":
                save = step["save"]
                step["save"] = {"id": save["id"], "title": save["title"], "action": "dms.fill-document", "unread": True, "on_fail": save["on_fail"],
                                "through": {"action": "own.fill-document", "as": "workflow", "reads": ["Document"],
                                            "params": {**{n: f"{{{{fill.{n}}}}}" for n in PARAMS}, "agent": "{{fill.by_name}}"}},
                                "params": {"next_part": True, "mark": True, **{n: f"{{{{through.{n}}}}}" for n in OUT}}}
                count += 1
    assert count == 1
    return wf


@pytest.fixture
def firm(theirs):  # noqa: F811 - in place of the module's: the same organization, filling by its own action
    for doc in SHOWN:   # the documents the module's tests say the analyst was shown, as records: what it wrote is told by them
        theirs.records.create("Document", {"id": doc["doc"], "title": doc["title"]})
    boss = theirs.member(APPROVER)
    own_action(theirs, "fill-document")
    wf = swapped(json.loads((MODULE / "workflows" / f"{WF}.json").read_text(encoding="utf-8")))
    try:
        got = theirs.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    theirs.approve_workflow(boss, WF, got["version"], alone=ALONE)
    return theirs


# what the module says in a comment on the submission an own action cannot (its run's words go into drafts alone): it is in the document
ON_THE_SUBMISSION = "says it in a comment on the submission; here it is a comment in the document"
DIFFERS = {name: ON_THE_SUBMISSION for name in (
    "test_a_hand_in_s_gaps_comment_does_not_name_the_agent",
    "test_the_analyst_agent_s_gaps_comment_still_names_the_agent_and_is_marked_as_from_outside",
    "test_a_key_the_analyst_was_not_shown_is_dropped_and_named_in_the_chunk_s_comment_not_refused",
    "test_a_long_list_of_keys_that_were_not_shown_is_named_up_to_twelve_and_then_counted",
    "test_a_long_comment_about_a_chunk_is_cut_and_not_lost",
    "test_a_note_that_could_not_be_placed_is_said_on_the_submission",
    "test_a_figure_for_a_field_that_is_not_of_the_chunk_is_left_out_and_the_others_are_drawn",
    "test_the_comment_on_figures_not_drawn_names_nobody",
    "test_a_figure_only_the_drawing_finds_wrong_costs_no_other",
    "test_a_row_still_wrong_is_left_out_and_named_and_costs_no_other_row_and_no_field",
    "test_a_table_of_two_rows_grows_to_the_five_items_the_analyst_gives_and_nothing_else_does")}
DIFFERS["test_an_answer_that_cites_two_documents_leaves_the_words_in_the_file_and_the_form_names_both"] = (
    "a document cited by its number is not a source: Nova gives the keys of what was shown, and no other name")


DIFFERS["test_the_analyst_leaves_a_document_blank_that_does_not_apply_and_everyone_after_it_is_told"] = (
    "what goes through an action says nobody has read it, and a release refuses such a document until a person says they have")


def kept_here(names: dict) -> None:
    """Of the module's tests collected into ``names``, those that differ are left out."""
    for name in DIFFERS:
        names.pop(name, None)


def test_what_could_not_be_established_is_a_comment_in_the_document_and_none_on_the_submission(firm, monkeypatch, fake):
    fake()
    analyst_leaving(firm, monkeypatch, "pi_name", gaps="The principal investigator was not shown.")
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    docref = figure_template(firm, ref)
    fill_loop(firm, ref)
    said = [c["text"] for c in file_comments(firm, docref) if "principal investigator was not shown" in c["text"]]
    assert said and all(t.startswith("What the analyst agent could not establish: ") for t in said), said
    assert not [c for c in comments_on(firm, ref) if "principal investigator was not shown" in c["body"]]


def test_a_key_it_was_not_shown_is_left_out_of_the_sources_and_named_in_the_document(firm, monkeypatch, fake):
    fake()
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    seen = citing(firm, monkeypatch, {0: "[[DOC-99]] Written from [[DOC-12]]."})
    fill_loop(firm, ref)
    said = [c["text"] for c in file_comments(firm, seen["document"]) if "not shown" in c["text"]]
    assert len(said) == 1 and "DOC-99" in said[0] and "DOC-12" not in said[0], said
    assert not [c for c in comments_on(firm, ref) if "not shown" in c["body"]]
