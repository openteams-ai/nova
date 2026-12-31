"""A list whose heading for the place is not the field's says so, in the chat and on the import page (#790): which headings are not read,
which there are and what the column of the place takes. Who may import is as it was."""
import json

from tasks_yard import space
from test_import_in_a_space import call as web
from test_web import _multipart
from test_doable import call, ok, refused, yard  # noqa: F401 - the fixture

NO_PLACE = "it names no place, which a task needs: the column 'Location' takes the key of a space or a task"


def said(res) -> str:
    assert res["isError"], res
    return res["content"][0]["text"]


def test_a_wrong_heading_for_the_place_is_said_in_the_chat(yard):  # noqa: F811
    hub, home, _ = yard
    there = len(hub.records.search("Task"))
    for heading in ("Space", "owned_by"):
        text = said(call(hub, "mel", "import_records", type="Task", csv=f"Title,{heading}\nScrub the deck,{home}\n"))
        assert f"Nothing is read from the heading '{heading}'." in text and "takes are 'Title', 'Location'" in text, text
        assert NO_PLACE in text and "may not" not in text, text
    none = said(call(hub, "mel", "import_records", type="Task", csv=f"Name,Space\nScrub the deck,{home}\n"))
    assert "Nothing is read from the headings 'Name', 'Space'." in none and "'Location' takes the key" in none, none
    # nothing of a space they may not open
    shut = space(hub, "Refit", people=["finn"])
    text = said(call(hub, "mel", "import_records", type="Task", csv=f"Title,Space\nSurvey,{shut}\n"))
    assert "Refit" not in text and shut not in text, text
    assert len(hub.records.search("Task")) == there


def test_a_heading_not_read_is_said_with_the_question_and_what_is_named_in_words_is_taken(yard):  # noqa: F811
    hub, home, _ = yard
    key = hub.records.read(*home.split("/", 1))["meta"]["key"]
    csv = f"Title,Location,Colour\nScrub the deck,{key},red\n"
    asked = ok(call(hub, "mel", "import_records", type="Task", csv=csv))
    assert asked["note"].startswith("Nothing is read from the heading 'Colour'.") 
    assert asked["question"] == "The column 'Colour' is not read. 1 task would be created without it. Import them?", asked
    done = ok(call(hub, "mel", "import_records", type="Task", csv=csv, confirm=asked["confirm"]))
    assert done["done"] and done["note"] == asked["note"]


def test_a_refusal_of_rights_is_still_one(yard):  # noqa: F811
    hub, home, _ = yard
    shut = space(hub, "Refit", people=["finn"])
    text = said(call(hub, "mel", "import_records", type="Task", csv=f"Title,Location\nSurvey,{shut}\n"))
    assert "names no place" not in text and "Refit" not in text, text


def test_the_import_page_says_it_too(yard):  # noqa: F811
    hub, home, _ = yard
    mapping = json.dumps({"type": "Task", "columns": {"title": "Title"}})
    body, ctype = _multipart({"mapping": mapping, "dry_run": "1"}, ("tasks.csv", "text/csv", f"Title,Space\nSurvey,{home}\n".encode()))
    status, page = web(hub, "mel", "POST", "/records/Task/import", body, ctype)
    assert "Nothing was imported" in page and "Nothing is read from the heading 'Space'." in page, (status, page)
    assert "row 2: it names no place, which a task needs" in page and "may not make" not in page
