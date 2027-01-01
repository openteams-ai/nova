"""A skill in the browser is Markdown with its settings on top (``nova/text_files.py``, #770): shown, compared and written so, saved as a
file a module can ship, and read in from one into the editor, where nothing is saved until it is proposed. It is kept as JSON.

The organization is the boatyard (tests/packs/neutral): Una and Finn are its policy owners."""
import html
import json
import re

import pytest

from conftest import M
from nova import remarks, text_files
from nova.hub import Denied
from nova.web.server import App
from test_agent_skills import LETTER, _app, _approved, yard  # noqa: F401 - yard: a fixture

LETTER_MD = """---
id: berth-letter
title: Write a berth letter
output: letter
output.letter.type: text
output.letter.required: true
---

Write a short, kind letter.
"""
PICTURE = {"id": "berth-photo", "title": "Read a berth photo", "instructions": "Say what it shows.",
           "reading": {"words": "seen"}, "output": [{"name": "seen", "type": "text"}]}


def text_of(page) -> str:
    """What the editor holds."""
    return html.unescape(re.search(r'<textarea name="source"[^>]*>(.*?)</textarea>', page, re.S)[1])


def send(hub, data: bytes, name="letter.md", who="una"):  # noqa: F811
    body = (f'--xx\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: text/markdown\r\n\r\n').encode() + data + b"\r\n--xx--\r\n"
    code, _, out = App(hub, dev=True).handle("POST", "/define/skills/from-file", {
        "cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "multipart/form-data; boundary=xx"}, body)
    return code, out.decode()


def test_a_skill_is_shown_compared_and_changed_as_markdown_and_kept_as_json(yard):  # noqa: F811
    _approved(yard, "skill", LETTER)
    go = _app(yard, "una")
    page = go("GET", "/define/skills/berth-letter")[1]
    assert html.escape(LETTER_MD) in page and '"instructions"' not in page
    page = go("GET", "/define/skills/berth-letter/edit")[1]
    assert text_of(page) == LETTER_MD and "(Markdown)" in page and "The text is JSON" not in page
    changed = LETTER_MD.replace("Write a short, kind letter.", "# How\n\nWrite a long letter.")
    assert go("POST", "/define/skills/propose", {"source": changed, "note": "longer", "did": "berth-letter"})[0] == 303
    row = yard.definition_versions("skill", "berth-letter")[0]
    assert (row["version"], row["status"], remarks.raw(row["source"])["instructions"]) == (2, "proposed", "# How\n\nWrite a long letter.")
    assert row["source"] == remarks.dumps({**LETTER, "instructions": "# How\n\nWrite a long letter."})
    page = _app(yard, "finn")("GET", "/define/skills/berth-letter")[1]
    diff = html.unescape(re.sub(r"<[^>]+>", "", re.search(r'<pre class="diff">(.*?)</pre>', page, re.S)[1]))
    assert "-Write a short, kind letter." in diff and "+# How" in diff and "+Write a long letter." in diff and '"' not in diff


def test_a_draft_of_a_skill_is_markdown_too(yard):  # noqa: F811
    _approved(yard, "skill", LETTER)
    go = _app(yard, "una")
    go("POST", "/define/skills/propose", {"source": LETTER_MD.replace("short", "brief"), "note": "", "keep": "1", "did": "berth-letter"})
    assert "Write a brief, kind letter." in text_of(go("GET", "/define/skills/berth-letter/edit")[1])
    page = go("GET", "/define/skills/berth-letter")[1]
    assert "+Write a brief, kind letter." in html.unescape(re.sub(r"<[^>]+>", "", page)) and '"instructions"' not in page


def test_what_is_wrong_with_it_is_said_as_it_is_written_and_when_it_is_proposed(yard):  # noqa: F811
    go, wrong = _app(yard, "una"), LETTER_MD.replace("required: true", "required: yes")
    page = go("POST", "/define/skills/propose", {"source": wrong, "note": "new"})[1]
    assert "line 6: required is true or false, not &#x27;yes&#x27;" in page and text_of(page) == wrong
    assert not yard.definition_versions("skill", "berth-letter")
    code, _, out = App(yard, dev=True).handle("POST", "/api/define/skills/check", {
        "cookie": "nova_as=una", "sec-fetch-site": "same-origin", "content-type": "application/json"}, json.dumps({"source": LETTER_MD}).encode())
    assert code == 200 and json.loads(out) == {"ok": True, "problems": []}


def test_a_skill_saved_as_a_file_is_one_a_module_ships_and_reads_back_in(yard):  # noqa: F811
    _approved(yard, "skill", LETTER)
    code, headers, body = App(yard, dev=True).handle("GET", "/define/skills/berth-letter/file", {"cookie": "nova_as=mel", "sec-fetch-site": "same-origin"}, b"")
    said = dict(headers)
    assert code == 200 and body.decode() == LETTER_MD and said["Content-Type"] == "text/markdown; charset=utf-8"
    assert said["Content-Disposition"] == 'attachment; filename="berth-letter.md"'
    assert 'href="/define/skills/berth-letter/file"' in _app(yard, "una")("GET", "/define/skills/berth-letter")[1]
    code, page = send(yard, body)   # the one there is: a change of it
    assert code == 200 and text_of(page) == LETTER_MD and 'name="did" value="berth-letter"' in page
    code, page = send(yard, body.replace(b"berth-letter", b"berth-note"))
    assert code == 200 and "New skill" in page and 'name="did"' not in page
    assert len(yard.definition_versions("skill", "berth-letter")) == 1 and not yard.definition_versions("skill", "berth-note")   # nothing is saved by it


def test_a_file_in_json_is_opened_as_markdown_and_one_that_is_no_skill_is_refused_in_words(yard):  # noqa: F811
    assert text_of(send(yard, json.dumps(LETTER).encode(), "letter.json")[1]) == LETTER_MD
    page = send(yard, b"Just the words.\n")[1]
    assert text_of(page) == "Just the words.\n" and "neither Markdown with its settings on top" in page
    assert "The file letter.md is not a text file" in send(yard, b"\xff\xfe\x00")[1]
    assert "is too large: a skill is at most 256 KiB" in send(yard, b"a" * (256 * 1024 + 1))[1]
    assert "Choose a skill&#x27;s file" in send(yard, b"")[1]


def test_both_lists_offer_to_read_a_file_in(yard):  # noqa: F811
    go = _app(yard, "una")
    for path in ("/define/skills", "/define/skills/new"):
        assert 'action="/define/skills/from-file"' in go("GET", path)[1], path
    assert 'action="/define/skills/from-file"' not in go("GET", "/define/gates/new")[1]


def test_a_skill_that_says_more_than_markdown_can_stays_json(yard):  # noqa: F811
    assert text_files.write(PICTURE) is None
    _approved(yard, "skill", PICTURE)
    go = _app(yard, "una")
    assert remarks.raw(text_of(go("GET", "/define/skills/berth-photo/edit")[1])) == PICTURE
    _, headers, body = App(yard, dev=True).handle("GET", "/define/skills/berth-photo/file", {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")
    assert dict(headers)["Content-Disposition"].endswith('"berth-photo.json"') and remarks.raw(body.decode()) == PICTURE
    # a change that makes it plain: both sides are compared in one form
    go("POST", "/define/skills/propose", {"source": json.dumps({k: v for k, v in PICTURE.items() if k != "reading"}), "note": "plain", "did": "berth-photo"})
    diff = html.unescape(re.sub(r"<[^>]+>", "", go("GET", "/define/skills/berth-photo")[1]))
    assert '-  "reading": {' in diff and '-  "id"' not in diff


def test_only_a_skill_in_force_is_a_file(yard):  # noqa: F811
    yard.propose("skill", M(yard, "una"), json.dumps(LETTER), "a new one")
    go = _app(yard, "una")
    assert go("GET", "/define/skills/berth-letter/file")[0] == 404 and go("GET", "/define/skills/no-such/file")[0] == 404
    assert "/define/skills/berth-letter/file" not in go("GET", "/define/skills/berth-letter")[1]


def test_an_agent_changes_no_skill_of_its_own_in_markdown_either(yard):  # noqa: F811
    mine = text_files.write(remarks.raw(yard.skill("job-estimate").source))
    with pytest.raises(Denied, match="on its own profile"):
        yard.propose("skill", M(yard, "yard-agent"), mine.replace("Do not promise a date.", "Promise a date."), "better")
