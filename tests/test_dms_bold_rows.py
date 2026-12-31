"""A Values row of a fill step takes ``**bold**`` (dms 128) only where its words are a task's answer or the workflow author's own;
a row that may hold a stranger's words, from a record, an action or a mix, is written as it stands."""
import json

import pytest

from conftest import M
from nova.web.workflow_editor import editor_text
from test_dms_templates import dms, document_xml, docx, fake, ids, new_documents, para, release, sdt_block  # noqa: F401 - fixtures
from test_word_bold import bold, runs

TAGS = ("asked", "typed", "record", "action", "mixed", "dated")
ROWS = {
    "asked": "{{say.asked}}",                  # one quote of a task's answer
    "typed": "**Typed** by the author",        # no quote in it
    "record": "{{record.title}}",              # a record's field
    "action": "{{fields.text}}",                 # an action's result
    "mixed": "Led by {{say.asked}}",           # typed words and a quote
    "dated": "**Since** {{run.today}}",        # typed words and a value of the run
}
ANSWER = "**Ana Roy** leads"
TITLE = "**Cedar** plan"


def flow(template: str, action: str, rows: dict) -> str:
    target = {"document": "{{run.record}}"} if action == "dms.fill-document" else {"template": template, "title": "Made"}
    return editor_text({
        "id": "rows-flow", "title": "Rows flow", "record": "Document",
        "start": {"to": "doing", "do": [{"id": "fields", "title": "Read the fields", "action": "dms.template-fields",
                                         "params": {"template": template}}]},
        "state": [{"id": "doing", "label": "Being done", "work": [
            {"id": "say", "title": "Say it", "kind": "task", "people_role": "document-author", "skill": "dms-template-values",
             "risk": "low", "context": ["fields"], "fields_from": "fields.form"}]},
            {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "go", "label": "Go", "from": "doing", "to": "done",
                  "do": [{"id": "fill", "title": "Fill", "action": action, "params": {**target, "values": rows}}]}]})


def blank() -> bytes:
    """Six fields, and words of the file's own with marks: what the action that reads it answers holds them."""
    return docx(para("**Oak** notes"), *(sdt_block(i, tag, tag.title()) for i, tag in enumerate(TAGS, 1)))


def filled(hub, action: str, who: str) -> str:
    """Run the workflow, ``who`` answering its task, and the document part of the file it wrote."""
    rana, doer = M(hub, "rana"), M(hub, who)
    template = release(hub, "Rows template", blank())
    subject = release(hub, TITLE, blank(), template=False, approve=False)
    source = flow(template, action, ROWS)
    out = hub.propose_workflow(rana, source, "rows")
    hub.approve_workflow(M(hub, "amara"), "rows-flow", out["version"])
    lists = {"start": ["document-author"], "exits": {"go": ["document-author"]}}
    asked = hub.propose_access(rana, ("workflow", "rows-flow"), lists, "who runs it")
    hub.approve_policy(M(hub, "amara"), "access", "workflow:rows-flow", asked["version"])
    before = ids(hub)
    run = hub.engine.start(rana, "rows-flow", record=subject)
    item = next(i for i in hub.db.items.find({"run_id": run["id"], "step_id": "say"}))
    hub.engine.claim(doer, item["id"])
    hub.engine.complete(doer, item["id"], {"asked": ANSWER})
    steps = hub.engine.run(run["id"])["steps"]
    assert steps["fill"]["state"] == "done", steps["fill"]
    if action == "dms.fill-document":
        made = subject
    else:
        (new,) = new_documents(hub, before)
        made = f"Document/{new['id']}"
    doc = hub.records.read(*made.split("/", 1))
    data, _ = hub.read_file(rana, made, doc["file"]["blob"])
    return document_xml(data)


@pytest.mark.parametrize("action", ["dms.fill-template", "dms.fill-document"])
@pytest.mark.parametrize("who", ["rana", "template-agent"])
def test_only_a_tasks_answer_and_typed_words_are_bold(dms, fake, action, who):
    hub = dms
    fake()
    if who == "template-agent":
        hub._create_member(M(hub, "rana"), {"id": who, "kind": "agent", "name": "Template agent", "sponsor": "rana",
                                            "roles": ["document-author"], "profile": {"model": "standin", "max_risk": "low", "skills": ["dms-template-values"]}})
    xml = filled(hub, action, who)
    assert bold(xml) == ["Ana Roy", "Typed"]
    said = "".join(words for words, _ in runs(xml))
    for plain in ("**Cedar** plan", "**Oak** notes", "Led by **Ana Roy** leads", "**Since** "):
        assert plain in said
    assert "**Typed**" not in said
