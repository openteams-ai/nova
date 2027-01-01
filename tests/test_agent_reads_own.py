"""An organization's own action may stand for a file where agents are concerned (``"agent_reads": "<file field>"``, ``nova/agent_reads.py``):
wherever an agent would get the file, it gets what the action answers, and nothing where that cannot be told. People read the file whole."""
import json

import pytest

from conftest import M
from nova import actions, agent_reads, asks, filetext, hooks, sandbox, sources
from nova.agent_reads import NONE_GIVEN, NOT_WHOLE, NOTE
from nova.hub import Denied, Invalid
from nova.mentions import mentions_of
from nova.workflows import DefinitionError
from test_file_in_a_steps_context import DOSSIER, READ, _install
from nova.web.server import App
from test_action_pages import get
from test_filetext_office import sheet, small_xlsx, workbook
from test_own_actions import approved

AGENT = "service-admin-agent"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BOOK = small_xlsx()   # made once: a zip is stamped with the time, and two of them differ across a second
CODE = """def run(input):
    if input['record']['fields']['title'] != 'Costs':
        return {'sheets': None}
    return {'sheets': {s['name']: {n: {} for n, cells in s['rows'] if cells[0] != 'Paint'} for s in input['sheets']}}
"""


def rule(code=CODE, **over):
    return json.dumps({"id": "no-paint", "title": "No paint for agents", "record": "Dossier", "reads": ["title"],
                       "agent_reads": "file", "code": code, **over})


def dossier(hub, title="Costs"):
    amara = M(hub, "amara")
    att = hub.add_file(amara, "Dossier", BOOK, "budget.xlsx", XLSX)
    return f"Dossier/{hub.create_record(amara, 'Dossier', {'title': title, 'file': att})['id']}", att


@pytest.fixture
def typed(hub):
    hub.approve(M(hub, "amara"), "type", "Dossier", hub.propose("type", M(hub, "rana"), DOSSIER, "dossiers")["version"])
    return hub


def read_by(hub, ref, att, who):
    """The words of the file as ``who`` is given them when asked about it."""
    return mentions_of(hub).file_text(M(hub, who), ref, "file", att["name"])


# ------------------------------------------------------------------------------------------ who may open it, and what the approver reads
@pytest.mark.usefixtures("field_lists_of_old")
def test_an_agent_that_may_not_open_the_file_is_given_nothing_of_what_the_action_answers(typed):
    closed = DOSSIER.replace('type = "attachment"', 'type = "attachment"\nscheme = "workshop-privacy"')
    ref, att = dossier(typed)
    typed.approve(M(typed, "amara"), "type", "Dossier", typed.propose("type", M(typed, "rana"), closed, "the file is the director's")["version"])
    approved(typed, rule())
    agent = M(typed, AGENT)
    assert not typed.may_read_file(agent, ref, att["blob"])
    part = agent_reads.of(typed, agent, ref, att)
    assert part.nothing and agent_reads.words(typed, part, att["blob"], BOOK, att["name"], XLSX, filetext.text_of) is None
    assert read_by(typed, ref, att, AGENT)["available"] is False


def test_the_approver_reads_which_file_and_by_whom(typed):
    version = typed.propose_action(M(typed, "jo"), rule())["version"]
    a, row = typed.action("no-paint", version)
    words = ("every agent that may open File of a dossier gets it no longer whole but as this action answers, and none of it where the action "
             "fails; the action is given every sheet of each such file and, of its dossier, Title; people who may open the file open it as before, "
             "and an agent that may not is given none of it")
    assert words in typed._signs("action", row, a, "")[0]
    assert any(words[1:] in n for n in typed.action_impact_of(None, a))
    typed.approve_action(M(typed, "rana"), "no-paint", version)


# ------------------------------------------------------------------------------------------ every road
def test_an_agent_is_not_handed_the_file_an_action_stands_for_and_a_person_is(typed):
    ref, att = dossier(typed)
    other, o_att = dossier(typed, "Notes")
    assert typed.read_file(M(typed, AGENT), ref, att["blob"])[0] == BOOK
    approved(typed, rule())
    with pytest.raises(Denied, match="only in part"):
        typed.read_file(M(typed, AGENT), ref, att["blob"])
    assert typed.read_file(M(typed, "amara"), ref, att["blob"])[0] == BOOK
    assert typed.read_file(M(typed, AGENT), other, o_att["blob"])[0] == BOOK   # not its business


def test_the_words_an_agent_is_given_are_what_the_action_answers_and_a_person_s_are_whole(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    part, whole = read_by(typed, ref, att, AGENT)["text"], read_by(typed, ref, att, "amara")["text"]
    assert "Paint" in whole and "Paint" not in part and "Brushes" in part and NOTE in part


def test_the_file_of_a_step_s_record_is_given_an_agent_as_the_action_answers(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    wid = _install(typed, READ % {"classes": "workshop-service", "field": "file"})
    run = typed.engine.run(typed.engine.start(M(typed, "amara"), wid, record=ref)["id"])
    step = typed.workflow(wid)[0].step("read")
    whole, part = (typed.engine._file_context(M(typed, who), run, step, "file") for who in ("amara", AGENT))
    assert "Paint" in whole["text"] and "Paint" not in part["text"] and "Brushes" in part["text"]


def test_a_search_made_for_an_agent_matches_nothing_kept_from_it_even_in_words_read_before(typed):
    ref, att = dossier(typed)
    specs = [sources.parse_source(f"files:{ref}")]

    def found(word, also=None):
        hits = sources.search_specs(typed, M(typed, "amara"), specs, word, also=also)["hits"]
        return [h for h in hits if word in h["text"]]

    assert found("Paint", M(typed, AGENT))   # indexed whole, for the agent, before there was a rule
    approved(typed, rule())
    assert not found("Paint", M(typed, AGENT)) and found("Brushes", M(typed, AGENT)) and found("Paint")


@pytest.mark.parametrize("code", [
    "def run(input):\n    raise ValueError('no')\n",
    "def run(input):\n    return {}\n",
    "def run(input):\n    return {'sheets': {'Budget': 'all of it'}}\n",
    "def run(input):\n    return []\n",
])
def test_an_action_that_cannot_tell_gives_an_agent_none_of_the_file(typed, code):
    ref, att = dossier(typed)
    approved(typed, rule(code))
    got = read_by(typed, ref, att, AGENT)
    assert not got["available"] and got["why"] == NONE_GIVEN
    with pytest.raises(Denied, match="only in part"):
        typed.read_file(M(typed, AGENT), ref, att["blob"])
    assert "Paint" in read_by(typed, ref, att, "amara")["text"]


@pytest.mark.usefixtures("field_lists_of_old")
def test_an_agent_that_may_not_read_what_the_action_goes_by_is_given_none_of_the_file(typed):
    closed = DOSSIER.replace('name = "title"\nrequired = true', 'name = "title"\nrequired = true\n[[field]]\nname = "code"\nscheme = "workshop-privacy"')
    typed.approve(M(typed, "amara"), "type", "Dossier", typed.propose("type", M(typed, "rana"), closed, "a code")["version"])
    ref, att = dossier(typed)
    approved(typed, rule(reads=["title", "code"]))
    assert read_by(typed, ref, att, AGENT)["why"] == NONE_GIVEN


def test_a_module_s_own_words_for_the_file_hold_beside_the_action_s(typed, monkeypatch):
    ref, att = dossier(typed)
    approved(typed, rule())
    monkeypatch.setattr(typed.pack, "agent_reads", {"desk.rota": lambda hub, record, file, data: {"Budget": {1: {}, 2: {}}}})
    part = read_by(typed, ref, att, AGENT)["text"]
    assert "Item" in part and "Paint" not in part and "Brushes" not in part   # the rows both give


def test_an_agent_is_not_offered_the_edit_of_the_file_nor_a_thread_that_quotes_it(typed, monkeypatch):
    ref, att = dossier(typed)
    agent, mentions = M(typed, AGENT), mentions_of(typed)
    row = {"ref": ref, "field": "file", "file": att["name"], "thread": "k1", "anchor": "file:file:k1"}
    rec = typed.records.read(*ref.split("/", 1))
    editing = {"file_of": lambda hub, row, rec, rtype: ("file", att)}
    threads = lambda data, name, ctype: [{"key": "k1", "comments": [], "passage": "Paint", "resolved": False}]
    monkeypatch.setattr(hooks, "editing", lambda pack: {"threads": threads})
    assert mentions._given_in_part(agent, row, editing) == ""
    approved(typed, rule())
    assert mentions._given_in_part(agent, row, editing) == NOT_WHOLE
    assert mentions.file_thread(agent, ref, row, rec) is None


def test_a_rule_that_cannot_be_read_as_it_was_approved_gives_an_agent_none_of_the_file(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    row = typed.db.action_versions.find_one({"action_id": "no-paint", "status": "active"})
    typed.db.action_versions.set(row["_id"], {"source": row["source"].replace("Paint", "Nothing")})
    assert read_by(typed, ref, att, AGENT)["why"] == NONE_GIVEN


def test_a_retired_rule_counts_until_it_is_approved_as_retired(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    got = typed.retire(M(typed, "rana"), "action", "no-paint", "done with it")
    assert "Paint" not in read_by(typed, ref, att, AGENT)["text"]
    typed.approve_retirement(M(typed, "amara"), "action", "no-paint")
    assert "Paint" in read_by(typed, ref, att, AGENT)["text"]


# ------------------------------------------------------------------------------------------ approving, and what is in force
def test_what_is_in_force_counts_while_a_change_or_a_retirement_waits(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    typed.propose_action(M(typed, "jo"), rule("def run(input):\n    return {'sheets': None}\n"))
    assert "Paint" not in read_by(typed, ref, att, AGENT)["text"]


@pytest.mark.parametrize("over, words", [
    ({"agent_reads": "title"}, "no file field"),
    ({"agent_reads": "nothing"}, "no file field"),
    ({"agent_reads": ["file"]}, "the name of one file field"),
    ({"writes": {"comment": True}, "params": [{"name": "by", "type": "member"}]}, "take out writes"),
    ({"asks": {"Dossier": ["title"]}}, "take out asks"),
    ({"code": "def run(input, nova):\n    return {}\n"}, "asks Nova nothing"),
])
def test_an_action_that_stands_for_a_file_only_answers(typed, over, words):
    with pytest.raises((DefinitionError, Invalid)) as e:
        typed.propose_action(M(typed, "jo"), rule(**over))
    assert words in str(getattr(e.value, "problems", e.value))


def test_one_action_for_a_type_and_a_field(typed):
    approved(typed, rule())
    with pytest.raises((DefinitionError, Invalid)) as e:
        typed.propose_action(M(typed, "jo"), rule(id="no-brushes"))
    assert "one action for a type and a field" in str(getattr(e.value, "problems", e.value))
    typed.propose_action(M(typed, "jo"), rule())   # its own next version


def test_a_file_whose_words_are_written_into_a_field_has_no_rule(typed):
    more = DOSSIER + '[[field]]\nname = "text"\ntype = "text"\nfrom_file = "file"\n'
    typed.approve(M(typed, "amara"), "type", "Dossier", typed.propose("type", M(typed, "rana"), more, "its words")["version"])
    with pytest.raises((DefinitionError, Invalid)) as e:
        typed.propose_action(M(typed, "jo"), rule())
    assert "from_file" in str(getattr(e.value, "problems", e.value))


# ------------------------------------------------------------------------------------------ what an action asks for the agent
def shows(hub, ref, doer=None, who="amara"):
    """What an action that shows a step asks: for ``who``, or for the agent ``doer`` where it reads as the workflow."""
    a = actions.parse(json.dumps({"id": "show", "title": "Show", "record": "Dossier", "reads": ["file"], "asks": {"Dossier": ["file"]},
                                  "code": "def run(input, nova):\n    return {}\n"}))
    block = actions.OwnBlock(a, 1)
    block.follows, block.beyond = hub.reach(None).follows(ref), actions.beyond_schemes(hub, a)
    block.limits, block.given, block.given_limits = set(), [], set()
    asked = asks.Shows(hub, block, ref, M(hub, who), doer=M(hub, doer) if doer else None)
    return lambda what, **given: asked(what, {"ref": ref, "field": "file", **given})


def test_an_action_asking_for_an_agent_is_given_the_words_and_rows_the_file_s_own_rule_gives_and_nothing_else_of_it(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    for ask in (shows(typed, ref, who=AGENT), shows(typed, ref, doer=AGENT)):
        assert "Paint" not in ask("text") and "Brushes" in ask("text")
        assert "Paint" not in json.dumps(ask("blocks")) and "Brushes" in json.dumps(ask("blocks"))
        assert [r[0] for r in ask("table", n=1)] == ["Item", "Brushes", "TRUE"]
        for what in ("file", "cells", "pages", "fields", "comments"):
            with pytest.raises((sandbox.Refused, Denied), match="only in part"):
                ask(what)
    assert [r[0] for r in shows(typed, ref)("table", n=1)] == ["Item", "Paint", "Brushes", "TRUE"]


def test_where_a_module_has_a_say_an_action_asking_for_an_agent_is_refused_as_before(typed, monkeypatch):
    ref, att = dossier(typed)
    approved(typed, rule())
    monkeypatch.setattr(typed.pack, "agent_reads", {"desk.rota": lambda hub, record, file, data: {"Budget": {1: {}}}})
    for what, given in (("text", {}), ("blocks", {}), ("table", {"n": 1})):
        with pytest.raises(sandbox.Refused, match="only in part"):
            shows(typed, ref, doer=AGENT)(what, **given)


# ------------------------------------------------------------------------------------------ what a definition says, and what it costs
def test_a_key_spelt_with_an_escape_is_the_same_key(typed, monkeypatch):
    ref, att = dossier(typed)
    monkeypatch.setattr(typed, "_written", lambda source: source)   # kept as it was written, as a text brought from elsewhere may be
    source = rule().replace('"agent_reads"', '"agent_\\u0072eads"')
    assert '"agent_reads"' not in source
    approved(typed, source)
    assert '"agent_reads"' not in typed.db.action_versions.find_one({"action_id": "no-paint"})["source"]
    assert "Paint" not in read_by(typed, ref, att, AGENT)["text"]


@pytest.mark.parametrize("code", ["def run(input):\n    return {'sheets': None}\n", CODE])
@pytest.mark.parametrize("why", ["more rows than are read", "damaged"])
def test_a_workbook_whose_sheets_cannot_be_read_is_given_to_no_agent_whatever_the_code_answers(typed, monkeypatch, code, why):
    ref, att = dossier(typed)
    approved(typed, rule(code))

    def unreadable(data):
        raise ValueError(why)
    monkeypatch.setattr(filetext, "numbered_sheets", unreadable)
    assert read_by(typed, ref, att, AGENT)["why"] == NONE_GIVEN


def test_the_numbered_sheets_are_refused_where_one_cannot_be_read_or_is_cut(monkeypatch):
    damaged = workbook([("Budget", "rId1", "")], {"rId1": ("worksheets/sheet1.xml", "<not xml")}, {})
    with pytest.raises(ValueError, match="cannot be read"):
        filetext.numbered_sheets(damaged)
    monkeypatch.setattr(filetext, "MAX_SHEET_ROWS", 2)
    with pytest.raises(ValueError, match="more than is read"):
        filetext.numbered_sheets(BOOK)


def test_an_answer_made_of_an_open_copy_is_not_the_one_of_the_kept_file(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    agent = M(typed, AGENT)
    rows = [(1, ["Item"]), (2, ["Brushes"])]
    kept = agent_reads.of(typed, agent, ref, att)
    other = workbook([("Budget", "rId1", "")], {"rId1": ("worksheets/sheet1.xml", sheet(
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Item</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Paint</t></is></c></row>'))}, {})
    copied = agent_reads.of(typed, agent, ref, att, lambda: other)
    assert [n for n, _ in copied.rows("Budget", rows)[0]] == [1] and copied.digest != kept.digest


def test_a_search_over_thirty_files_looks_for_the_rules_as_often_as_one_over_three(typed, monkeypatch):
    approved(typed, rule())
    coll, reads = typed.db.action_versions, []
    for name in ("find", "find_one", "get"):
        real = getattr(coll, name)
        monkeypatch.setattr(coll, name, lambda *a, real=real, **kw: (reads.append(1), real(*a, **kw))[1])

    def searched(refs):
        del reads[:]
        specs = [sources.parse_source(f"files:{r}") for r in refs]
        assert sources.search_specs(typed, M(typed, "amara"), specs, "Brushes", also=M(typed, AGENT))["documents"] == len(refs)
        return len(reads)
    refs = [dossier(typed)[0] for _ in range(30)]
    few = searched(refs[:3])
    assert few and searched(refs) == few


# ------------------------------------------------------------------------------------------ a type changed afterwards
FILLED = '[[field]]\nname = "text"\ntype = "text"\nfrom_file = "file"\n'


def test_a_type_that_would_write_the_file_s_words_into_a_field_is_refused_when_proposed(typed):
    approved(typed, rule())
    with pytest.raises((DefinitionError, Invalid)) as e:
        typed.propose("type", M(typed, "rana"), DOSSIER + FILLED, "its words")
    assert "No paint for agents" in str(e.value.problems) and "from_file" in str(e.value.problems)


def test_and_again_when_it_is_approved_after_the_action(typed):
    version = typed.propose("type", M(typed, "rana"), DOSSIER + FILLED, "its words")["version"]
    approved(typed, rule())
    with pytest.raises(Invalid) as e:
        typed.approve(M(typed, "amara"), "type", "Dossier", version)
    assert "No paint for agents" in str(e.value.problems)
    assert not typed.record_type("Dossier").field("text")


# ------------------------------------------------------------------------------------------ agents given the file whole again
WHOLE = "gents get File of dossiers whole again (today "


def name_of(hub, who):
    return M(hub, who)["name"]


def test_a_version_without_the_key_says_first_that_agents_get_the_file_whole_again(typed):
    dossier(typed)
    approved(typed, rule())
    assert not any(WHOLE in n for n in typed.action_impact_of(typed.action("no-paint")[0], actions.parse(rule())))
    version = typed.propose_action(M(typed, "jo"), rule().replace('"agent_reads": "file", ', ""))["version"]
    a, row = typed.action("no-paint", version)
    first = typed.action_impact_of(typed.action("no-paint")[0], a)[0]
    assert WHOLE in first and name_of(typed, AGENT) in first and "will read all of it" in first
    assert typed._signs("action", row, a, "")[0].index(WHOLE) < typed._signs("action", row, a, "")[0].index("Python code")


def test_retiring_it_says_the_same_to_whoever_approves_and_in_what_they_sign(typed):
    ref, att = dossier(typed)
    approved(typed, rule())
    typed.retire(M(typed, "rana"), "action", "no-paint", "done with it")
    assert WHOLE in agent_reads.whole_again(typed, "no-paint")
    page = get(App(typed, dev=True), typed, "amara", "/actions/no-paint")[1]
    assert WHOLE in page and page.index(WHOLE) < page.index("Approve and retire")
    typed.approve_retirement(M(typed, "amara"), "action", "no-paint")
    assert WHOLE in str(typed.db.events.find_one({"action": "action.retired", "subject": "action:no-paint"}))
