"""A chat's list with no mapping reads the columns the import page offers (#790), the state among them: whether the states are the
space's workflow's or the type's own, the same file gives the same records in the chat and on the page, and is refused in both."""
import urllib.parse

import pytest

from conftest import M
from nova import importer, remarks
from nova.web import import_table
from tasks_yard import a_yard, space
from test_dms_drop_revision import dms, released  # noqa: F401 - the fixture
from test_doable import call as chat, ok
from test_import_in_a_space import call as web
from test_import_state import changed, deals, open_work, shop, yard  # noqa: F401 - fixtures
from test_web import _multipart

STATES = [("Lead", "lead"), ("Quoted", "quoted"), ("negotiating", "negotiating"), ("sales-flow/won", "won"), ("Lost", "lost"), ("", "lead")]


@pytest.fixture
def tasks(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch, key="tasks-import")
    return hub, space(hub, "Website")


def columns(hub, tid: str) -> dict:
    return remarks.raw(importer.template(hub.record_type(tid), hub, own_states=True))["columns"]


def listed(hub, rows: list[dict]) -> str:
    heads = list(rows[0])
    return "".join(",".join(x) + "\n" for x in [heads, *([r[h] for h in heads] for r in rows)])


def by_chat(hub, who: str, tid: str, text: str) -> str:
    """The list in the chat with no mapping, agreed to; its refusal in words where it is refused."""
    got = chat(hub, who, "import_records", type=tid, csv=text)
    if got["isError"]:
        return got["content"][0]["text"]
    asked = ok(got)
    assert ok(chat(hub, who, "import_records", type=tid, csv=text, confirm=asked["confirm"]))["done"]
    return ""


def by_page(hub, who: str, tid: str, text: str) -> str:
    """The list on the import page as it stands once the file is read: its columns matched by their names."""
    rt = hub.record_type(tid)
    fmt, heads, rows = import_table.read(rt, text.encode(), "list.csv")
    got = import_table.chosen(hub, M(hub, who), rt, {}, heads, rows)
    mapping = import_table.as_text(import_table.mapping(rt, fmt, got))
    body, ctype = _multipart({"mapping": mapping}, ("list.csv", "text/csv", text.encode()))
    status, page = web(hub, who, "POST", f"/records/{urllib.parse.quote(tid)}/import", body, ctype)
    return "" if status == 200 and "Nothing was imported" not in page else page


def deal_rows(hub, where: str, prefix: str) -> str:
    said = columns(hub, "Deal")
    return listed(hub, [{said["title"]: f"{prefix} {i}", said["customer"]: "Roy", said["value"]: str(100 + i), said["owned_by"]: where,
                         "Status": word} for i, (word, _) in enumerate(STATES)])


def test_states_of_the_space_s_workflow_are_read_as_on_the_page(yard):  # noqa: F811
    hub, where = yard
    assert columns(hub, "Deal")["status"] == "Status"
    assert by_chat(hub, "rana", "Deal", deal_rows(hub, where, "Chat")) == ""
    assert by_page(hub, "rana", "Deal", deal_rows(hub, where, "Page")) == ""
    there = deals(hub)
    for prefix in ("Chat", "Page"):
        assert [there[f"{prefix} {i}"]["status"] for i in range(len(STATES))] == [state for _, state in STATES], prefix
    for i in range(len(STATES)):
        assert open_work(hub, there[f"Chat {i}"]) == open_work(hub, there[f"Page {i}"])


def test_a_way_the_importer_may_not_take_is_refused_in_both(yard):  # noqa: F811
    hub, where = yard
    changed(hub, lambda d, e, s: e["negotiating-won"].update(gates=[{"gate": "in-group", "groups": ["document-controller"]}]))
    said = by_chat(hub, "sam", "Deal", deal_rows(hub, where, "Chat"))
    assert "row 5: a deal can't be brought in as won: " in said, said
    assert "a deal can&#x27;t be brought in as won" in by_page(hub, "sam", "Deal", deal_rows(hub, where, "Page")).replace("'", "&#x27;")
    assert deals(hub) == {}   # all rows or none


def test_another_workflow_s_state_and_another_word_for_the_column_are_not_taken(yard):  # noqa: F811
    hub, where = yard
    text = deal_rows(hub, where, "Chat").replace("sales-flow/won", "service-flow/won")
    assert "is no state of a deal here" in by_chat(hub, "rana", "Deal", text)
    staged = deal_rows(hub, where, "Chat").replace(",Status\n", ",Stage\n")
    asked = ok(chat(hub, "rana", "import_records", type="Deal", csv=staged))
    assert asked["question"] == "The column 'Stage' is not read. 6 deals would be created without it. Import them?", asked
    assert deals(hub) == {}


def test_states_of_the_type_s_own_are_read_as_on_the_page(tasks):
    hub, home = tasks
    said = columns(hub, "Task")
    assert said["status"] == "Status"
    states = [("To do", "to-do"), ("in-progress", "in-progress"), ("tasks-simple/done", "done"), ("", "to-do")]

    def text(prefix):
        return listed(hub, [{said["title"]: f"{prefix} {i}", said["owned_by"]: home, "Status": word} for i, (word, _) in enumerate(states)])
    assert by_chat(hub, "mel", "Task", text("Chat")) == ""
    assert by_page(hub, "mel", "Task", text("Page")) == ""
    there = {r["title"]: r["status"] for r in hub.records.search("Task", limit=None)}
    for prefix in ("Chat", "Page"):
        assert [there[f"{prefix} {i}"] for i in range(len(states))] == [state for _, state in states], prefix


def test_a_document_comes_in_or_stays_out_as_on_the_page(dms):  # noqa: F811
    hub = dms
    said = columns(hub, "Document")
    assert said["status"] == "Status"
    at = hub.records.read(*released(hub).split("/", 1))["owned_by"]["reference"]

    def text(prefix, state):
        return listed(hub, [{said["title"]: f"{prefix} manual", said["owned_by"]: at, "Status": state}])

    def there():
        return {r["title"]: r["status"] for r in hub.records.search("Document", limit=None) if r["title"].endswith("manual")}
    assert by_chat(hub, "sam", "Document", text("Chat", "Draft")) == ""
    assert by_page(hub, "sam", "Document", text("Page", "Draft")) == ""
    assert there() == {"Chat manual": "draft", "Page manual": "draft"}
    # further on: a release is signed on the page, so a file brings none in; and a chat puts nothing into force
    assert "it would put a record into force" in by_chat(hub, "sam", "Document", text("Signed", "Released"))
    assert "a controlled document can\'t be brought in as released" in by_page(hub, "sam", "Document", text("Signed", "Released"))
    assert there() == {"Chat manual": "draft", "Page manual": "draft"}
