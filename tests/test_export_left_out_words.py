"""What a file of a subject says of the records it leaves out (``export.left_out_words``): nothing when none, else that
there were some, on the page that offers the file and as a note in the file a person is handed, never which records they were or how many. Walked on the repair workshop
(tests/packs/workshop), whose front desk may not read a customer's service records."""

import io
import zipfile

from conftest import M
from nova import export
from test_record_page import _ellen
from test_web import call, server, token  # noqa: F401 - server is a fixture


def test_the_words_for_what_a_file_left_out_say_that_there_was_some_and_say_nothing_of_none():
    assert export.left_out_words(0) == ""
    assert export.left_out_words(1) == export.left_out_words(3) == "Records you may not read were left out."
    assert [export.Export(b"", "json", "a.json", 1, n).headers()["X-Left-Out"] for n in (0, 1, 3)] == ["0", "1", "1"]


def test_the_page_that_offers_a_file_and_the_file_itself_say_that_records_were_left_out(hub, server):
    ref = _ellen(hub)
    jo = M(hub, "jo")
    _, hidden = export.gather(hub, jo, ref)
    assert hidden > 0
    words = export.left_out_words(hidden)
    page = call(server, "GET", f"/customers/{ref.split('/')[1]}/export", token(hub, "jo"))[1]
    assert words in page
    # a policy owner reads all of it: nothing is said
    page = call(server, "GET", f"/customers/{ref.split('/')[1]}/export", token(hub, "amara"))[1]
    assert "left out" not in page
    made = export.subject_file(hub, jo, ref, "odt")
    assert made.left_out == hidden
    with zipfile.ZipFile(io.BytesIO(made.body)) as z:
        text = z.read("content.xml").decode()
    assert words in text
    assert "left out" not in zipfile.ZipFile(io.BytesIO(export.subject_file(hub, M(hub, "amara"), ref, "odt").body)).read("content.xml").decode()
