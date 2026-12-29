"""Small rules of the hub that every organization relies on, each held by the behaviour a person or a pack would see:
who a view is written down for, what a table's member column may name, what an unfilled pin leaves alone, what a
signature says it covered when the signing run went on to write, what a link a gate needs is, how titles are found,
how a keyed type reads a record with no owner, who is told of a change that waits for a second policy owner, and which
upgrade needs a review. The workshop organization is the fixture; a module is dms."""

from builders import dms as dms_data
from types import SimpleNamespace

import pytest

import defs
from conftest import M, make_doc
from notes import notes  # noqa: F401 - a fixture: dms and a few notes
from test_web import server  # noqa: F401 - a fixture the notes use
from nova.hub import Denied, Invalid
from nova.records import fold
# fixtures and helpers of the rules tests (none of these files imports this one)
from test_listing import CLIENT_T, ENGAGEMENT_T
from test_rules import (CHIT, FEE_WF, FILE, JOB, edited, install, mods, tables, _in_force,  # noqa: F401 - mods: a fixture
                        _type)


# ------------------------------------------------------------------------------------------------ who is seen to look
def test_a_view_by_the_hub_s_own_automation_or_of_no_record_is_not_written_down_and_one_by_a_person_is_once(hub):
    amara = M(hub, "amara")
    ref = "Customer/" + hub.records.search("Customer", limit=1)[0]["id"]
    seen = lambda: hub.db.events.count({"action": "record.viewed", "subject": ref})  # noqa: E731
    before = hub.db.events.count({"action": "record.viewed"})
    hub.note_view({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, ref)
    hub.note_view(amara, "")
    assert hub.db.events.count({"action": "record.viewed"}) == before
    hub.note_view(amara, ref)
    hub.note_view(amara, ref)  # the same member, the same record, within the window: one view
    assert hub.db.events.count({"action": "record.viewed"}) == before + 1 and seen() == 1


# ------------------------------------------------------------------------------------------------ who a table may name
CREW = ('[[field]]\nname = "crew"\nlabel = "Crew"\ntype = "table"\n'
        '[[field.column]]\nname = "lead"\nlabel = "Lead"\ntype = "member"\n'
        '[[field.column]]\nname = "drafter"\nlabel = "Drafted by"\ntype = "member"\nagents = true\n'
        '[[field.column]]\nname = "what"\n')


def test_a_table_s_member_column_names_a_person_unless_it_says_an_agent_may_be_chosen(hub):
    """The rule of a member field holds for a table's member column (``Hub._check_people_named``): an agent in a column
    that does not say ``agents = true`` is refused in words, one in a column that does is taken, and a row the record
    already had is kept as it was."""
    amara = M(hub, "amara")
    _in_force(hub, JOB.format(top="").replace("[[signature]]", CREW + "[[signature]]", 1))
    with pytest.raises(Invalid) as exc:
        hub.create_record(amara, "Job", {"title": "Fix", "crew": [{"lead": "scribe-agent", "what": "all"}]})
    assert exc.value.problems == ["Lead is for a person: Scribe agent is an agent"]
    rec = hub.create_record(amara, "Job", {"title": "Fix", "crew": [{"lead": "amara", "drafter": "scribe-agent"}]})
    ref = f"Job/{rec['id']}"
    assert hub.read_record(amara, ref)["crew"][0]["drafter"] == "scribe-agent"
    with pytest.raises(Invalid, match="has problems"):
        hub.update_record(amara, ref, {"crew": [{"lead": "scribe-agent", "drafter": "scribe-agent"}]})
    hub.update_record(amara, ref, {"title": "Fix it", "crew": [{"lead": "amara", "drafter": "scribe-agent"}]})


# ------------------------------------------------------------------------------------------------ a pin not yet given
def test_a_record_with_nothing_in_its_pinned_field_pins_nothing_and_pins_what_is_given_later(hub):
    _type(hub, CHIT, "Chit")
    _type(hub, FILE.replace('covers = ["Entry"]\n', ''), "Packet")
    amara = M(hub, "amara")
    empty = hub.create_record(amara, "Packet", {"title": "none yet"})
    ref = f"Packet/{empty['id']}"
    assert "counted" not in hub.records.read("Packet", empty["id"])  # not an empty list of pins written in its place
    assert hub.pins_behind(hub.record_type("Packet"), hub.read_record(amara, ref)) == []
    chit = f"Chit/{hub.create_record(amara, 'Chit', {'amount': 10})['id']}"
    hub.update_record(amara, ref, {"counted": [chit]})
    (pin,) = hub.read_record(amara, ref)["counted"]
    assert pin["reference"] == chit and pin["version"] == 1 and len(pin["sha256"]) == 64


# ------------------------------------------------------------------------------------------------ what a signature covered
SHEET = ('id = "Sheet"\nkey = "SHT"\nscheme = "workshop-service"\n[[field]]\nname = "title"\n[[field]]\nname = "memo"\n'
         '[[field]]\nname = "status"\ntype = "choice"\nchoices = ["open", "done"]\n[lifecycle]\nterminal = ["done"]\nfield = "status"\n'
         'initial = "open"\n[[lifecycle.transition]]\nfrom = ["open"]\nto = "done"\n')


def test_a_signature_says_it_covered_what_its_own_run_wrote_after_it_and_that_the_record_moved_after(hub):
    """"Signed version 1, before it moved to Done": a move changes where the record is, and says so. What the signing
    run went on to write right after the signature is the decision's own, and is not said to have changed."""
    _type(hub, SHEET, "Sheet")
    amara = M(hub, "amara")
    ref = f"Sheet/{hub.create_record(amara, 'Sheet', {'title': 'Plan'})['id']}"
    hub.sign_record(amara, ref, "checked")
    (sig,) = hub.signatures(amara, ref)
    assert sig["version"] == 1 and hub.signed_covers(amara, ref, {**sig, "current": True}) == "This version"
    hub.update_record(amara, ref, {"memo": "the run's own note"}, run_id="run-signing")
    hub.update_record(amara, ref, {"status": "done"})
    sig = hub.signatures(amara, ref)[0]
    assert not sig["current"]
    # as a plain signature: the memo changed, and the record moved
    assert hub.signed_covers(amara, ref, {**sig, "run": None}) == "Signed version 1, before Memo changed and it moved to Done"
    # as a decision its run carried out: the memo was the run's, so only the later move is said
    assert hub.signed_covers(amara, ref, {**sig, "run": "run-signing"}) == "Signed version 1, before it moved to Done"


# ------------------------------------------------------------------------------------------------ links a gate wants
def test_a_link_a_step_wants_only_for_some_outcomes_is_missing_only_for_those(hub):
    need = {"rel": "report", "from": None, "min": 2, "outcomes": ["accept"]}
    step = SimpleNamespace(requires_links=[need])
    ref = "ServiceRequest/none-yet"
    assert hub.missing_links(step, ref, "decline") == []  # a need for another outcome is not this one's
    (words,) = hub.missing_links(step, ref, "accept")
    assert "report" in words.lower() and words.endswith("(2 needed, 0 so far)")
    assert hub.missing_links(step, ref) == [words]  # no outcome decided: what any wants
    assert hub.missing_links(SimpleNamespace(requires_links=[{**need, "outcomes": None}]), ref, "decline") == [words]


# ------------------------------------------------------------------------------------------------ a block not there
def test_a_workflow_that_uses_a_block_there_is_not_is_refused_naming_the_blocks_there_are(hub):
    src = FEE_WF.replace('block = "workshop-missed-appointment-fee"', 'block = "no-such-block"')
    assert src != FEE_WF
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "jo"), src, "a block that is not there")
    assert any("step assess: there is no approved block 'no-such-block' (blocks: " in p and "workshop-missed-appointment-fee" in p
               for p in exc.value.problems), exc.value.problems
    assert hub.propose_workflow(M(hub, "jo"), FEE_WF, "the block that is")["version"]


def test_a_prompt_block_s_params_may_read_only_the_run_and_what_the_step_reads(hub):
    """The words a prompt block is filled with are shown to the agent, so a step's params read the run, or what its
    ``context`` names (or something under it): the live record only for a field whose data class it reads, and never what the step does not read."""
    from nova.workflows import DefinitionError
    src = hub.workflow("workshop-customer-question")[1]["source"]
    hub.check_workflow(src)  # as it is: the question it is filled from is in its context

    def checked(question):
        bad = edited(src, lambda d: next(t for t in tables(d) if t.get("block") == "workshop-customer-reply-draft")[
            "params"].update(question=question))
        try:
            hub.check_workflow(bad)
        except DefinitionError as exc:
            return " | ".join(exc.problems)
        return ""
    assert checked("{{run.title}}") == "" and checked("{{input.question.words}}") == ""
    # the live record may be read only for a field it has, and only once its data class is in what the step reads
    assert "params read {{record.body}}; add 'record:correspondence' to the step's context" in checked("{{record.body}}")
    assert "params read {{record.name}}, but Message has no field 'name'" in checked("{{record.name}}")
    assert "params read {{input.other}}; add 'input.other' (or 'input') to the step's context" in checked("{{input.other}}")


# ------------------------------------------------------------------------------------------------ titles found
@pytest.fixture
def dms(hub):
    install(hub, "dms")
    dms_data.build(hub)
    return hub


def test_titles_written_before_a_type_kept_an_index_are_indexed_the_first_time_one_is_looked_up(notes):  # noqa: F811
    """A Document's title, and the names a page's text mentions (the test Note: a document has no text of its own)."""
    hub = notes[0]
    rana = M(hub, "rana")
    a = make_doc(hub, rana, {"title": "Alpha policy"})
    book = hub.records.search("Notebook", limit=1)[0]
    b = hub.create_record(rana, "Note", {"title": "Beta policy", "body": "see [[Alpha policy]] and [[work:12]]", "keeper": "rana",
                                         "owned_by": {"reference": f"Notebook/{book['id']}"}})
    refs = [f"Document/{a['id']}", f"Note/{b['id']}"]
    for r in refs:  # as they were when the types had no index: nothing indexed, and the hub not told it had
        hub.db.titles.delete({"_id": r})
        hub.db.mention_names.delete({"from_ref": r})
    for t in ("Document", "Note"):
        hub.db.set_setting(f"titles.indexed.2.{t}", False)
    assert hub.mention_ref(hub.record_type("Note"), "ALPHA policy") == refs[0]
    assert hub.db.titles.get(refs[0])["key"] == fold("Alpha policy") and hub.db.titles.get(refs[1])["key"] == "beta policy"
    assert [m["key"] for m in hub.db.mention_names.find({"from_ref": refs[1]})] == ["alpha policy"]  # not the work: one
    assert hub.db.get_setting("titles.indexed.2.Document") is True


# ------------------------------------------------------------------------------------------------ a key with no owner
def test_a_type_keyed_from_a_record_has_no_code_for_a_record_that_names_none(hub):
    """``scope_code``: None for a record that points at no record (a keyed type's records need one: ``_scoped_key``)."""
    keyed = _in_force(hub, CLIENT_T)
    work = _in_force(hub, ENGAGEMENT_T.replace("abstract = true\n", ""))
    amara = M(hub, "amara")
    client = hub.create_record(amara, "Client", {"name": "Quay", "code": "QUAY"})
    assert keyed.key == "CLT" and hub.scope_code(work, {"title": "x", "client": {"reference": f"Client/{client['id']}"}}) == "QUAY"
    assert hub.scope_code(work, {"title": "x"}) is None and hub._type_key("Engagement", {"title": "x"}) is None


SITE_CALL_T = """id = "SiteCall"
label = "Site call"
scheme = "workshop-visits"
owner = "Client"
key = { from = "owner" }
title = "{title}"
[[field]]
name = "title"
required = true
"""


def test_a_type_keyed_from_its_owner_has_no_code_for_a_record_whose_owner_chain_holds_none(hub):
    """``scope_code`` for a type keyed from its owner: the code of the nearest owner up the chain that has one, and None
    for a record with no owner, or one that names an owner that is not there (no code to start its key with)."""
    _in_force(hub, CLIENT_T)
    call = _in_force(hub, SITE_CALL_T)
    client = hub.create_record(M(hub, "amara"), "Client", {"name": "Quay", "code": "QUAY"})
    owned = {"title": "x", "owned_by": {"reference": f"Client/{client['id']}"}}
    assert hub.scope_code(call, owned) == "QUAY"  # the owner's code, so the None below is the missing owner
    assert hub.scope_code(call, {"title": "x"}) is None
    assert hub.scope_code(call, {"title": "x", "owned_by": {"reference": "Client/none-such"}}) is None


# ------------------------------------------------------------------------------------------------ who is told
def test_nobody_is_told_of_a_change_that_waits_for_a_second_policy_owner_when_there_is_no_one_to_tell(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    told = lambda: hub.db.events.count({"action": "approval.owners_told"})  # noqa: E731
    assert {m["id"] for m in hub.members("person") if hub.is_policy_owner(m)} == {"rana", "amara"}
    assert hub._tell_approvers(rana, 1, {"amara"}, "Waits", "It waits", "/x") == [] and told() == 0
    (item,) = hub._tell_approvers(rana, 1, set(), "Waits", "It waits", "/x", waits="roles:x")
    assert hub.db.items.get(item)["assignee"] == "amara" and told() == 1


# ------------------------------------------------------------------------------------------------ an upgrade, reviewed
def test_a_module_whose_files_are_as_they_were_reviewed_is_upgraded_without_a_second_review(hub, mods):
    """Amara reviewed the dms module and Rana put it into force. Amara then upgrades it to the files that are there, which
    are those: no one else needs to have reviewed them. Changed files are not: she is the only one who read them."""
    amara = M(hub, "amara")
    install(hub, "dms")
    assert set(hub.module_code_reviewers("dms", next(m for m in hub.pack.modules if m.id == "dms"))) == {"amara"}
    hub.upgrade_module(amara, "dms")
    assert len(hub.track.trusted({"action": "module.upgraded", "subject": "module:dms"})) == 1
    defs.edit(mods / "dms" / "workflows" / "dms-document", lambda d: d.update(title="Changed: " + d["title"]))
    with pytest.raises(Denied, match="has not been reviewed by another policy owner"):
        hub.upgrade_module(amara, "dms")
