"""The chat builds what a module brings (#790): in an organization with nothing but Nova, a person's chat makes record types, their
workflows, an action the clock runs, a space specification with the four it names, a space with tasks, and a view, by the tools of its
MCP address alone. Each approval, signature and "Yes" is pressed on its page by a person. Every text here is the chat's own, written
from what the tools and their answers say; all names are invented."""
import html
import json
import re
from urllib.parse import urlencode

import pytest

from conftest import M, notices_told, run_all_local
from nova import cli, mcp
from nova.hub import Hub
from nova.web.server import App
from test_web import passphrase

SITE = {"host": "nova.example.org", "origin": "http://nova.example.org"}
SARAH, DAVID, EMILY = "sarah-martin", "david-clark", "emily-wilson"


class Organization:
    """The organization, the chat of one person in it (JSON in, text out) and the pages its people press."""

    def __init__(self, hub):
        self.hub, self.app, self.words = hub, App(hub, dev=False), {}

    # ---------------------------------------------------------------- the chat
    def connect(self) -> None:
        """Sarah's chat may use every server: asked by Sarah, approved by David."""
        hub = self.hub
        clients = [{"name": "desk chat", "runs_in": mcp.residency(hub) or "on premises"}]
        for s in mcp.servers(hub):
            mcp.ask_access(hub, M(hub, SARAH), s["id"], members=[SARAH], clients=clients, reason="to set up", acknowledged=True)
            if mcp.request_of(hub, s["id"]):
                mcp.approve_access(hub, M(hub, DAVID), s["id"])
        self.token = mcp.issue_token(hub, M(hub, SARAH), SARAH, servers_=[s["id"] for s in mcp.servers(hub)],
                                     client="desk chat", runs_in=clients[0]["runs_in"], label="chat")

    def rpc(self, method: str, params=None) -> dict:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
        headers = {"authorization": f"Bearer {self.token}", "content-type": "application/json",
                   "accept": "application/json, text/event-stream", "host": SITE["host"]}
        code, _, said = self.app.handle("POST", "/mcp/all", headers, body)
        assert code == 200, said
        return json.loads(said)["result"]

    def tools(self) -> dict:
        return {t["name"]: t for t in self.rpc("tools/list")["tools"]}

    def call(self, tool: str, /, **args):
        got = self.rpc("tools/call", {"name": tool, "arguments": args})
        assert not got.get("isError"), got["content"][0]["text"]
        return got["structuredContent"]

    def refused(self, tool: str, /, **args) -> str:
        got = self.rpc("tools/call", {"name": tool, "arguments": args})
        assert got["isError"], got
        return got["content"][0]["text"]

    # ---------------------------------------------------------------- the pages
    def _as(self, who: str, **more) -> dict:
        return {**SITE, "cookie": f"nova_session={self.hub.start_session(M(self.hub, who))}", **more}

    def page(self, who: str, path: str) -> str:
        code, _, said = self.app.handle("GET", path, self._as(who), b"")
        assert code == 200, (code, path)
        return said.decode()

    def press(self, who: str, path: str, action: str, *, outcome: str = "", **more) -> None:
        """Send the form of ``path`` that posts to ``action`` (its end), as a browser does: its hidden fields, a ticked box, and the
        passphrase where it asks for one."""
        for url, inner in re.findall(r'<form method="post" action="([^"]+)"[^>]*>(.*?)</form>', self.page(who, path), re.S):
            fields = {n: html.unescape(v) for n, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', inner)}
            if url.endswith(action) and (not outcome or fields.get("outcome") == outcome):
                break
        else:
            raise AssertionError(f"{path} has no form for {action} {outcome}")
        fields |= {n: "1" for n in re.findall(r'<input type="checkbox" name="(_sign_ok)"', inner)}
        if 'name="passphrase"' in inner:
            fields["passphrase"] = self.words.setdefault(who, passphrase(self.hub, who))
        code, _, said = self.app.handle("POST", url, self._as(who, **{"content-type": "application/x-www-form-urlencoded"}),
                                        urlencode(fields | more).encode())
        assert code == 303, (code, re.sub(r"<[^>]+>", " ", said.decode())[:900])


@pytest.fixture
def org(tmp_path, monkeypatch):
    """``nova init``: nothing but Setup. Sarah and David may approve changes; Emily works there."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "init", "--name", "Northside Station", "--timezone", "America/Halifax",
              "--owner", "Sarah Martin"])
    hub = Hub(tmp_path / "state")
    sarah = M(hub, SARAH)
    for mid, name in ((DAVID, "David Clark"), (EMILY, "Emily Wilson")):
        hub.add_member(sarah, {"id": mid, "kind": "person", "name": name, "roles": []})
    asked = hub.propose_group(sarah, "Approvers", "who approves changes", people=[DAVID])
    hub.approve_policy(sarah, "group", asked["key"], 1, alone="a second approver is needed")
    asked = hub.propose_access(sarah, ("organization",), {"policy_owner": [asked["key"]]})
    hub.approve_policy(sarah, asked["kind"], asked["key"], asked["version"], alone="a second approver is needed")
    got = Organization(hub)
    got.connect()
    return got


# ------------------------------------------------------------------------------------------ what the chat writes
def part(kind: str, data: dict) -> dict:
    return {"kind": kind, "id": data["id"], "text": json.dumps(data)}


def field(name: str, label: str, **says) -> dict:
    return {"name": name, "label": label, **says}


TASK = {"id": "Task", "extends": "Record", "owner": ["Space", "Task"], "parent": "owned_by", "key": {"from": "owner"},
        "label": "Task", "plural": "Tasks", "title": "{title}", "due": "due", "workflow": {"id": "tasks-simple"},
        "summary": "Something to do, by someone and by a date.",
        "field": [field("title", "Title", required=True, max_length=200), field("owned_by", "Location"),
                  field("section", "Section", type="reference", target=["Section"], rel="section", section=True, same="owned_by"),
                  field("due", "Due", type="date"), field("description", "Description", type="markdown", max_length=20000),
                  field("milestone", "Milestone", type="boolean"),
                  field("approved_by", "Approved by", type="member", show="record.status == 'done'")]}
SECTION = {"id": "Section", "extends": "Record", "owner": ["Space"], "hidden": True, "key": "SECT", "label": "Section",
           "plural": "Sections", "title": "{name}", "summary": "A heading in a space's list of tasks.",
           "field": [field("name", "Name", required=True, max_length=100)]}
CODE_FIELD = {"old": '"name": "space_specification"',
              "new": '"name": "code", "label": "Code", "key_code": true, "made_from": "name", "max_length": 8},\n'
                     '    {"name": "space_specification"'}


def work(wid: str, title: str) -> list:
    return [{"id": wid, "title": title, "kind": "task", "assign_to": "{{record.meta.assignee}}", "from_their_chat": True}]


def state(sid: str, label: str, tone: str, **says) -> dict:
    return {"id": sid, "label": label, "tone": tone, **says}


def edge(eid: str, label: str, frm: str, to: str, **says) -> dict:
    return {"id": eid, "label": label, "from": frm, "to": to, **says}


def back(step: str) -> list:
    return [{"id": step, "title": "Give it back to whoever did it", "action": "record.assign",
             "params": {"to": "{{do.by}}", "or_stay": True}}]


DONE = [state("done", "Done", "done", terminal=True), state("wont-do", "Won't do", "ended", terminal=True, uncounted=True)]
OPEN = [state("to-do", "To do", "waiting", work=work("waits", "Start it")),
        state("in-progress", "In progress", "active", work=work("do", "Do it"))]
FINISHED = [{"gate": "under-finished"}]
WAYS = [edge("begin", "Start", "to-do", "in-progress"), edge("put-back", "Back to to do", "in-progress", "to-do"),
        edge("drop", "Won't do", "to-do", "wont-do"), edge("stop", "Won't do", "in-progress", "wont-do"),
        edge("reopen", "Reopen", "done", "in-progress"), edge("take-up", "Reopen", "wont-do", "to-do")]
SIMPLE = {"id": "tasks-simple", "title": "Task", "record": "Task", "start": {"to": "to-do"}, "state": [*OPEN, *DONE],
          "edge": [*WAYS, edge("finish", "Done", "in-progress", "done", gates=FINISHED)]}
REVIEWED = {"id": "tasks-review", "title": "Task with review", "record": "Task", "start": {"to": "to-do"},
            "state": [*OPEN, state("in-review", "In review", "attention", work=[
                {"id": "review", "title": "Review it", "kind": "gate", "signer": "person", "meaning": "I looked at this, and it is done",
                 "unsigned": ["send-back"], "say_why": ["send-back"], "gates": [{"gate": "not-earlier", "work": ["do"]}]}]), *DONE],
            "edge": [*WAYS, edge("send", "Send for review", "in-progress", "in-review", gates=FINISHED),
                     edge("approve", "Approve", "in-review", "done", stamp=["approved_by"], gates=FINISHED, do=back("approved-to")),
                     edge("send-back", "Send back", "in-review", "in-progress", do=back("back-to"))]}

TELL = {"id": "tell-overdue", "title": "Tell whoever has a late task", "record": "Task", "reads": ["due", "overdue_told"],
        "writes": {"set": ["overdue_told"], "notice": True},
        "code": "def run(input):\n"
                "    task = input['record']\n"
                "    due = task['fields']['due']\n"
                "    if task['finished'] or task['fields']['overdue_told'] == due:\n"
                "        return {}\n"
                "    return {'set': {'overdue_told': due}, 'notice': {'text': [{'key': task['ref']}, ' was due on ' + due]}}\n"}
LATE = {"id": "tasks-overdue", "title": "A task past its due date", "record": "Task",
        "trigger": {"schedule": "daily 06:30", "for_each": "Task",
                    "where": "record.status != 'done' and record.status != 'wont-do' and record.due != null and "
                             "record.due < run.today and record.overdue_told != record.due"},
        "start": {"label": "Past its due date", "do": [{"id": "tell", "title": "Tell whoever has it", "action": "own.tell-overdue"}]}}
TOLD = {"old": '"name": "approved_by"', "new": '"name": "overdue_told", "label": "Told it is overdue", "type": "date", '
                                               '"by": "workflow", "show": false},\n    {"name": "approved_by"'}


def ref(new: str) -> dict:
    return {"reference": f"new:{new}"}


RECORDS = {"id": "new:records", "name": "Tasks", "offers": "listed", "types": [{"type": "Task"}]}
WHO = {"id": "new:who", "name": "Tasks, for everyone", "record_specification": ref("records"),
       "lines": [{"types": ["Space", "Section", "Task"], **{a: ["everyone"] for a in ("view", "create", "edit", "delete", "move")}}]}
FLOWS = {"id": "new:flows", "name": "Tasks with review", "record_specification": ref("records"),
         "workflows": [{"type": "Task", "workflow": "tasks-review"}]}
LOOKS = {"id": "new:looks", "name": "Tasks, usual screens", "record_specification": ref("records"),
         "panel": [{"shows": "views"}, {"shows": "outline"}, {"shows": "kinds"}]}
SPACE = {"id": "new:space", "name": "Projects with tasks", "record_specification": ref("records"), "permission_specification": ref("who"),
         "workflow_specification": ref("flows"), "screen_specification": ref("looks")}


# ------------------------------------------------------------------------------------------ the proof
def test_the_chat_says_how_each_kind_is_written_and_its_examples_are_accepted(org):
    for kind in ("type", "workflow", "action", "view", "skill", "block", "gate", "settings", "screen", "record-specification", "permission-specification",
                 "workflow-specification", "screen-specification", "space-specification"):
        told = org.call("setup__read_definition", kind=kind)
        assert told["writing"] and told.get("example", told.get("fields")), kind
    item = org.call("setup__read_definition", kind="type")["example"]
    way = org.call("setup__read_definition", kind="workflow")["example"]
    got = org.call("setup__check_change", **part("type", item), together_with=[part("workflow", way)])
    assert got["ok"], got
    org.call("setup__propose_change", **part("type", item), together_with=[part("workflow", way)])
    proposed = org.call("setup__list_my_proposals")["proposals"][0]
    org.press(DAVID, proposed["link"], "/approve")
    for kind in ("view", "action", "skill", "block", "gate", "settings", "screen"):
        example = org.call("setup__read_definition", kind=kind)["example"]
        assert org.call("setup__check_change", **part(kind, example), note="As the team reads it")["ok"], kind


def test_a_module_s_worth_is_built_from_the_chat_and_worked_on_the_pages(org):
    hub = org.hub
    # ---- record types and workflows: one proposal, approved by another on its page
    spaces = {"kind": "type", "id": "Space", "edits": [CODE_FIELD]}
    out = org.call("setup__propose_change", **part("type", TASK),
                   together_with=[part("type", SECTION), spaces, part("workflow", SIMPLE), part("workflow", REVIEWED)])
    assert hub.record_type("Task") is None and not hub.workflows()   # nothing is in force yet
    org.press(DAVID, out["link"], "/approve")
    assert hub.record_type("Task") and {w["workflow"].id for w in hub.workflows()} == {"tasks-simple", "tasks-review", "plain"}
    # ---- the action the clock runs
    out = org.call("setup__propose_change", kind="type", id="Task",
                   edits=[TOLD],
                   together_with=[part("action", TELL), part("workflow", LATE)])
    org.press(DAVID, out["link"], "/approve")
    # ---- a new space specification and its four: nothing is written before the Yes, nothing holds before the approval
    four = [part("record-specification", RECORDS), part("permission-specification", WHO),
            part("workflow-specification", FLOWS), part("screen-specification", LOOKS)]
    assert "before it" in org.refused("setup__check_change", **part("space-specification", SPACE | {
        "record_specification": {"reference": "RecordSpecification/new:records"}}), together_with=four)
    unopenable = part("permission-specification", WHO | {"lines": [{**WHO["lines"][0], "types": ["Task"]}]})
    assert "who may view a space" in org.refused("setup__propose_change", **part("space-specification", SPACE),
                                                 together_with=[four[0], unopenable, *four[2:]])
    assert "a hidden type is never listed" in str(org.call("setup__check_change", **part("record-specification", {
        "id": "new", "name": "Odd", "offers": "listed", "types": [{"type": "Section"}]})))
    asked = org.call("setup__propose_change", **part("space-specification", SPACE), together_with=four, note="Projects the way the team runs them")
    mine = lambda: [p for p in org.call("setup__list_my_proposals")["proposals"] if "set" in p]
    assert not mine()   # nothing was said Yes to
    listed = lambda: {d["label"]: d["status"] for d in org.call("setup__list_definitions", kind="space-specification")["definitions"]}
    assert "Projects with tasks" not in listed()
    org.press(SARAH, asked["link"], "/yes")
    assert listed()["Projects with tasks"] == "review" and "organization__create_task" not in org.tools()
    spec = next(d["id"] for d in org.call("setup__list_definitions", kind="space-specification")["definitions"]
                if d["label"] == "Projects with tasks")
    [held] = mine()
    assert (held["status"], held["note"], held["link"]) == ("waiting for approval", "Projects the way the team runs them",
                                                           f"/specification-sets/{spec}")
    assert {d["kind"] for d in held["definitions"]} == {"space-specification", "record-specification", "permission-specification",
                                                       "workflow-specification", "screen-specification"}
    assert mine() == [p for p in org.call("setup__list_my_proposals", kind="screen-specification")["proposals"] if "set" in p]
    assert not [p for p in org.call("setup__list_my_proposals", kind="view")["proposals"] if "set" in p]
    org.press(DAVID, f"/specification-sets/{spec}", "/approve")
    assert listed()["Projects with tasks"] == "in-force"
    assert mine()[0]["status"] == "approved, in force"
    # ---- a project, its sections and its tasks
    home = org.call("spaces__create_space", name="Website", space_specification="Projects with tasks")["ref"]
    org.call("organization__create_section", name="Design", owned_by="Website")
    page = org.call("organization__create_task", title="Draw the home page", owned_by="Website", section="Design", due="2025-01-10")
    colours = org.call("organization__create_task", title="Pick the colours", owned_by="Draw the home page")
    assert (page["key"], colours["key"], page["state"]) == ("WEB-1", "WEB-2", "tasks-review/to-do")
    hub.engine.tick()
    run_all_local(hub, log=lambda *_: None)
    assert any("WEB-1 was due on 2025-01-10" in str(n["title"]) for n in notices_told(hub, {"kind": "notice", "status": "open"}))
    # ---- the moves of the space's workflow are said to the chat, which makes them; approving stays on the page
    assert "all__move_record" in org.tools() and "organization__move_task" not in org.tools()
    org.call("organization__move_task", id="WEB-1", version=org.call("all__read_record", id="WEB-1")["version"], to="in-progress")
    ways = {w["label"]: w["to"] for w in org.call("all__read_record", id="WEB-1")["moves"]}
    assert ways["Send for review"] == "in-review"
    org.call("organization__move_task", id="WEB-2", version=colours["version"], to="wont-do")
    at = org.call("all__move_record", id="WEB-1", version=org.call("all__read_record", id="WEB-1")["version"], to="Send for review",
                  assign="Emily Wilson")
    assert "person's to decide" in org.refused("organization__move_task", id="WEB-1", version=at["version"], to="done")
    decide = re.search(r'href="(/items/[^"]+outcome=approve[^"]*)"', org.page(EMILY, f"/records/{page['ref']}"))
    org.press(EMILY, html.unescape(decide[1]), "/decide")
    assert org.call("organization__read_task", id="WEB-1")["record"]["approved_by"] == EMILY
    # ---- a person makes a task on the page and moves it, and a view made from the chat shows it
    org.press(EMILY, f"/records/Task/new?_in={home}", "/records/Task", title="Write the welcome page", owned_by=home)
    mine = next(r for r in hub.records.search("Task", limit=10) if r["title"] == "Write the welcome page")
    org.press(EMILY, f"/records/Task/{mine['id']}", "/complete", outcome="begin")
    org.call("organization__create_view", name="Open tasks", space="Website", widgets=[
        {"kind": "table", "title": "Open", "source": "records", "type": "Task", "where": "record.status == 'tasks-review/in-progress'"}])
    rows = org.call("core__read_page", what="view", of="open-tasks")["rows"]
    assert [(r["row"]["title"], r["row"]["state"]) for r in rows if "row" in r] == [("Write the welcome page", "tasks-review/in-progress")]
    gone = org.call("setup__check_change", **part("view", {"id": "lost-tasks", "title": "Lost", "widget": [
        {"kind": "count", "source": "records", "type": "Task", "where": "record.status == 'gone'"}]}))
    assert not gone["ok"] and "no record of Task can have the state" in str(gone) and "tasks-review/done" in str(gone)
    assert hub.track.verify()["ok"]
