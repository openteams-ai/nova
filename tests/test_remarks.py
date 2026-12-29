"""Definitions carry remarks, not comments (``nova/remarks.py``).

A ``#`` comment in the text of a definition (TOML, still read for one more release) is refused: it could change what Nova
does (an upgrade compared the raw text, the configuration agent read it). An explanation is a ``"remark": "..."`` on any
table; it is dropped where the text is parsed, so nothing that runs ever sees it, and a change to remarks alone changes no
meaning: an upgrade puts it in force with no approval, a real change is proposed as ever. The tests that write a fixture in
TOML say so on purpose: that is the older format, and the scanner for its comments is still the one that refuses them."""

import re
import shutil
import tomllib
from pathlib import Path

import pytest

from conftest import M
from nova import config_ops, convert, definitions, remarks, schema
from nova import pack as packmod
from nova.hub import Hub, Invalid
from test_load_order import installed, make_module, make_root, modules_dir  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = [p for d in ("modules", "base", "overlays", "connectors", "nova/base", "tests/packs") for p in sorted((ROOT / d).rglob("*.json"))
           if p.name != definitions.SIDECAR]


# --------------------------------------------------------------------------------------------------- the scanner
STRINGS = {
    "a basic string": 'a = "x # y"',
    "a literal string": "a = 'x # y'",
    "a basic string with an escaped quote": 'a = "x \\" # y"',
    "a basic string that ends in an escaped backslash": 'a = "x \\\\" # y"',   # the comment is the last # (see below)
    "a multi-line basic string": 'a = """\nx # y\n# z\n"""',
    "a multi-line literal string": "a = '''\nx # y\n# z\n'''",
    "a multi-line basic string closed by four quotes": 'a = """x # y""""',
    "a multi-line literal string closed by four quotes": "a = '''x # y''''",
    "a multi-line basic string with escaped quotes": 'a = """x \\""" # y"""',
    "a quoted key": '"a # b" = 1',
    "a quoted table name": '[t."a # b"]',
    "an array of strings": 'a = ["# x", \'# y\']',
}


@pytest.mark.parametrize("what", [k for k in STRINGS if k != "a basic string that ends in an escaped backslash"])
def test_a_hash_inside_a_string_of_any_kind_is_not_a_comment(what):
    text = STRINGS[what] + "\n"
    tomllib.loads(text)                       # the text is TOML, so the scanner's reading can be checked against it
    assert remarks.comments(text) == []
    assert remarks.comment_problems(text) == []


def test_a_hash_after_a_string_that_ends_in_an_escaped_backslash_is_a_comment():
    text = 'a = "x \\\\" # y\n'
    assert [(ln, col, c) for ln, col, c in remarks.comments(text)] == [(1, 12, "# y")]


def test_a_comment_is_found_where_it_stands_with_its_line_and_column():
    text = ('# the file\n'
            'a = 1  # trailing\n'
            's = """\n# not one\n"""  # after the string\n'
            "l = '''\nx\n'''\n"
            '[t]   # on a header\n'
            '   # indented\n'
            'b = [1,\n # inside an array\n 2]\n')
    assert remarks.comments(text) == [(1, 1, "# the file"), (2, 8, "# trailing"), (5, 6, "# after the string"),
                                      (9, 7, "# on a header"), (10, 4, "# indented"), (12, 2, "# inside an array")]


def test_lines_are_counted_through_a_backslash_that_joins_lines_in_a_multi_line_string():
    text = 'a = """one \\\ntwo"""\n# here\n'
    assert remarks.comments(text) == [(3, 1, "# here")]


def test_the_hubs_old_marker_lines_are_comments_like_any_other_in_a_text_that_comes_in():
    marked = 'id = "T"\n\n# >>> added by the dms-site module\n[[field]]\nname = "site"\n# <<< dms-site\n'
    assert len(remarks.comments(marked)) == 2           # what a module adds is marked in the data now (``added_by``)
    assert remarks.comments('{"a": "# not a comment"}') == []      # JSON has no comments


def test_the_refusal_names_the_file_the_line_and_the_remark_to_write():
    text = 'id = "T"\n\n# why it is so\n[[field]]\nname = "a"  # the name\n'
    got = remarks.comment_problems(text, "types/T.toml")
    assert len(got) == 2
    assert got[0].startswith("types/T.toml: line 3: a # comment is not allowed in a definition ('# why it is so')")
    assert '"remark": "..."' in got[0] and "line 5" in got[1]
    many = remarks.comment_problems("\n".join(f"# {n}" for n in range(9)), "x.toml")
    assert len(many) == 4 and "6 more # comments" in many[-1]


def test_a_file_with_a_comment_is_refused_on_reading_naming_it_and_its_line(tmp_path):
    f = tmp_path / "types" / "Thing.toml"
    f.parent.mkdir()
    f.write_text('id = "Thing"\n# why\nlabel = "Thing"\n')
    with pytest.raises(ValueError, match=r"types/Thing\.toml: line 2: a # comment is not allowed"):
        remarks.read(f)
    f.write_text('id = "Thing"\nremark = "why"\nlabel = "Thing"\n')
    assert remarks.loads(remarks.read(f)) == {"id": "Thing", "label": "Thing"}      # read, it is JSON
    g = tmp_path / "types" / "Other.json"
    g.write_text('{"id": "Other", "remark": "# a hash in a string is not a comment"}')
    assert remarks.loads(remarks.read(g)) == {"id": "Other"}


# ----------------------------------------------------------------------------------------------- remarks are data
def test_a_remark_is_dropped_from_every_table_where_the_text_is_read():
    text = ('remark = "the file"\nid = "t"\n[a]\nremark = """\nmore\nthan one line\n"""\nx = 1\n'
            '[[b]]\nremark = "one"\ny = [ { remark = "inline", z = 2 } ]\n[[b]]\nremark = "two"\n[[b.c]]\nremark = "deep"\nw = 3\n')
    assert remarks.loads(text) == {"id": "t", "a": {"x": 1}, "b": [{"y": [{"z": 2}]}, {"c": [{"w": 3}]}]}
    assert tomllib.loads(text)["remark"] == "the file"        # it is in the text, as data, and nowhere after it
    assert remarks.raw(text)["remark"] == "the file" and remarks.loads(remarks.dumps(remarks.raw(text))) == remarks.loads(text)


def test_a_remark_that_is_not_text_is_refused_and_where_it_is_said():
    for bad in ('remark = 3\n', '[a]\nremark = ["x"]\n', '[[b]]\n[[b]]\nremark = true\n', '{"a": {"remark": 3}}',
                '{"remark": [1, 2]}'):
        with pytest.raises(remarks.TextError, match="remark is text"):
            remarks.loads(bad)
    with pytest.raises(remarks.TextError, match=r"b\[0\]\.c\[0\].*remark is text"):
        remarks.loads('[[b]]\n[[b.c]]\nremark = 1\n')


def test_note_comment_and_description_are_not_remarks():
    got = remarks.loads('note = "n"\ncomment = "c"\ndescription = "d"\nremark = "r"\n')
    assert got == {"note": "n", "comment": "c", "description": "d"}


def test_without_remarks_leaves_every_other_line_and_what_a_multi_line_string_holds():
    text = ('id = "t"\nremark = """\nabout\nremark = not one\n"""\nhelp = """\nremark = "inside a string"\n"""\n[a]\n'
            '  remark = \'\'\'\nx\n\'\'\'\nk = 1\n')
    out = remarks.without_remarks(text)
    assert out == ('id = "t"\nhelp = """\nremark = "inside a string"\n"""\n[a]\nk = 1\n')
    assert remarks.loads(out) == remarks.loads(text)
    assert remarks.without_remarks('id = "t"\n') == 'id = "t"\n'
    as_json = remarks.dumps({"remark": "r", "id": "t", "a": [{"remark": ["x", "y"], "k": 1}]})
    assert remarks.without_remarks(as_json) == remarks.dumps({"id": "t", "a": [{"k": 1}]})


def test_a_remark_before_the_first_table_is_taken_off_a_fragment_that_is_put_after_other_text():
    assert remarks.without_head_remark('remark = "x"\n[[field]]\nremark = "y"\nname = "a"\n') == \
        '[[field]]\nremark = "y"\nname = "a"\n'


def test_the_same_meaning_is_the_same_data_without_remarks_or_layout():
    a = 'id = "t"\n\n[[field]]\nname = "a"\nlabel = "A"\n'
    b = 'remark = "now explained"\nid   = "t"\n[[field]]\nlabel = "A"\nremark = "the first"\nname = "a"\n'
    assert remarks.same_meaning(a, b) and remarks.meaning_sha256(a) == remarks.meaning_sha256(b)
    assert not remarks.same_meaning(a, a.replace('"A"', '"B"'))
    assert not remarks.same_meaning(a, a + '[[field]]\nname = "b"\n')
    assert not remarks.same_meaning(a, "not toml [")


def with_remarks(node):
    """The data with a remark on every table (and every table inside a list)."""
    if isinstance(node, dict):
        return {"remark": "about this table", **{k: with_remarks(v) for k, v in node.items()}}
    if isinstance(node, list):
        return [with_remarks(x) for x in node]
    return node


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_shipped_definition_reads_the_same_with_a_remark_on_each_of_its_tables(path):
    text = path.read_text()
    data = remarks.raw(text)
    more = remarks.dumps(with_remarks(data))
    assert remarks.loads(more) == remarks.loads(text) and more.count('"remark":') >= 1   # (the key: a view has a field of that name)
    plain = remarks.without_remarks(more)
    assert '"remark":' not in plain and remarks.loads(plain) == remarks.loads(text)       # what an agent is shown
    assert remarks.same_meaning(text, more)


def test_modules_load_the_same_with_a_remark_on_every_table_of_every_file(tmp_path, monkeypatch):
    copy = tmp_path / "modules"
    shutil.copytree(ROOT / "modules", copy, ignore=shutil.ignore_patterns("__pycache__"))
    for p in copy.rglob("*.json"):
        if definitions.is_definition(Path(*p.relative_to(copy).parts[1:])):
            p.write_text(remarks.dumps(with_remarks(remarks.raw(p.read_text()))))
    ids = sorted(d.name for d in (ROOT / "modules").iterdir() if (d / "module.json").exists())
    plain = {m: packmod.load_module(m, run_code=False) for m in ids}
    monkeypatch.setattr(packmod, "MODULES_DIR", copy)
    for m in ids:
        got, want = packmod.load_module(m, run_code=False), plain[m]
        assert got.organization == want.organization and got.roles == want.roles and got.access == want.access
        assert got.data_classes == want.data_classes and got.members == want.members
        for kind in ("type_sources", "workflow_sources", "view_sources", "block_sources"):
            a, b = getattr(got, kind), getattr(want, kind)
            assert a.keys() == b.keys() and all(remarks.loads(a[k]) == remarks.loads(b[k]) for k in a), (m, kind)
        assert {k: (s.instructions, s.output) for k, s in got.skills.items()} == \
            {k: (s.instructions, s.output) for k, s in want.skills.items()}
        for key, frag in got.extensions.items():
            assert remarks.loads(frag) == remarks.loads(want.extensions[key])
        assert got.digest == want.digest                      # a unit with remarks everywhere is the unit that was reviewed


# ----------------------------------------------------------------------- loading refuses comments, accepts remarks
def test_a_module_file_with_a_comment_is_refused_and_one_with_a_remark_loads(tmp_path, modules_dir):  # noqa: F811
    d = make_module(modules_dir, "alpha")
    t = d / "types" / "Alpha.toml"
    t.write_text("# a note\n" + t.read_text())
    with pytest.raises(ValueError, match=r"types/Alpha\.toml: line 1: a # comment is not allowed in a definition"):
        packmod.load_module("alpha", run_code=False)
    t.write_text(t.read_text().replace("# a note\n", 'remark = "a note"\n'))
    assert remarks.raw(packmod.load_module("alpha", run_code=False).type_sources["Alpha"])["remark"] == "a note"
    m = d / "module.toml"
    m.write_text(m.read_text().replace("[[groups]]", "[[groups]]  # who\n"))
    with pytest.raises(ValueError, match=r"alpha/module\.toml: line \d+: a # comment"):
        packmod.load_module("alpha", run_code=False)


def test_an_overlay_file_with_a_comment_is_refused(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    root = make_root(tmp_path, ["alpha"], requires=["alpha"])
    (root / "pack.toml").write_text((root / "pack.toml").read_text() + "\n# the people\n")
    with pytest.raises(ValueError, match=r"root/pack\.toml: line \d+: a # comment"):
        packmod.load(str(root), run_code=False)


# ------------------------------------------------------------------------------- proposing refuses comments too


@pytest.fixture
def hub(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    root = make_root(tmp_path, ["alpha"], requires=["alpha"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    return h


def _own(hub, did="Alpha"):
    return schema.own_text(hub._active_row("type", did)["source"])


def _toml_type(hub):
    """The type's text as TOML (the older format, the one a comment can be written in)."""
    return (packmod.MODULES_DIR / "alpha" / "types" / "Alpha.toml").read_text()


def test_a_proposal_with_a_comment_is_refused_with_the_line_and_the_remark_to_write(hub):
    for kind, source in (("type", _toml_type(hub) + '\n[[field]]  # new\nname = "x"\n'),):
        with pytest.raises(Invalid) as exc:
            hub.propose(kind, M(hub, "lee"), source, "why")
        assert any("a # comment is not allowed" in p and '"remark": "..."' in p for p in exc.value.problems), exc.value.problems
    flow = 'id = "alpha-f"\n# why\ntitle = "F"\n'
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "lee"), flow, "why")
    assert any("line 2: a # comment is not allowed" in p for p in exc.value.problems)
    with pytest.raises(Invalid) as exc:
        hub.propose_block(M(hub, "lee"), 'id = "b"\n# why\n', "why")
    assert any("line 2: a # comment is not allowed" in p for p in exc.value.problems)
    ok = remarks.dumps({**remarks.raw(_own(hub)), "remark": "a # in a string is no comment"})
    hub.check_definition("type", ok)


def test_the_checks_of_the_editors_say_so_too(hub):
    from nova.workflows import DefinitionError
    with pytest.raises(DefinitionError) as exc:
        hub.check_definition("type", _toml_type(hub) + "# no\n")
    assert "a # comment is not allowed" in exc.value.problems[0]
    with pytest.raises(DefinitionError):
        hub.check_workflow('id = "w"\n# no\n')
    hub.check_definition("type", _toml_type(hub) + "# no\n", legacy=True)        # text already in force is read as it is


# ------------------------------------------------------------------- compare meaning, not text: module upgrades
def _bump(d, version="2"):
    (d / "module.toml").write_text(re.sub(r'version = "1"', f'version = "{version}"', (d / "module.toml").read_text()))


def test_an_upgrade_that_changes_only_remarks_is_put_in_force_with_no_proposal_and_recorded(hub, modules_dir):  # noqa: F811
    d = modules_dir / "alpha"
    t = d / "types" / "Alpha.toml"
    t.write_text('remark = "Why alpha exists."\n' + t.read_text().replace(
        'label = "Serial"\n', 'label = "Serial"\nremark = "the serial number"\n'))
    _bump(d)
    plan = hub.module_plan("alpha")
    assert plan["remarked"] == ["type Alpha"] and plan["changed"] == [] and plan["kept"] == [] and plan["same"] == []
    fields = repr(hub.record_type("Alpha").fields)
    hub.approve_module_code(M(hub, "kai"), "alpha")
    out = hub.upgrade_module(M(hub, "lee"), "alpha")
    assert out["proposed"] == []                                              # no one is asked to approve it
    row = hub._active_row("type", "Alpha")
    assert row["version"] == 2 and "Why alpha exists." in row["source"] and row["status"] == "active"
    (event,) = [e for e in installed(hub, "type.remarked") if e["subject"] == "type:Alpha"]
    assert event["data"]["version"] == 2 and "emarks" in event["data"]["note"]
    assert hub.sealed_active("type", "Alpha") == 2                           # the track put it in force
    hub._require_sealed("type", row)
    assert not hub.db.type_versions.exists({"status": "proposed"})
    assert repr(hub.record_type("Alpha").fields) == fields                    # what runs is the same
    assert all("remark" not in f for f in hub.record_type("Alpha").fields)
    assert hub.verify()["ok"]
    assert hub.module_plan("alpha")["remarked"] == [] and hub.module_plan("alpha")["same"] == ["type Alpha"]


def test_a_difference_in_layout_alone_is_no_change_either(hub, modules_dir):  # noqa: F811
    d = modules_dir / "alpha"
    t = d / "types" / "Alpha.toml"
    t.write_text(re.sub(r"\n\n(\[\[field\]\])", r"\n\n\n\1", t.read_text()).replace('label = "Serial"\ntype = "string"',
                                                                                  'type = "string"\nlabel = "Serial"'))
    _bump(d)
    assert hub.module_plan("alpha")["remarked"] == ["type Alpha"]
    hub.approve_module_code(M(hub, "kai"), "alpha")
    assert hub.upgrade_module(M(hub, "lee"), "alpha")["proposed"] == []


def test_an_upgrade_that_changes_what_a_type_says_puts_it_in_force(hub, modules_dir):  # noqa: F811
    d = modules_dir / "alpha"
    t = d / "types" / "Alpha.toml"
    t.write_text('remark = "and a new field"\n' + t.read_text() + '\n[[field]]\nname = "size"\ntype = "string"\n')
    _bump(d)
    plan = hub.module_plan("alpha")
    assert plan["changed"] == ["type Alpha"] and plan["remarked"] == []
    hub.approve_module_code(M(hub, "kai"), "alpha")
    out = hub.upgrade_module(M(hub, "lee"), "alpha")
    assert out["changed"] == ["type Alpha"] and out["proposed"] == []          # its approval is the review of the version
    assert hub._active_row("type", "Alpha")["version"] == hub.sealed_active("type", "Alpha") == 2 and hub.record_type("Alpha").field("size")
    [ev] = hub.db.events.find({"action": "type.upgraded", "subject": "type:Alpha"})
    assert ev["cause"] == hub.db.events.find_one({"action": "module.upgraded"})["seq"] and not installed(hub, "type.remarked")


def test_what_the_organization_changed_is_still_held_for_review_when_the_module_only_remarked(hub, modules_dir):  # noqa: F811
    own = remarks.raw(_own(hub))
    own["field"].append({"name": "colour", "label": "Colour", "type": "string"})
    hub.propose("type", M(hub, "lee"), remarks.dumps(own), "a colour")
    hub.approve(M(hub, "kai"), "type", "Alpha", 2)
    d = modules_dir / "alpha"
    t = d / "types" / "Alpha.toml"
    t.write_text('remark = "only a remark"\n' + t.read_text())
    _bump(d)
    plan = hub.module_plan("alpha")
    # the organization's version differs from the module's in a field, so this is a real difference, not a remark
    assert plan["changed"] == [] and plan["kept"] == ["type Alpha"] and plan["remarked"] == []


def test_an_edit_in_the_editor_that_changes_only_remarks_is_in_force_at_once_when_a_policy_owner_makes_it(hub):
    own = remarks.raw(_own(hub))
    out = hub.propose("type", M(hub, "lee"), remarks.dumps({"remark": "what it is", **own}), "explain it")
    assert out["remarked"] and out["version"] == 2 and hub._active_row("type", "Alpha")["version"] == 2
    assert not hub.db.type_versions.exists({"status": "proposed"})
    assert [e["actor"] for e in installed(hub, "type.remarked")] == ["lee"]
    row = hub._active_row("type", "Alpha")
    assert remarks.raw(row["source"])["remark"] == "what it is" and hub.sealed_active("type", "Alpha") == 2
    assert all("remark" not in f for f in hub.record_type("Alpha").fields)
    # a real change is a proposal, as ever, and while one waits a remark does not pass it by
    more = {**own, "field": [*own["field"], {"name": "size", "type": "string"}]}
    waiting = hub.propose("type", M(hub, "lee"), remarks.dumps(more), "a field")
    assert "remarked" not in waiting and hub._active_row("type", "Alpha")["version"] == 2
    again = hub.propose("type", M(hub, "lee"), remarks.dumps({"remark": "more words", **own}), "explain again")
    assert "remarked" not in again and hub._active_row("type", "Alpha")["version"] == 2


def test_an_override_is_not_newer_when_the_module_only_changed_its_remarks():
    held = {"base_sha256": "x"}
    text = 'id = "t"\n[a]\nk = 1\n'
    against = Hub._text_against(text)
    assert not Hub._moved_on(text, against)
    assert not Hub._moved_on('remark = "now said"\n' + text, against)
    assert Hub._moved_on(text + "[b]\n", against)
    assert Hub._moved_on(text, held)           # an older record holds the text's own hash only, compared as it was
    assert not Hub._moved_on(text, {"base_sha256": Hub._text_sha(text)})


# ------------------------------------------------------------------ the text shown without remarks
REMARKED = ('remark = "Top: do not tell the agent."\nid = "T"\n\n[[field]]\nremark = """\nabout a\nmore about a\n"""\n'
            'name = "a"\nlabel = "A"\ntype = "string"\n\n[[field]]\nname = "b"\nlabel = "B"\nremark = "about b"\ntype = "choice"\nchoices = ["p"]\n')


def test_the_text_shown_without_remarks_has_none_and_still_reads_the_same():
    seen = remarks.without_remarks(REMARKED)
    assert "remark" not in seen and "about" not in seen and "Top" not in seen
    assert remarks.loads(seen) == remarks.loads(REMARKED)


# ------------------------------------------------------------------------------- config_ops keeps remarks in place
def test_ops_keep_every_remark_in_place_when_they_change_other_keys():
    text = remarks.dumps({**remarks.raw(REMARKED), "lifecycle": {"transition": [
        {"remark": "the first move", "from": ["a"], "to": "b"}]}})
    out = config_ops.apply_ops("type", text, [{"op": "set_field", "name": "a", "label": "Aye", "required": True},
                                              {"op": "add_choice", "name": "b", "value": "x"},
                                              {"op": "add_field", "name": "c", "label": "C"}])
    doc = remarks.raw(out)
    assert remarks.loads(out)["field"][0]["label"] == "Aye"
    assert doc["remark"] == "Top: do not tell the agent." and doc["field"][0]["remark"] == "about a\nmore about a\n"
    assert doc["field"][1]["remark"] == "about b" and doc["lifecycle"]["transition"][0]["remark"] == "the first move"
    assert doc["field"][0]["required"] is True and doc["field"][1]["choices"] == ["p", "x"] and doc["field"][2]["name"] == "c"
    assert out == remarks.dumps(doc)                                       # in the one layout


def test_removing_a_field_takes_its_remark_with_it_and_no_other():
    out = config_ops.apply_ops("type", remarks.shown(REMARKED), [{"op": "remove_field", "name": "a"}])
    assert "about a" not in out and '"remark": "about b"' in out and '"remark": "Top: do not tell the agent."' in out
    assert [f["name"] for f in remarks.loads(out)["field"]] == ["b"]


def test_a_remark_that_looks_like_a_table_is_only_text_to_the_ops():
    text = remarks.dumps({"id": "T", "field": [{"remark": '[[field]]\nname = "ghost"', "name": "a", "label": "A",
                                                 "type": "string"}]})
    out = config_ops.apply_ops("type", text, [{"op": "set_field", "name": "a", "label": "B"}])
    assert remarks.raw(out)["field"][0]["remark"].endswith('"ghost"') and remarks.raw(out)["field"][0]["label"] == "B"
    with pytest.raises(config_ops.OpError):
        config_ops.apply_ops("type", text, [{"op": "set_field", "name": "ghost", "label": "B"}])


def test_the_text_shown_without_remarks_keeps_the_layout_of_the_rest():
    text = remarks.dumps({"id": "T", "field": [{"name": "a", "remark": "keep me", "label": "A", "type": "string"},
                                               {"name": "b", "label": "B"}]})
    seen = remarks.without_remarks(text)
    assert '"name": "a",\n      "label": "A"' in seen and "keep me" not in seen


# --------------------------------------------------------------------- the converter that moved the comments
def test_the_converter_turns_each_kind_of_comment_into_a_remark_and_changes_no_data():
    old = ('# The file: what it is.\n# More of it.\n\nid = "t"  # the id\n\n'
           '# above the field\n[[field]]\nname = "a"  # trailing on a\n# inside the field\nlabel = "A"\n\n'
           '# -----------\n[[field]]  # on the header\nname = "b"\nhelp = "has a # in it"\n\n\n# a key: commented out\n'
           '# size = 3\n[x]\ny = [1,  # in an array\n  2]\n')
    new, stats = convert.comments_to_remarks(old, "t.toml")
    convert.check_remarked(old, new, "t.toml")
    assert not remarks.comments(new)
    assert new.startswith('remark = ')
    got = tomllib.loads(new)
    assert got["remark"] == "The file: what it is.\nMore of it.\nid: the id"
    assert got["field"][0]["remark"] == "above the field\nname: trailing on a\ninside the field"
    assert got["field"][1]["remark"] == "on the header"
    assert got["x"]["remark"] == "a key: commented out\nsize = 3\ny: in an array"
    assert 'help = "has a # in it"' in new and stats["dropped"] == 1 and len(stats["code"]) == 1
    again, _ = convert.comments_to_remarks(new, "t.toml")
    assert again == new                                  # nothing is left to convert


# ------------------------------------------------------ the organization's own definitions, and text kept in step
def test_an_organization_pack_upgrade_that_changes_only_remarks_puts_them_in_force_as_it_does_a_real_change(tmp_path, modules_dir):  # noqa: F811
    make_module(modules_dir, "alpha")
    root = make_root(tmp_path, ["alpha"], requires=["alpha"])
    (root / "types").mkdir()
    own = (modules_dir / "alpha" / "types" / "Alpha.toml").read_text().replace('"Alpha"', '"Gamma"').replace('"Alphas"', '"Gammas"')
    (root / "types" / "Gamma.toml").write_text(own)
    h = Hub(None, pack=str(root))
    h.install(str(root))
    assert h._active_row("type", "Gamma")["version"] == 1
    (root / "types" / "Gamma.toml").write_text('remark = "the organization\'s own"\n' + own)
    h.review_pack(M(h, "lee"))
    out = h.upgrade_pack(M(h, "kai"))
    assert out["remarked"] == ["type Gamma"] and out["proposed"] == []
    assert h._active_row("type", "Gamma")["version"] == 2 and installed(h, "type.remarked")
    (root / "types" / "Gamma.toml").write_text('remark = "and one more field"\n' + own + '\n[[field]]\nname = "x"\ntype = "string"\n')
    h.review_pack(M(h, "lee"))
    out = h.upgrade_pack(M(h, "kai"))
    assert out["remarked"] == [] and out["changed"] == ["type Gamma"] and out["proposed"] == []
    assert h._active_row("type", "Gamma")["version"] == 3 and h.record_type("Gamma").field("x")


def test_the_words_set_for_a_type_keep_its_remarks_and_what_a_remark_says_is_never_taken_for_a_key():
    src = remarks.dumps({"remark": 'About the type:\n  [[lifecycle.transition.check]]\nkey = "in the remark"\nid = "no"',
                         "id": "T", "key": "OLD", "field": [{"name": "a"}]})
    out = packmod.type_with_words(src, {"key": "NEW", "plural": "Ts"}, "t")
    got = remarks.raw(out)
    assert got["key"] == "NEW" and got["plural"] == "Ts" and got["id"] == "T" and "in the remark" in got["remark"]
    assert list(got)[:4] == ["remark", "id", "plural", "key"] or list(got)[:3] == ["remark", "id", "key"]
    assert got["field"] == [{"name": "a"}] and out == remarks.dumps(got)
