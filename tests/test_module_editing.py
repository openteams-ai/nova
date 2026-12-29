"""Who edits office files here is one entry of a module's pack.py (``EDITING``, ``nova/hooks.py``), walked over the desk module of
tests/packs/edit-modules (invented and neutral): each of its functions is reached from the core, a second part that edits
files is refused in words, and an organization where nothing edits files works without. The office editor Nova ships is
document control's entry in the same table (tests/test_dms_editor.py, and its own tests, tests/test_office*.py and
tests/test_coedit*.py)."""

import copy
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import M, give_workflow_to, item_for, overlay_on, quiet, remove_module
from nova import cli, engine, hooks
from nova import pack as packmod
from nova.agents.runner import AgentRunner, LocalClient
from nova.hub import Hub, Invalid
from nova.live import live_of
from nova.mentions import Mentions, mentions_of
from nova.models import ModelGateway
from nova.web.server import App
from test_office import _page

HERE = Path(__file__).parent / "packs"
MODULES = packmod.MODULES_DIR
AGENT = "desk-agent"


@pytest.fixture(autouse=True)
def places(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    monkeypatch.setattr(packmod, "MODULES_DIR", HERE / "edit-modules")


@pytest.fixture
def quay():
    """The root with the desk module installed, whose files are edited at the desk."""
    pack = overlay_on(str(HERE / "edit-root"))
    h = Hub(None, pack=pack)
    h.install(pack)
    hooks.open_editor(h)
    asked(h).clear()
    return h


@pytest.fixture
def bare(quay):
    """The same organization where no part edits files: the table is empty, everything else is as it was."""
    quay.pack.editing.clear()
    hooks.open_editor(quay)
    return quay


def asked(h) -> list:
    return next(m for m in h.pack.modules if m.id == "desk").module.ASKED


def named(h, *functions) -> list:
    return [a for a in asked(h) if a[0] in functions]


def sheet(h, name="Rota", file=(b"Lee, Kai", "rota.nvx")) -> str:
    data = {"name": name, "status": "open"}
    if file:
        data["file"] = h.add_file(M(h, "lee"), "Sheet", *file, "application/octet-stream")
    return f"Sheet/{h.create_record(M(h, 'lee'), 'Sheet', data)['id']}"


def mention(h, ref) -> dict:
    """Lee's comment on the record that asks the agent."""
    c = live_of(h).comment(M(h, "lee"), ref, f"@{AGENT} please swap the two names")
    return h.db.mentions.find_one({"anchor": c["id"], "member": AGENT})


def in_file(h, ref) -> dict:
    """The same mention as made in a comment inside the file."""
    row = mention(h, ref)
    h.db.mentions.set(row["id"], {"anchor": "file:file:k1", "file": "rota.nvx", "field": "file", "comment": "k1", "thread": "k1"})
    return h.db.mentions.get(row["id"])


def worked(h, *plans) -> list:
    """One round of the agent, which sends ``plans`` to ``edit_file`` where it is offered: the tools it was given each time."""
    seen = []

    def chat(ctx):
        seen.append(ctx["tools"])
        assert len(seen) < 6, "the loop does not stop"
        if "edit_file" in ctx["tools"] and len(ctx["results"]) < len(plans):
            return {"calls": [{"id": f"e{len(seen)}", "name": "edit_file", "args": plans[len(ctx["results"])]}]}
        return {"text": "done"}
    gateway = ModelGateway(h, standins={"chat": chat, "mention": lambda ctx: {"body": "In my own words."}}, scripted=True)
    AgentRunner(LocalClient(h, AGENT), gateway, quiet).work_once()
    return seen


def replies(h, row) -> list[str]:
    return [r["body"] for r in h.db.live_comments.get(row["anchor"])["replies"]]


# ------------------------------------------------------------------------------------------------ the host
def test_the_web_server_and_the_agents_run_by_hand_open_what_the_entry_builds(quay, monkeypatch):
    quay.editor = None
    App(quay, dev=False)
    assert type(quay.editor).__name__ == "Desk" and named(quay, "host") == [("host", quay)]
    quay.editor, held = None, []
    monkeypatch.setattr(cli, "build_hub", lambda args: quay)
    monkeypatch.setattr("nova.agents.runner.run_all_local", lambda h, **kw: held.append(h.editor) or 0)
    cli.cmd_agents_run(SimpleNamespace(url=None, agent=None, once=True, interval=5.0))
    assert [type(x).__name__ for x in held] == ["Desk"]


def test_settings_that_cannot_be_right_end_the_start_and_a_broken_entry_does_not(quay, monkeypatch, caplog):
    def no(hub):
        raise SystemExit("NOVA_DESK_URL is an http(s) URL")
    monkeypatch.setitem(quay.pack.editing["desk.files"], "host", no)
    with pytest.raises(SystemExit, match="NOVA_DESK_URL"):
        App(quay, dev=False)
    monkeypatch.setitem(quay.pack.editing["desk.files"], "host", lambda hub: 1 / 0)
    App(quay, dev=False)
    assert quay.editor is None and "what edits office files here could not be opened" in caplog.text


@pytest.fixture
def pier(tmp_path, monkeypatch):
    """An organization without the desk, in a place where the desk can be installed: the one who installs it, and who reviews."""
    shutil.copytree(HERE / "hook-modules", tmp_path / "modules")
    shutil.copytree(HERE / "edit-modules" / "desk", tmp_path / "modules" / "desk", ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    pack = overlay_on(str(HERE / "hook-root"))
    h = Hub(None, pack=pack)
    h.install(pack)
    return h


def test_the_editor_follows_the_module_that_comes_and_goes_while_nova_runs(pier):
    hooks.open_editor(pier)
    assert pier.editor is None and not hooks.editing(pier.pack)
    pier.approve_module_code(M(pier, "kai"), "desk")
    pier.install_module(M(pier, "lee"), "desk")
    assert type(pier.editor).__name__ == "Desk"
    held = pier.editor
    pier._defs_reset()                                             # a definition changed, not the module: the same desk
    assert pier.editor is held
    remove_module(pier, M(pier, "lee"), "desk")
    assert pier.editor is None


def test_a_process_that_edits_nothing_opens_no_editor(pier):
    pier.approve_module_code(M(pier, "kai"), "desk")
    pier.install_module(M(pier, "lee"), "desk")
    assert pier.editor is None and not named(pier, "host")


@pytest.mark.parametrize("error", ["RuntimeError", "SystemExit"])
def test_a_module_whose_editor_cannot_be_opened_while_nova_runs_is_installed_all_the_same(pier, tmp_path, caplog, error):
    code = tmp_path / "modules" / "desk" / "pack.py"
    code.write_text(code.read_text().replace("    return Desk(hub)\n", f"    raise {error}('the desk is broken')\n"))
    hooks.open_editor(pier)
    pier.approve_module_code(M(pier, "kai"), "desk")
    pier.install_module(M(pier, "lee"), "desk")
    assert "desk" in pier.installed_modules() and pier.editor is None
    assert "what edits office files here could not be opened" in caplog.text


# ------------------------------------------------------------------------------------------- an agent's edit
def test_an_agents_edit_is_offered_checked_and_made_by_the_entry(quay):
    row = mention(quay, sheet(quay))
    seen = worked(quay, {"steps": "all of them"}, {"steps": ["swap"]})
    assert seen[0] == ["mention_search", "mention_read", "edit_file"]
    assert {a[1] for a in named(quay, "refusal")} == {row["id"]}
    assert [a[1] for a in named(quay, "check_plan")] == [{"steps": "all of them"}, {"steps": ["swap"]}]
    assert named(quay, "edit") == [("edit", row["id"], ["swap"], "Desk")]
    assert replies(quay, row) == ["I changed 1 line at the desk."]
    [done] = [e["data"] for e in quay.db.events.find({"action": "agent.sources", "data.tool": "edit_file", "data.status": "ok"})]
    assert (done["applied"], done["steps"]) == (1, 1)


def test_an_edit_the_entry_refuses_is_told_in_its_words(quay):
    row = mention(quay, sheet(quay))
    worked(quay, {"steps": ["refuse"]})
    assert replies(quay, row) == ["I did not change the document: the sheet is on the wall"]


def test_an_agent_the_entry_refuses_is_not_offered_the_tool(quay, monkeypatch):
    monkeypatch.setitem(quay.pack.editing["desk.files"], "refusal", lambda hub, mention_id: "not today")
    row = mention(quay, sheet(quay))
    assert mentions_of(quay).edit_refusal(M(quay, AGENT), row) == "not today"
    assert worked(quay, {"steps": ["swap"]})[0] == ["mention_search", "mention_read"] and not named(quay, "edit")


@pytest.mark.parametrize("there, words", [(True, "the desk is not set up"), (False, "documents are not edited here")])
def test_where_nothing_edits_files_the_tool_is_not_offered_and_a_call_of_it_is_refused(quay, there, words):
    if there:
        quay.editor = None                                         # the module is there, and its desk is not set up
    else:
        quay.pack.editing.clear()
    row = mention(quay, sheet(quay))
    agent = M(quay, AGENT)
    assert mentions_of(quay).edit_refusal(agent, row) == words
    got = mentions_of(quay).read_tool(agent, row["id"], "edit_file", {"steps": ["swap"]})
    assert got["refused"] and got["body"] == words and not named(quay, "refusal", "check_plan", "edit")
    assert worked(quay, {"steps": ["swap"]})[0] == ["mention_search", "mention_read"]
    assert replies(quay, row) == ["In my own words."]


# --------------------------------------------------------------------------------------- a comment in a file
def test_a_comment_inside_a_file_is_read_and_answered_through_the_entry(quay):
    ref = sheet(quay)
    row, agent = in_file(quay, ref), M(quay, AGENT)
    got = mentions_of(quay).context(agent, row["id"])["thread"]
    assert (got["id"], got["by"], got["body"], got["file"]) == ("k1", "lee", "Is this right?", "rota.nvx")
    assert got["quote"] == "Lee, Kai" and [r["body"] for r in got["replies"]] == ["And this?"]
    said = mentions_of(quay).reply(agent, row["id"], "It is.")
    assert said["in_file"] is True and said["id"] == "r1"
    assert named(quay, "reply") == [("reply", AGENT, row["id"], "It is.")]
    assert quay.db.mentions.get(row["id"])["answered"] and not [c for c in live_of(quay).comments(M(quay, "lee"), ref) if c["by"] == AGENT]


def test_an_answer_the_entry_cannot_write_in_the_file_goes_on_the_record_with_why(quay):
    ref = sheet(quay)
    row = in_file(quay, ref)
    mentions_of(quay).reply(M(quay, AGENT), row["id"], "nowhere")
    [said] = [c["body"] for c in live_of(quay).comments(M(quay, "lee"), ref) if c["by"] == AGENT]
    assert said.startswith("nowhere") and "It could not be written into the file: the desk is closed." in said


def test_where_nothing_edits_files_a_comment_inside_one_is_answered_on_the_record(bare, monkeypatch):
    ref = sheet(bare)
    row, agent = in_file(bare, ref), M(bare, AGENT)
    assert mentions_of(bare).context(agent, row["id"])["thread"] is None
    got = mentions_of(bare).reply(agent, row["id"], "It is.")
    assert "in_file" not in got and got["body"] == "It is." and not named(bare, "threads", "reply")
    assert [c["body"] for c in live_of(bare).comments(M(bare, "lee"), ref) if c["by"] == AGENT] == ["It is."]
    monkeypatch.setattr(Mentions, "_open_copy", lambda *a: pytest.fail("the file is read though nothing reads its comments"))
    assert mentions_of(bare).file_thread(agent, ref, row, bare.records.read(*ref.split("/"))) is None


def test_a_web_agents_write_is_let_through_only_while_the_entry_says_so(quay):
    """The handshake: what ``reply`` sets on ``hub.mentions_now`` around its write."""
    quay.pack.internet = {**(quay.pack.internet or {}), "agents": [AGENT], "comments": [AGENT]}
    ref, agent = sheet(quay), M(quay, AGENT)
    assert quay.is_web_agent(agent) and not quay.web_file_reply(agent, "record.updated", ref)
    quay.mentions_now.file_reply = {"agent": AGENT, "ref": ref, "blob": "b1"}
    try:
        assert quay.web_file_reply(agent, "record.updated", ref) and quay.web_file_reply(agent, "file.added", "file:b1")
        assert not quay.web_file_reply(agent, "record.updated", "Sheet/other") and not quay.web_file_reply(agent, "record.moved", ref)
    finally:
        quay.mentions_now.file_reply = None
    assert not quay.web_file_reply(agent, "record.updated", ref)


# ------------------------------------------------------------------------------------- the action agent_edit
FLOW = {"id": "sheet-swap", "title": "Swap on request", "record": "Sheet", "start": {"to": "asking"},
        "state": [{"id": "asking", "label": "Asking",
                   "work": [{"id": "ask", "title": "Ask for the swap", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]},
                  {"id": "swapped", "label": "Swapped", "tone": "done", "terminal": True}],
        "edge": [{"id": "asked", "from": "asking", "to": "swapped",
                  "do": [{"id": "edit", "title": "Have the agent swap them", "action": "agent_edit",
                          "params": {"agent": AGENT, "instructions": "Swap the two names."}}]}]}


def moved(h, ref) -> dict:
    """Lee's move over the edge that asks the agent, in a workflow that is in force: its run."""
    if not h.db.workflow_versions.find_one({"workflow_id": FLOW["id"]}):
        in_force(h)
    h.engine.start(M(h, "lee"), FLOW["id"], record=ref)
    run = next(r for r in h.engine.runs(record=ref) if r["workflow_id"] == FLOW["id"])
    iid = item_for(h, run, "ask")
    h.engine.claim(M(h, "lee"), iid)
    h.engine.complete(M(h, "lee"), iid, {"note": "please"})
    return h.engine.run(run["id"])


def in_force(h) -> None:
    row = h.propose_workflow(M(h, "lee"), json.dumps(FLOW), "swaps")
    h.approve_workflow(M(h, "kai"), FLOW["id"], row["version"])
    give_workflow_to(h, FLOW["id"], "desk-lead", by="lee", approved_by="kai")


def notes(h, ref) -> list[str]:
    return [c["body"] for c in h.db.live_comments.find({"ref": ref})]


def test_the_action_asks_the_entry_which_file_it_is_and_gives_the_agent_the_work(quay):
    ref = sheet(quay)
    run = moved(quay, ref)
    assert run["steps"]["edit"]["state"] == "done"
    assert named(quay, "file_of") == [("file_of", {"field": "", "file": ""}, "Sheet")]
    [row] = quay.db.mentions.find({"step.run": run["id"]})
    assert (row["member"], row["by"], row["field"], row["file"]) == (AGENT, "lee", "file", "rota.nvx")
    worked(quay, {"steps": ["swap"]})
    assert named(quay, "edit") == [("edit", row["id"], ["swap"], "Desk")]


def test_the_action_says_on_the_record_why_the_entry_finds_no_file(quay):
    ref = sheet(quay, file=None)
    assert moved(quay, ref)["steps"]["edit"]["state"] == "done"
    assert notes(quay, ref) == ["Desk agent was not asked to change the document: the sheet holds no file"]


def test_where_nothing_edits_files_a_workflow_that_asks_for_an_edit_goes_on_and_says_why_none_is_made(quay):
    ref = sheet(quay)
    in_force(quay)                                                 # it was put in force while the module was there
    quay.pack.editing.clear()
    run = moved(quay, ref)
    assert run["steps"]["edit"]["state"] == "done" and not quay.db.mentions.find({"step.run": run["id"]})
    assert notes(quay, ref) == ["Desk agent was not asked to change the document: documents are not edited here"]
    [ev] = quay.db.events.find({"action": "coedit.refused"})
    assert ev["data"]["why"] == "documents are not edited here"
    assert "the sheet-swap workflow, step edit: there is no action 'agent_edit'" in quay.names_not_given()


def test_the_action_is_offered_only_where_something_edits_files(quay):
    app = App(quay, dev=False)
    assert "agent_edit" in {a["id"] for a in app._action_catalog()} and quay.pack.knows_action("agent_edit")
    quay.check_workflow(json.dumps(FLOW))
    quay.pack.editing.clear()
    assert "agent_edit" not in {a["id"] for a in app._action_catalog()} and "notice.send" in {a["id"] for a in app._action_catalog()}
    assert not quay.pack.knows_action("agent_edit") and quay.pack.knows_action("notice.send")
    with pytest.raises(Exception, match="there is no action 'agent_edit'") as exc:
        quay.check_workflow(json.dumps(FLOW))
    assert "agent_edit," not in str(exc.value)                     # nor is it in the list of those there are
    assert "agent_edit" in engine.CORE_ACTIONS                     # the name stays the core's: no module may take it


# --------------------------------------------------------------------------------------------- blank files
def test_the_blank_kinds_are_the_entrys(quay):
    lee = M(quay, "lee")
    assert quay.blank_kinds() == ["nvx", "nvy"]                    # a new organization's own choice names none of them: all
    quay.set_organization(lee, {"blank_kinds": ["nvy"]})
    assert quay.blank_kinds() == ["nvy"]
    with pytest.raises(Invalid, match="Nova makes nvx, nvy, not docx"):
        quay.set_organization(lee, {"blank_kinds": ["docx"]})
    page = _page(App(quay, dev=True), "/settings/organization", "lee")[2].decode()
    assert re.findall(r'name="blank_kinds" value="(\w+)"( checked)?> <span>([^<]+)<', page) == [
        ("nvx", "", "Desk sheet (.nvx)"), ("nvy", " checked", "Desk plan (.nvy)")]


def test_a_record_is_made_from_a_blank_of_the_entrys_and_opens_where_it_says(quay):
    app = App(quay, dev=True)
    page = _page(app, "/records/Sheet/new", "lee")[2].decode()
    assert re.findall(r'<option value="(nv\w)"(?: selected)?>([^<]+)<', page) == [
        ("nvx", "Blank sheet for the desk (.nvx)"), ("nvy", "Blank plan for the desk (.nvy)")]
    code, headers, _ = _page(app, "/records/Sheet", "lee", "POST", b"name=Rota&status=open&_blank_file=nvy")
    assert code == 303 and named(quay, "make_blank") == [("make_blank", "Sheet", "nvy", "Rota")]
    [rec] = quay.records.search("Sheet", limit=None)
    assert rec["file"]["name"] == "Rota.nvy"
    assert headers["Location"] == f"/records/Sheet/{rec['id']}/at-the-desk/file/{rec['file']['blob']}"


def test_who_makes_one_from_a_blank_and_may_not_change_it_lands_on_its_page(quay):
    """Making it is the Create list's; the editor is for whoever is on Edit."""
    editors = [t for t in quay.authz.read() if t[0] == f"scheme:{quay.record_type('Sheet').data_class}" and t[1] == "editor"]
    assert editors and quay.may_write(M(quay, "lee"), "Sheet")
    quay.authz.delete(editors)
    assert quay.may_create(M(quay, "lee"), "Sheet") and not quay.may_write(M(quay, "lee"), "Sheet")
    code, headers, _ = _page(App(quay, dev=True), "/records/Sheet", "lee", "POST", b"name=Rota&status=open&_blank_file=nvy")
    [rec] = quay.records.search("Sheet", limit=None)
    assert code == 303 and rec["file"]["name"] == "Rota.nvy" and headers["Location"] == f"/records/Sheet/{rec['id']}"


def test_the_record_page_has_the_entrys_box_for_a_new_file(quay, monkeypatch):
    app, ref = App(quay, dev=True), sheet(quay, file=None)
    assert f'<form data-desk-new="{ref.split("/")[1]}">1 field</form>' in _page(app, f"/records/{ref}", "lee")[2].decode()
    monkeypatch.setitem(quay.pack.editing["desk.files"], "new_html", lambda *a: 1 / 0)    # a module's bug costs its box alone
    code, _, page = _page(app, f"/records/{ref}", "lee")
    assert code == 200 and b"data-desk-new" not in page


def test_where_nothing_edits_files_no_blank_is_offered_nor_its_setting_shown(bare):
    lee, app = M(bare, "lee"), App(bare, dev=True)
    assert bare.blank_kinds() == [] and bare.editor is None
    with pytest.raises(Invalid, match="blank_kinds: nothing here makes blank files"):
        bare.set_organization(lee, {"blank_kinds": ["docx"]})
    page = _page(app, "/settings/organization", "lee")[2].decode()
    assert "blank_kinds" not in page and "Blank files offered" not in page
    assert 'name="office_format"' in page                          # what an export is made as is the core's own
    code, _, body = _page(app, "/settings/organization", "lee", "POST",
                          b"name=Quay&escalation_role=desk-lead&timezone=America%2FHalifax&office_format=opendocument")
    assert code == 200 and bare.office_format() == "opendocument", body
    form = _page(app, "/records/Sheet/new", "lee")[2].decode()
    assert "_blank_file" not in form and 'type="file" name="file"' in form
    code, _, body = _page(app, "/records/Sheet", "lee", "POST", b"name=Rota&status=open&_blank_file=nvx")
    assert code == 422 and b"pick one of the blank files offered" in body
    code, _, page = _page(app, f"/records/{sheet(bare, file=None)}", "lee")
    assert code == 200 and b"data-desk-new" not in page and b"data-office-new" not in page and b"Attach" in page


# ------------------------------------------------------------------------------------------- one entry alone
def test_a_second_part_that_edits_files_is_refused_and_changes_nothing(quay):
    desk = next(m for m in quay.pack.modules if m.id == "desk")
    before = {k: dict(getattr(quay.pack, k)) for k in packmod.CODE_TABLES}
    other = copy.copy(desk)
    other.id, other.editing = "desk2", {"desk2.files": desk.editing["desk.files"]}
    with pytest.raises(ValueError, match="module desk2: EDITING desk2.files: office files are already edited by desk.files, and one part"):
        packmod.add_module(quay.pack, other)
    assert {k: dict(getattr(quay.pack, k)) for k in packmod.CODE_TABLES} == before


def test_the_core_has_no_entry_of_its_own_and_document_controls_is_one_like_any_other(quay):
    assert hooks.editing(None) == {} and hooks.routes(None) == {} and hooks.viewers(None) == {}
    dms = packmod.load_module(str(MODULES / "dms"))
    assert list(dms.editing) == ["dms.office"] and set(dms.editing["dms.office"]) == {*hooks._EDITING_FNS, "blanks", "without", "events"}
    with pytest.raises(ValueError, match="module dms: EDITING dms.office: office files are already edited by desk.files, and one"):
        hooks.check_clash(quay.pack, dms, "module dms")


@pytest.mark.parametrize("old, new, words", [
    ('"desk.files": {', '"other.files": {', "must start with the module's id"),
    ('"desk.files": {', '"core.office": {', "ids that start with core. are no module's"),
    ('"host": host, ', '', "EDITING desk.files: host is a function fn(hub)"),
    ('"edit": edit,', '"edit": "edit",', "EDITING desk.files: edit is a function"),
    ('"without": "the desk is not set up"', '"without": 7', "without is words"),
    ('"without": "the desk is not set up"', '"without": "the desk is not set up", "events": {"desk.saved": ""}', "events is a table of an event"),
    ('"blanks": BLANKS', '"blanks": {".nvx": ("Desk sheet", "desk sheet")}', "blanks is a table of a file extension"),
    ('"blanks": BLANKS', '"blanks": {"nvx": "Desk sheet"}', "blanks is a table of a file extension"),
    ('EDITING = {\n', 'EDITING = {\n    "desk.more": {},\n', "EDITING is a table of one entry"),
])
def test_an_entry_that_is_not_whole_is_refused_at_install(tmp_path, old, new, words):
    dest = tmp_path / "desk"
    shutil.copytree(HERE / "edit-modules" / "desk", dest, ignore=shutil.ignore_patterns("__pycache__"))
    code = (dest / "pack.py").read_text()
    assert old in code
    (dest / "pack.py").write_text(code.replace(old, new))
    with pytest.raises(ValueError, match=re.escape(words)):
        packmod.load_module(str(dest))
