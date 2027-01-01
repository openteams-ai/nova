"""Field schemas: what a step's output looks like, for a person's form and for an agent's structured answer alike.

A step's output is validated against its fields whoever produced it. Model output is data: parsed, coerced and
checked here, never executed.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime

from . import decimals, expr, keylinks
from .expr import lookup

TYPES = {"text", "string", "number", "decimal", "boolean", "choice", "list", "date", "datetime", "member", "reference"}
# What an action's ``output`` may hold besides the kinds above: a ``table``, a list of rows with named columns, each column of one
# of these. Only an output is one: a step of a workflow works through it (``in_parts``) or reads it. Its sizes are those of the
# parts an action shows a step (``nova/context_actions.py``): rows, characters in one cell and in all the answer's tables.
TABLE_COLUMNS = ("string", "text", "number", "boolean", "date", "choice")
TABLE_MAX_ROWS, TABLE_MAX_COLUMNS, TABLE_MAX_CELL, TABLE_MAX_ALL = 200, 20, 30000, 400000
# A step's check (a pack's guard) says a problem is for a person by starting it with this: it is not the answerer's
# to fix (the slip is someone else's, or already on file), so an agent's answer refused for it is not asked again,
# and the work goes to a person at once, with why. A person's own answer is never checked for such things.
FOR_A_PERSON = "for a person: "
# A step's guard says a problem is to be fixed if it can be, and is not worth refusing the answer a second time for, by
# starting it with this (a figure drawn badly beside words that are fine): an agent is refused for it once, in the words
# without the mark, and its next answer on that take of the work is taken with it, for the step's own action to deal
# with what is still wrong. Nobody else is refused for it (``Engine._to_refuse``). An answer refused for nothing else says so
# beside its problems (``Invalid.once``), and Nova's runner does not count it as one of the two it asks for.
ONCE = "once: "
REF = re.compile(r"[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_.-]+")


class FieldError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def normalize(spec: dict) -> dict:
    f = {"name": spec["name"], "label": spec.get("label") or spec["name"].replace("_", " ").capitalize(),
         "type": spec.get("type", "string"), "required": bool(spec.get("required", False)),
         "help": spec.get("help", "")}
    # ``hidden``: a workflow input another page fills (not asked on the start form), or a form field sent back as it came; ``group``: the
    # heading fields are folded under in a task's form; ``labels``: a choice's words
    # (``{ soon = "This week" }``); ``roles``: a member field's who may be picked (only someone holding one of them);
    # ``agents``: a member field that may name an agent too (a step's answer offers the agents who could take the work
    # it names: ``Engine.answer_agents``); ``outcomes``: on a task with outcomes, the ones it is asked for (``asked``);
    # ``empty``: a choice's own words for leaving it empty, as a type's field has them ("Left unplaced");
    # ``same``: a reference input's limit to the record's own scope: the name of a field the workflow's record and
    # each type the input takes both have (a parcel's site), and only a record with the same value of it
    # may be picked; ``makes``: a reference input that names the place a record is kept (a space or a folder): the type of
    # record the work makes there, so the picker offers only the places that type may be kept in (``nova/places.py``);
    # ``lines_for``: a task's list whose lines are ``<name> | <words>``, one for each of the names a list the step reads holds
    # (``<context entry>.<field>``): an agent on a local model is given a box for each, so that none is left out (``models.boxed``)
    for k in ("choices", "choices_from", "labels", "default", "max_length", "min", "max", "target", "of_record",
              "active", "hidden", "group", "scale", "unit", "roles", "agents", "outcomes", "empty", "same", "makes", "lines_for"):
        if k in spec:
            f[k] = spec[k]
    # ``help_links``: where a record's key stands in the help (``nova/keylinks.py``), kept by the code that wrote those words, so
    # the form can link them for a reader who may open the record; only those that match the help's own text are kept
    if links := keylinks.clean(f["help"], spec.get("help_links")):
        f["help_links"] = links
    return f


def check_spec(spec: dict) -> list[str]:
    problems = []
    if not spec.get("name") or not re.fullmatch(r"[a-z][a-z0-9_]*", str(spec.get("name"))):
        problems.append(f"field {spec.get('name')!r}: a name is lower_case letters, digits and underscores")
    if spec.get("type", "string") not in TYPES:
        problems.append(f"field {spec.get('name')!r}: unknown type {spec.get('type')!r} (one of {', '.join(sorted(TYPES))})")
    if spec.get("type") == "choice" and not (spec.get("choices") or spec.get("choices_from")):
        problems.append(f"field {spec.get('name')!r}: a choice needs choices or choices_from")
    labels = spec.get("labels")
    if labels is not None and not (isinstance(labels, dict) and spec.get("type") in ("choice", "list")
                                   and all(isinstance(v, str) for v in labels.values())):
        problems.append(f"field {spec.get('name')!r}: labels are a choice's words, e.g. {{ soon = \"This week\" }}")
    if "lines_for" in spec and not (spec.get("type") == "list" and isinstance(spec["lines_for"], str) and spec["lines_for"].strip()
                                    and not spec.get("choices") and not spec.get("choices_from")):
        problems.append(f"field {spec.get('name')!r}: lines_for is for a list without choices, and names the list the step reads whose "
                        f"names each take a line, e.g. \"provider:rooms.names\"")
    empty = spec.get("empty")
    if empty is not None and not (isinstance(empty, str) and empty.strip() and len(empty) <= 60
                                  and spec.get("type") == "choice"):
        problems.append(f"field {spec.get('name')!r}: empty is a few words (at most 60) for what leaving a choice "
                        f"empty means, e.g. \"Left unplaced\"")
    makes = spec.get("makes")
    if makes is not None and not (isinstance(makes, str) and makes and spec.get("type") == "reference"):
        problems.append(f"field {spec.get('name')!r}: makes is for a reference input naming a place: the id of the record type "
                        f"the work keeps there")
    roles = spec.get("roles")
    if roles is not None and not (isinstance(roles, list) and roles and all(isinstance(r, str) for r in roles)
                                  and spec.get("type") == "member"):
        problems.append(f"field {spec.get('name')!r}: roles is for a member field: a list of group ids, e.g. "
                        f"[\"lead\"] (only someone holding one of them may be picked)")
    agents = spec.get("agents")
    if agents is not None and not (isinstance(agents, bool) and spec.get("type") == "member"):
        problems.append(f"field {spec.get('name')!r}: agents = true is for a member field (an agent may be chosen "
                        f"for it, not only a person)")
    same = spec.get("same")
    if same is not None and not (isinstance(same, str) and same.strip() and spec.get("type") == "reference"):
        problems.append(f"field {spec.get('name')!r}: same is for a reference input: the name of a field the workflow's "
                        f"record and the records it takes share, e.g. \"site\" (only one of the record's own "
                        f"site may be picked)")
    outs = spec.get("outcomes")
    if outs is not None and not (isinstance(outs, list) and outs and all(isinstance(o, str) and o for o in outs)):
        problems.append(f"field {spec.get('name')!r}: outcomes lists the ways its task ends that ask it, e.g. "
                        f"[\"reached\"] (on a workflow written as states and edges, edge ids)")
    scale = spec.get("scale")
    if spec.get("type") == "decimal":
        if isinstance(scale, bool) or not isinstance(scale, int) or not 0 <= scale <= decimals.MAX_SCALE:
            problems.append(f"field {spec.get('name')!r}: a decimal keeps a set number of places: scale = 2 (0 to "
                            f"{decimals.MAX_SCALE})")
    elif scale is not None:
        problems.append(f"field {spec.get('name')!r}: scale is for a decimal")
    return problems


def check_output_spec(spec) -> list[str]:
    """The problems in one declared output of an action: a field of :func:`check_spec`, or a table with its ``columns``."""
    if not isinstance(spec, dict) or spec.get("type") != "table":
        return check_spec(spec)
    name = spec.get("name")
    problems = check_spec({**spec, "type": "string"})
    cols = spec.get("columns")
    if not (isinstance(cols, list) and 0 < len(cols) <= TABLE_MAX_COLUMNS and all(isinstance(c, dict) for c in cols)):
        return problems + [f"field {name!r}: a table names its columns, from 1 to {TABLE_MAX_COLUMNS} of them, e.g. "
                           f"[{{\"name\": \"ref\", \"type\": \"string\"}}]"]
    for c in cols:
        problems += [p.replace("field ", f"field {name!r}: column ", 1) for p in check_spec(c)]
        if c.get("type", "string") not in TABLE_COLUMNS:
            problems.append(f"field {name!r}: a column is one of {', '.join(TABLE_COLUMNS)}, not {c.get('type')!r}")
        if c.get("choices_from"):
            problems.append(f"field {name!r}: a column names its choices")
    names = [str(c.get("name")) for c in cols]
    return problems + [f"field {name!r}: two columns are called {n}" for n in dict.fromkeys(names) if names.count(n) > 1]


def normalize_output(spec: dict) -> dict:
    """:func:`normalize` for an action's output: a table keeps its columns, a text cell as long as a part an action shows."""
    f = normalize(spec)
    if f["type"] == "table":
        f["columns"] = [{**({"max_length": TABLE_MAX_CELL} if c.get("type") == "text" else {}), **c} for c in spec["columns"]]
        f["columns"] = [normalize(c) for c in f["columns"]]
    return f


def _rows(f: dict, rows, ctx: dict) -> list[dict]:
    """A table's rows, each cell checked as its column says. Raises FieldError."""
    label = f["label"]
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise FieldError([f"{label}: expected rows (a list of {{column: value}})"])
    if len(rows) > TABLE_MAX_ROWS:
        raise FieldError([f"{label}: at most {TABLE_MAX_ROWS} rows"])
    names = {c["name"] for c in f["columns"]}
    out = []
    for i, row in enumerate(rows, 1):
        if extra := sorted(str(k) for k in row if k not in names):
            raise FieldError([f"{label}, row {i}: {', '.join(extra)[:80]} is not a column"])
        if any(isinstance(v, (dict, list)) for v in row.values()):
            raise FieldError([f"{label}, row {i}: a cell holds one plain value"])
        try:
            out.append(coerce(f["columns"], row, ctx))
        except FieldError as exc:
            raise FieldError([f"{label}, row {i}: {p}" for p in exc.problems]) from None
    return out


# the types only an action's parameter has: ``object`` (a table of name = value), ``ref`` (a record's reference,
# ``Type/id``), ``json`` (any value), and ``record`` (core 1.313): one record, which the editor finds by its key or title.
# ``of`` says of which types (one or a list; ``"*"``: any), ``where`` (``nova/expr.py``, over ``record`` and ``me``) and
# ``offer`` (a name in the part's ``OFFERS``) which of them are offered, ``by_name`` that the action also takes words for
# it (a key, a title), ``exact`` that a value written out is ``Type/id``, as a ``ref``'s is. ``rows`` (core 1.313): a table
# the editor draws as rows, ``columns`` (each ``name``, ``label``, ``type``: choice, string or text, ``required``), ``key``
# the column whose value names the row's entry, ``value`` the column that is the whole entry where there is no other,
# ``fields_of`` the sibling ``record`` parameter whose fields the key column offers
PARAM_ONLY_TYPES = {"object", "ref", "json", "record", "rows"}
PARAM_TYPES = TYPES | PARAM_ONLY_TYPES


def check_param_spec(spec) -> list[str]:
    """The problems in one declared parameter of an action (a field spec of :func:`check_spec`, whose type may also be
    ``object``, ``ref`` or ``json``); [] when it reads."""
    if not isinstance(spec, dict):
        return [f"a parameter is a table with a name, e.g. {{\"name\": \"to\", \"type\": \"string\"}}, not {spec!r}"]
    name = spec.get("name")
    type_ = spec.get("type", "string")
    if type_ in PARAM_ONLY_TYPES:
        problems = check_spec({**spec, "type": "string"})
        if spec.get("choices"):
            problems.append(f"field {name!r}: choices are for a choice")
        if type_ == "record":
            problems += _record_spec(name, spec)
        if type_ == "rows":
            problems += _rows_spec(name, spec)
    else:
        problems = check_spec(spec)
    return [p.replace("field ", "parameter ", 1) for p in problems]


def _record_spec(name, spec: dict) -> list[str]:
    of = spec.get("of")
    of = [of] if isinstance(of, str) else of
    problems = []
    if not (isinstance(of, list) and of and all(isinstance(t, str) and t for t in of)):
        problems.append(f"field {name!r}: a record says of which type (of), one or a list, or \"*\" for any")
    if spec.get("where"):
        try:
            expr.check(str(spec["where"]), reader=True)
        except expr.ExprError as exc:
            problems.append(f"field {name!r}: where: {exc}")
    return problems


def _rows_spec(name, spec: dict) -> list[str]:
    cols = spec.get("columns")
    if not (isinstance(cols, list) and cols and all(isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"]
                                                   and c.get("type", "string") in ("choice", "string", "text") for c in cols)):
        return [f"field {name!r}: rows have columns, each a name and a type: choice, string or text"]
    names = [c["name"] for c in cols]
    problems = []
    if len(set(names)) != len(names):
        problems.append(f"field {name!r}: a column twice")
    if spec.get("key") not in names:
        problems.append(f"field {name!r}: key names the column that names each row")
    if spec.get("value") is not None and (spec["value"] not in names or spec["value"] == spec.get("key") or len(names) != 2):
        problems.append(f"field {name!r}: value names the one column beside the key")
    return problems


def rows_shape(spec: dict) -> dict:
    """How a table of rows is written out: an object by the key column, each entry the value column, or the other columns."""
    key, value = spec.get("key"), spec.get("value")
    columns = [c for c in spec.get("columns") or () if c["name"] != key]
    said = {c["name"]: f"<{'|'.join(map(str, c['choices'])) if c.get('choices') else c.get('label') or c['name']}"
                       f"{'' if c.get('required') else ', if any'}>" for c in columns}
    return {f"<{_column(spec, key)}>": said.get(value, "<words>") if value else said}


def _rows_problem(spec: dict, value) -> str | None:
    """Why a table written out is not one of the parameter's rows: a row with no key, or one that lacks what it needs. What a
    row holds that the columns don't say is left to the action."""
    name, label = spec.get("name"), spec.get("label") or spec.get("name")
    if not isinstance(value, dict):
        return (f"its parameter {name!r} is a table of rows, written as an object such as {json.dumps(rows_shape(spec), ensure_ascii=False)}, "
                f"not {value!r}")
    for key, row in value.items():
        if not str(key).strip():
            return f"its parameter {name!r}: a row of {label} says no {_column(spec, spec.get('key'))}"
        if isinstance(row, dict) and not spec.get("value"):
            for c in spec.get("columns") or ():
                if c.get("required") and c["name"] != spec.get("key") and not str(row.get(c["name"]) or "").strip():
                    return f"its parameter {name!r}: the row {key!r} of {label} says no {c.get('label') or c['name']}"
    return None


def _column(spec: dict, name) -> str:
    return next((c.get("label") or c["name"] for c in spec.get("columns") or () if c["name"] == name), str(name)).lower()


def _ref_ok(v) -> bool:
    """A record's name as text, or as a reference field holds it (``{"reference": "Type/id"}``, read the same): none, or ``Type/id``."""
    return isinstance(v, str) and (not v or bool(REF.fullmatch(v)))


def param_literal_problem(spec: dict, value) -> str | None:
    """Why a literal ``value`` is not of the parameter's type (in words), or None when it is. A text holding ``{{`` is
    filled in when the step runs, so it is not judged."""
    if isinstance(value, str) and "{{" in value:
        return None
    type_ = spec.get("type", "string")
    if type_ == "record":
        said = value["reference"] if isinstance(value, dict) and "reference" in value else value
        if _ref_ok(said) if spec.get("exact") else isinstance(said, str):
            return None
        return f"{spec.get('name')} is a record's reference such as Type/id, not {value!r}"
    if type_ == "rows":
        return _rows_problem(spec, value)
    ok = {
        "text": isinstance(value, str), "string": isinstance(value, str), "member": isinstance(value, str),
        "date": isinstance(value, str), "datetime": isinstance(value, str),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "decimal": isinstance(value, (int, float, str)) and not isinstance(value, bool),
        "boolean": isinstance(value, bool), "list": isinstance(value, list),
        "choice": isinstance(value, str) and (not spec.get("choices") or value in spec["choices"]),
        "reference": isinstance(value, str), "object": isinstance(value, dict),
        "ref": _ref_ok(value["reference"] if isinstance(value, dict) and "reference" in value else value), "json": True,
    }.get(type_, True)
    if ok:
        return None
    want = {"object": "a table of name = value", "ref": "a record's reference such as Type/id", "list": "a list",
            "boolean": "true or false", "number": "a number", "decimal": "a number or exact text such as \"1.50\"",
            "choice": f"one of {', '.join(map(str, spec.get('choices') or []))}"}.get(type_, "text")
    return f"{spec.get('name')} is {want}, not {value!r}"


def given_problem(spec: dict, value) -> str | None:
    """Why the run would refuse a literal ``value`` for an own action's parameter (in words), or None: judged by
    :func:`coerce`, as the run judges it, so what it would take ("5" for a number) is not refused here. A value that holds
    ``{{`` is filled in when the step runs, and a choice whose list the run holds is judged there."""
    if "{{" in str(value) or spec.get("choices_from"):
        return None
    try:
        coerce([spec], {spec["name"]: value})
    except FieldError as exc:
        return "; ".join(exc.problems)
    return None


MAX_FROM_RUN = 200  # the fields a task asks from what its run holds (``fields_from``), at most


def from_run(value) -> list[dict]:
    """The fields a task asks that its run holds (a step's ``fields_from``: what an earlier step or action wrote, such as
    a document's own fill-in fields): each spec :func:`check_spec` takes, normalized, the first of each name, at most
    :data:`MAX_FROM_RUN`; one that is not a field (or is named ``outcome``, the way a task ended) is left out. [] when the
    run holds no list of them, and the task asks what it is written to."""
    if not isinstance(value, list):
        return []
    out, seen = [], {"outcome"}
    for spec in value[:MAX_FROM_RUN]:
        if isinstance(spec, dict) and not check_spec(spec) and spec["name"] not in seen:
            seen.add(spec["name"])
            out.append(normalize(spec))
    return out


def choices_for(field: dict, ctx: dict) -> list | None:
    if field.get("choices"):
        return list(field["choices"])
    if field.get("choices_from"):
        found = lookup(ctx, field["choices_from"]) or []
        return [c["value"] if isinstance(c, dict) and "value" in c else c for c in found]
    return None


def blank(v) -> bool:
    """Whether ``v`` says nothing: nothing, an empty list, or text of only spaces."""
    return (v.strip() if isinstance(v, str) else v) in (None, "", [])


def asked(field: dict, outcome) -> bool:
    """Whether a task's answer that ends with ``outcome`` asks this field: always, unless the field names the
    outcomes it is for (``outcomes``: why, only when a call was not reached). One not asked is neither required nor
    taken."""
    return field.get("outcomes") is None or outcome in field["outcomes"]


def canonical(value, allowed: list) -> str:
    """``value`` as the field's own list writes it, when it differs only in case or in spaces at either end and
    exactly one allowed value matches so (two that differ only in case: only the exact one matches); else as it is."""
    value = str(value)
    names = [str(a) for a in allowed]
    if value in names:
        return value
    like = [a for a in names if a.strip().casefold() == value.strip().casefold()]
    return like[0] if len(set(like)) == 1 else value


def coerce(fields: list[dict], raw: dict, ctx: dict | None = None, *, model: bool = False) -> dict:
    """Coerce and validate ``raw`` against ``fields``. Raises FieldError listing every problem. A field the answer's
    ``outcome`` does not ask (``asked``) is left empty, whatever was sent for it. ``model``: ``raw`` is a model's
    answer, whose structured output may change the case of a value it chooses (Claude's does) or add spaces: a value
    that differs from one allowed only so is taken as that one (:func:`canonical`). A person's value is taken as typed."""
    ctx = ctx or {}
    out, problems, tabled = {}, [], 0
    for f in fields:
        name, typ = f["name"], f["type"]
        if not asked(f, out.get("outcome", raw.get("outcome"))):
            out[name] = [] if typ in ("list", "table") else None
            continue
        val = raw.get(name, f.get("default"))
        if blank(val) and typ != "boolean":
            if f.get("required"):
                problems.append(f"{f['label']} is required")
            out[name] = [] if typ in ("list", "table") else None
            continue
        try:
            if typ in ("text", "string", "member"):
                # an answer that should be JSON written as text may come as the object itself: its JSON, not Python's words for it
                val = json.dumps(val, ensure_ascii=False) if typ == "text" and isinstance(val, dict) else str(val).strip()
                if typ == "string" and "\n" in val:
                    val = " ".join(val.split())
                limit = f.get("max_length") or (20000 if typ == "text" else 500)
                if len(val) > limit:
                    problems.append(f"{f['label']} is longer than {limit} characters")
            elif typ == "number":
                val = float(val)
                if val.is_integer():
                    val = int(val)
                if "min" in f and val < f["min"]:
                    problems.append(f"{f['label']} is below {f['min']}")
                if "max" in f and val > f["max"]:
                    problems.append(f"{f['label']} is above {f['max']}")
            elif typ == "decimal":  # exact, at its places: an answer of 12.345 at 2 places is 12.35
                try:
                    val = decimals.to_decimal(val, f.get("scale", 2))
                except ValueError:
                    problems.append(f"{f['label']}: expected a number like {decimals.example(f.get('scale', 2))}")
                    continue
                if f.get("min") is not None and val < decimals.to_decimal(f["min"]):
                    problems.append(f"{f['label']} is below {f['min']}")
                if f.get("max") is not None and val > decimals.to_decimal(f["max"]):
                    problems.append(f"{f['label']} is above {f['max']}")
            elif typ == "boolean":
                val = val if isinstance(val, bool) else str(val).lower() in ("1", "true", "yes", "on")
            elif typ == "list":
                if isinstance(val, str):  # typed as text: one item to a line, and a line may hold commas
                    val = [v.strip() for v in val.splitlines() if v.strip()]
                val = [str(v).strip() for v in val if str(v).strip()]
            elif typ == "table":
                try:
                    val = _rows(f, val, ctx)
                except FieldError as exc:
                    problems += exc.problems
                    continue
                tabled += sum(len(k) + len(str(v)) for row in val for k, v in row.items() if v is not None)
                if tabled > TABLE_MAX_ALL:
                    problems.append(f"{f['label']}: the answer's tables hold more than {TABLE_MAX_ALL:,} characters")
            elif typ == "date":
                val = date.fromisoformat(str(val)[:10]).isoformat()
            elif typ == "datetime":
                val = datetime.fromisoformat(str(val).replace("Z", "+00:00")).isoformat()
            elif typ == "choice":
                val = str(val)
            elif typ == "reference":  # Type/id; that it exists, is a target and is about the run's record: Engine
                val = str(val).strip()
                if not REF.fullmatch(val):
                    problems.append(f"{f['label']}: {val[:40]!r} is not a record (Type/id)")
                    continue
            allowed = choices_for(f, ctx)
            if allowed is not None:
                if model:
                    val = [canonical(v, allowed) for v in val] if isinstance(val, list) else canonical(val, allowed)
                vals = val if isinstance(val, list) else [val]
                bad = [v for v in vals if v not in [str(a) for a in allowed]]
                if bad:
                    problems.append(f"{f['label']}: {', '.join(map(str, bad))} is not one of the allowed values")
        except (TypeError, ValueError):
            problems.append(f"{f['label']}: {str(val)[:40]!r} is not a valid {typ}")
            continue
        if f.get("required") and typ in ("list", "table") and not val:  # a list of only blank lines says nothing
            problems.append(f"{f['label']} is required")
        out[name] = val
    if problems:
        raise FieldError(problems)
    return out


def json_schema(fields: list[dict], ctx: dict | None = None) -> dict:
    """A JSON Schema for the fields, given to models that support structured output."""
    props, required = {}, []
    for f in fields:
        typ = f["type"]
        if typ == "number":
            p = {"type": "number"}
        elif typ == "decimal":  # a number, which a model fills (a string with a pattern it can leave empty);
            p = {"type": "number"}  # read back exactly: at most 15 digits, which a float keeps (decimals.to_decimal)
        elif typ == "boolean":
            p = {"type": "boolean"}
        elif typ == "list":
            p = {"type": "array", "items": {"type": "string"}}
        else:
            p = {"type": "string"}
        allowed = choices_for(f, ctx or {})
        if allowed is not None:
            if typ == "list":
                p["items"] = {"type": "string", "enum": [str(a) for a in allowed]}
            else:
                p["enum"] = [str(a) for a in allowed]
        if f.get("help") or f.get("outcomes"):
            p["description"] = " ".join(x for x in (f.get("help"), when_asked(f)) if x)
        props[f["name"]] = p
        if f.get("required") and f.get("outcomes") is None:  # one asked only for some outcomes may be null
            required.append(f["name"])
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


def when_asked(field: dict) -> str:
    """``(required when outcome is reached)``, for a model: a field asked only for some outcomes says which."""
    if field.get("outcomes") is None:
        return ""
    return f"({'required' if field.get('required') else 'only'} when outcome is {' or '.join(field['outcomes'])})"
