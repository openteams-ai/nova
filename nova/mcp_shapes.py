"""How each kind of definition is written, in words and by one small example, for a chat that has nothing to copy (#790). The
schema of ``nova/schema_export.py`` lists the keys a definition may hold; most of them say nothing of what goes in them. This is
what ``read_definition`` without an id adds to it: the keys a first draft needs. It decides nothing: every change is checked as
ever, and a key left out of here is still accepted."""
from __future__ import annotations

import json

from . import blocks, fields, schema, settings_forms, specifications, workflows

TYPE = (
    ["A record type says its fields. Its states are said by a workflow, and who may do what with its records by a permission specification.",
     f"Each field: name, label, type (one of {', '.join(sorted(schema.FIELD_TYPES))}; left out: string), required, help, max_length.",
     "choice: choices [..]. reference: target [type ids]. table: column [fields]. Several values: list true. Written by a workflow alone: by \"workflow\". "
     "Shown only sometimes: show, a condition over record (show false: never).",
     "extends \"Record\". label, plural. title: how a record is named, \"{title}\". key: letters its records are numbered with (\"ITEM\"), or "
     "{\"from\": \"owner\"} to take them from what keeps it: a type among its owners has a field with key_code true (with made_from \"name\" it is made "
     "from the name when left empty; max_length 8).",
     "owner: the type or types that keep each record (\"<space>\", or [\"<space>\", the type itself] for one under another). Records under one another: "
     "parent \"owned_by\". hidden true: found only on its owner's page, and it is not listed in a record specification.",
     "due: the date field it is due by. workflow {\"id\": ..}: the one new records start, where the space names none. Put that workflow in the same proposal.",
     "A new reference to a heading a record is listed under: rel \"section\", section true, same \"owned_by\".",
     "To add a field to a type that is there, use ops add_field; for keys it does not take (by, show, key_code, made_from) use edits."],
    {"id": "Item", "extends": "Record", "owner": ["<space>"], "key": "ITEM", "label": "Item", "plural": "Items", "title": "{title}",
     "workflow": {"id": "item-way"},
     "field": [{"name": "title", "label": "Title", "required": True, "max_length": 200}, {"name": "due", "label": "Due", "type": "date"}],
     "due": "due"})

WORKFLOW = (
    [f"A workflow is its record type's states and the ways between them. record: the type. start {{\"to\": state}}: where a new record is.",
     "state: id, label, tone (waiting, active, attention, done or ended), terminal true where the work is finished, uncounted true for work that "
     "will not be done, work [..] while a record is there.",
     f"work: id, title, kind ({', '.join(workflows.KINDS)}). A task for whoever has the record: assign_to \"{{{{record.meta.assignee}}}}\"; add "
     "from_their_chat true to let their chat finish it. A state with one way on and a task for people says gates [{\"gate\": \"a-person\"}] on the work. A signed decision: kind gate, signer \"person\", meaning (what the signature says), "
     "unsigned [edge ids not signed], say_why [edge ids that need a reason].",
     "edge: id, label, from, to. gates: rules that must hold, each {\"gate\": id, ..its settings} (read_definition kind gate with an id for its "
     "settings, list_definitions kind gate for the ids). stamp [field]: who took the way. do [{id, title, action, params}]: what then happens "
     "(each id once in the workflow).",
     "A workflow the clock starts: trigger {\"schedule\": \"daily 06:30\" (or hourly, every 2h, weekdays 07:00, weekly mon 08:00, monthly 1 09:00), "
     "\"for_each\": type, \"where\": condition over record and run.today}, start {\"label\": .., \"do\": [{id, title, action}]}, no states.",
     "An action of the organization is named \"own.<its id>\". Who may take a way is said by the permission specification's move."],
    {"id": "item-way", "title": "Item", "record": "Item", "start": {"to": "open"},
     "state": [{"id": "open", "label": "Open", "tone": "waiting",
                "work": [{"id": "do", "title": "Do it", "kind": "task", "assign_to": "{{record.meta.assignee}}",
                          "gates": [{"gate": "a-person"}]}]},
               {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
     "edge": [{"id": "finish", "label": "Done", "from": "open", "to": "done", "gates": [{"gate": "under-finished"}]},
              {"id": "reopen", "label": "Reopen", "from": "done", "to": "open"}]})

ACTION = (
    ["An action is what it may read and write, and Python in code: def run(input) returning a dict. Nothing runs it before it is approved.",
     "record: the type it works on. reads [fields]. writes: set [fields of its record], notice true (tell whoever has it), create [types], comment true.",
     "input has record (ref, key, type, state, finished, fields), today, now, params, settings. Return any of: set {field: value}, "
     "notice {text: [..words and {\"key\": ref}], urgent}, output {..the outputs named}."],
    {"id": "mark-seen", "title": "Mark as seen", "record": "Item", "reads": ["due"], "writes": {"notice": True},
     "code": "def run(input):\n    task = input['record']\n    return {'notice': {'text': [{'key': task['ref']}, ' was looked at']}}\n"})

VIEW = (
    ["A view is a title and widgets. Saving it puts it in force at once. A view of a space lists what is kept there (source records).",
     "widget: title, kind (count, table, list, board, chart, line, tree, timeline, calendar), source \"records\", type, where (a condition over "
     "record and today), columns [field names], sort, descending, group_by (board and chart; a state is \"status\").",
     "In a condition of a view, a state of a workflow is \"<workflow>/<state>\", as records give it: record.status == \"item-way/open\"."],
    {"id": "open-items", "title": "Open items", "widget": [{"kind": "table", "title": "Open", "source": "records", "type": "Item",
                                                            "columns": ["title", "due"], "sort": "due"}]})

_ANSWERS = f"[{{name, type ({', '.join(sorted(fields.TYPES))}), label, required, help; choice: choices [..]}}]"

SKILL = (
    ["A skill is what an agent is told to do and the shape of its answer. A workflow's task names it (skill: its id).",
     f"instructions: what to do, in words. output {_ANSWERS}. check: the id of an action that checks the answer."],
    {"id": "item-summary", "title": "Summarise an item", "instructions": "Read the record and say in two sentences what is asked.",
     "output": [{"name": "summary", "label": "Summary", "type": "text", "required": True}]})

BLOCK = (
    ["A block is one step a workflow can reuse (block: its id), with what it is given and what it answers. It has no use until approved.",
     f"runtime ({', '.join(blocks.RUNTIMES)}). python: code, def run(input) returning a dict of the outputs. prompt: prompt, with "
     "{{input.<name>}} where an input goes.",
     f"input and output {_ANSWERS}."],
    {"id": "count-words", "title": "Count words", "runtime": "python", "input": [{"name": "words", "type": "text"}],
     "output": [{"name": "count", "type": "number"}], "code": "def run(input):\n    return {'count': len(str(input['words']).split())}\n"})

GATE = (
    ["A gate is a rule that a way of a workflow asks before it is taken: edge gates [{\"gate\": id}].",
     "about \"record\" (what is moved) or \"person\" (who moves it). types: the record types it is for. must: a condition over record "
     "and run.today, and me and me.groups for a person. message: what whoever is refused reads."],
    {"id": "item-has-due", "title": "Has a due date", "about": "record", "types": ["Item"], "must": "record.due != null",
     "message": "Say when it is due first."})

SETTINGS = (
    ["A settings page is a form of the organization's own choices, read by everybody: nothing secret goes in it.",
     f"id: lower-case letters, digits and underscores. field [{{name, label, kind ({', '.join(settings_forms.KINDS)}), help, required, "
     "default; choice: choices [..]}]."],
    {"id": "item_rules", "title": "Item rules", "field": [{"name": "days", "label": "Days to do an item", "kind": "number", "default": 7}]})

SCREEN = (
    ["A screen is which fields of a record are filled in or shown, on named tabs. A screen specification or a way of a workflow names it.",
     "for: the record type. tab [{label, fields [field names]}], each field on one tab. shows true for a page that is read, not a form."],
    {"id": "item-details", "title": "Item details", "for": "Item", "tab": [{"label": "Details", "fields": ["title", "due"]}]})

WORDS = {"type": TYPE, "workflow": WORKFLOW, "action": ACTION, "view": VIEW, "skill": SKILL, "block": BLOCK, "gate": GATE,
         "settings": SETTINGS, "screen": SCREEN}

_NEW = ("A new one has the id new. A new space specification and the new specifications it names go in one call (together_with), with ids "
        "such as new:records, and name one another as {\"reference\": \"new:records\"}: no type before it.")
_SPEC = {
    specifications.SPACE: ["It names the others. A space follows one, chosen as it is made."],
    specifications.RECORDS: ["offers \"listed\" with types [{\"type\": id}], or \"every\". A hidden type is not listed: it goes with what keeps it."],
    specifications.PERMISSIONS: ["lines [{types: [ids], view, create, edit, move, delete}], each a list of groups (\"everyone\" among them) or [] for "
                                 "nobody; comment \"view\"; limit [..] or \"edit\". A type no line names is closed to everybody. Name \"<space>\" in a "
                                 "line, or nobody can open a space that follows it."],
    specifications.WORKFLOWS: ["workflows [{type, workflow}]: the workflow each type follows in the space; one not named follows its own."],
    specifications.SCREENS: ["panel: what the space's left panel lists, [{shows: heading, text}, {shows: views}, {shows: outline}, {shows: kinds}]."]}


def _named(hub, value):
    """``value`` with ``<space>`` said as the type of this organization's spaces."""
    spaces = [t for t in hub.space_types() if t not in hub.types_ruled_by_setup()]
    return json.loads(json.dumps(value).replace("<space>", spaces[0] if spaces else "<the type of a space>"))


def of(hub, kind: str) -> dict | None:
    """What to add to the schema of ``kind`` (a kind of :data:`nova.mcp_setup.KINDS`), or None."""
    if got := WORDS.get(kind):
        return _named(hub, {"writing": got[0], "example": got[1]})
    return None


def of_specification(hub, spec) -> dict:
    """The same for a kind of specification: its fields, what each takes, and Nova's standard one as the example."""
    fields = [{"name": "name", "type": "string", "required": True}, {"name": "about", "type": "text"}]
    fields += [{k: f[k] for k in ("name", "type", "required", "choices", "target", "help") if k in f} for f in spec.fields]
    return _named(hub, {"fields": fields, "writing": [*_SPEC[spec.type], _NEW,
                        "Read the one with the id standard for a whole example, and leave out its from and lists keys."]})
