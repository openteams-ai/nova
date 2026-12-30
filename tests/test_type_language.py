"""The record-type language: what ``schema.parse`` accepts, and the problems it names for what it does not."""

import glob
from pathlib import Path

import pytest

from conftest import M
from nova import remarks, schema
from nova.hub import Invalid
from nova.workflows import DefinitionError

ROOT = Path(__file__).parent.parent
HEAD = 'id = "Part"\nscheme = "workshop-service"\n'
STATUS = ('[[field]]\nname = "status"\ntype = "choice"\nchoices = ["draft", "final"]\n'
          '[lifecycle]\nfield = "status"\ninitial = "draft"\n'
          '[[lifecycle.transition]]\nfrom = ["draft"]\nto = "final"\n')


def problems(src: str) -> list[str]:
    with pytest.raises(DefinitionError) as e:
        schema.parse(src)
    return e.value.problems


def ok(src: str) -> schema.RecordType:
    return schema.parse(src)


def test_every_shipped_type_still_parses():
    """The allow-lists are what parse reads: every type a pack, module or test pack ships is within them."""
    paths = [p for pat in ("overlays/*/types", "modules/*/types", "modules/*/extends/types",
                           "tests/packs/*/types") for p in glob.glob(str(ROOT / pat / "*.json"))]
    assert paths
    unknown = []
    for p in paths:
        try:
            schema.parse(Path(p).read_text())
        except DefinitionError as exc:
            unknown += [f"{Path(p).name}: {x}" for x in exc.problems if "unknown key" in x]
    assert unknown == []


def test_a_type_says_how_its_own_flag_codes_read():
    """A flag reads by the words any trade uses (critical, urgent, overdue; normal, routine), and a type whose flag
    is a code says which codes are which: the core knows no meter's."""
    plain = ok(HEAD + 'flag = "level"\n[[field]]\nname = "level"\n')
    assert [schema.flag_tone(plain, v) for v in ("Critical", "overdue", "routine", "HH", "odd")] == \
        ["critical", "critical", "normal", "abnormal", "abnormal"]
    coded = ok(HEAD + 'flag = "level"\nflag_tones = { critical = ["HH", "LL"], normal = ["N"] }\n'
               '[[field]]\nname = "level"\n')
    assert [schema.flag_tone(coded, v) for v in ("hh", "LL", "N", "H", "urgent")] == \
        ["critical", "critical", "normal", "abnormal", "critical"]
    for src, want in ((HEAD + 'flag_tones = { critical = ["X"] }\n', "on a type that has a flag"),
                      (HEAD + 'flag = "level"\nflag_tones = { loud = ["X"] }\n[[field]]\nname = "level"\n',
                       "'loud' is not one of critical, normal, abnormal")):
        with pytest.raises(DefinitionError) as exc:
            schema.parse(src)
        assert any(want in p for p in exc.value.problems), exc.value.problems


@pytest.mark.parametrize("src, want", [
    (HEAD + 'sumary = "x"\n', 'top level: unknown key "sumary" (did you mean "summary"?)'),
    (HEAD + 'lable = "x"\n', 'top level: unknown key "lable" (did you mean "label"?)'),
    (HEAD + '[[field]]\nname = "sku"\nrequried = true\n', 'field sku: unknown key "requried" (did you mean "required"?)'),
    (HEAD + '[[field]]\nname = "sku"\ntipe = "number"\n', 'field sku: unknown key "tipe" (did you mean "type"?)'),
    (HEAD + STATUS + 'bye = "workflow"\n', "lifecycle.transition to 'final': unknown key \"bye\" (did you mean \"by\"?)"),
    (HEAD + STATUS + '[[signature]]\nmeaning = "Approved"\nrole = ["x"]\n',
     "signature 'Approved': unknown key \"role\" (did you mean \"roles\"?)"),
    (HEAD + STATUS.replace('initial = "draft"\n', 'initial = "draft"\nlockd = ["final"]\n'),
     'lifecycle: unknown key "lockd" (did you mean "locked"?)'),
    (HEAD + STATUS + '[[screen]]\nid = "edit"\nfeilds = ["status"]\n',
     'screen edit: unknown key "feilds" (did you mean "fields"?)'),
    (HEAD + STATUS + '[[screen]]\nid = "edit"\n[[screen.tab]]\nlabel = "Main"\nfield = ["status"]\n',
     "screen edit tab 'Main': unknown key \"field\" (did you mean \"fields\"?)"),
    (HEAD + '[[field]]\nname = "up"\ntype = "reference"\ntarget = ["Part"]\nparent = "up"\n', None),
])
def test_unknown_keys_are_named_with_the_nearest_known_one(src, want):
    if want is None:  # ``parent`` inside the [[field]] table is a misplaced top-level key
        assert any('field up: unknown key "parent"' in p for p in problems(src))
    else:
        assert want in problems(src)


def test_navigator_unknown_keys_are_named():
    src = (HEAD + 'parent = "up"\n[[field]]\nname = "up"\ntype = "reference"\ntarget = ["Part"]\n'
           '[navigator]\ntop = "Spaces"\n')
    assert 'navigator: unknown key "top" (did you mean "tops"?)' in problems(src)


def test_a_lifecycle_says_where_a_new_record_starts():
    assert "lifecycle.initial: say which state a new record starts in" in problems(
        HEAD + STATUS.replace('initial = "draft"\n', ""))
    assert ok(HEAD + STATUS).lifecycle["initial"] == "draft"


def test_title_placeholders_date_and_flag_name_its_fields():
    base = HEAD + '[[field]]\nname = "sku"\n[[field]]\nname = "period"\ntype = "object"\n'
    assert "title: {skus} is not one of its fields (did you mean {sku}?)" in problems('title = "{skus}"\n' + base)
    assert any(p.startswith("date: 'when'") for p in problems('date = "when"\n' + base))
    assert any(p.startswith("flag: 'colour'") for p in problems('flag = "colour"\n' + base))
    rt = ok('title = "{sku}[ ({period})]"\ndate = "period.start"\nflag = "sku"\n' + base)
    assert rt.date == "period.start"
    # a base field counts: Subject's name is the record's name, whatever field holds it
    sub = ('id = "Client"\nscheme = "workshop-service"\nextends = "Subject"\ntitle = "{name} {identifier}"\n'
           '[base]\nname = "full"\n[[field]]\nname = "full"\n')
    assert ok(sub).title


def test_version_names_a_number_or_text_field_of_one_value():
    """``version`` names the field its readers number its versions by (a document's revision): a number or text of
    one value, never a list, a choice or a field it does not have."""
    base = HEAD + '[[field]]\nname = "rev"\ntype = "number"\n[[field]]\nname = "tags"\ntype = "list"\n'
    assert ok('version = "rev"\n' + base).version == "rev"
    assert ok(base).version is None
    assert any(p.startswith("version: 'revision' is not the path of any of its fields")
               for p in problems('version = "revision"\n' + base))
    assert any(p.startswith("version: 'tags' is not a number or text field of one value")
               for p in problems('version = "tags"\n' + base))
    assert any(p.startswith("version: 'status' is not a number or text field")
               for p in problems('version = "status"\n' + HEAD + STATUS))


@pytest.mark.parametrize("line, want", [
    ('required = "yes"', "required is true or false"),
    ('advanced = 1', "advanced is true or false"),
    ('show = "no"', "show is true or false"),
    ('match = "x"', "match is true or false"),
    ('max_length = "long"', "max_length is a whole number"),
    ('type = "number"\nmin = "0"', "min is a number"),
    ('max = 3', "max is for a number or decimal field"),
    ('type = "choice"\nchoices = "a, b"', "choices is a list of words"),
    ('type = "choice"\nchoices = ["a", "a"]', "choices lists 'a' twice"),
    ('target = ["Part"]', "target is for a reference field"),
])
def test_field_options_are_type_checked(line, want):
    assert any(want in p for p in problems(HEAD + f'[[field]]\nname = "sku"\n{line}\n'))


@pytest.mark.parametrize("src", [
    HEAD + 'order = "ten"\n',
    HEAD + '[[field]]\nname = "status"\ntype = "choice"\nchoices = ["a"]\n[lifecycle]\nfield = "oops"\ninitial = "a"\n',
    HEAD + '[lifecycle]\nfield = 3\n',
    HEAD + 'lifecycle = "status"\n',
    HEAD + 'field = ["oops"]\n',
    HEAD + 'field = "oops"\n',
    HEAD + STATUS + '[[signature]]\nmeaning = "x"\nstates = 3\n',
    HEAD + 'extends = "Subject"\nbase = ["name"]\n',
    HEAD + STATUS + 'from = 3\n',
    HEAD + 'navigator = 3\n',
    HEAD + 'screen = [1]\n',
    HEAD + 'title = 3\n',
])
def test_bad_shapes_are_problems_not_crashes(src):
    assert problems(src)


def test_propose_reports_shape_errors_as_problems(hub):
    with pytest.raises(Invalid) as e:
        hub.propose("type", M(hub, "rana"), HEAD + 'order = "ten"\nfield = "oops"\n')
    assert any("order" in p for p in e.value.problems)


def test_a_workflow_only_field_is_not_required_nor_the_lifecycle_field():
    ps = problems(HEAD + '[[field]]\nname = "on_hand"\ntype = "number"\nby = "workflow"\nrequired = true\n')
    assert any("cannot be required" in p and "every new record would fail" in p for p in ps)
    ps = problems(HEAD + STATUS.replace('choices = ["draft", "final"]\n', 'choices = ["draft", "final"]\nby = "workflow"\n'))
    assert any(p.startswith('lifecycle.field: status says "by": "workflow"') for p in ps)
    assert ok(HEAD + '[[field]]\nname = "on_hand"\ntype = "number"\nby = "workflow"\n')


def test_default_labels_split_camel_case():
    rt = ok(HEAD + '[[field]]\nname = "serviceProvider"\n[[field]]\nname = "lotNumber"\n'
                   '[[field]]\nname = "customer_card"\n[[field]]\nname = "status"\n')
    assert [f["label"] for f in rt.fields] == ["Service provider", "Lot number", "Customer card", "Status"]


def test_number_fields_have_a_min_and_max():
    rt = ok(HEAD + '[[field]]\nname = "quantity"\ntype = "number"\nmin = 0\nmax = 10.5\n')
    assert schema.validate(rt, {"quantity": -4}) == ["Part: Quantity is below 0"]
    assert schema.validate(rt, {"quantity": 11}) == ["Part: Quantity is above 10.5"]
    assert schema.validate(rt, {"quantity": 0}) == []
    assert any("min 5 is above max 1" in p for p in problems(
        HEAD + '[[field]]\nname = "q"\ntype = "number"\nmin = 5\nmax = 1\n'))


def test_two_fields_of_one_type_do_not_share_a_label():
    ps = problems(HEAD + '[[field]]\nname = "status"\n[[field]]\nname = "state"\nlabel = "status"\n')
    assert "field state: status has the same label 'status'; give one a label of its own" in ps


OWNED = ('id = "Hazard"\nlabel = "Hazard"\nplural = "Hazards"\nscheme = "workshop-service"\n'
         '[[field]]\nname = "customer"\ntype = "reference"\ntarget = ["Customer"]\nrequired = true\n'
         '[[field]]\nname = "substance"\ntype = "string"\n')


def test_part_of_names_the_one_record_that_owns_it():
    rt = ok('part_of = "customer"\n' + OWNED)
    assert rt.part_of == {"field": "customer", "path": "customer", "target": ["Customer"]}
    assert ok(OWNED).part_of is None   # without it, a reference is a link: both records stand on their own


@pytest.mark.parametrize("src, want", [
    ('part_of = "substance"\n' + OWNED, "refers to one record"),
    ('part_of = "nope"\n' + OWNED, "refers to one record"),
    ('part_of = "customer"\n' + OWNED.replace("required = true\n", ""), "must be required"),
    ('part_of = "customer"\n' + OWNED.replace('target = ["Customer"]', 'target = ["Hazard"]'), "its own kind"),
])
def test_part_of_must_be_a_required_reference_to_another_type(src, want):
    assert any(want in p for p in problems(src))



def test_a_type_s_key_is_its_own_or_one_taken_from_its_label():
    """The key starts its records' keys (T1-12), as a Jira project's starts its issues'. One taken from a label always
    starts with a letter."""
    assert ok(HEAD + 'key = "T1"\n').key == "T1"
    assert ok(HEAD + 'label = "Engagement"\n').key == "ENG"
    assert ok(HEAD + 'label = "Change order"\n').key == "CO"
    assert ok(HEAD + 'label = "T1 return"\n').key == "T1R"
    assert ok(HEAD + 'label = "Slip or document"\n').key == "SD"
    assert schema.default_key("Résumé") == "RES" and schema.default_key("2024 file") == "F"
    for bad in ('"t1"', '"1T"', '"TOOLONGKEY"', '"T-1"', "1"):
        assert any(p.startswith("key: one to eight capital letters") for p in problems(HEAD + f"key = {bad}\n"))


def test_every_shipped_type_has_a_key_no_other_shipped_type_has():
    """Shipped types set their keys, unlike in any pack and module they may be installed beside: a module installs
    into any organization. (Two overlays are never in one hub, so an overlay's type may share a key with another's.) A type
    under one of its own overlay's types shares its parent's key, as a family does (an Individual is a CLI, as a Business
    is)."""
    def parent_of(p, doc):
        part = Path(p).parent.parent
        if (part / "types" / f"{doc.get('extends')}.json").exists():
            return part / "types" / f"{doc.get('extends')}.json"
        for d in sorted((ROOT / "modules").glob(f"*/types/{doc.get('extends')}.json")):  # a module's kind under another's type
            return d
        return Path(p).parent / f"{doc.get('extends')}.json"
    owners, scoped = {}, []
    for p in sorted(glob.glob(str(ROOT / "overlays/*/types/*.json")) + glob.glob(str(ROOT / "modules/*/types/*.json"))):
        doc = remarks.loads(Path(p).read_text())
        parent = parent_of(p, doc)
        if "key" not in doc and parent.exists():
            assert remarks.loads(parent.read_text()).get("key") or "extends" in remarks.loads(parent.read_text()), p
            continue
        assert "key" in doc, f"{p}: no key of its own"
        if isinstance(doc["key"], dict):  # a scoped key (key = { from = "project.code" }): keyed by a scope record's code
            scoped.append((p, doc))
            continue
        same = sorted((ROOT / "modules").glob(f"*/types/{Path(p).name}")) if "/overlays/" in p else []
        if same and remarks.loads(same[0].read_text()).get("key") == doc["key"]:  # an overlay's own copy of a module's type
            continue  # (nova overlay status says it is overridden): the same type, so the same key, not another's
        owners.setdefault(doc["key"], set()).add(Path(p).parts[-3])
    modules = {d.name for d in (ROOT / "modules").iterdir()}
    clash = {k: o for k, o in owners.items() if len(o) > 1 and o & modules}
    assert clash == {}
    # A scoped key joins no string uniqueness (its records are keyed by the scope's code). The core checks the rest at
    # load time (schema._check_key_from, CatalogMixin._key_from_problems); this only asserts, lightly, that ``from``
    # names a reference field of the type whose target type has a key_code field of the code's name.
    for p, doc in scoped:
        ref, _, code = str(doc["key"].get("from", "")).partition(".")
        if ref == "owner":  # the code of the nearest owner with one: the core checks the owners it names (nova/owners.py)
            assert doc.get("owner"), f"{p}: key.from owner, but the type names no owner"
            continue
        fields = {f["name"]: f for f in doc.get("field", [])}
        assert ref in fields and fields[ref].get("type") == "reference", f"{p}: key.from {ref!r} is no reference field"
        for target in fields[ref].get("target", []):
            ttoml = glob.glob(str(ROOT / f"overlays/*/types/{target}.json")) + glob.glob(str(ROOT / f"modules/*/types/{target}.json"))
            assert ttoml, f"{p}: key.from target {target} is no shipped type"
            tfields = remarks.loads(Path(ttoml[0]).read_text()).get("field", [])
            assert any(f["name"] == code and f.get("key_code") for f in tfields), \
                f"{p}: {target} has no key_code field {code!r}"


def test_two_types_with_one_key_are_refused(hub):
    with pytest.raises(Invalid) as e:
        hub.propose("type", M(hub, "rana"), 'id = "Pet"\nkey = "CUS"\nscheme = "workshop-service"\n')
    assert any("already has the key 'CUS'" in p for p in e.value.problems)


NUMBERED = ('[[field]]\nname = "no"\ntype = "string"\n[[field]]\nname = "on"\ntype = "date"\n'
            '[[field]]\nname = "many"\ntype = "string"\nlist = true\n')


def numbered(table: str) -> str:
    return HEAD + "[number]\n" + table + NUMBERED + STATUS


def test_a_number_names_a_string_field_a_sound_pattern_its_date_and_states():
    """``[number]``: the field the hub writes it in (a string, one per record, not required), a pattern naming {seq}
    once and only letters, digits and - / . _ around it, the date a pattern with {year} or {month} reads, and states
    of its lifecycle. Its field leaves every form: the hub alone writes it."""
    rt = ok(numbered('field = "no"\npattern = "N-{year}{month}-{seq:05}"\ndate = "on"\nwhen = ["final"]\n'))
    assert rt.number == {"field": "no", "path": "no", "pattern": "N-{year}{month}-{seq:05}", "date": "on",
                         "when": ["final"], "scope": None, "scope_path": None}  # one series for all its records
    assert rt.field("no")["by"] == "workflow"
    assert ok(numbered('field = "no"\npattern = "N{seq}"\n')).number["when"] == []  # given when the record is made
    assert ok(HEAD + 'date = "on"\n[number]\nfield = "no"\npattern = "{year}/{seq}"\n' + NUMBERED + STATUS
              ).number["date"] == "on"  # the type's own date by default
    for table, want in (
            ('pattern = "N{seq}"\n', "number.field: name the string field"),
            ('field = "many"\npattern = "N{seq}"\n', "number.field: many is a string field of several values"),
            ('field = "on"\npattern = "N{seq}"\n', "number.field: on is a date field"),
            ('field = "status"\npattern = "N{seq}"\n', "number.field: status is a choice field"),
            ('field = "no"\npattern = "N-{year}"\n', "number.pattern: 'N-{year}' names {seq}"),
            ('field = "no"\npattern = "{seq}{seq}"\n', "names {seq}"),
            ('field = "no"\npattern = "N {seq}"\n', "only letters, digits and - / . _"),
            ('field = "no"\npattern = "N{day}{seq}"\n', "only letters, digits"),
            ('field = "no"\npattern = "N-{year}-{seq}"\n', "number.date: 'N-{year}-{seq}' names the year or month"),
            ('field = "no"\npattern = "N{seq}"\ndate = "no"\n', "number.date: name its date field"),
            ('field = "no"\npattern = "N{seq}"\nwhen = ["sent"]\n', "number.when: 'sent' is not one of its states"),
            ('field = "no"\npattern = "N{seq}"\nwhen = "final"\n', "number.when: a list of states"),
            ('field = "no"\npatern = "N{seq}"\n', 'unknown key "patern" (did you mean "pattern"?)')):
        assert any(want in p for p in problems(numbered(table))), (table, problems(numbered(table)))
    req = numbered('field = "no"\npattern = "N{seq}"\n').replace('name = "no"\ntype = "string"\n',
                                                                 'name = "no"\ntype = "string"\nrequired = true\n')
    assert any("number.field: no is not required" in p for p in problems(req))


def test_a_number_is_counted_in_its_series():
    """Each year (or month) a pattern names is a series of its own, counted from 1; a number is read back as its
    place in its series."""
    from datetime import date
    d = date(2026, 3, 4)
    assert schema.number_series("TW-{year}-{seq:04}", d) == "TW-2026-{seq}"
    assert schema.render_number("TW-{year}-{seq:04}", d, 12) == "TW-2026-0012"
    assert schema.render_number("{year}{month}/{seq}", d, 12345) == "202603/12345"
    assert schema.number_in_series("TW-2026-{seq}", "TW-2026-0012") == 12
    assert schema.number_in_series("TW-2026-{seq}", "TW-2025-0012") is None
    assert schema.number_series("C-{seq:05}", None) == "C-{seq}" and schema.render_number("C-{seq:05}", None, 7) == "C-00007"


def test_final_states_pins_and_covers_are_declared_soundly():
    """``final`` names states (locked too); ``pin`` is for one reference field; ``covers`` names other types; a
    reversing field is the type's own and not required; a type reverses only what can be final."""
    rt = ok(HEAD + STATUS.replace('initial = "draft"\n', 'initial = "draft"\nfinal = ["final"]\n'))
    assert rt.is_final("final") and "final" in rt.lifecycle["locked"] and not rt.is_final("draft")
    assert any("lifecycle.final: 'done' is not one of its states" in p for p in
               problems(HEAD + STATUS.replace('initial = "draft"\n', 'initial = "draft"\nfinal = ["done"]\n')))
    pin = '[[field]]\nname = "ref"\ntype = "{t}"\ntarget = ["Part"]\npin = true\n'
    assert ok(HEAD + pin.format(t="reference")).fields[0]["pin"] is True
    assert any("pin" in p and "reference" in p for p in problems(HEAD + pin.format(t="string").replace('target = ["Part"]\n', '')))
    assert any("not a path through a list" in p for p in problems(
        HEAD + '[[field]]\nname = "ref"\npath = "rows.*.ref"\ntype = "reference"\ntarget = ["Part"]\npin = true\n'))
    for bad, want in (('covers = ["Part"]\n', "not part of itself"), ('covers = "Line"\n', "each once"),
                      ('covers = ["Line", "Line"]\n', "each once")):
        assert any(want in p for p in problems(HEAD + bad)), (bad, problems(HEAD + bad))
    rev = '[[field]]\nname = "of"\ntype = "reference"\ntarget = ["Part"]\n'
    final = STATUS.replace('initial = "draft"\n', 'initial = "draft"\nfinal = ["final"]\n')
    assert ok('reverses = "of"\n' + HEAD + rev + final).reverses["field"] == "of"
    assert any("required" in p for p in problems('reverses = "of"\n' + HEAD + rev + 'required = true\n' + final))
    assert any("a record is reversed once it is final" in p for p in problems('reverses = "of"\n' + HEAD + rev + STATUS))


def test_an_exact_number_is_declared_with_its_places_and_a_unit_only_beside_a_number():
    """A decimal says its places (scale, 0 to 10); its bounds are exact; a unit is a few characters beside a number."""
    from decimal import Decimal
    dec = '[[field]]\nname = "amount"\ntype = "decimal"\n'
    f = ok(HEAD + dec + 'scale = 2\nunit = "kg"\nmin = 0\n').fields[0]
    assert (f["scale"], f["unit"], f["min"]) == (2, "kg", Decimal("0"))
    places = 'field amount: a decimal keeps a set number of places: "scale": 2 (a whole number from 0 to 10)'
    for bad, want in ((dec, places), (dec + "scale = 11\n", places), (dec + "scale = 2.5\n", places),
                      ('[[field]]\nname = "n"\nscale = 2\n', "field n: scale is for a decimal field"),
                      ('[[field]]\nname = "n"\nunit = "kg"\n', "field n: unit is for a number or decimal field"),
                      ('[[field]]\nname = "n"\ntype = "number"\nunit = "' + "x" * 21 + '"\n',
                       'field n: unit is a few characters shown beside the value (at most 20), e.g. "%" or "kg"')):
        assert want in problems(HEAD + bad), (bad, problems(HEAD + bad))


def test_a_table_names_its_columns_each_one_value_a_row():
    """A table lists its columns ([[field.column]], each a field without a path, not a table); two columns never
    share a name; min_rows and max_rows (at most 1000, the default) are said of a table only."""
    tab = '[[field]]\nname = "lines"\ntype = "table"\n'
    col = '[[field.column]]\nname = "a"\n'
    rt = ok(HEAD + tab + col + '[[field.column]]\nname = "what"\nrequired = true\n')
    lines = rt.field("lines")
    assert [c["name"] for c in lines["columns"]] == ["a", "what"] and lines["max_rows"] == 1000
    assert lines["columns"][1]["label"] == "What" and [c["path"] for c in rt.cells()] == ["lines.*.a", "lines.*.what"]
    for bad, want in (
            (tab, "field lines: a table names its columns: [[field.column]] with name = ..., type = ..."),
            (tab + '[[field.column]]\nname = "sub"\ntype = "table"\n',
             "field lines, column sub: a column is one value in each row (string, text, number, decimal, boolean, "
             "date, datetime, choice, member, reference), not table"),
            (tab + col + 'path = "x"\n', "field lines, column a: path is said of the table, not of a column"),
            (tab + col + col, "field lines: two columns are called a"),
            (tab + "max_rows = 1001\n" + col, "field lines: max_rows is a whole number of rows, at most 1000"),
            (tab + "min_rows = 3\nmax_rows = 2\n" + col, "field lines: min_rows 3 is above max_rows 2"),
            ('[[field]]\nname = "lines"\nmin_rows = 1\n', "field lines: min_rows is for a table field"),
            (tab + col + 'type = "number"\nmin = "x"\n', "field lines, column a: min is a number, not 'x'"),
            (tab + col + 'labl = "A"\n', 'field lines, column a: unknown key "labl" (did you mean "label"?)')):
        assert want in problems(HEAD + bad), (bad, problems(HEAD + bad))


def test_a_types_checks_name_its_fields_and_a_moves_checks_its_parts():
    """A type's [[check]] says what must hold (must, over record.<field> and today) and, in words, what does not
    (message); a list is read through sum(), count(), min() or max(); a misspelt field, column or key is named with
    what was meant. Parts are read only by a move's check, as parts.<part type>.*, each its record and signed."""
    flds = ('[[field]]\nname = "amount"\ntype = "decimal"\nscale = 2\n[[field]]\nname = "lines"\ntype = "table"\n'
            '[[field.column]]\nname = "amount"\ntype = "decimal"\nscale = 2\n')
    good = '[[check]]\nmust = "record.amount == sum(record.lines.*.amount)"\nmessage = "the amount is the sum of its lines"\n'
    assert ok(HEAD + flds + good).checks == [{"when": None, "must": "record.amount == sum(record.lines.*.amount)",
                                              "message": "the amount is the sum of its lines", "parts": []}]
    chk = lambda must, more='message = "m"\n': f'[[check]]\nmust = "{must}"\n{more}'  # noqa: E731
    for bad, want in (
            (chk("record.amout > 0"), 'check 1: must: record.amout: there is no field \'amout\' (did you mean "amount"?)'),
            (chk("count(parts.Point.*) == 0"), "check 1: must: parts.Point.*: parts are read only by a move's check "
                                               "([[lifecycle.transition.check]]): a part is written apart from its record"),
            (chk("run.today > 0"), "check 1: must: run.today: a check reads record.<field> and today"),
            ('[[check]]\nmus = "record.amount > 0"\nmessage = "m"\n', 'check 1: unknown key "mus" (did you mean "must"?)'),
            ('[[check]]\nmus = "record.amount > 0"\nmessage = "m"\n',
             'check 1: must is the condition that holds, e.g. "must": "record.end >= record.start"'),
            (chk("record.lines.*.amount > 0"), "check 1: must: record.lines.*.amount reads every item of a list: read "
                                               "it with sum(), count(), min() or max()"),
            (chk("sum(record.lines.*.amont) > 0"),
             "check 1: must: record.lines.*.amont: lines has no column 'amont' (did you mean \"amount\"?)"),
            (chk("record.amount > 2025-01-31"), "check 1: must: a date is written in quotes: '2025-01-31'"),
            (chk("record.amount > 0", ""),
             'check 1: message says, in words, what does not hold ("the total is the amount plus its lines")')):
        assert want in problems(HEAD + flds + bad), (bad, problems(HEAD + flds + bad))
    move = '[[lifecycle.transition.check]]\nmust = "{m}"\nmessage = "m"\n'
    rt = ok(HEAD + STATUS + move.format(m="count(parts.Point.*, it.record.status != 'closed') == 0"))
    assert rt.transition("draft", "final")["check"][0]["parts"] == ["Point"]
    for bad, want in (
            (move.format(m="count(parts.Point.*, it.recrd.status != 'closed') == 0"),
             "lifecycle.transition to 'final': check 1: must: parts.Point.*.recrd.status: a record's parts are read "
             "as parts.<part type>.*, each with its record.<field> and signed, e.g. count(parts.Point.*, "
             "it.record.status != 'closed')"),
            (move.format(m="record.stats == 'x'"),
             'lifecycle.transition to \'final\': check 1: must: record.stats: there is no field \'stats\' (did you mean '
             '"status"?)'),
            (move.format(m="count(parts.Point.*) == 0") + 'when = "x"\n',
             "lifecycle.transition to 'final': check 1: when: x: a check reads record.<field> and today, and "
             "parts.<part type>")):
        assert want in problems(HEAD + STATUS + bad), (bad, problems(HEAD + STATUS + bad))


def test_a_moves_check_reads_the_records_that_point_at_it_as_linked_type_field():
    """A move's check reads the records whose reference field points at its record as linked.<type>.<field>.*, each
    its record and signed (the catalog checks the type and field); a record's own check does not."""
    move = '[[lifecycle.transition.check]]\nmust = "{m}"\nmessage = "m"\n'
    rt = ok(HEAD + STATUS + move.format(m="count(linked.Task.project.*, 'Done' in it.signed) > 0"))
    assert rt.transition("draft", "final")["check"][0]["linked"] == ["Task.project"]
    for bad, want in (
            (move.format(m="count(linked.Task.project) > 0"),
             "lifecycle.transition to 'final': check 1: must: linked.Task.project: the records that point at this "
             "one are read as linked.<type>.<its reference field>.*, each with its record.<field> and signed"),
            (move.format(m="count(linked.Task.project.*, it.status == 'x') > 0"),
             "linked.Task.project.*.status: the records that point at this one are read as linked.<type>."),
            (move.format(m="count(linked.Task.project.*, it.record == 'x') > 0"),
             "linked.Task.project.*.record: the records that point at this one are read as linked.<type>.")):
        assert want in "\n".join(problems(HEAD + STATUS + bad)), (bad, problems(HEAD + STATUS + bad))
    own = '[[check]]\nmust = "count(linked.Task.project.*) == 0"\nmessage = "m"\n'
    assert "check 1: must: linked.Task.project.*: the records that point at this one are read only by a move's " \
           "check ([[lifecycle.transition.check]]): each is written apart from this record" in problems(HEAD + own)


def test_a_moves_stamp_is_one_member_date_or_time_field_the_move_alone_sets():
    """``stamp`` on a move names fields the move sets as it is made: each one member, date or datetime field, not the
    state, not a list and not one the move asks for; each is then off every form (``by = "workflow"``)."""
    flds = ('[[field]]\nname = "done_by"\ntype = "member"\n[[field]]\nname = "done_on"\ntype = "date"\n'
            '[[field]]\nname = "done_at"\ntype = "datetime"\n[[field]]\nname = "note"\n'
            '[[field]]\nname = "helpers"\ntype = "member"\nlist = true\n')
    rt = ok(HEAD + flds + STATUS + 'stamp = ["done_by", "done_on", "done_at"]\n')
    assert rt.transition("draft", "final")["stamp"] == ["done_by", "done_on", "done_at"]
    assert {rt.field(n)["by"] for n in ("done_by", "done_on", "done_at")} == {"workflow"}
    assert schema.stamped(rt) == {"done_by", "done_on", "done_at"}
    assert ok(HEAD + flds + STATUS + 'stamp = "done_by"\n').transition("draft", "final")["stamp"] == ["done_by"]
    where = "lifecycle.transition to 'final': "
    for bad, want in (('stamp = ["note"]', where + "stamp: note is string; a stamp is one member, date or datetime field"),
                      ('stamp = ["helpers"]', where + "stamp: helpers is a list; a stamp is one member, date or datetime "
                                                      "field"),
                      ('stamp = ["status"]', where + "the move itself sets status"),
                      ('stamp = ["nobody"]', where + "there is no field 'nobody'"),
                      ('stamp = ["done_by"]\nasks = ["done_by"]',
                       where + "stamp: done_by is asked for by the move as well; the move sets it, so it is not asked"),
                      ('stamp = [3]', where + 'stamp is a list of fields the move sets to who made it and when, e.g. '
                                              '"stamp": ["reviewed_by", "reviewed_on"]')):
        assert want in problems(HEAD + flds + STATUS + bad + "\n"), (bad, problems(HEAD + flds + STATUS + bad + "\n"))


def test_a_moves_today_starts_dates_it_asks_for_and_leaves_them_the_movers():
    """``today`` on a move names dates its screen starts at the organization's today while the record holds none: each one
    date field the move asks for (what it requires, it asks for too). It is the screen's start, nothing more: the
    field stays the mover's to change (not stamped, not ``by = "workflow"``)."""
    flds = ('[[field]]\nname = "done_on"\ntype = "date"\n[[field]]\nname = "due"\ntype = "date"\n'
            '[[field]]\nname = "note"\n[[field]]\nname = "days"\ntype = "date"\nlist = true\n')
    rt = ok(HEAD + flds + STATUS + 'asks = ["done_on"]\nrequires = ["due"]\ntoday = ["done_on", "due"]\n')
    assert rt.transition("draft", "final")["today"] == ["done_on", "due"]
    assert rt.field("done_on")["by"] == "anyone" and schema.stamped(rt) == set()
    assert ok(HEAD + flds + STATUS + 'asks = ["done_on"]\ntoday = "done_on"\n').transition(
        "draft", "final")["today"] == ["done_on"]
    assert "today" not in ok(HEAD + flds + STATUS + 'asks = ["done_on"]\n').transition("draft", "final")
    where = "lifecycle.transition to 'final': "
    for bad, want in (('asks = ["note"]\ntoday = ["note"]',
                       where + "today: note is string; today starts one date field"),
                      ('asks = ["days"]\ntoday = ["days"]',
                       where + "today: days is a list; today starts one date field"),
                      ('today = ["done_on"]', where + "today: done_on is not asked for by the move; today starts a "
                                                      "date its screen asks for"),
                      ('asks = ["done_on"]\ntoday = ["nobody"]', where + "there is no field 'nobody'"),
                      ('asks = ["done_on"]\ntoday = [3]',
                       where + 'today is a list of the dates it asks for that its screen starts at today, '
                               'e.g. "today": ["amended_on"]')):
        assert want in problems(HEAD + flds + STATUS + bad + "\n"), (bad, problems(HEAD + flds + STATUS + bad + "\n"))


# ------------------------------------------------------------------ inheritance

PARENT = HEAD.replace('"Part"', '"Kit"') + '''abstract = true
extends = "Subject"
key = "KIT"
[[field]]
name = "code"
required = true
max_length = 12
[[field]]
name = "grade"
type = "choice"
choices = ["a", "b", "c"]
[[field]]
name = "weight"
type = "number"
min = 0
max = 100
[[field]]
name = "lead"
type = "reference"
target = ["Practitioner"]
roles = ["technician", "workshop-assistant"]
[[field]]
name = "tags"
type = "string"
list = true
[[signature]]
meaning = "Checked"
roles = ["technician"]
''' + STATUS.replace("draft", "open").replace("final", "shut")
UNDER = 'id = "Part"\nextends = "Kit"\n'


def under(src: str) -> schema.RecordType:
    return schema.parse(UNDER + src, parent=schema.parse(PARENT))


def under_problems(src: str) -> list[str]:
    with pytest.raises(DefinitionError) as e:
        under(src)
    return e.value.problems


def test_a_type_under_another_is_read_under_it():
    """Its parent's fields first, then its own; the parent's key, scheme, lifecycle and signatures; its own id,
    label and plural; abstract only if it says so. The core base at the root is its base."""
    rt = under('[[field]]\nname = "colour"\n[[field]]\nname = "grade"\nchoices = ["a", "b"]\nrequired = true\n')
    names = [f["name"] for f in rt.fields]
    assert names == ["code", "grade", "weight", "lead", "tags", "status", "colour",
                     "name", "identifier", "contact", "responsible"]  # the parent's, its own, then the base's
    assert (rt.key, rt.data_class, rt.label, rt.plural, rt.abstract) == ("KIT", "workshop-service", "Part", "Parts", False)
    assert (rt.extends, rt.ancestors, rt.base) == ("Kit", ("Kit", "Subject"), "Subject")
    assert rt.field("grade")["choices"] == ["a", "b"] and rt.field("grade")["required"]
    assert rt.lifecycle["initial"] == "open" and [s["meaning"] for s in rt.signatures] == ["Checked"]
    assert under('key = "PT"\nabstract = true\n').key == "PT" and under('abstract = true\n').abstract


def test_a_type_under_another_names_a_workflow_of_its_own_and_its_siblings_keep_the_parents():
    """Contract 1.12: a workflow is not fixed. A kind of record that walks its own workflow (over the same lifecycle
    states) names it; the parent's workflow, and the scope's choice of one, do not apply to it; a sibling that names none
    walks the parent's. The lifecycle is still the parent's."""
    parent = schema.parse(PARENT.replace('abstract = true\n', 'abstract = true\nworkflow = { id = "kit-flow" }\n', 1))
    own = schema.parse(UNDER + 'workflow = { id = "part-flow", when = "record.status == \'open\'" }\n', parent=parent)
    plain = schema.parse('id = "Strap"\nextends = "Kit"\n', parent=parent)
    assert own.workflow["id"] == "part-flow" and own.workflow.get("when") == "record.status == 'open'"
    assert plain.workflow["id"] == "kit-flow" and parent.workflow["id"] == "kit-flow"
    assert own.lifecycle["initial"] == "open"  # the lifecycle is still the parent's
    assert [p for p in under_problems('[lifecycle]\nfield = "status"\ninitial = "shut"\n') if "lifecycle is Kit's" in p]


@pytest.mark.parametrize("src, want", [
    ('[[field]]\nname = "code"\nscheme = "workshop-demographics"\n', "field code: its scheme is Kit's"),
    ('[lifecycle]\nfield = "status"\ninitial = "shut"\n', "lifecycle is Kit's"),
    ('[[field]]\nname = "code"\ntype = "number"\n', "field code: its type is Kit's"),
    ('[[field]]\nname = "tags"\nlist = false\n', "field tags: its list is Kit's"),
    ('[[field]]\nname = "code"\npath = "c.0"\n', "field code: its path is Kit's"),
    ('[[field]]\nname = "code"\nrequired = false\n', "field code: Kit requires it, and so does every type under it"),
    ('[[field]]\nname = "code"\nmax_length = 20\n', "field code: max_length is 12 at Kit"),
    ('[[field]]\nname = "grade"\nchoices = ["a", "z"]\n', "a type under Kit gives fewer of its choices, never others ('z')"),
    ('[[field]]\nname = "weight"\nmin = -1\n', "field weight: min is 0 at Kit"),
    ('[[field]]\nname = "weight"\nmax = 101\n', "field weight: max is 100 at Kit"),
    ('[[field]]\nname = "lead"\nroles = ["technician", "admin"]\n', "field lead: Kit lets members of technician, workshop-assistant"),
    ('[[field]]\nname = "status"\nchoices = ["open"]\n', "its choices are the states of Kit's lifecycle"),
    ('[[signature]]\nmeaning = "Checked"\nroles = ["workshop-assistant"]\n', "signature 'Checked' is Kit's"),
])
def test_a_type_under_another_narrows_and_never_changes_it(src, want):
    assert any(want in p for p in under_problems(src)), under_problems(src)


def test_a_type_under_another_may_name_a_scheme_of_its_own():
    """A type's scheme is inherited and a kind may change it (it is not one of the keys a kind never changes)."""
    assert under("").data_class == "workshop-service"
    assert under('scheme = "workshop-demographics"\n').data_class == "workshop-demographics"


def test_a_type_under_another_may_drop_a_signature_of_its_parent_by_its_meaning_and_no_other_change():
    rt = under('[[signature]]\nmeaning = "Checked"\ndrop = true\n')
    assert rt.signatures == []                                              # the parent's one is gone from this type
    assert [s["meaning"] for s in under('').signatures] == ["Checked"]      # and a sibling that drops none keeps it
    assert any("has no signature of that meaning to drop" in p
               for p in under_problems('[[signature]]\nmeaning = "Never there"\ndrop = true\n'))   # there is nothing of that meaning to drop
    with pytest.raises(DefinitionError):
        schema.parse('id = "Kit"\nabstract = true\n[[signature]]\nmeaning = "Checked"\ndrop = true\n')   # nothing above it to drop it from


SHELF = PARENT.replace(STATUS.replace("draft", "open").replace("final", "shut"), (
    '[[field]]\nname = "status"\ntype = "choice"\nchoices = ["open", "review", "shut", "gone"]\n'
    '[lifecycle]\nfield = "status"\ninitial = "open"\ngone = ["gone"]\nabandoned = { review = "open" }\n'
    '[[lifecycle.transition]]\nfrom = ["open"]\nto = "review"\nlabel = "Send for review"\n'
    '[[lifecycle.transition]]\nfrom = ["review"]\nto = "shut"\nlabel = "Close"\nby = "workflow"\n'
    '[[lifecycle.transition]]\nfrom = ["review", "shut"]\nto = "open"\nlabel = "Reopen"\n'
    '[[lifecycle.transition]]\nfrom = ["open"]\nto = "gone"\nlabel = "Throw away"\n'))


def shelf_kind(src: str) -> schema.RecordType:
    return schema.parse(UNDER + src, parent=schema.parse(SHELF))


def moves_of(rt) -> list[tuple]:
    return [(t["label"], t["from"], t["to"], t["by"]) for t in rt.lifecycle["transition"] if not t.get("abandon")]


def test_a_kind_narrows_its_parent_s_moves_by_their_labels_and_its_states_and_words_stay_the_parent_s():
    """A kind whose records never make one of its family's moves drops it, so nothing offers it; one only its
    workflow makes is left to it; one made from fewer states says which. Named by the labels the parent's page gives."""
    parent = schema.parse(SHELF)
    rt = shelf_kind('[lifecycle]\ntransition = [{ label = "Reopen", from = ["shut"] }, '
                    '{ label = "Throw away", by = "workflow" }, { label = "Send for review", drop = true }]\n'
                    'abandoned = { open = "open" }\n')
    assert moves_of(rt) == [("Close", ["review"], "shut", "workflow"), ("Reopen", ["shut"], "open", "anyone"),
                            ("Throw away", ["open"], "gone", "workflow")]
    assert rt.lifecycle["states"] == parent.lifecycle["states"] and rt.lifecycle["initial"] == "open"
    assert rt.lifecycle["abandoned"] == {"review": "open", "open": "open"}       # the parent's, and the one it adds
    assert len(moves_of(parent)) == 4                                               # the parent is as it was
    dropped = shelf_kind('[lifecycle]\ntransition = [{ label = "Reopen", drop = true }]\n')
    assert "open" not in [t["to"] for t in dropped.lifecycle["transition"] if not t.get("abandon")]


@pytest.mark.parametrize("src, want", [
    ('[lifecycle]\ntransition = [{ label = "Revise", drop = true }]\n', "Kit has no move of that name ('Send for review'"),
    ('[lifecycle]\ntransition = [{ label = "Close", to = "gone" }]\n', "never changes its to"),
    ('[lifecycle]\ntransition = [{ label = "Close", drop = false }]\n', "drop is true"),
    ('[lifecycle]\ntransition = [{ label = "Close", by = "anyone" }]\n', "never a move made by more"),
    ('[lifecycle]\ntransition = [{ label = "Reopen", from = ["open"] }]\n', "from is some of the states"),
    ('[lifecycle]\ntransition = [{ label = "Close", drop = true }]\nabandoned = { review = "review" }\n',
     "'review' is Kit's"),
    ('[lifecycle]\ntransition = [{ label = "Send for review", by = "workflow" }, { label = "Throw away", drop = true }]\n',
     'only workflows move a record out of "open"'),
    ('[lifecycle]\ninitial = "review"\n', "lifecycle is Kit's"),               # more than its moves: still the parent's
])
def test_a_kind_narrows_its_parent_s_moves_and_never_changes_or_widens_them(src, want):
    with pytest.raises(DefinitionError) as e:
        shelf_kind(src)
    assert any(want in p for p in e.value.problems), e.value.problems


def test_a_kind_holds_back_a_move_its_own_workflow_makes_with_a_check_of_its_own():
    """Core 1.25: a kind may say a move its workflow makes (in the words of the workflow's edge) that its parent has
    none of, only to hold it back with a check or the fields it requires. Only the workflow makes it; nothing else."""
    rt = shelf_kind('[lifecycle]\ntransition = [{ label = "Ship it", from = ["review"], to = "shut", by = "workflow", '
                    'check = [{ code = "x.ready" }] }]\n')
    assert moves_of(rt)[-1] == ("Ship it", ["review"], "shut", "workflow")
    assert [c["code"] for c in rt.lifecycle["transition"][-1]["check"]] == ["x.ready"]
    assert len(moves_of(schema.parse(SHELF))) == 4                                  # the parent is as it was


@pytest.mark.parametrize("row, want", [
    ('{ label = "Ship it", from = ["review"], to = "shut", by = "workflow" }', "Kit has no move of that name: a type "),
    ('{ label = "Ship it", from = ["review"], to = "nowhere", by = "workflow", check = [{ code = "x.ready" }] }',
     "goes from some of Kit's states to another"),
    ('{ label = "Ship it", from = ["review"], to = "shut", by = "workflow", roles = ["a"], check = [{ code = "x.ready" }] }',
     "never roles"),
])
def test_a_kind_s_move_of_its_workflow_is_held_back_and_nothing_more(row, want):
    with pytest.raises(DefinitionError) as e:
        shelf_kind(f"[lifecycle]\ntransition = [{row}]\n")
    assert any(want in p for p in e.value.problems), e.value.problems


def test_narrowing_a_field_keeps_what_it_does_not_say():
    """A field named again gives only what it changes: the rest is its parent's. Fewer choices keep their labels and
    their tones."""
    rt = under('[[field]]\nname = "code"\nlabel = "Part code"\nmax_length = 8\n'
               '[[field]]\nname = "weight"\nmin = 5\nmax = 50\n[[field]]\nname = "lead"\nroles = ["workshop-assistant"]\n')
    assert rt.field("code")["required"] and rt.field("code")["max_length"] == 8 and rt.field("code")["label"] == "Part code"
    assert (rt.field("weight")["min"], rt.field("weight")["max"]) == (5, 50) and rt.field("lead")["roles"] == ["workshop-assistant"]
    toned = schema.parse(PARENT.replace('choices = ["a", "b", "c"]\n',
                                        'choices = ["a", "b", "c"]\ntones = { a = "done", c = "attention" }\n'))
    fewer = schema.parse(UNDER + '[[field]]\nname = "grade"\nchoices = ["a", "b"]\n', parent=toned)
    assert (toned.field("grade")["tones"], fewer.field("grade")["tones"]) == ({"a": "done", "c": "attention"},
                                                                             {"a": "done"})


class _Known:
    """What a hub answers of its types: each one's own chain."""

    def __init__(self, *types):
        self.types = {t.id: t for t in types}

    def is_a(self, tid, base):
        return tid == base or tid in self.types and self.types[tid].is_a(base)


TASK = {"id": "Task", "extends": "Page", "scheme": "workshop-service", "owner": ["Dock", "Task"],
        "base": {"body": False}, "field": [{"name": "due", "type": "date"}]}


def _bug(*fields, **more) -> schema.RecordType:
    """A type under Task, which is under Page and writes none of Page's fields."""
    task = schema.parse(remarks.dumps(TASK))
    return schema.parse(remarks.dumps({"id": "Bug", "extends": "Task", **more, "field": list(fields)}), _Known(task), parent=task)


def test_a_kind_of_a_kind_narrows_a_field_of_the_core_base_its_parent_does_not_write():
    """Task has Page's keeper and parent without writing them. A Bug under it gives only what it changes, and each field stands
    where Task has it."""
    bug = _bug({"name": "seen_in"}, {"name": "keeper", "label": "Assignee"}, {"name": "parent", "required": True})
    keeper, up = bug.field("keeper"), bug.field("parent")
    assert (keeper["type"], keeper["label"], keeper["help"]) == ("member", "Assignee", "who answers for it")
    assert (up["type"], up["target"], up["required"]) == ("reference", ["Page"], True)
    assert [f["name"] for f in bug.fields] == ["due", "seen_in", "owned_by", "title", "parent", "keeper", "made_from"]
    # and one under Bug: what Bug changed holds there, in the same place
    crash = schema.parse(remarks.dumps({"id": "Crash", "extends": "Bug", "field": [{"name": "title", "label": "What broke"}]}), parent=bug)
    assert [f["name"] for f in crash.fields] == [f["name"] for f in bug.fields]
    assert (crash.field("keeper")["label"], crash.field("title")["label"], crash.field("title")["required"]) == ("Assignee", "What broke", True)


@pytest.mark.parametrize("field, want", [
    ({"name": "title", "required": False}, "field title: Task requires it, and so does every type under it"),
    ({"name": "keeper", "type": "string"}, "field keeper: its type is Task's"),
    ({"name": "keeper", "list": True}, "field keeper: its list is Task's"),
    ({"name": "parent", "target": ["Dock"]}, "Dock is not one"),
])
def test_a_kind_of_a_kind_changes_nothing_of_a_base_field_that_stays(field, want):
    with pytest.raises(DefinitionError) as e:
        _bug(field)
    assert any(want in p for p in e.value.problems), e.value.problems


def test_a_new_type_may_point_a_reference_it_narrows_at_itself():
    """Nothing knows the type yet: it is under what the type above it is."""
    assert _bug({"name": "parent", "target": ["Bug"]}).field("parent")["target"] == ["Bug"]


def test_a_base_field_the_parent_dropped_does_not_come_back_by_narrowing_it():
    bug = _bug({"name": "body", "label": "What happened"})
    assert bug.field("body") is None and bug.layout == "record"


def test_types_read_together_resolve_their_own_chains():
    """A pack's files, read without a hub: a type under another of them is read under it; a loop is refused."""
    leaf = 'id = "Leaf"\nextends = "Part"\n[[field]]\nname = "vein"\n'
    rts = schema.parse_all({"leaf": leaf, "part": UNDER, "kit": PARENT})
    assert rts["Leaf"].ancestors == ("Part", "Kit", "Subject") and rts["Leaf"].key == "KIT"
    assert rts["Leaf"].field("code")["required"] and rts["Leaf"].field("vein")
    with pytest.raises(DefinitionError, match="would be under itself"):
        schema.parse_all({"a": 'id = "A"\nextends = "B"\n', "b": 'id = "B"\nextends = "A"\nscheme = "x"\n'})
    assert any("nor a record type in force here" in p for p in problems('id = "Lone"\nextends = "Nowhere"\n'))


def _extended(hub):
    """A type under the core base, and two types under it (both read their parent when they are read)."""
    for tid, src in (("Household", 'id = "Household"\nextends = "Subject"\nkey = "HHX"\nscheme = "workshop-service"\n'),
                     ("Family", 'id = "Family"\nextends = "Household"\n'),
                     ("Lodger", 'id = "Lodger"\nextends = "Household"\n')):
        hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def test_a_type_under_another_is_read_the_same_while_others_read_it_in_other_threads(hub, monkeypatch):
    """Reading a type under another reads its parent first. Requests read types at the same moment, and none of
    them may be told a type is not there (or is broken) because another is reading its parent just then."""
    import threading
    import time

    _extended(hub)
    real, got, stop = hub.record_type, [], threading.Event()
    slow = schema.parse

    def slowly(*a, **kw):  # the parent takes a moment to read, as a large type does
        rt = slow(*a, **kw)
        time.sleep(0.002)
        return rt

    def reader(tid):
        while not stop.is_set():
            hub._defs_reset()  # a changed definition anywhere empties what was read
            if real(tid) is None:
                got.append(tid)

    monkeypatch.setattr(schema, "parse", slowly)
    threads = [threading.Thread(target=reader, args=(t,)) for t in ("Family", "Lodger") * 3]
    try:
        for t in threads:
            t.start()
        time.sleep(1.5)
    finally:
        stop.set()
        for t in threads:
            t.join()
    assert got == []
    assert not getattr(hub, "broken_types", {})


# ------------------------------------------------------------------------------------------ the core's Page base
PAGE = 'id = "Memo"\nextends = "Page"\nscheme = "workshop-service"\n'
PAGE_STATUS = ('[[field]]\nname = "status"\ntype = "choice"\nchoices = ["live", "gone"]\n[lifecycle]\nfield = "status"\n'
               'initial = "live"\nterminal = ["gone"]\n[[lifecycle.transition]]\nfrom = ["live"]\nto = "gone"\n')


def test_a_type_under_the_page_base_has_its_tree_its_text_and_its_layout():
    """``Page`` is a core base: a type under it holds a title, a page of text, the place it sits under and a keeper,
    is one tree with every other type under the base, and is laid out as a page unless it says otherwise."""
    page = schema.bases()["Page"]
    assert page.abstract and page.parent == "parent" and page.layout == "page"
    assert [f["name"] for f in page.fields] == ["title", "body", "parent", "keeper", "made_from"]
    rt = ok(PAGE)
    assert rt.parent == "parent" and rt.layout == "page" and rt.base == "Page" and schema.tree_base(rt).id == "Page"
    assert rt.base_map["body"] == {"fields": ["body"]} and rt.field("parent")["target"] == ["Page"]
    assert ok(PAGE + 'layout = "record"\n').layout == "record"
    assert ok(HEAD).layout == "record" and schema.tree_base(ok(HEAD)) is None      # a type under no base keeps its own
    noted = ok('id = "Memo"\nextends = "Page"\nscheme = "workshop-service"\n[base]\nbody = false\n')
    assert noted.layout == "record"                                                 # no text, so nothing to lay out
    # the tree field is the one that holds the base's parent, whatever it is called
    under = ok(PAGE + '[base]\nparent = "up"\n[[field]]\nname = "up"\ntype = "reference"\ntarget = ["Memo"]\n')
    assert under.parent == "up"


def test_a_field_of_the_base_a_type_repeats_says_only_what_it_changes():
    """Repeated with no type, a field of the core base is the base's with what the type changes; what is not the base's is
    a field of its own, text unless it says otherwise, and is checked as one."""
    task = ok(PAGE.replace("Memo", "Task") + '[[field]]\nname = "parent"\ntarget = ["Task"]\n')
    f, base = task.field("parent"), schema.bases()["Page"].field("parent")
    assert (f["type"], f["target"], f["label"], f["help"]) == ("reference", ["Task"], base["label"], base["help"])
    assert task.parent == "parent" and task.base_map["parent"] == {"fields": ["parent"]}
    named = ok(PAGE + '[[field]]\nname = "parent"\nlabel = "Part of"\n').field("parent")
    assert (named["type"], named["target"], named["label"]) == ("reference", ["Page"], "Part of")
    title = ok(PAGE + '[[field]]\nname = "title"\nlabel = "Name"\nmax_length = 80\n').field("title")
    assert (title["type"], title["required"], title["max_length"]) == ("string", True, 80)
    shown = ok('id = "Binder"\nextends = "Folder"\nscheme = "workshop-service"\n[[field]]\nname = "body"\nshow = true\n')
    assert shown.field("body")["type"] == "markdown" and shown.field("body")["show"]    # a base under another base
    # a kind of a kind: narrowed again, still a reference
    top = schema.parse(PAGE.replace("Memo", "Task") + '[[field]]\nname = "parent"\ntarget = ["Task"]\n')
    step = schema.parse('id = "Step"\nextends = "Task"\n[[field]]\nname = "parent"\nrequired = true\n', parent=top)
    assert (step.field("parent")["type"], step.field("parent")["required"]) == ("reference", True)
    # one that is a string is refused as before: it says so, it is no field of the base, or the base's is held elsewhere
    wrong = "target is for a reference field (this one is string)"
    for src in (PAGE + '[[field]]\nname = "parent"\ntype = "string"\ntarget = ["Memo"]\n',
                PAGE + '[[field]]\nname = "other"\ntarget = ["Memo"]\n',
                HEAD + '[[field]]\nname = "parent"\ntarget = ["Part"]\n',
                PAGE + '[base]\nparent = false\n[[field]]\nname = "parent"\ntarget = ["Memo"]\n',
                PAGE + '[base]\nparent = "up"\n[[field]]\nname = "up"\ntype = "reference"\ntarget = ["Memo"]\n'
                       '[[field]]\nname = "parent"\ntarget = ["Memo"]\n'):
        assert any(p.endswith(wrong) for p in problems(src)), src


def _above(doc: dict, parent=None) -> list[tuple[str, str]]:
    return [(f["name"], of) for f, of in schema.fields_above(doc, parent)]


def test_the_fields_a_type_has_without_writing_them_say_which_type_they_come_from():
    page = [("title", "Page"), ("body", "Page"), ("parent", "Page"), ("keeper", "Page"), ("made_from", "Page")]
    assert _above({"extends": "Page"}) == page and _above({}) == _above({"extends": "Record"}) == []
    assert _above({"extends": "Nowhere"}) == []
    # one it writes is its own, typed or not; one held in another field, or not kept, is not there
    assert _above({"extends": "Page", "field": [{"name": "keeper", "label": "Editor"}, {"name": "body", "type": "markdown"}]}) \
        == [("title", "Page"), ("parent", "Page"), ("made_from", "Page")]
    assert _above({"extends": "Page", "base": {"title": "subject_line", "body": False}}) == page[2:]
    assert ("cancelled", "Booking") not in _above({"extends": "Booking", "base": {"cancelled": {"when": "record.off"}}})
    # a base under a base
    folder = schema.fields_above({"extends": "Folder"})
    assert [(f["name"], of) for f, of in folder] == [(n, "Folder") for n, _ in page]
    assert [f["show"] for f, _ in folder] == [True, False, True, True, True]
    # the core's reference to its owner is given by the type itself
    owned = schema.fields_above({"extends": "Page", "owner": "Part"})
    assert [(f["name"], of) for f, of in owned] == [("owned_by", ""), *page]
    assert owned[0][0]["required"] and owned[0][0]["target"] == ["Part"]
    assert _above({"owner": ["Part"], "field": [{"name": "owned_by", "label": "On"}]}) == []
    # a kind of a kind: all its parent has, the base's among them, and the parent's reference to its owner once
    task = ok(PAGE.replace("Memo", "Task") + 'owner = ["Part", "Dock"]\n[base]\nbody = false\n[[field]]\nname = "due"\ntype = "date"\n')
    bug = {"id": "Bug", "extends": "Task", "owner": ["Part"], "field": [{"name": "due", "required": True}]}
    assert _above(bug, task) == [("owned_by", "Task"), ("title", "Task"), ("parent", "Task"), ("keeper", "Task"), ("made_from", "Task")]


@pytest.mark.parametrize("bad", [
    {"owner": 5}, {"owner": {}}, {"owner": [["Part"]]}, {"owner": ["Part", "Part"]}, {"owner": "Part", "part_of": "due"},
    {"base": "body"}, {"base": ["body"]}, {"field": "title"}, {"field": {"name": "title"}}, {"field": ["title", 3, {"name": ["title"]}]}])
def test_a_badly_shaped_text_gives_no_field_for_what_it_says_wrongly_and_no_error(bad):
    assert _above({"extends": "Page", **bad}) == [("title", "Page"), ("body", "Page"), ("parent", "Page"), ("keeper", "Page"), ("made_from", "Page")]


def test_a_base_field_held_by_something_that_is_no_field_name_is_not_one_the_type_has():
    assert _above({"extends": "Page", "base": {"title": 5, "body": {"is": "x"}, "parent": ["a", "b"]}}) == [("keeper", "Page"), ("made_from", "Page")]
    assert _above({"extends": ["Page"]}) == _above({"extends": 3}) == []


def test_a_create_screen_shows_every_required_field_but_the_state():
    """One missing from it would make every new record fail: refused, naming the field, wherever the field comes from."""
    screen = '[[screen]]\nid = "create"\non = ["create"]\nfields = [{}]\n'
    due = '[[field]]\nname = "due"\ntype = "date"\nrequired = true\n'
    missing = lambda n: f"screen create: {n} is required, so the create screen shows it"  # noqa: E731
    owned = PAGE + 'owner = "Part"\n' + due + PAGE_STATUS
    assert problems(owned + screen.format('"keeper"')) == [missing("due"), missing("owned_by"), missing("title")]
    assert problems(owned + screen.format('"title", "due"')) == [missing("owned_by")]
    shown = ok(owned + screen.format('"title", "due", "owned_by"')).own_screen("create")
    assert [n for tab in shown.tabs for n in tab["fields"]] == ["title", "due", "owned_by"]
    required = PAGE_STATUS.replace('type = "choice"', 'type = "choice"\nrequired = true')
    assert ok(PAGE + required + screen.format('"title"')).own_screen("create"), "its lifecycle gives the state"


def test_a_parent_field_may_point_at_another_kind_only_under_a_base_that_names_a_tree():
    elsewhere = '[[field]]\nname = "parent"\ntype = "reference"\ntarget = ["Elsewhere"]\n'
    assert ok(PAGE + elsewhere).parent == "parent"           # another kind of page (the catalog says which exist)
    own = 'id = "Binder"\nscheme = "workshop-service"\nparent = "up"\n[[field]]\nname = "up"\ntype = "reference"\n'
    assert any("is not a field that refers to one other Binder" in p
               for p in problems(own + 'target = ["Elsewhere"]\n'))   # a tree of no base is still its own kind's


def test_a_navigator_under_a_page_base_says_its_tops_or_only_what_its_own_states_hide():
    tops = ok(PAGE + PAGE_STATUS + '[navigator]\ntops = "Rooms"\nhide = ["gone"]\n')
    assert tops.navigator == {"tops": "Rooms", "hide": ["gone"], "says_tops": True}
    hides = ok(PAGE + PAGE_STATUS + '[navigator]\nhide = ["gone"]\n')
    assert hides.navigator["says_tops"] is False and hides.navigator["hide"] == ["gone"]
    assert any("navigator.hide" in p for p in problems(PAGE + PAGE_STATUS + '[navigator]\nhide = ["nowhere"]\n'))


def _page_types(hub, *srcs):
    for src in srcs:
        tid = schema.parse(src).id
        hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def test_only_one_type_in_a_tree_of_kinds_gives_its_tops_and_a_parent_points_only_under_the_base(hub):
    _page_types(hub, PAGE + PAGE_STATUS + '[navigator]\ntops = "Rooms"\nhide = ["gone"]\n')
    other = PAGE.replace("Memo", "Leaflet")
    with pytest.raises(Invalid) as e:  # a second type giving tops: the tree has one set of them
        hub.propose("type", M(hub, "rana"), other + PAGE_STATUS + '[navigator]\ntops = "Shelves"\n')
    assert any("Memo gives the tops of the tree already" in p for p in e.value.problems), e.value.problems
    _page_types(hub, other + PAGE_STATUS + '[navigator]\nhide = ["gone"]\n')                # hiding its own is fine
    assert hub.tree_types("Memo") == ["Memo", "Leaflet"] and hub.record_type("Leaflet").navigator["says_tops"] is False
    # a parent field pointing at a type that is not under the base, or not there, is refused in words
    for target, why in (("Practitioner", "not a Page type"), ("Nowhere", "there is no record type")):
        src = ('id = "Slip"\nextends = "Page"\nscheme = "workshop-service"\n[[field]]\nname = "parent"\ntype = "reference"\n'
               f'target = ["{target}"]\n')
        if target == "Practitioner":
            _page_types(hub, 'id = "Practitioner"\nscheme = "workshop-service"\n')
        with pytest.raises(Invalid) as e:
            hub.propose("type", M(hub, "rana"), src)
        assert any(why in p for p in e.value.problems), e.value.problems
    _page_types(hub, 'id = "Slip"\nextends = "Page"\nscheme = "workshop-service"\n[[field]]\nname = "parent"\n'
                'type = "reference"\ntarget = ["Memo", "Leaflet"]\n')                       # across kinds: fine


SIGNED_PARENT = HEAD.replace('"Part"', '"Form"') + '''abstract = true
extends = "Subject"
key = "FRM"
[[signature]]
meaning = "Approved"
roles = ["clinician"]
not_by = ["record.editors"]
''' + STATUS.replace("draft", "open").replace("final", "shut").replace(
    'to = "shut"\n', 'to = "shut"\nlabel = "Approve"\nsign = "Approved"\n')


def test_a_type_under_another_may_not_drop_a_signature_that_a_move_it_inherits_still_signs():
    parent = schema.parse(SIGNED_PARENT)
    assert any(t.get("sign") == "Approved" for t in parent.lifecycle["transition"])
    with pytest.raises(DefinitionError) as e:
        schema.parse('id = "Memo"\nextends = "Form"\n[[signature]]\nmeaning = "Approved"\ndrop = true\n', parent=parent)
    assert any("Memo drops the signature 'Approved' that its move 'Approve' signs" in p for p in e.value.problems), e.value.problems
    kept = schema.parse('id = "Memo"\nextends = "Form"\n', parent=parent)         # a sibling that drops none keeps both
    assert [s["meaning"] for s in kept.signatures] == ["Approved"]
