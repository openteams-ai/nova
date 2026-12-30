"""Definitions are JSON, in one layout, written by one writer (``nova/remarks.py``, ``nova/definitions.py``).

What they rely on is stated here: the writer's layout does not move; the TOML of before reads as the same data; a definition
in both formats is refused; long prose is a list of lines only under the documented keys; what a module adds is marked in
the data; a unit's review digest is taken over what its definitions say, and what was reviewed before still counts; the
editors change data and keep remarks; a change of remarks alone, made by a policy owner, needs no second one;
``nova overlay convert`` changes a directory and checks it; and every shipped definition fits its JSON Schema."""

import hashlib
import json
import shutil
import tomllib
import warnings
from pathlib import Path

import pytest

import defs
from conftest import M
from nova import cli, config_ops, convert, definitions, remarks, schema, schema_export, text_files
from nova import pack as packmod
from nova.hub import Hub
from test_load_order import installed, make_module, make_root, modules_dir  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent
ROOTS = ("modules", "base", "overlays", "connectors", "nova/base", "tests/packs")
TEXTS = [p for d in ROOTS for folder in text_files.FOLDERS for p in sorted((ROOT / d).rglob(f"{folder}/*.md")) if p.name != "README.md"]
SHIPPED = [p for d in ROOTS for p in sorted((ROOT / d).rglob("*.json")) if p.name != definitions.SIDECAR]


# ------------------------------------------------------------------------------------------------ the one layout
@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_shipped_definition_is_written_in_the_one_layout(path):
    text = path.read_text()
    assert remarks.dumps(remarks.raw(text)) == text


@pytest.mark.parametrize("path", TEXTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_shipped_definition_in_markdown_is_written_in_the_one_layout(path):
    text, body = path.read_text(), text_files.FOLDERS[path.parent.name]
    assert text_files.write(text_files.read(text, body), body) == text


# what each skill said when its JSON file became a Markdown one (#770): the first letters of the sha256 of that file. One that is changed
# later says something else than then: take its line out with the change.
AS_JSON = {
    "dms-document-values": "ef4c39eb5d3f3253",
    "dms-template-values": "3d82f2dfd2b6b843",
    "sbir-dossier": "0e303d7093d94c57",
    "sbir-fill": "e5e4e5ddc8d6d1dd",
    "sbir-improve": "35897ba77ed2fe25",
    "sbir-research": "c11a723be6987d4d",
    "sbir-review": "19d296baec1f0b43",
    "sbir-reviewer": "2eb7dc749f35a0de",
    "sbir-solicitation": "af2330e1929c7e26",
    "sbir-template": "63a11bade06fb4f1",
}


@pytest.mark.parametrize("sid", AS_JSON)
def test_a_skill_says_in_markdown_what_its_json_file_said_to_the_letter(sid):
    now = remarks.read(next((ROOT / "modules").glob(f"*/skills/{sid}.md")))
    assert AS_JSON[sid] in {hashlib.sha256(text.encode()).hexdigest()[:16] for text in (now, remarks.with_end(now))}


def test_no_shipped_definition_is_left_as_toml():
    assert not [p for d in ROOTS for p in (ROOT / d).rglob("*.toml")]


def test_the_layout_is_two_spaces_keys_in_order_short_lists_on_a_line_and_a_newline_at_the_end():
    data = {"id": "t", "choices": ["a", "b"], "z": {}, "a": [], "field": [{"name": "n", "x": 1.5, "ok": True, "no": None}]}
    text = remarks.dumps(data)
    assert text == ('{\n  "id": "t",\n  "choices": ["a", "b"],\n  "z": {},\n  "a": [],\n  "field": [\n    {\n'
                    '      "name": "n",\n      "x": 1.5,\n      "ok": true,\n      "no": null\n    }\n  ]\n}\n')
    long = {"c": [f"word{i}" for i in range(30)]}
    assert remarks.dumps(long).count("\n") > 30          # a list that does not fit in 100 columns has a line to each
    assert remarks.dumps({"é": "ü"}) == '{\n  "é": "ü"\n}\n'    # not escaped


def test_toml_and_json_say_the_same_data():
    text = ('id = "t"\n[[field]]\nname = "a"\nchoices = ["x", "y"]\n[lifecycle]\nfield = "status"\n'
            '[[lifecycle.transition]]\nto = "done"\nfrom = ["*"]\n[also.m]\nabstract = true\n')
    as_json = remarks.dumps(tomllib.loads(text))
    assert as_json.startswith("{") and remarks.loads(as_json) == tomllib.loads(text) == remarks.loads(text)
    assert remarks.same_meaning(text, as_json) and remarks.meaning_sha256(text) == remarks.meaning_sha256(as_json)
    assert remarks.shown(text) == as_json
    assert not remarks.same_meaning(as_json, as_json.replace('"x"', '"q"'))


def test_a_json_text_with_a_key_twice_or_that_is_not_an_object_does_not_read():
    with pytest.raises(remarks.TextError, match="written twice"):
        remarks.loads('{"a": 1, "a": 2}')
    with pytest.raises(remarks.TextError):
        remarks.loads('{"a": ')
    with pytest.raises(remarks.TextError):
        remarks.dumps([1])


# ------------------------------------------------------------------------------------------------------ prose
def test_long_prose_is_a_list_of_lines_under_the_documented_keys_only():
    got = remarks.raw('{"instructions": ["one", "two"], "remark": ["a", "", "b"], "choices": ["one", "two"], "x": ["q"]}')
    assert got["instructions"] == "one\ntwo" and got["remark"] == "a\n\nb"
    assert got["choices"] == ["one", "two"] and got["x"] == ["q"]           # a real list stays a list
    out = remarks.dumps({"instructions": "one\ntwo\n", "summary": "one line", "choices": ["a\nb"]})
    assert '"instructions": [\n    "one",\n    "two",\n    ""\n  ]' in out
    assert '"summary": "one line"' in out and '"choices": ["a\\nb"]' in out
    assert remarks.raw(out)["instructions"] == "one\ntwo\n"                  # nothing is lost on the way round
    for key in remarks.PROSE:
        assert remarks.raw(remarks.dumps({key: "a\nb"}))[key] == "a\nb"


def test_a_remark_and_the_hubs_marks_are_read_and_dropped_and_a_remark_must_be_text():
    got = remarks.loads('{"$schema": "../x.json", "remark": ["a", "b"], "field": [{"name": "n", "remark": "r", '
                        '"added_by": "beta"}]}')
    assert got == {"field": [{"name": "n"}]}
    with pytest.raises(remarks.TextError, match="remark is text"):
        remarks.loads('{"field": [{"remark": 3}]}')


# ----------------------------------------------------------------------------- both formats, and TOML still read
def test_a_definition_in_both_formats_is_refused_naming_it(tmp_path, modules_dir):  # noqa: F811
    d = make_module(modules_dir, "alpha")
    (d / "types" / "Alpha.json").write_text(remarks.shown((d / "types" / "Alpha.toml").read_text()))
    with pytest.raises(ValueError, match=r"types/Alpha: both Alpha\.json and Alpha\.toml are there"):
        packmod.load_module("alpha", run_code=False)
    (d / "types" / "Alpha.toml").unlink()
    (d / "module.json").write_text(remarks.shown((d / "module.toml").read_text()))
    with pytest.raises(ValueError, match=r"alpha/module: both module\.json and module\.toml"):
        packmod.load_module("alpha", run_code=False)


def test_a_toml_definition_still_loads_with_a_notice_and_is_stored_as_json(tmp_path, modules_dir):  # noqa: F811
    d = make_module(modules_dir, "alpha")
    with pytest.warns(FutureWarning, match="is TOML"):
        m = packmod.load_module("alpha", run_code=False)
    assert remarks.is_json(m.type_sources["Alpha"]) and remarks.loads(m.type_sources["Alpha"])["id"] == "Alpha"
    assert m.digest == definitions.meaning_digest(d)


def test_the_older_organization_table_reads_in_both_formats(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    root = make_root(tmp_path, ["alpha"], requires=["alpha"])
    as_toml = packmod.load(str(root), run_code=False).organization
    data = remarks.raw((root / "pack.toml").read_text())
    data["practice"] = data.pop("organization")
    (root / "pack.toml").unlink()
    (root / "pack.json").write_text(remarks.dumps(data))
    assert packmod.load(str(root), run_code=False).organization == as_toml
    data["organization"] = {}
    (root / "pack.json").write_text(remarks.dumps(data))
    with pytest.raises(ValueError, match=r"both \[practice\] and \[organization\]"):
        packmod.load(str(root), run_code=False)


# ------------------------------------------------------------------------------- what a module adds, as data
@pytest.fixture
def two(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta", requires=["alpha"])
    ext = modules_dir / "beta" / "extends" / "types"
    ext.mkdir(parents=True)
    (ext / "Alpha.json").write_text(remarks.dumps({
        "remark": "what beta keeps of an alpha", "field": [{"name": "extra", "label": "Extra", "type": "string",
                                                             "remark": "beta's"}],
        "also": {"abstract": False}}))
    root = make_root(tmp_path, ["alpha", "beta"], requires=["alpha", "beta"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    return h


def test_what_a_module_adds_is_marked_in_the_data_and_not_in_comments(two):
    src = two._active_row("type", "Alpha")["source"]
    assert remarks.is_json(src) and "# >>>" not in src
    doc = remarks.raw(src)
    extra = [f for f in doc["field"] if f.get("name") == "extra"]
    assert extra == [{"name": "extra", "label": "Extra", "type": "string", "remark": "beta's", "added_by": "beta"}]
    assert doc["also"]["beta"]["added_by"] == "beta" and "remark" not in doc            # its head remark is not the type's
    assert definitions.added_by(src) == ["beta"]
    assert "extra" in [f["name"] for f in two.record_type("Alpha").fields]          # the mark is read by nothing that runs
    assert all("added_by" not in f for f in two.record_type("Alpha").fields)
    assert "extra" not in schema.own_text(src) and "added_by" not in schema.own_text(src)
    (mid, frag), = definitions.additions(src)
    assert mid == "beta" and frag["field"][0]["name"] == "extra" and "added_by" not in frag["field"][0]


def test_the_organizations_own_text_cannot_add_change_or_define_what_a_module_added(two):
    src = two._active_row("type", "Alpha")["source"]
    own = schema.own_text(src)
    out, problems = schema.keep_module_additions(own, src)               # leaving them out puts them back
    assert not problems and definitions.added_by(out) == ["beta"]
    forged = remarks.raw(own)
    forged["field"].append({"name": "x", "type": "string", "added_by": "beta"})
    _, problems = schema.keep_module_additions(remarks.dumps(forged), src)
    assert any("what it added cannot be changed here" in p for p in problems)
    again = remarks.raw(own)
    again["field"].append({"name": "extra", "type": "string"})
    _, problems = schema.keep_module_additions(remarks.dumps(again), src)
    assert any("added by the beta module" in p for p in problems)
    other = remarks.raw(own)
    other["field"].append({"name": "x", "type": "string", "added_by": "gamma"})
    _, problems = schema.keep_module_additions(remarks.dumps(other), src)
    assert any("the gamma module" in p for p in problems)


def test_removing_a_module_takes_out_what_it_added_and_nothing_else(two):
    before = remarks.loads(definitions.extend(two._active_row("type", "Alpha")["source"], "beta", None))
    assert [f["name"] for f in before["field"]] == [f["name"] for f in remarks.loads(
        schema.own_text(two._active_row("type", "Alpha")["source"]))["field"]]
    assert "also" not in before                                         # the table it created goes with it


def test_a_text_stored_before_json_with_marker_lines_still_reads_and_is_written_as_json():
    legacy = ('id = "T"\n\n[[field]]\nname = "a"\n\n# >>> added by the beta module\n[[field]]\nname = "b"\n[also]\nabstract = false\n'
              '# <<< beta\n')
    assert definitions.added_by(legacy) == ["beta"]
    (mid, frag), = definitions.additions(legacy)
    assert mid == "beta" and frag["field"] == [{"name": "b"}]
    assert remarks.loads(schema.own_text(legacy)) == {"id": "T", "field": [{"name": "a"}]}
    out = definitions.extend(legacy, "beta", {"field": [{"name": "c"}]})
    assert remarks.is_json(out) and "# >>>" not in out
    assert [f["name"] for f in remarks.loads(out)["field"]] == ["a", "c"]
    assert definitions.same_text(legacy, remarks.dumps(definitions.with_marked(legacy)))


def test_a_scanner_no_longer_lets_marker_lines_pass_as_comments():
    marked = 'id = "T"\n\n# >>> added by the dms-site module\n[[field]]\nname = "site"\n# <<< dms-site\n'
    assert len(remarks.comments(marked)) == 2


# ---------------------------------------------------------------------------------------- the review digest
def test_the_digest_is_what_the_definitions_say_so_remarks_layout_and_format_leave_it_alone(tmp_path, modules_dir):  # noqa: F811
    d = make_module(modules_dir, "alpha")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        base, bytes_before = definitions.meaning_digest(d), definitions.byte_digest(d)
    t = d / "types" / "Alpha.toml"
    data = remarks.raw(t.read_text())
    t.unlink()
    (d / "types" / "Alpha.json").write_text(remarks.dumps({"remark": "now explained", **data}))        # format and a remark
    assert definitions.meaning_digest(d) == base and definitions.byte_digest(d) != bytes_before
    data["field"][0]["label"] = "Other"                                                              # a real change
    (d / "types" / "Alpha.json").write_text(remarks.dumps(data))
    assert definitions.meaning_digest(d) != base
    (d / "pack.py").write_text("X = 1\n")                                  # any other file is by its bytes
    one = definitions.meaning_digest(d)
    (d / "pack.py").write_text("X = 2\n")
    assert definitions.meaning_digest(d) != one


def _old_hub(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    root = make_root(tmp_path, ["alpha"], requires=["alpha"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    return h


def test_a_review_recorded_under_the_old_digest_still_counts_for_files_converted_with_the_same_meaning(tmp_path, modules_dir):  # noqa: F811
    h = _old_hub(tmp_path, modules_dir)
    d = modules_dir / "alpha"
    old = definitions.byte_digest(d)                                  # what a review recorded before this release
    kai, lee = M(h, "kai"), M(h, "lee")
    h.track.append(kai, "module.code_approved", "module:alpha", data={"module": "alpha", "version": "1", "digest": old,
                                                                      "pack_py_sha256": ""})
    h.track.append(lee, "module.upgraded", "module:alpha", data={"module": "alpha", "version": "1", "digest": old,
                                                                 "pack_py_sha256": ""})
    p = packmod.load_module("alpha", run_code=False)
    assert old in h._digests_of(p) and h._digest_ok(old, p)             # the files are as they were: by bytes
    assert h.module_code_reviewers("alpha", p) == ["kai"]
    rep = convert.convert(d)                                            # the directory becomes JSON, remarks and all
    assert not rep.failed and (d / definitions.SIDECAR).exists() and not list(d.rglob("*.toml"))
    p = packmod.load_module("alpha", run_code=False)
    assert p.byte_digest != old
    h._aliases = None
    assert not h._digest_ok(old, p)                                     # nothing yet says the old digest covered these
    h.pack.modules[:] = [p if m.id == "alpha" else m for m in h.pack.modules]
    h._note_meanings()                                                  # the hub rebuilds it from what the convert kept
    (note,) = installed(h, "module.meaning_noted")
    assert note["data"] == {"module": "alpha", "digest": old, "meaning_digest": p.digest}
    assert h._digest_ok(old, p) and h.module_code_reviewers("alpha", p) == ["kai"]
    assert not h.module_plan("alpha")["needs_review"]
    # a change to what the definitions say is a change: it needs a review of its own
    defs.edit(d / "types" / "Alpha", lambda x: x["field"].append({"name": "size", "type": "string"}))
    q = packmod.load_module("alpha", run_code=False)
    assert not h._digest_ok(old, q) and h.module_code_reviewers("alpha", q) == [] and h.module_plan("alpha")["needs_review"]


def test_a_sidecar_cannot_make_a_digest_up(tmp_path, modules_dir):  # noqa: F811
    d = make_module(modules_dir, "alpha")
    convert.convert(d)
    side = json.loads((d / definitions.SIDECAR).read_text())
    real = definitions.digest_before_convert(d)
    assert real == side["before"]
    side["files"]["types/Alpha.toml"] += "\n"                           # not the bytes that were hashed: another digest
    (d / definitions.SIDECAR).write_text(json.dumps(side))
    assert definitions.digest_before_convert(d) != real
    side["files"]["types/Alpha.toml"] = 'id = "Other"\n'                # not what the JSON says: no digest at all
    (d / definitions.SIDECAR).write_text(json.dumps(side))
    assert definitions.digest_before_convert(d) is None


# ------------------------------------------------------------------------------------ editing data, not text
def test_the_assistants_operations_change_the_data_and_keep_every_remark():
    text = remarks.dumps({"remark": "the type", "id": "T", "field": [
        {"remark": "the name", "name": "name", "type": "string"}, {"remark": "the status", "name": "status",
                                                                     "type": "choice", "choices": ["a", "b"]}]})
    out = config_ops.apply_ops("type", text, [{"op": "add_field", "name": "size", "type": "string"},
                                              {"op": "add_choice", "name": "status", "value": "c"}])
    doc = remarks.raw(out)
    assert doc["remark"] == "the type" and doc["field"][0]["remark"] == "the name" and doc["field"][1]["remark"] == "the status"
    assert doc["field"][1]["choices"] == ["a", "b", "c"] and doc["field"][2]["name"] == "size"
    assert remarks.dumps(doc) == out                                          # written in the one layout
    gone = remarks.raw(config_ops.apply_ops("type", out, [{"op": "remove_field", "name": "name"}]))
    assert [f["name"] for f in gone["field"]] == ["status", "size"] and "the name" not in remarks.dumps(gone)
    from_toml = config_ops.apply_ops("type", 'id = "T"\n[[field]]\nname = "a"\n', [{"op": "add_field", "name": "b"}])
    assert remarks.is_json(from_toml) and [f["name"] for f in remarks.raw(from_toml)["field"]] == ["a", "b"]


def test_what_a_module_added_is_not_the_operations_to_change(two):
    src = two._active_row("type", "Alpha")["source"]
    with pytest.raises(config_ops.OpError, match="no field 'extra'"):
        config_ops.apply_ops("type", src, [{"op": "remove_field", "name": "extra"}])


def test_a_remark_stays_when_the_workflow_editor_writes_the_diagram_back():
    from nova.web.workflow_editor import editor_text
    model = {"id": "w", "title": "W", "remark": "why", "state": [{"id": "a", "label": "A", "remark": "first", "terminal": True}],
             "edge": []}
    doc = remarks.raw(editor_text(model))
    assert list(doc)[0] == "remark" and doc["state"][0]["remark"] == "first"


def test_a_view_read_by_the_canvas_and_written_back_keeps_its_remarks():
    from nova import views
    src = remarks.dumps({"remark": "the view", "id": "v", "title": "V", "widget": [
        {"remark": "the count", "kind": "count", "title": "N", "type": "Alpha"}]})
    again = remarks.raw(views.to_text(views.doc_of(src)))
    assert again["remark"] == "the view" and again["widget"][0]["remark"] == "the count"


def test_a_bpmn_diagram_carries_the_remarks_and_gives_them_back():
    from nova import bpmn
    wf = remarks.dumps({"remark": "why", "id": "w", "title": "W", "record": "Alpha", "start": {"to": "a", "label": "Go"},
                        "state": [{"id": "a", "label": "A", "remark": "first", "work": [
                            {"id": "do-it", "title": "Do it", "kind": "task",
                             "fields": [{"name": "note", "label": "Note", "type": "text"}]}]},
                                  {"id": "b", "label": "B", "tone": "done", "terminal": True}],
                        "edge": [{"id": "done", "label": "Done", "from": "a", "to": "b"}]})
    out = bpmn.import_bpmn(bpmn.export_bpmn(wf))
    doc = remarks.raw(out.source)
    assert doc["remark"] == "why" and doc["state"][0]["remark"] == "first"
    plain = remarks.dumps(remarks.loads(wf))                                   # a diagram edited elsewhere has none
    kept = bpmn.keeping_remarks(bpmn.Imported(source=plain), wf)
    assert remarks.raw(kept.source)["state"][0]["remark"] == "first"


# ------------------------------------------------------ a change of remarks alone needs no second policy owner
def test_a_policy_owners_edit_that_changes_only_remarks_is_in_force_at_once_and_recorded(two):
    own = schema.own_text(two._active_row("type", "Alpha")["source"])
    doc = remarks.raw(own)
    doc = {"remark": "what it is", **doc}
    out = two.propose("type", M(two, "lee"), remarks.dumps(doc), "explain it")
    assert out["remarked"] and two._active_row("type", "Alpha")["version"] == out["version"]
    (event,) = [e for e in installed(two, "type.remarked") if e["subject"] == "type:Alpha"]
    assert event["actor"] == "lee" and not two.db.type_versions.exists({"status": "proposed"})
    assert two.sealed_active("type", "Alpha") == out["version"] and two.verify()["ok"]
    assert definitions.added_by(two._active_row("type", "Alpha")["source"]) == ["beta"]     # what beta added is kept
    # and again: any number of them
    again = two.propose("type", M(two, "lee"), remarks.dumps({**doc, "remark": "other words"}), "x")
    assert again["remarked"]


def test_a_real_change_or_a_change_by_someone_else_is_a_proposal_as_ever(two):
    own = remarks.raw(schema.own_text(two._active_row("type", "Alpha")["source"]))
    real = {**own, "field": [*own["field"], {"name": "colour", "label": "Colour", "type": "string"}]}
    out = two.propose("type", M(two, "lee"), remarks.dumps(real), "a colour")
    assert "remarked" not in out and two.db.type_versions.find_one({"type_id": "Alpha", "version": out["version"]})["status"] \
        == "proposed"
    two.approve(M(two, "kai"), "type", "Alpha", out["version"])
    now = remarks.raw(schema.own_text(two._active_row("type", "Alpha")["source"]))
    mark = remarks.dumps({"remark": "only words", **now})
    waiting = two.propose("type", M(two, "lee"), remarks.dumps({**now, "field": [*now["field"], {"name": "z"}]}), "more")
    held = two.propose("type", M(two, "lee"), mark, "words")                    # a proposal already waits: not passed over
    assert "remarked" not in held and waiting["version"] < held["version"]
    assert not installed(two, "type.remarked")


def test_the_workflow_and_block_editors_do_the_same(two):
    wf = remarks.dumps({"id": "alpha-flow", "title": "Flow", "summary": "Does it.", "start": {
        "label": "Told", "do": [{"id": "tell", "title": "Tell", "action": "context.set"}]}})
    two.propose_workflow(M(two, "lee"), wf, "new")
    two.approve_workflow(M(two, "kai"), "alpha-flow", 1)
    out = two.propose_workflow(M(two, "lee"), remarks.dumps({"remark": "why", **remarks.raw(wf)}), "explain")
    assert out["remarked"] and installed(two, "workflow.remarked")


# ----------------------------------------------------------------------------------- nova overlay convert
OLD = ('# The module: what it is.\nid = "t"  # the id\n\n# above the field\n[[field]]\nname = "a"  # trailing\n'
       'label = "A"\nhelp = "has a # in it"\n')


def _unit(tmp_path) -> Path:
    d = tmp_path / "mods" / "alpha"
    (d / "types").mkdir(parents=True)
    (d / "workflows").mkdir()
    (d / "module.toml").write_text('[module]\nid = "alpha"\nname = "Alpha"\nversion = "1"\n\n# a group\n[[groups]]\nid = "r"\nname = "R"\ndescription = "A group."\n')
    (d / "types" / "T.toml").write_text(OLD)
    (d / "workflows" / "alpha-w.toml").write_text('id = "alpha-w"\ntitle = "W"\n')
    (d / "pack.py").write_text("ACTIONS = {}\n")
    return d


def test_convert_turns_toml_and_its_comments_into_json_and_remarks_and_checks_the_meaning(tmp_path, capsys):
    d = _unit(tmp_path)
    was = {p.name: remarks.loads(p.read_text()) for p in d.rglob("*.toml")}
    before = definitions.byte_digest(d)
    cli.main(["overlay", "convert", str(tmp_path / "mods"), "--dry-run"])
    capsys.readouterr()
    assert (d / "types" / "T.toml").exists() and not (d / "types" / "T.json").exists()         # nothing written
    cli.main(["overlay", "convert", str(tmp_path / "mods")])
    out = capsys.readouterr().out
    assert "3 definition files read, 3 converted to JSON" in out and "comments became" in out
    assert not list(d.rglob("*.toml")) and (d / "pack.py").read_text() == "ACTIONS = {}\n"
    t = remarks.raw((d / "types" / "T.json").read_text())
    assert t["remark"].splitlines()[0] == "The module: what it is." and t["field"][0]["remark"].startswith("above the field")
    assert remarks.loads((d / "types" / "T.json").read_text()) == was["T.toml"]                   # the data is the data
    assert remarks.loads((d / "module.json").read_text()) == was["module.toml"]
    assert definitions.digest_before_convert(d) == before                                      # the old digest is rebuilt
    again = convert.convert(tmp_path / "mods")
    assert again.files == 0                                                                    # nothing left to convert
    assert packmod.load_module(str(d), run_code=False).type_sources["t"]


def test_convert_leaves_everything_as_it_was_when_one_file_cannot_be_converted(tmp_path):
    d = _unit(tmp_path)
    (d / "types" / "Bad.toml").write_text('id = "x\n')
    rep = convert.convert(tmp_path / "mods")
    assert rep.failed and not rep.converted
    assert (d / "types" / "T.toml").exists() and not (d / "types" / "T.json").exists() and not (d / definitions.SIDECAR).exists()


def test_convert_refuses_a_file_that_is_there_in_both_formats_and_a_flat_directory_is_named(tmp_path):
    d = _unit(tmp_path)
    (d / "types" / "T.json").write_text("{}\n")
    rep = convert.convert(d)
    assert rep.failed and (d / "types" / "T.toml").exists()
    flat = tmp_path / "flat"
    flat.mkdir()
    (flat / "Record.toml").write_text('id = "Record"\n')
    assert convert.convert(flat).files == 0
    assert convert.convert(flat, flat=True).converted == 1 and (flat / "Record.json").exists()


# ----------------------------------------------------------------------------------------- the JSON Schemas
# (a lesson is no definition: ``learn.problems`` says what is wrong with one, tests/test_lessons.py)
@pytest.mark.parametrize("path", [p for p in SHIPPED if "lessons" not in p.parts], ids=lambda p: str(p.relative_to(ROOT)))
def test_every_shipped_definition_passes_its_json_schema(path):
    name = schema_export.schema_for(path)
    assert name, f"no schema for {path}"
    problems = schema_export.validate(schema_export.schemas()[name], remarks.raw(path.read_text()))
    assert not problems, problems


def test_a_typo_in_a_type_is_what_the_schema_says_it_is():
    sch = schema_export.schemas()["type.json"]
    assert schema_export.validate(sch, {"id": "T", "feild": []})
    assert not schema_export.validate(sch, {"$schema": "../x.json", "remark": ["a"], "id": "T",
                                            "field": [{"name": "n", "remark": "r"}]})
    assert schema_export.validate(sch, {"id": "T", "field": [{"name": "n", "colour": "x"}]})


def test_an_own_action_that_nova_reads_passes_its_schema_and_each_slip_is_named():
    from nova import actions
    sch = schema_export.schemas()["action.json"]
    doc = {"$schema": "../schema/action.json", "remark": ["why"], "id": "tidy-note", "title": "Tidy a note", "record": "Task",
           "summary": "Sets a priority.", "params": [{"name": "by", "type": "member", "required": True, "help": "who"}],
           "reads": ["what"], "writes": {"set": ["priority"], "create": ["Task"], "comment": True},
           "output": [{"name": "n", "type": "number"}],
           "code": ["def run(input):", "    return {'set': {}, 'comment': None}"]}
    assert not schema_export.validate(sch, doc)
    assert actions.parse(json.dumps(doc)).id == "tidy-note"                       # what the schema passes, Nova reads
    for over, word in (({"id": "Tidy Note"}, "id"), ({"id": "own.x"}, "id"), ({"title": None}, "title is required"),
                       ({"record": None}, "record is required"), ({"reads": "what"}, "reads"),
                       ({"writes": {"delete": True}}, "delete is not a key"), ({"writes": {"comment": "yes"}}, "writes.comment"),
                       ({"params": [{"name": "x", "type": "nonsense"}]}, "params[0].type"),
                       ({"output": {"name": "n"}}, "output")):
        got = schema_export.validate(sch, {k: v for k, v in {**doc, **over}.items() if v is not None})
        assert any(word in p for p in got), (over, got)


def test_the_types_an_actions_parameter_takes_are_the_ones_nova_reads():
    from nova import fields
    spec = schema_export.schemas()["action.json"]["properties"]["params"]["items"]
    assert spec["properties"]["type"]["enum"] == sorted(fields.TYPES)
    kept = fields.normalize({"name": "x", **dict.fromkeys(schema_export.SPEC_KEYS - {"name"}, 1)})
    assert set(kept) >= schema_export.SPEC_KEYS - {"name"}                         # each listed key is one normalize keeps


def test_the_schemas_in_the_docs_are_the_ones_the_code_makes(tmp_path):
    shipped = ROOT / "docs" / "schema"
    made = schema_export.export(tmp_path)
    assert sorted(p.name for p in made) == sorted(p.name for p in shipped.glob("*.json"))
    for p in made:
        assert (shipped / p.name).read_text() == p.read_text(), f"{p.name} is stale: nova schema export"


def test_the_export_command_writes_them(tmp_path, capsys):
    cli.main(["schema", "export", "--out", str(tmp_path / "s")])
    assert len(list((tmp_path / "s").glob("*.json"))) == 14 and "type.json" in capsys.readouterr().out
    shutil.rmtree(tmp_path / "s")
