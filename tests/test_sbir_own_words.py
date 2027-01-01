"""The words the approver of an organization's own SBIR actions and workflows reads (#770): the page of each action, and of each
workflow as it waits for approval. No word stands twice in a row, and no sentence puts "the" or "its" before a field's label that
begins with its own article or question word."""
import html
import json
import re

from nova.hub import Hub
from nova.web.server import App

from builders import sbir_own
from sbir_people import add_people
from test_module_added_pages import _at

WRONG = re.compile(r"\b([a-z]+) \1\b|\b(?:the|its) (?:the|a|an|its|what|how|why|when|where|who|which|whether)\b")
WORKFLOWS = ("sbir-batch", "sbir-submission")


def words(app, hub, path) -> list[str]:
    code, _, said = app.handle("GET", path, _at(hub, "sophie"), b"")
    assert code == 200, path
    page = re.sub(r"<(script|style|svg|pre|table|select)\b.*?</\1>", " ", said.decode(), flags=re.S)
    page = re.sub(r"</(li|p|h\d|tr|div|summary|td|th|a|span|dd|dt|button|label)>", "\n", page)
    return [" ".join(line.split()) for line in html.unescape(re.sub(r"<[^>]+>", " ", page)).splitlines()]


def test_the_approver_of_the_own_actions_and_workflows_reads_no_doubled_word():
    hub = Hub(None, pack=sbir_own.overlay_dir())
    hub.install(str(sbir_own.overlay_dir()))
    add_people(hub)
    sbir_own.make_own(hub)
    for wid in WORKFLOWS:   # a version that waits: its page says what changes for agents
        wf = json.loads((sbir_own.MODULE / "own" / f"{wid}.json").read_text(encoding="utf-8"))
        wf["remark"] = "read again"
        hub.propose_workflow(hub.member("priya"), json.dumps(wf))
    app = App(hub, dev=False)
    in_force = [a.stem for a in sorted((sbir_own.MODULE / "own").glob("*.py")) if hub.action_versions(a.stem)]
    assert len(in_force) > 30
    wrong = []
    for path in [*(f"/workflows/{w}" for w in WORKFLOWS), *(f"/actions/{a}" for a in in_force)]:
        wrong += [(path, line[max(0, m.start() - 60):m.end() + 40]) for line in words(app, hub, path) for m in WRONG.finditer(line)]
    assert not wrong, wrong[:6]
