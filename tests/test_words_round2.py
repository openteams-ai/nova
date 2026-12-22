"""Words left over from the re-walk (2026-12-11): the new-document form keeps its file with its first page, a record's
details do not list what is not filled in, a Location's choices all read title first and key after, problem texts say
JSON as it is written today, field types and file kinds show in words, and Home names a record by its own type.

The test-only field station is the organization (Priya leads and is a document controller, Sophie is a director)."""
import json
import re

import pytest

from conftest import M
from dmstree import folder
from nova import filetext, schema
from nova.hub import Invalid
from nova.web.server import App
from station import firm, web  # noqa: F401 - fixtures
from test_type_language import HEAD, problems
from test_web import call, token

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _space(h, name="Company documents"):
    return next(r for r in h.records.search("DocumentSpace", limit=None) if r["name"] == name)


def test_the_new_document_form_puts_its_file_on_its_first_page_before_next(firm, web):
    html = call(web, "GET", "/records/Document/new?kind=Document", token(firm, "priya"))[1]
    parts = re.split(r'<fieldset id="create-document-\d"', html)
    assert len(parts) == 3, "the form is in two parts (Details, More)"
    assert 'type="file"' in parts[1] and 'type="file"' not in parts[2]   # the first page holds it, so Next follows it


def test_a_record_page_lists_no_not_filled_in_line_for_what_is_optional_and_empty(firm, web):
    """A space's "Also open to", a folder's Owner and the like, left empty, are not rows: not one line naming them."""
    sp = _space(firm)
    inner = folder(firm, "priya", "Procedures", sp)
    for path in (f"/records/DocumentSpace/{sp['id']}", f"/records/DocumentFolder/{inner['id']}"):
        assert "Not filled in" not in call(web, "GET", path, token(firm, "priya"))[1], path


def test_every_location_choice_reads_title_first_and_key_after(firm, web):
    folder(firm, "priya", "Procedures", _space(firm))
    html = call(web, "GET", "/records/Document/new?kind=Document", token(firm, "priya"))[1]
    sel = html.split('<select name="owned_by"', 1)[1].split("</select>", 1)[0]
    labels = re.findall(r'<option value="[^"]+"[^>]*>([^<]*)</option>', sel)
    assert len(labels) >= 3 and any(x.startswith("Procedures (DFOLD-") and x.endswith(", in Company documents") for x in labels)
    for label in labels:   # "Company documents (DSPACE-2)", "Procedures (DFOLD-1), in Company documents"
        assert re.fullmatch(r"[^›,]*[^›,\s] \([A-Z]+-\d+\)(, in [^›]*[^›\s]( › [^›]*[^›\s])*)?", label), label
        assert not re.match(r"[A-Z]+-\d+ ", label), label


def test_the_key_problem_says_json_with_a_neutral_example():
    said = " ".join(problems(HEAD + 'key = "t1"\n'))
    assert '{"from": "project.code"}' in said and "client.code" not in said
    assert "from =" not in said and "= {" not in said
    wrong = " ".join(problems(HEAD + 'key = { from = "code" }\n'))
    assert '{"from": "project.code"}' in wrong and "client.code" not in wrong


def test_problem_texts_say_json_not_the_older_text_form():
    said = " ".join(problems(HEAD + '[[field]]\nname = "amount"\ntype = "decimal"\nscale = "x"\n'))
    assert '"scale": 2' in said and "scale = 2" not in said
    said = " ".join(problems(HEAD + '[[field]]\nname = "pick"\ntype = "choice"\nchoices = ["a"]\nlabels = 3\n'))
    assert '"wip": "In progress"' in said and "wip =" not in said and "table of" not in said
    said = " ".join(problems(HEAD + 'owner = 5\n'))
    assert '"owner": "Boat"' in said and 'owner = "Boat"' not in said


def test_a_type_key_that_is_the_organizations_code_is_refused_in_json_words(firm):
    code = firm.organization_code()
    assert code
    kind = {"id": "Policy", "extends": "Document", "key": code, "label": "Policy", "plural": "Policies"}
    with pytest.raises(Invalid) as bad:
        firm.propose("type", firm.member("daniel"), json.dumps(kind), "a kind of document")
    said = " ".join(bad.value.problems)
    assert f"{code} is the organization's code" in said and '("key": "...")' in said and "key = " not in said


def test_a_field_type_shows_in_words_wherever_a_field_is_listed(firm, web):
    assert schema.field_type_words("string") == "Short text" and schema.field_type_words("member") == "A person"
    assert schema.field_type_words({"type": "member", "list": True}) == "A person (several)"
    assert set(schema.FIELD_TYPES) <= set(schema.FIELD_TYPE_WORDS)
    app = App(firm, dev=False)
    from nova import blocks as blockmod
    block = blockmod.parse(json.dumps({
        "id": "yard-note", "title": "Write a note", "runtime": "prompt", "prompt": "Write a note about {{input.what}}.",
        "input": [{"name": "what", "type": "string", "required": True}, {"name": "who", "type": "member"}],
        "output": [{"name": "note", "type": "text", "required": True}]}))
    table = app._fields_table(block.inputs)
    assert "<td>Short text</td>" in table and "<td>A person</td>" in table and "<td>string" not in table
    editor = call(web, "GET", "/define/types/Site/edit", token(firm, "sophie"))[1]
    assert re.search(r'<option value="string"[^>]*>Short text</option>', editor) and ">string</option>" not in editor


def test_an_event_names_its_record_type_and_its_files_kind_in_words(firm):
    app = App(firm, dev=False)
    me = firm.member("sophie")
    ev = {"seq": 1, "action": "file.added", "subject": "file:abc", "data": {"type": "SitePack", "size": 120,
                                                                              "contentType": DOCX}}
    shown = app._event_words(ev, me, raw=False)
    label = firm.record_type("SitePack").label
    assert f"Type:</span> {label}" in shown and "SitePack" not in shown
    assert "Kind of file:</span> Word document" in shown and "openxml" not in shown and "Content type" not in shown


def test_a_files_kind_is_said_in_words():
    assert [filetext.kind_words(x) for x in (DOCX, XLSX, "application/pdf", "image/png", "text/csv", "text/plain",
                                              "application/zip")] == [
        "Word document", "Excel workbook", "PDF", "Picture", "CSV file", "Text file", "File"]
    assert filetext.kind_words("application/octet-stream", "Plan.docx") == "Word document"


def test_home_names_a_kind_of_document_by_its_own_label_not_its_bases(firm, web):
    p = firm.propose("type", firm.member("daniel"), json.dumps(
        {"id": "Policy", "extends": "Document", "key": "POL", "label": "Policy", "plural": "Policies"}), "a kind")
    firm.approve(firm.member("sophie"), "type", "Policy", p["version"])
    firm.create_record(M(firm, "priya"), "Policy", {"title": "Travel policy", "keeper": "priya",
                                                    "owned_by": {"reference": f"DocumentSpace/{_space(firm)['id']}"}})
    page = call(web, "GET", "/", token(firm, "priya"))[1]
    row = re.search(r"<tr><td>(?:(?!</tr>).)*Travel policy(?:(?!</tr>).)*</tr>", page, re.S)
    assert row and "<td>Policy</td>" in row.group(0) and "Controlled document" not in row.group(0)
