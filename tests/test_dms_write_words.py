"""``dms.write-words`` (#770): an agent's words into a draft document's own Word file, through an action that changes nothing. Invented: the
bid of ``tests/test_dms_required_fields.py``."""
import json
from types import SimpleNamespace

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT
from conftest import M, set_access
from nova import agent_writes, hooks, web_access
from nova.engine import Engine
from nova.hub import Invalid
from dmstree import doc, read, space
from test_dms_fill_comments import attach, cover, history
from test_dms_required_fields import dlib, dms, docs_of, file_of, made  # noqa: F401 - dms is a fixture
from test_dms_templates import dotx, fake, item_for, open_run, para, sdt, sdt_block  # noqa: F401 - fake is a fixture
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)
from test_own_actions import approved
from test_through_unread import WID, drafting, made_, refused, run_, work_out  # noqa: F401 - made_ is a fixture

CODE = "def run(input):\n    p = input['params']\n    return {'output': {'document': p['doc'], 'words': p['body']}}\n"
OUTPUT = [{"name": "document", "type": "string"}, {"name": "words", "type": "text"}]
OPENED = "https://example.org/opened"
WORDS = ("The bay is shallow. See https://example.org/opened and https://example.org/never and [the study](https://example.org/other).\n\n"
         "![a picture](https://example.org/p.png) <b>bold</b> [[DOC-99|the unseen note]] and [[{seen}]].")


def reading(h, monkeypatch, shown=()):
    monkeypatch.setattr(Engine, "web_opened", lambda self, run, sid: [{"url": OPENED, "final": OPENED}] if sid == "write" else [])
    monkeypatch.setattr(Engine, "sources_shown", lambda self, run, sid: list(shown) if sid == "write" else [])


def writing(letter, how="anew", code=CODE, **params):
    way = {"action": "own.work-out", "params": {"body": "{{write.body}}", "doc": letter}, "as": "workflow"}
    return {"action": "dms.write-words", "unread": True, "through": way,
            "params": {"document": "{{through.document}}", "how": how, "words": "{{through.words}}", **params}}


@pytest.fixture
def world_(made_):
    h, refs, letter = made_
    approved(h, work_out(output=OUTPUT, code=CODE))
    return h, refs, letter


def words_of(h, ref) -> str:
    from nova import filetext
    got = filetext.blocks_of(file_of(h, ref), "a.docx", dlib(h).word_write.DOCX)
    return "\n".join(b["text"] for b in got["blocks"])


def xml_of(h, ref) -> str:
    import io
    import zipfile
    zf = zipfile.ZipFile(io.BytesIO(file_of(h, ref)))
    return "".join(zf.read(n).decode() for n in zf.namelist() if n.startswith("word/") and n.endswith((".xml", ".rels")))


def test_the_words_go_into_the_file_under_a_note_and_the_record_is_marked(world_, monkeypatch):
    h, refs, letter = world_
    reading(h, monkeypatch)
    run, st = run_(h, refs, writing(letter), body="The brooms are in the back room.")
    assert st["state"] == "done", st
    name = M(h, AGENT)["name"]
    text = words_of(h, letter)
    assert "The brooms are in the back room." in text and f"Drafted by {name} on " in text and "No person has checked it yet." in text
    assert "written outside the organization" in text   # (the work read the web)
    mark = agent_writes.mark_of(read(h, letter))
    assert mark["by"] == name and (read(h, letter)["meta"]["kept"])["outside"] is True
    assert "no person has checked them" in history(h, letter)
    assert "brooms" not in json.dumps(h.engine.run(run["id"]) | {"ctx": {k: v for k, v in run["ctx"].items() if k != "write"}}, default=str)


def test_an_address_not_opened_and_a_link_not_shown_are_taken_out(world_, monkeypatch):
    h, refs, letter = world_
    reading(h, monkeypatch, shown=[{"ref": letter, "key": "DOC-7", "number": "", "title": "Site notes"}])
    run, st = run_(h, refs, writing(letter), body=WORDS.format(seen="Site notes"))
    assert st["state"] == "done", st
    text, xml = words_of(h, letter), xml_of(h, letter)
    assert OPENED in text and "the study (a source could not be confirmed)" in text and "the unseen note" in text and "[[" not in text
    for gone in ("example.org/never", "example.org/other", "example.org/p.png", "DOC-99", "<b>", "a picture"):
        assert gone not in xml, gone
    ctx = h.engine.run(run["id"])["ctx"]["keep"]
    assert (ctx["addresses_removed"], ctx["links_removed"]) == (2, 1), ctx
    assert "2 address(es)" in ctx["summary"] and "1 link(s)" in ctx["summary"]


@pytest.mark.parametrize("why", ["not a draft", "read by fewer", "too long"])
def test_what_may_not_be_written_is_not(world_, monkeypatch, why):
    h, refs, letter = world_
    reading(h, monkeypatch)
    world.in_force(h, drafting(writing(letter)))
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    was = file_of(h, letter)
    if why == "not a draft":
        real = agent_writes.not_a_draft
        monkeypatch.setattr(agent_writes, "not_a_draft", lambda hub, rec: "is in review" if rec["resourceType"] == "Document" else real(hub, rec))
    if why == "read by fewer":   # (what the action was given is not for everybody who reads the document)
        monkeypatch.setattr(Engine, "_own_carries", lambda self, run, block, target, fields=(): False)
    if why == "too long":
        monkeypatch.setattr(dlib(h).words, "MAX_WORDS", 5)
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": "Order the brooms."})
    st = h.engine.run(run["id"])["steps"]["keep"]
    assert st["state"] == "failed", st
    assert file_of(h, letter) == was and agent_writes.mark_of(read(h, letter)) is None


def test_a_part_is_added_once_and_what_people_wrote_stays(world_, monkeypatch):
    h, refs, letter = world_
    reading(h, monkeypatch)
    before = xml_of(h, letter).split("<w:sectPr")[0].split("word/document")[0]
    body = file_of(h, letter)
    step = writing(letter, how="append", heading="Research (web)")
    run, st = run_(h, refs, step, body="# A heading of its own\n\nThe tide table was found.")
    assert st["state"] == "done", st
    from nova import filetext
    old = filetext.blocks_of(body, "a.docx", dlib(h).word_write.DOCX)["blocks"]
    new = filetext.blocks_of(file_of(h, letter), "a.docx", dlib(h).word_write.DOCX)["blocks"]
    assert new[:len(old)] == old
    assert [b["text"] for b in new if b["level"] == 1][len([b for b in old if b["level"] == 1]):] == ["Research (web)"]
    name = M(h, AGENT)["name"]
    assert f"wrote this part on " in words_of(h, letter) and "No person has checked it." in words_of(h, letter) and name[1:] in words_of(h, letter)
    once = file_of(h, letter)
    again = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    h.engine.complete(M(h, AGENT), world.item(h, again, "write")["_id"], {"body": "Something else."})
    st = h.engine.run(again["id"])["steps"]["keep"]
    assert st["state"] == "done", st
    got = h.engine.run(again["id"])["ctx"]["keep"]
    assert got["already"] is True and "already" in got["summary"] and file_of(h, letter) == once


@pytest.mark.parametrize("how", ["anew", "append"])
def test_what_people_have_open_is_saved_first(world_, monkeypatch, how):
    h, refs, letter = world_
    reading(h, monkeypatch)
    saved = []

    def save(hub, ref=None):
        if ref != letter or saved:
            return
        saved.append(ref)
        data = dlib(hub).words.appended(file_of(hub, ref), "Typed by Sam, not saved yet.")
        attach(hub, ref, data, "Cover.docx")
    monkeypatch.setattr(hooks, "save_open", save)
    run, st = run_(h, refs, writing(letter, how=how, **({"heading": "More"} if how == "append" else {})), body="The brooms.")
    assert st["state"] == "done", st
    assert saved and ("Typed by Sam" in words_of(h, letter)) is (how == "append")
    versions = [file_of_version(h, v) for v in h.db.record_versions.find({"id": letter.split("/")[1]})]
    assert any("Typed by Sam" in v for v in versions)


def file_of_version(h, row) -> str:
    from nova import filetext
    att = (row.get("data") or {}).get("file")
    if not att:
        return ""
    got = filetext.blocks_of(h.db.get_file(att["blob"])[0], "a.docx", dlib(h).word_write.DOCX)
    return "\n".join(b["text"] for b in got["blocks"])


def test_a_person_s_own_words_carry_no_note_and_keep_their_addresses(world_, monkeypatch):
    h, refs, letter = world_
    reading(h, monkeypatch)
    world.in_force(h, drafting(writing(letter)))
    people = M(h, "amara")["roles"]
    set_access(h, WID, start=people, exits={"to-check": people, "finish": people})
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    h.engine.complete(M(h, "amara"), world.item(h, run, "write")["_id"], {"body": "See https://example.org/mine for the chart."})
    st = h.engine.run(run["id"])["steps"]["keep"]
    assert st["state"] == "done", st
    text = words_of(h, letter)
    assert "https://example.org/mine" in text and "checked" not in text and "Drafted by" not in text
    assert agent_writes.mark_of(read(h, letter)) is None


def release_here(h, title: str, data: bytes, where: str) -> str:
    """A template in force, kept in the space ``where`` (its reference)."""
    d = doc(h, "sam", title, h.records.read(*where.split("/", 1)), ("Brief.dotx", data), template=True)
    ref = f"Document/{d['id']}"
    run = open_run(h, "dms-document", ref)
    h.update_record(M(h, "sam"), ref, {"change_summary": "First issue.", "status": "review"})
    i = item_for(h, run, "approve")
    h.engine.claim(M(h, "amara"), i)
    h.engine.decide(M(h, "amara"), i, "approve")
    assert read(h, ref)["status"] == "released"
    return ref


TEMPLATE = dotx(para("Client: ", sdt(1, "client", "Client")), sdt_block(2, "review", "Review"), para("From the template."))


@pytest.mark.parametrize("there", [True, False])
def test_the_file_is_made_from_the_released_template_of_the_space_or_from_the_words(world_, monkeypatch, there):
    h, refs, letter = world_
    reading(h, monkeypatch)
    from nova import space_starts
    if there:
        release_here(h, "Brief", TEMPLATE, space_starts.space_of(h, read(h, letter)))
    approved(h, work_out(output=[*OUTPUT, {"name": "values", "type": "text"}, {"name": "places", "type": "text"}],
                         code="import json\n\ndef run(input):\n    p = input['params']\n    return {'output': {'document': p['doc'], 'words': p['body'], "
                              "'values': json.dumps({'client': 'Lakeview'}), 'places': json.dumps({'review': '## Found\\n\\n' + p['body']})}}\n"))
    step = writing(letter, template_named="Brief", values="{{through.values}}", places="{{through.places}}")
    run, st = run_(h, refs, step, body="The brooms.")
    assert st["state"] == "done", st
    text = words_of(h, letter)
    assert "The brooms." in text and ("From the template." in text) is there and ("Lakeview" in text) is there
    assert "Drafted by" in text
    assert ("There is no released template" in history(h, letter)) is not there


def test_the_way_is_checked_and_the_approver_reads_it(world_):
    h, refs, letter = world_
    step = writing(letter)
    del step["through"]
    assert any("name that action in through" in p for p in refused(h, drafting(step)))
    version = h.propose_workflow(M(h, "jo"), drafting(writing(letter)), "x")["version"]
    said = " ".join(agent_writes.told(h, h.workflow(WID, version)[0]))
    assert "nobody has read it yet" in said and "the file" in said


def test_a_plain_step_holds_an_agent_s_words_too(world_, monkeypatch):
    """Called by an ordinary automation, once a person has decided on the answer."""
    h, refs, letter = world_
    reading(h, monkeypatch)
    wf = json.loads(world.drafting({"action": "record.comment", "params": {"body": "x", "by": "amara"}}, WID))
    wf["edge"][0].pop("do")
    wf["edge"][1]["do"] = [{"id": "keep", "title": "Write", "action": "dms.write-words", "params": {"document": letter, "words": "{{write.body}}"}}]
    world.in_force(h, json.dumps({**wf, "record": "DocumentPackage"}))
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": "See https://example.org/never."})
    h.engine.complete(M(h, "amara"), world.item(h, run, "check")["_id"], {})
    st = h.engine.run(run["id"])["steps"]["keep"]
    assert st["state"] == "done", st
    assert "example.org/never" not in words_of(h, letter) and "Drafted by" in words_of(h, letter)


# ------------------------------------------------------------------------------------------------ {{<work>.opened}}
def opening(**work):
    wf = json.loads(world.drafting({"action": "own.count", "unread": True, "params": {"pages": "{{write.opened}}"}}, web=True))
    wf["state"][0]["work"][0].update(work)
    if "internet" in work and not work["internet"]:
        del wf["state"][0]["work"][0]["internet"]
    return json.dumps(wf)


def counting(code="def run(input):\n    return {'set': {'summary': ' '.join(input['params']['pages'])}}\n"):
    return world.keep(id="count", params=[{"name": "pages", "type": "list"}], code=code)


@pytest.fixture
def sheets(hub, monkeypatch, internet_on):
    monkeypatch.setattr(hub.pack, "internet", world.OUTSIDE, raising=False)
    monkeypatch.setattr(web_access, "states_for", lambda *a: frozenset())
    return hub, world.build(hub)


def test_the_unread_action_is_given_the_pages_opened_and_they_are_recorded_nowhere_else(sheets, monkeypatch):
    hub, refs = sheets
    reading(hub, monkeypatch)
    approved(hub, counting())
    world.in_force(hub, opening())
    run, st = world.drafted(hub, "drafting", refs["sheet"])
    assert st["state"] == "done", st
    assert world.rec(hub, refs["sheet"])["summary"] == OPENED
    rows = [hub.engine.run(run["id"]), *hub.db.events.find({}), *hub.db.notices.find({})]
    assert OPENED not in json.dumps(rows, default=str)


def test_work_that_reads_nothing_on_the_web_has_no_pages_to_give(sheets):
    hub, _ = sheets
    approved(hub, counting())
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), opening(internet=[]), "x")
    assert any("reads nothing on the web" in p for p in e.value.problems), e.value.problems


# ------------------------------------------------------------------------------------- what an agent kept, whoever finishes its work
KEPT = ("import json\n\ndef run(input):\n    p = input['params']\n    kept = [x['parts']['note'] for x in json.loads(p['kept'])]\n"
        "    return {'output': {'document': p['doc'], 'words': '\\n\\n'.join([p['body'], *kept])}}\n")


def finished_by_a_person(h, refs, letter, monkeypatch, note: str, body: str):
    """The agent at the write keeps ``note`` (none: nothing) and gives the work up; a person finishes it: ``(the run, the step)``."""
    reading(h, monkeypatch)
    approved(h, work_out(output=OUTPUT, code=KEPT, params=[{"name": "body", "type": "string"}, {"name": "doc", "type": "string"},
                                                           {"name": "kept", "type": "text", "max_length": 100000}]))
    step = writing(letter)
    step["through"]["params"]["kept"] = "{{write.kept}}"
    source = json.loads(drafting(step))
    source["state"][0]["work"][0]["scratch"] = {}
    world.in_force(h, json.dumps(source))
    people, agent = M(h, "amara")["roles"], M(h, AGENT)["roles"]
    set_access(h, WID, start=people, exits={"to-check": [*agent, *people], "finish": people})
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    item = world.item(h, run, "write")["_id"]
    h.engine.claim(M(h, AGENT), item)
    if note:
        got = h.engine.scratch(M(h, AGENT), item, "scratch_write", {"section": "stock", "part": "note", "text": note})
        assert not got.get("error"), got
    h.engine.release(M(h, AGENT), item)
    h.engine.claim(M(h, "amara"), item)
    h.engine.complete(M(h, "amara"), item, {"body": body})
    run = h.engine.run(run["id"])
    return run, run["steps"]["keep"]


def test_what_the_agent_kept_is_the_agent_s_words_though_a_person_finished_its_work(world_, monkeypatch):
    h, refs, letter = world_
    run, st = finished_by_a_person(h, refs, letter, monkeypatch, "The tide table is at https://example.org/never.", "I looked too.")
    assert st["state"] == "done", st
    text = words_of(h, letter)
    assert "The tide table" in text and "example.org/never" not in xml_of(h, letter) and "I looked too." in text
    name = M(h, AGENT)["name"]
    assert f"Drafted by {name} on " in text and agent_writes.mark_of(read(h, letter))["by"] == name


def test_only_a_person_s_words_into_a_record_an_agent_wrote_name_the_person(world_, monkeypatch):
    h, refs, letter = world_
    agent_writes.mark(h, refs["run"], by="Stock agent", step="earlier", run="run-earlier", fields=[], words=True)
    monkeypatch.setattr(agent_writes, "carried", lambda hub, given: {"by": "Stock agent"})
    run, st = finished_by_a_person(h, refs, letter, monkeypatch, "", "The brooms are counted.")
    assert st["state"] == "done", st
    text, person = words_of(h, letter), M(h, "amara")["name"]
    assert f"{person} handed this in on " in text and "Stock agent's words that no person has checked" in text and "Drafted by" not in text
    assert f"Words {person} handed in" in history(h, letter)
