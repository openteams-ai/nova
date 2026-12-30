"""A skill or a ready-made prompt as Markdown with its settings on top (``nova/text_files.py``, #770): it says what the JSON says, to the
letter, and whatever it does not understand it refuses in words."""

import json

import pytest

from nova import definitions, pack as packmod, prompts, remarks, schema_export, text_files
from nova.workflows import DefinitionError

BRIEF = """---
remark: Why it is as it is.
remark:
remark: More of why.
id: client-brief
title: Prepare a brief: the short one
organization_rules: false
output: hours, urgency, seen
output.hours.label: Hours
output.hours.type: number
output.hours.required: true
output.hours.min: 0.5
output.urgency.type: choice
output.urgency.choices: soon, not now
output.urgency.labels.not now: Next month
output.urgency.default: soon
output.seen.type: boolean
output.seen.default: false
output.seen.help: "Seen" is a word: nothing is quoted
output.seen.help: and this is its second line
---

# What to do

Total what the client asked for.
---
  - A line of dashes, and one that begins with spaces, are the text's.
"""
SAYS = {"remark": "Why it is as it is.\n\nMore of why.", "id": "client-brief", "title": "Prepare a brief: the short one", "organization_rules": False,
        "instructions": "# What to do\n\nTotal what the client asked for.\n---\n  - A line of dashes, and one that begins with spaces, are the text's.",
        "output": [{"name": "hours", "label": "Hours", "type": "number", "required": True, "min": 0.5},
                   {"name": "urgency", "type": "choice", "choices": ["soon", "not now"], "labels": {"not now": "Next month"}, "default": "soon"},
                   {"name": "seen", "type": "boolean", "default": False, "help": '"Seen" is a word: nothing is quoted\nand this is its second line'}]}


def test_a_skill_in_markdown_says_what_its_json_says():
    assert remarks.raw(BRIEF) == SAYS and list(remarks.raw(BRIEF)) == list(SAYS)
    assert text_files.write(SAYS) == BRIEF   # the one layout
    a, b = packmod.parse_skill(BRIEF), packmod.parse_skill(remarks.dumps(SAYS))
    assert (a.id, a.title, a.instructions, a.output, a.organization_rules) == (b.id, b.title, b.instructions, b.output, b.organization_rules)
    assert remarks.same_meaning(BRIEF, remarks.dumps(SAYS)) and remarks.meaning_sha256(BRIEF) == remarks.meaning_sha256(remarks.dumps(SAYS))
    assert "remark" not in remarks.loads(BRIEF) and remarks.comments(BRIEF) == []   # a heading is no comment
    assert "Why" not in remarks.without_remarks(BRIEF) and remarks.shown(BRIEF) == remarks.dumps(SAYS)


def test_the_empty_line_a_skills_instructions_end_with_says_nothing():
    was = remarks.dumps({**SAYS, "instructions": SAYS["instructions"] + "\n"})
    assert was != remarks.shown(BRIEF) and was == remarks.with_end(BRIEF) and packmod.parse_skill(was).instructions == SAYS["instructions"]
    assert remarks.same_meaning(was, BRIEF) and text_files.write(remarks.raw(was)) == BRIEF
    assert not remarks.same_meaning(was, BRIEF.replace("Total what", "Total all"))
    other = json.dumps({"id": "Note", "label": "Note"})
    assert remarks.with_end(other) == other   # what has no instructions is as it was


def test_how_a_computer_ends_its_lines_or_marks_its_files_changes_nothing():
    assert remarks.raw("\ufeff" + BRIEF.replace("\n", "\r\n")) == SAYS


@pytest.mark.parametrize("was, now, says", [
    ("---\nremark", "remark", "neither Markdown"),                                            # nothing begins the settings
    ("id: client-brief", "id client-brief", "line 5: 'id client-brief' is not a setting"),
    ("id: client-brief", "id:client-brief", "line 5: 'id:client-brief' is not a setting"),
    ("id: client-brief", "  id: client-brief", "from the start of the line"),
    ("id: client-brief", "# who: me", "line 5: there are no # comments: explain it as remark: ..."),
    ("id: client-brief", "id:", "line 5: id says nothing"),
    ("title: Prepare a brief: the short one", 'title: "Prepare a brief"', "line 6: title is written without quotes"),
    ("title: Prepare", "title: A\ntitle: Prepare", "line 7: title is said already, on line 6"),
    ("title: Prepare", "titel: Prepare", 'unknown key "titel" (did you mean "title"?)'),
    ("title: Prepare", "instructions: Do it\ntitle: Prepare", "line 6: instructions is the text under the settings"),
    ("title: Prepare", "reading: words\ntitle: Prepare", "write this skill as JSON"),
    ("title: Prepare", "reading.words: seen\ntitle: Prepare", "write this skill as JSON"),
    ("title: Prepare", "title.long: x\ntitle: Prepare", "there is no setting title.long: only output has settings with a dot"),
    ("organization_rules: false", "organization_rules: no", "line 7: organization_rules is true or false, not 'no'"),
    ("output: hours, urgency, seen", "output: [hours, urgency, seen]", "line 8: output is a list: its values with a comma between them, without brackets"),
    ("output: hours, urgency, seen", "output: hours,, urgency, seen", "line 8: output is a list"),
    ("output: hours, urgency, seen", "output: hours, seen", "'urgency' is not one of output: name it there (output: hours, seen, urgency)"),
    ("output.hours.min: 0.5", "output.hours.min: half", "line 12: min is a number, not 'half'"),
    ("output.hours.min: 0.5", "output.hours.min: 05", "min is a number"),
    ("output.hours.label", "output.hours.lable", "there is no setting output.hours.lable (did you mean output.hours.label?)"),
    ("output.hours.label", "output.hours", "line 9: there is no setting output.hours"),
    ("labels.not now", "labels", "there is no setting output.urgency.labels (did you mean output.urgency.labels.<choice>?)"),
    ("output.hours.min", "output.hours.min.most", "there is no setting output.hours.min.most"),
    ("output.seen.default: false", "output.seen.default: maybe", "default is true or false, not 'maybe'"),
])
def test_what_is_not_understood_is_refused_with_its_line(was, now, says):
    assert BRIEF.count(was) == 1
    with pytest.raises(DefinitionError) as no:
        packmod.parse_skill(BRIEF.replace(was, now))
    assert says in "; ".join(no.value.problems)


def test_all_that_is_wrong_is_said_at_once_and_settings_without_an_end_are_refused():
    with pytest.raises(remarks.TextError, match="line 2: .*; line 3: "):
        remarks.raw("---\nid x\ntitle:\n---\nDo it.\n")
    with pytest.raises(remarks.TextError, match="nothing ends the settings"):
        remarks.raw("---\nid: x\nDo it.\n")


@pytest.mark.parametrize("more", [{"reading": {"words": "seen"}}, {"output": [{"name": "a", "type": "choice", "choices": ["one, or two", "none"]}]},
                                  {"title": " spaced"}, {"title": "two\nlines"}, {"output": [{"name": "a", "odd": 1}]}, {"output": {"name": "a"}},
                                  {"title": '"quoted"'}, {"output": [{"name": "a", "min": "0.10"}]}, {"instructions": None}, {"title": None}])
def test_what_a_setting_cannot_say_stays_json(more):
    assert text_files.write({**SAYS, **more}) is None
    assert text_files.write({**SAYS, "output": [], "$schema": "../x.json"}) is not None   # (which say nothing)


def test_each_setting_of_an_answer_is_one_that_nova_reads():
    assert text_files.PARTS["instructions"][1] - {"remark"} == schema_export.SPEC_KEYS - {"name"}
    assert text_files.PARTS["prompt"][1] - {"remark"} == prompts.ARGUMENT_KEYS - {"name"}


# ------------------------------------------------------------------------------------------------------- the files
PROMPT = {"id": "kit-late", "title": "What's late", "summary": "Work past its date", "argument": [{"name": "boat", "summary": "its name", "required": True}],
          "prompt": "List the open work on {boat}.\nSay who has each."}


def test_a_file_is_a_skill_or_a_prompt_by_its_folder_and_a_unit_says_the_same_in_either_form(tmp_path):
    for unit, suffix in (("a", ".json"), ("b", ".md")):
        for folder, data in (("skills", SAYS), ("prompts", PROMPT)):
            d = tmp_path / unit / folder
            d.mkdir(parents=True)
            (d / f"{data['id']}{suffix}").write_text(remarks.dumps(data) if suffix == ".json" else text_files.write(data, text_files.FOLDERS[folder]))
        (tmp_path / unit / "types").mkdir()
    a, b = tmp_path / "a", tmp_path / "b"
    (skill,), (prompt,) = definitions.files(b / "skills"), definitions.files(b / "prompts")
    assert remarks.read(skill) == (a / "skills" / "client-brief.json").read_text()
    assert prompts.parse(remarks.read(prompt)) == prompts.parse(remarks.read(a / "prompts" / "kit-late.json"))
    assert definitions.meaning_digest(a) == definitions.meaning_digest(b)      # what was reviewed is what is there
    skill.write_text(BRIEF.replace("Total what", "Total all"))
    assert definitions.meaning_digest(a) != definitions.meaning_digest(b)
    skill.write_text(BRIEF.replace("Why it is", "Why this is"))
    assert definitions.meaning_digest(a) == definitions.meaning_digest(b)      # a remark changes nothing that runs


def test_a_readme_is_no_skill_and_a_skill_in_two_formats_is_refused(tmp_path):
    d = tmp_path / "skills"
    d.mkdir()
    (d / "README.md").write_text("What the skills here are for.\n")
    (d / "client-brief.md").write_text(BRIEF)
    assert [p.name for p in definitions.files(d)] == ["client-brief.md"]
    (tmp_path / "types").mkdir()
    (tmp_path / "types" / "notes.md").write_text("Notes.\n")
    assert definitions.files(tmp_path / "types") == []
    (d / "client-brief.json").write_text(remarks.dumps(SAYS))
    with pytest.raises(definitions.BothFormats, match=r"skills/client-brief: both client-brief\.json and client-brief\.md are there"):
        definitions.files(d)


@pytest.mark.parametrize("text", ["Just the words.\n", "Read this first.\n" + BRIEF])
def test_a_file_that_does_not_read_says_which_it_is(tmp_path, text):
    (tmp_path / "skills").mkdir()
    p = tmp_path / "skills" / "brief.md"
    p.write_text(text)
    with pytest.raises(ValueError, match=r"^skills/brief\.md: not written as Nova reads it: the first line is ---"):
        remarks.read(p)


def test_a_unit_converted_from_toml_and_then_to_markdown_keeps_its_review(tmp_path):
    d = tmp_path / "skills"
    d.mkdir()
    old = 'id = "a"\ninstructions = "Do it."\n'
    (d / "a.toml").write_text(old)
    before = definitions.byte_digest(tmp_path)
    (d / "a.toml").unlink()
    (d / "a.md").write_text(text_files.write({"id": "a", "instructions": "Do it."}))
    (tmp_path / definitions.SIDECAR).write_text(json.dumps({"files": {"skills/a.toml": old}}))
    assert definitions.digest_before_convert(tmp_path) == before
    (d / "a.md").write_text(text_files.write({"id": "a", "instructions": "Do that."}))
    assert definitions.digest_before_convert(tmp_path) is None
