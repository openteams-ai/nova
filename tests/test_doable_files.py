"""Files and lists through a person's chat (``nova/mcp_files.py`` and ``record.read_file``, #790): a text file attached, a file's words
read again, and a CSV list imported after its question. Each done once, refused once for who asks and once by the page's own rule."""
import test_doable_everyday as chat
from conftest import M, private
from dmstree import pdf, read
from nova.hub import Denied
from tasks_yard import space
from test_dms_drop_revision import dms, released  # noqa: F401 - the fixture
from test_doable import call, ok, refused, yard  # noqa: F401 - the fixture


def draft(hub) -> str:
    """A document sam keeps, not yet approved."""
    sam = M(hub, "sam")
    d = released(hub)
    hub.update_record(sam, d, {"status": "draft", "revision_reason": "Gloves"})
    return d


def attach(hub, who, ref, name="Notes.txt", **more):
    return call(hub, who, "attach_file", record=ref, name=name, **more)


def version(hub, ref) -> str:
    return read(hub, ref)["meta"]["versionId"]


def test_a_text_file_is_attached_and_any_other_is_attached_on_the_page(dms):  # noqa: F811
    hub = dms
    d = draft(hub)
    out = ok(attach(hub, "sam", d, "Scan.pdf", content="not a scan"))
    assert out["attached"] is False and out["link"] == f"/records/{d}" and "Attach the file there" in attach(hub, "sam", d)["content"][0]["text"]
    assert read(hub, d)["file"]["name"] == "One.pdf"
    ok(attach(hub, "sam", d, content="Wear gloves.", version=version(hub, d)))
    assert read(hub, d)["file"]["name"] == "Notes.txt" and read(hub, d)["meta"]["kept"]["model"] is True
    assert "is required" in refused(attach(hub, "sam", d, content="x"), "invalid")
    assert "changed this record" in refused(attach(hub, "sam", d, content="x", version="1"), "invalid")
    final = released(hub, "Gloves")
    refused(attach(hub, "sam", final, content="x", version=version(hub, final)), "invalid")   # (approved: not changed)
    assert read(hub, final)["file"]["name"] == "One.pdf"
    private(hub, d, ["sam"])
    for more in ({}, {"content": "x", "version": version(hub, d)}):
        res = attach(hub, "liam", d, **more)
        assert res["isError"] and "Sharps" not in res["content"][0]["text"], res


def test_a_files_words_are_read_again(dms, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", "http://127.0.0.1:9")   # a converter that is down
    hub = dms
    d = draft(hub)
    att = hub.add_file(M(hub, "sam"), "Document", pdf("old"), "Old.doc", "application/msword")
    hub.update_record(M(hub, "sam"), d, {"file": att})
    assert "record.read_file" not in chat.offered(hub, "sam", d)
    hub.db.note_unread(att["blob"], {"why": "timeout", "at": "2026-01-01T00:00:00Z", "until": "", "words": False})
    assert chat.offered(hub, "sam", d)["record.read_file"]["needs"][0]["choices"] == {att["blob"]: "Old.doc"}
    assert "has no such file" in chat.refused(chat.do(hub, "sam", "record.read_file", d, file="0" * 64), "not_found")
    private(hub, d, ["sam"])
    assert chat.do(hub, "liam", "record.read_file", d, file="Old.doc")["isError"]
    ok(chat.do(hub, "sam", "record.read_file", d, file="Old.doc"))


def test_a_list_is_imported_only_once_its_question_is_answered(yard):  # noqa: F811
    hub, home, _ = yard
    csv = f"Title,Location\nScrub the deck,{home}\nOil the oars,{home}\n"
    there = lambda: {r["title"] for r in hub.records.search("Task")}  # noqa: E731
    asked = ok(call(hub, "mel", "import_records", type="Task", csv=csv))
    assert asked["done"] is False and "2 created" in asked["question"] and "Scrub the deck" not in there()
    other = ok(call(hub, "mel", "import_records", type="Task", csv=csv + f"More,{home}\n", confirm=asked["confirm"]))
    assert other["done"] is False and "More" not in there()   # an answer to another question is none
    ok(call(hub, "mel", "import_records", type="Task", csv=csv, confirm=asked["confirm"]))
    assert {"Scrub the deck", "Oil the oars"} <= there()
    assert hub.db.events.find_one({"action": "records.imported"})["actor"] == "mel"
    made = next(r for r in hub.records.search("Task") if r["title"] == "Oil the oars")
    assert made["meta"]["kept"]["model"] is True
    assert "have a problem" in refused(call(hub, "mel", "import_records", type="Task", csv=f"Title,Location\n,{home}\n"), "invalid")
    shut = space(hub, "Refit", people=["finn"])
    res = call(hub, "mel", "import_records", type="Task", csv=f"Title,Location\nSurvey,{shut}\n")
    assert res["isError"] and "Refit" not in res["content"][0]["text"], res


def test_whoever_may_not_attach_is_not_sent_to_the_page_to_attach(dms, monkeypatch):  # noqa: F811
    hub = dms
    d = draft(hub)

    def no(member, ref, what):
        raise Denied(f"{member['name']} may not {what}")

    monkeypatch.setattr(hub, "require_writer", no)
    res = attach(hub, "sam", d)
    assert res["isError"] and "Attach the file there" not in res["content"][0]["text"], res
