"""JSON Schemas of the definitions, for an editor to complete and check them as they are written.

``nova schema export`` writes one schema for each kind of definition (a record type, a workflow, a view, a skill, a block, a prompt,
an own action, an overlay's ``pack.json``, a module's ``module.json``, a connector's ``connector.json``, the base organization's
``base.json``, and what a module adds to another's definition) into ``docs/schema/``. A file points at one with
``"$schema": "<relative path>"``; that key is dropped where a definition is read, as ``remark`` is.

The schemas are made from the lists the checks themselves use (``schema.KEYS`` for a record type, ``states.KEYS`` for a
workflow, ``views.TOP``...), so they say what Nova accepts and cannot drift from it. A table whose keys the checks refuse
unknown ones of is ``additionalProperties: false``; one they do not check is left open, listing the keys it is known to
take. ``remark`` (text, or a list of lines) and ``$schema`` are allowed on every table. :func:`validate` checks data against
a schema as made here (the subset of JSON Schema these use), for the test that holds every shipped definition to them.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import screen_widgets
from . import pack as packmod
from . import actions, blocks, fetches, fields, gates, prompts, schema, screens, settings_forms, states, views, web_access

DRAFT = "https://json-schema.org/draft/2020-12/schema"
TEXT = {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}   # text, or its lines
ANY: dict = {}


def _table(keys, props: dict | None = None, *, closed: bool, top: bool = False, title: str = "") -> dict:
    """An object that may hold ``keys`` (each with the schema ``props`` gives it, else any), ``remark`` among them."""
    p = {k: (props or {}).get(k, ANY) for k in sorted(keys)}
    p["remark"] = TEXT
    if top:
        p["$schema"] = {"type": "string"}
    out: dict = {"type": "object", "properties": p}
    if title:
        out["title"] = title
    if closed:
        out["additionalProperties"] = False
    return out


def _list(item: dict) -> dict:
    return {"type": "array", "items": item}


def _obj(**props) -> dict:
    return _table(props, props, closed=False)


def _prose(*names: str) -> dict:
    return {n: TEXT for n in names}


# ------------------------------------------------------------------------------------------------ the record type
def _type() -> dict:
    k = schema.KEYS
    # ``drop``: a type under another drops one of its parent's moves (``schema._lifecycle_narrowed``)
    transition = _table(k["transition"], {"from": {"type": ["string", "array"]}, "label": TEXT,
                                          "drop": {"type": "boolean"}}, closed=True)
    lifecycle = _table(k["lifecycle"], {"transition": _list(transition), "final": _list({"type": "string"}),
                                        "gone": _list({"type": "string"}), "terminal": _list({"type": "string"}), "uncounted": _list({"type": "string"}),
                                        "progress": {"type": "object", "additionalProperties": {"enum": list(schema.PROGRESS)}},
                                        "edit_by": {"type": "object"}, "comment_by": {"type": "object"}, "obsolete": {"type": "object"},
                                        "drop_revision": {"type": "object"},
                                        "states": _list({"type": "string"}), "labels": {"type": "object"},
                                        "tones": {"type": "object"}}, closed=True)
    field = _table(k["field"], {"name": {"type": "string"}, "type": {"type": "string"},
                                "choices": {"type": "array"}, "help": TEXT,
                                "required": {"type": ["boolean", "string"]},
                                "scheme": {"deprecated": True, "description": "Read where a text still has it. Who may read or change a field "
                                           "is said in a permission specification."}}, closed=True)
    tab = _table(k["tab"], {"fields": _list(_entry())}, closed=True)
    screen = _table(k["screen"], {"tab": _list(tab), "fields": _list(_entry()), "on": _list({"type": "string"})},
                    closed=True)
    root = {"field": _list(field), "lifecycle": lifecycle, "screen": _list(screen),
            "screens": {"type": "object", "additionalProperties": {"type": "string"}},
            "signature": _list(_table(k["signature"], closed=True)),
            "link": _list(_table(k["link"], closed=True)), "links": {"type": "object"},
            "check": _list(_table(k["check"], {"message": TEXT}, closed=True)),
            "totals": _list(_table(k["totals"], {"label": {"type": "string"}, "measure": {"type": "string"}}, closed=True)),
            "also": {"type": "object"}, "summary": TEXT, "id": {"type": "string"}, "extends": {"type": "string"},
            "abstract": {"type": "boolean"}, "one_file": {"type": "boolean"}, "agent_drafts": {"type": "boolean"}, "space": {"type": "boolean"},
            "instead_of": {"type": "object"},
            "scheme": {"description": "The class its records go by in a step's reading (record:<class>) and in restrictions. Who may do "
                                      "what with them is said in a permission specification."}}
    out = _table(k[""], root, closed=True, top=True, title="A Nova record type")
    out["required"] = ["id"]
    return out


# ------------------------------------------------------------------------------------------------------ a workflow
def _workflow() -> dict:
    k = states.KEYS
    save = _table(k["save"], {"params": {"type": "object"}}, closed=True)
    asked = {"anyOf": [{"type": "string"}, _list(_table({"when", "screen"}, {"when": {"type": "string"}, "screen": {"type": "string"}}, closed=True))]}
    work = _table(k["work"], {"instructions": TEXT, "screen": asked, "fields": {"type": "array"}, "subtasks": {"type": "string"}, "save": save, "gates": _list({"type": "object"})}, closed=True)
    auto = _table(k["automation"], {"params": {"type": "object"}, "reads": _list({"type": "string"}), "writes": _list({"type": "string"})}, closed=True)
    signed = _table({"meaning", "by", "not_by", "covers"}, {"meaning": {"type": "string"}, "by": _list({"type": "string"}), "not_by": _list({"type": "string"}),
                                                              "covers": {"enum": ["contents"]}}, closed=True)
    signed["required"] = ["meaning", "by"]
    state = _table({"id", "label", "tone", "help", "work", "in_order", "terminal", "uncounted", "final", "edit_by", "comment_by", "in_force", "locked", "put_aside", "contents", "contents_go_on", "signatures", "remark"}, {"work": _list(work), "id": {"type": "string"}, "in_order": {"type": "boolean"}, "terminal": {"type": "boolean"}, "final": {"type": "boolean"},
                    "uncounted": {"type": "boolean"}, "within": {"type": "string"},
                    "edit_by": {"type": "object"}, "comment_by": {"type": "object"},
                    "contents": {"enum": list(states.CONTENTS)}, "contents_go_on": {"type": "boolean"}, "signatures": _list({"anyOf": [{"type": "string"}, signed]}),
                    **{k: {"type": "boolean"} for k in states.MARK_KEYS}},
                   closed=False)
    edge = _table(states.EDGE_KEYS | {"outcome", "remark"}, {"do": _list(auto), "gates": _list({"type": "object"}), "main": {"type": "boolean"},
                                                               "out_of_use": {"type": "object"}, "drop_revision": {"type": "object"},
                                                               "escalation": {"type": "boolean"}, "writes": {"type": "string"},
                                                               "screen": asked}, closed=False)
    root = {"trigger": _table(k["trigger"], closed=True),
            "start": _table(k["start"], {"do": _list(auto)}, closed=True), "state": _list(state), "edge": _list(edge),
            "summary": TEXT, "id": {"type": "string"}, "title": {"type": "string"}, "input": {"type": "array"}}
    out = _table(k["workflow"] | {"steps"}, root, closed=True, top=True, title="A Nova workflow")
    out["required"] = ["id", "title"]
    return out


def _view() -> dict:
    widget = _table(set(views.WIDGET_KEYS) | {"where", "remark"}, {"columns": {"type": "array"}, "grid": {"type": "object"}},
                    closed=False)
    out = _table(set(views.TOP) | {"widget"}, {"widget": _list(widget), "summary": TEXT, "id": {"type": "string"},
                                              "roles": _list({"type": "string"})}, closed=False, top=True,
                 title="A Nova view")
    out["required"] = ["id", "title"]
    return out


def _entry(widgets: bool = False) -> dict:
    """One entry of a screen's ``fields``: a name, or a field with its width or its place."""
    n = {"type": "integer"}
    at = {"type": "object", "properties": {k: n for k in ("x", "y", "w", "h")}, "required": ["x", "y", "w", "h"], "additionalProperties": False}
    width = {"type": "integer", "minimum": 1, "maximum": schema.SCREEN_COLUMNS}
    said = {"title": {"type": "string"}, "width": width, "at": at, "remark": TEXT, "when": {"type": "string"}}
    widget = {"type": "object", "required": ["widget", "fields"], "additionalProperties": False, "properties": {
        "widget": {"enum": ["details"]}, "fields": _list({"type": "string"}), **said}}
    listed = [{"type": "object", "required": ["widget", "type"], "additionalProperties": False, "properties": {
        "widget": {"enum": [name]}, **{k: {"type": "array"} if k == "columns" else {"type": "boolean"} if k == "descending" else
                                        {"type": "string"} for k in keys if k not in ("action", "see")}, **said}} for name, keys in screen_widgets.SAYS.items() if name != "picture"]
    listed += [{"type": "object", "required": ["widget"], "additionalProperties": False, "properties": {   # (``closed``: as one is told)
        "widget": {"enum": ["picture"]}, "picture": {"type": "string"}, "version": n, "closed": {"type": "string"}, **said}}]
    listed += [{"type": "object", "required": ["widget", "of"], "additionalProperties": False, "properties": {
        "widget": {"type": "string", "pattern": f"^{schema.VIEWER_WIDGET.pattern}$"}, "of": {"type": "string"}, **said}}]
    listed += [{"type": "object", "required": ["widget", "action"], "additionalProperties": False, "properties": {
        "widget": {"enum": ["list"]}, "action": {"type": "string"}, "empty": {"type": "string"}, "see": {"type": "string"}, **said}}]
    return {"anyOf": [{"type": "string"}, {"type": "object", "required": ["field"], "additionalProperties": False, "properties": {
        "field": {"type": "string"}, "width": width, "at": at, "remark": TEXT}}, *([widget, *listed] if widgets else [])]}


def _screen() -> dict:
    tab = _table(schema.KEYS["tab"], {"fields": _list(_entry(widgets=True))}, closed=True)
    out = _table(screens.KEYS, {"tab": _list(tab), "id": {"type": "string"}, "title": {"type": "string"}, "summary": TEXT,
                                "for": {"type": "string"}, "shows": {"type": "boolean"},
                                "as": _list({"type": "string"})},
                 closed=True, top=True, title="A Nova screen for the records of a type")
    out["required"] = ["id", "title", "tab"]
    return out


def _skill() -> dict:
    out = _table({"id", "title", "instructions", "output", "reading", "organization_rules", "check"},
                 {**_prose("instructions"), "output": {"type": "array"}, "id": {"type": "string"}, "check": {"type": "string"}}, closed=False, top=True,
                 title="A Nova skill")
    out["required"] = ["id", "instructions"]
    return out


def _prompt() -> dict:
    argument = _table(prompts.ARGUMENT_KEYS, {**_prose("summary"), "name": {"type": "string"}, "required": {"type": "boolean"}}, closed=True)
    argument["required"] = ["name"]
    out = _table(prompts.KEYS, {**_prose("summary", "prompt"), "id": {"type": "string"}, "title": {"type": "string"},
                                "argument": _list(argument)}, closed=True, top=True, title="A Nova prompt (prompts/<id>.json)")
    out["required"] = ["id", "title", "prompt"]
    return out


def _gate() -> dict:
    setting = _table(gates.SETTING_KEYS, {"name": {"type": "string"}, "type": {"enum": list(gates.SETTING_TYPES)},
                                          "of": _list({"enum": sorted(schema.FIELD_TYPES)}), "many": {"type": "boolean"},
                                          "required": {"type": "boolean"}, "choices": {"type": "array"}}, closed=True)
    out = _table(gates.KEYS, {"id": {"type": "string", "pattern": f"^{gates.ID.pattern}$"}, "title": {"type": "string"},
                              "about": {"enum": list(gates.ABOUT)}, "types": _list({"type": "string"}), "settings": _list(setting),
                              "must": {"type": "string"}, "code": {"type": "string"}, **_prose("summary", "message")},
                 closed=True, top=True, title="A Nova gate: what has to hold before a record takes a way out of a state")
    out["required"] = ["id", "title", "about", "types", "message"]
    return out


def _settings() -> dict:
    row = _table(settings_forms.FIELD_KEYS, {**_prose("help"), "name": {"type": "string", "pattern": f"^{settings_forms.ID.pattern}$"},
                                             "label": {"type": "string"}, "kind": {"enum": list(settings_forms.KINDS)},
                                             "required": {"type": "boolean"}, "choices": _list({"type": "string"}),
                                             "min": {"type": "number"}, "max": {"type": "number"}}, closed=True)
    row["required"] = ["name", "label"]
    out = _table(settings_forms.KEYS, {**_prose("summary"), "id": {"type": "string", "pattern": f"^{settings_forms.ID.pattern}$"},
                                       "title": {"type": "string"}, "field": _list(row)}, closed=True, top=True,
                 title="A Nova settings page (settings/<id>.json)")
    out["required"] = ["id", "title", "field"]
    return out


def _block() -> dict:
    out = _table({"id", "title", "runtime", "summary", "input", "output", "code", "prompt", "extends", "engine", "target", "record"},
                 {**_prose("summary", "code", "prompt"), "runtime": {"enum": list(blocks.RUNTIMES)},
                  "input": {"type": "array"}, "output": {"type": "array"}, "record": {"type": "array"}},
                 closed=False, top=True, title="A Nova block")
    out["required"] = ["id", "title", "runtime"]
    return out


def _action() -> dict:
    """An action (``nova/actions.py``): written in Nova's editor, or brought by a module as a file (``actions/<name>.json``, whose Python is in
    ``<name>.py`` beside it, so it has no ``code``). ``actions.parse`` refuses a key in ``writes`` it does not know and ignores one at the
    top, so the top is left open and ``writes`` is closed."""
    names = _list({"type": "string"})
    spec = _table(SPEC_KEYS, {"name": {"type": "string"}, "label": {"type": "string"},
                              "type": {"enum": sorted(fields.TYPES)}, "required": {"type": "boolean"},
                              "help": TEXT, "choices": {"type": "array"}}, closed=False)
    gives = {**spec, "properties": {**spec["properties"], "type": {"enum": sorted({*fields.TYPES, "table"})},
                                    "columns": {**_list({**spec, "properties": {**spec["properties"], "type": {"enum": sorted(fields.TABLE_COLUMNS)}}}),
                                                "maxItems": fields.TABLE_MAX_COLUMNS, "title": "The columns of a table"}}}
    writes = _table(actions.WRITE_KEYS, {"set": names, "create": names, "creates": {"type": "integer", "minimum": 1, "maximum": actions.MOST_CREATES}, "comment": {"type": "boolean"}, "notice": {"type": "boolean"}, "change": {"type": "object", "additionalProperties": names},
                                          "comments": names, "tells": _table({"groups", "people"}, {"groups": names, "people": names}, closed=True),
                                          "move": {"type": "object", "additionalProperties": names}}, closed=True,
                    title="What the action may write")
    out = _table({"id", "title", "record", "summary", "params", "reads", "asks", "fetches", "organization", "groups", "asks_agents", "asks_shown", "limits_from", "goes_on", "writes", "output", "settings", "outside", "code", "within", "gives", "agent_reads"},
                 {**_prose("summary", "code"), "id": {"type": "string", "pattern": f"^(?!own\\.)({actions.ID.pattern}|{actions.BROUGHT.pattern})$"},
                  "title": {"type": "string"}, "record": {"type": "string"}, "params": _list(spec),
                  "reads": {**names, "title": f"The fields of its record it is given; a file field is given as name, type and size, and its bytes by nova.file: at most "
                                              f"{actions.MAX_FILE_BYTES // 2**20} MB a file and {actions.MAX_FILES_BYTES // 2**20} MB a run, read or written"},
                  "groups": {**names, "title": "The groups whose people it may ask the names of"},
                  "asks_shown": {**names, "title": "The works whose agent's shown documents it may ask the keys of: nova.shown"},
                  "asks_agents": {**names, "title": "The works of which it may ask whether an agent here can do them: nova.agent_for"},
                  "limits_from": {**names, "title": "Spaces, as Type/id, whose limits a space it makes may take"},
                  "goes_on": {"type": "boolean", "title": "It may go on later: nova.later"},
                  "within": {"const": actions.OWN_SPACE, "title": "Of what it asks for, it is given only records of the space the work is in"},
                  "gives": {"enum": ["list"], "title": "It only gives a list: output says its columns"},
                  "agent_reads": {"type": "string", "title": "The file field of its record it stands for where agents are concerned"},
                  "outside": {"type": "string", "maxLength": 200, "title": "Of one that shows a step: what its words from outside the organization are and who wrote them"},
                  "asks": {"type": "object", "additionalProperties": {"anyOf": [names, _table({"fields", "leaves_out"}, {"fields": names, "leaves_out": {"type": "boolean"}}, closed=True)]},
                           "title": "What it may ask Nova for while it runs: record types, each with the fields it reads; with leaves_out, records of it that may not be given are left out, unsaid"},
                  "fetches": _list(_table(fetches.KEYS - {"remark"}, {"id": {"type": "string"}, "address": {"type": "string"}, "values": {"type": "object"},
                                                                      "why": {"type": "string"}}, closed=True)),
                  "organization": {**_list({"type": "string", "pattern": f"^{actions.ORGANIZATION_NAME.pattern}$"}), "maxItems": actions.MAX_ORGANIZATION,
                                   "title": "The organization's settings it is given, each group.field of a settings form"},
                  "writes": writes, "output": _list(gives), "settings": _list(spec)}, closed=False, top=True, title="A Nova action")
    out["required"] = ["id", "title", "record"]
    return out


# What a declared parameter or output field takes: ``fields.normalize`` keeps these (and it passes any other key by).
SPEC_KEYS = {"name", "label", "type", "required", "help", "choices", "choices_from", "labels", "default", "max_length", "min",
             "max", "target", "of_record", "active", "hidden", "scale", "unit", "roles", "agents", "outcomes", "empty",
             "same", "makes", "lines_for"}


# --------------------------------------------------------------------------------------- the files of a unit itself
COMMON = {"groups", "schemes", "events", "portal", "calendar", "members", "models", "internet", "shortcuts"}


def _access(keys=packmod.ACCESS_KEYS) -> dict:
    """An organization's ``access``: lists of groups (ids) for each scheme's actions, each workflow's start and exits, and the
    organization's powers (``pack.check_access`` says which groups and schemes exist)."""
    groups = _list({"type": "string"})
    return _table(keys, {k: v for k, v in {
        "lines": _list(_table(("types", "remark", *packmod.ACCESS_ACTIONS), {"types": groups, **dict.fromkeys(packmod.ACCESS_ACTIONS, groups)},
                              closed=True)),
        "schemes": {"type": "object", "additionalProperties": _table(packmod.ACCESS_ACTIONS, dict.fromkeys(packmod.ACCESS_ACTIONS, groups), closed=True)},
        "workflows": {"type": "object", "additionalProperties": _table(
            {"start", "exits"}, {"start": groups, "exits": {"type": "object", "additionalProperties": groups}}, closed=True)},
        "organization": _table(packmod.ORGANIZATION_POWERS, dict.fromkeys(packmod.ORGANIZATION_POWERS, groups), closed=True)}.items() if k in keys},
        closed=True, title="Lists of groups: who may take each action")


def _pack() -> dict:
    keys = (packmod.BASE_KEYS | COMMON | {"organization", "subjects", "types", "connectors", "modules", "leave_out", "hand_over",
                                          "requires", "base", "version"})
    ids = _list({"type": "string"})
    handed = _table(packmod.HAND_OVER_KEYS, {**dict.fromkeys(packmod.HAND_OVER, ids), "schemes": ids, "to": {"type": "string"},
                                             "names": {"type": "object", "additionalProperties": {"type": "string"}}}, closed=True)
    return _table(keys, {"requires": _list({"type": "string"}), "organization": {"type": "object"},
                         "subjects": _list(_table(packmod.SUBJECT_KEYS, closed=True)),
                         "groups": {"type": "array"}, "schemes": {"type": "array"}, "access": _access(),
                         "members": {"type": "array"}, "base": {"type": "string"},
                         "hand_over": _list(handed)}, closed=False, top=True,
                  title="A Nova overlay (pack.json)")


def _module() -> dict:
    return _table(COMMON | {"module", "requires"}, {"module": _table(
        {"id", "name", "version", "requires", "requires_core", "summary", "changes", "replaces", "replaces_types",
         "hand_over", "shortcuts", "needs_groups", "starts_with", "internet", "libraries", "connectors"}, {**_prose("summary", "changes"), "id": {"type": "string"},
        "internet": _table({"search", "mcp"}, {"search": {"type": "string"}, "mcp": _list(_table(web_access.ASK_KEYS, {
            **{k: {"type": "string"} for k in ("id", "title", "about", "url", "auth_env", "auth_header")},
            "transport": {"enum": list(web_access.TRANSPORTS)}, **{k: _list({"type": "string"}) for k in ("command", "tools", "env")}}, closed=True))}, closed=True),
        "hand_over": _list(_table({"to", "types", "schemes", "remark"}, {"to": {"type": "string"}, **{
            k: {"type": "object", "additionalProperties": {"type": "string"}} for k in ("types", "schemes")}}, closed=True)),
        "starts_with": _access(("lines", "schemes", "workflows")), "libraries": _list({"type": "string"}), "connectors": _list({"type": "string"}), "needs_groups": _list(_table(
             {"id", "name", "description", "people_only", "agents_only"},
             {**_prose("description"), "id": {"type": "string"}, "name": {"type": "string"}, "people_only": {"type": "boolean"},
              "agents_only": {"type": "boolean"}}, closed=True))}, closed=False),
        "groups": {"type": "array"}, "schemes": {"type": "array"}}, closed=False, top=True,
        title="A Nova module (module.json)")


def _connector() -> dict:
    return _table(COMMON | {"connector", "needs"}, {"connector": _table(
        {"id", "name", "version", "needs", "requires_core", "summary", "settings", "editor"}, _prose("summary"), closed=False)},
        closed=False, top=True, title="A Nova connector (connector.json)")


def _base() -> dict:
    return _table(packmod.BASE_KEYS, {"base": {"type": "object"}, "requires": _list({"type": "string"})}, closed=True,
                  top=True, title="The base organization (base.json)")


def _extension() -> dict:
    """What a module adds to a type, view or workflow another part owns: lists of tables, and for a type a ``links``
    and an ``also`` table."""
    return {"type": "object", "title": "What a module adds to another part's definition (extends/<kind>/<id>.json)",
            "properties": {"remark": TEXT, "$schema": {"type": "string"}, "links": {"type": "object"},
                           "also": {"type": "object"}},
            "additionalProperties": {"type": ["array", "object"]}}


def schemas() -> dict[str, dict]:
    """``{file name: schema}`` for every kind of definition."""
    out = {"type": _type(), "workflow": _workflow(), "view": _view(), "screen": _screen(), "skill": _skill(), "block": _block(), "prompt": _prompt(),
           "action": _action(), "gate": _gate(), "settings": _settings(), "pack": _pack(), "module": _module(), "connector": _connector(), "base": _base(), "extension": _extension()}
    return {f"{name}.json": {"$schema": DRAFT, "$id": f"{name}.json", **body} for name, body in out.items()}


def export(out: Path) -> list[Path]:
    """Write the schemas into ``out`` (one ``<kind>.json`` each, in the writer's layout); returns the paths."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, body in schemas().items():
        p = out / name
        p.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n")
        written.append(p)
    return written


# ------------------------------------------------------------------------------------------------------- the check
def schema_for(path: Path) -> str | None:
    """The schema file that holds a definition file of a unit (by where it is), or None for a file that is none."""
    parts = path.parts
    if path.suffix != ".json":
        return None
    if path.stem in ("pack", "module", "connector", "base") and "extends" not in parts \
            and path.parent.name not in ("types", "workflows", "skills", "blocks", "actions", "views", "prompts", "gates", "screens", "settings"):
        return f"{path.stem}.json"
    if path.parent.parent.name == "extends" or (len(parts) > 2 and parts[-3] == "extends"):
        return "extension.json"
    return {"types": "type.json", "workflows": "workflow.json", "skills": "skill.json", "blocks": "block.json", "actions": "action.json", "own": "action.json",
            "views": "view.json", "prompts": "prompt.json", "gates": "gate.json", "screens": "screen.json", "settings": "settings.json", "base": "type.json"}.get(path.parent.name)


def validate(sch: dict, data, where: str = "") -> list[str]:
    """What is wrong with ``data`` against a schema made here (``type``, ``properties``, ``additionalProperties``,
    ``items``, ``required``, ``enum``, ``pattern``, ``anyOf``): a list of sentences, empty when it fits."""
    out: list[str] = []
    at = where or "the file"
    if "anyOf" in sch and not any(not validate(s, data, where) for s in sch["anyOf"]):
        return [f"{at}: matches none of the allowed forms"]
    t = sch.get("type")
    kinds = [t] if isinstance(t, str) else list(t or [])
    names = {"object": dict, "array": list, "string": str, "boolean": bool, "number": (int, float), "integer": int}
    if kinds and not any(isinstance(data, names[k]) and not (k in ("number", "integer") and isinstance(data, bool))
                         for k in kinds):
        return [f"{at}: should be {' or '.join(kinds)}"]
    if "pattern" in sch and isinstance(data, str) and not re.search(sch["pattern"], data):
        out.append(f"{at}: should match {sch['pattern']}")
    if "enum" in sch and data not in sch["enum"]:
        out.append(f"{at}: should be one of {', '.join(map(str, sch['enum']))}")
    if isinstance(data, dict):
        props = sch.get("properties", {})
        for k in sch.get("required", []):
            if k not in data:
                out.append(f"{at}: {k} is required")
        for k, v in data.items():
            here = f"{where}.{k}" if where else k
            if k in props:
                out += validate(props[k], v, here)
            elif sch.get("additionalProperties") is False:
                out.append(f"{at}: {k} is not a key it takes")
            elif isinstance(sch.get("additionalProperties"), dict):
                out += validate(sch["additionalProperties"], v, here)
    if isinstance(data, list) and "items" in sch:
        for i, v in enumerate(data):
            out += validate(sch["items"], v, f"{where}[{i}]")
    return out
