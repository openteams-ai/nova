"""How each kind of definition is written, in words and by one small example, for a chat that has nothing to copy (#790). The
schema of ``nova/schema_export.py`` lists the keys a definition may hold; most of them say nothing of what goes in them. This is
what ``read_definition`` without an id adds to it: the keys a first draft needs. It decides nothing: every change is checked as
ever, and a key left out of here is still accepted."""
from __future__ import annotations

import ast
import inspect
import json
import re
import textwrap

from . import actions as actionsmod
from . import blocks, fields, schema, settings_forms, specifications, workflows
from .engine import CORE_ACTION_DOES, CORE_ACTION_WORDS, CORE_ACTIONS, core_actions
from .catalog import DefinitionError
from .hub import NotFound

TYPE = (
    ["A record type says its fields only. Its states are said by a workflow, which workflow its records follow by the workflow specification of a "
     "space, and who may do what with them by a permission specification.",
     "Who may read or change one field is said by a permission specification, never by the type.",
     f"Each field: name, label, type (one of {', '.join(sorted(schema.FIELD_TYPES))}; left out: string), required, help, max_length.",
     "choice: choices [..]. reference: target [type ids]. table: column [fields]. Several values: list true. Written by a workflow alone: by \"workflow\". "
     "Shown only sometimes: show, a condition over record (show false: never).",
     "extends \"Record\". label, plural. title: how a record is named, \"{title}\". key: letters its records are numbered with (\"ITEM\"), or "
     "{\"from\": \"owner\"} to take them from what keeps it: a type among its owners has a field with key_code true (with made_from \"name\" it is made "
     "from the name when left empty; max_length 8).",
     "owner: the type or types that keep each record (\"<space>\", or [\"<space>\", the type itself] for one under another). Records under one another: "
     "parent \"owned_by\". hidden true: found only on its owner's page, and it is not listed in a record specification.",
     "due: the date field it is due by. A type may still carry a workflow key from before: leave it as it is, and do not write it on a new one.",
     "Do not propose a type that is there again to name a workflow: name it in the workflow specification (read_definition kind "
     "workflow-specification).",
     "A new reference to a heading a record is listed under: rel \"section\", section true, same \"owned_by\".",
     "To add a field to a type that is there, use ops add_field; for keys it does not take (by, show, key_code, made_from) use edits."],
    {"id": "Item", "extends": "Record", "owner": ["<space>"], "key": "ITEM", "label": "Item", "plural": "Items", "title": "{title}",
     "field": [{"name": "title", "label": "Title", "required": True, "max_length": 200}, {"name": "due", "label": "Due", "type": "date"}],
     "due": "due"})

WORKFLOW = (
    [f"A workflow is its record type's states and the ways between them. record: the type. start {{\"to\": state}}: where a new record is.",
     "state: id, label, tone (waiting, active, attention, done or ended), terminal true where the work is finished, uncounted true where a record "
     "is no part of how far the work above it is (it will not be done, or there is no work in it), work [..] while a record is there.",
     f"work: id, title, kind ({', '.join(workflows.KINDS)}). A task for whoever has the record: assign_to \"{{{{record.meta.assignee}}}}\"; add "
     "from_their_chat true to let their chat finish it. A state with one way on and a task for people says gates [{\"gate\": \"a-person\"}] on the work. A signed decision: kind gate, signer \"person\", meaning (what the signature says), "
     "unsigned [edge ids not signed], say_why [edge ids that need a reason]. A gate has at least two ways out. A task takes due (\"2d\"), which "
     "escalate_to needs; people_role only where an agent may do it. What an agent reads is the work's context: record.<field>, or an earlier "
     "work's or step's id.",
     "A later step reads an answer as {{<work id>.<field>}}, who did it as {{<work id>.by}} and a decision's comment as {{<work id>.comment}}.",
     "edge: id, label, from, to. gates: rules that must hold, each {\"gate\": id, ..its settings} (read_definition kind gate with an id for its "
     "settings, list_definitions kind gate for the ids). Who may take a decision is a gate on each of its ways out (in-group, for one), not on "
     "the work: work takes only a-person and not-earlier. stamp [field]: who took the way. do [{id, title, action, params}]: what then happens "
     "(each id once in the workflow).",
     "A workflow the clock starts: trigger {\"schedule\": \"daily 06:30\" (or hourly, every 2h, weekdays 07:00, weekly mon 08:00, monthly 1 09:00), "
     "\"for_each\": type, \"where\": condition over record and run.today}, start {\"label\": .., \"do\": [{id, title, action}]}, no states.",
     "The clock's run is in no space unless trigger says \"in_spaces\": true: then, with record and no for_each, one run starts in each space "
     "that uses the workflow and makes its record there, at the step start names in makes (start {\"to\", \"makes\": <step id>, \"do\": [..]}); "
     "the states are that record's. No specification need name it yet.",
     "A workflow is used only where a space's workflow specification names it for its type: say where it will be used.",
     "The actions a step may name: list_definitions kind action. What one takes and answers: read_definition kind action with its id. "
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
     "asks {type: [fields]}: records it may ask for while it runs, as def run(input, nova); {type: {fields, leaves_out: true}} leaves out, "
     "unsaid, those it may not be given. asks_agents [work ids]: it may ask nova.agent_for(work) whether an agent here can do that work. "
     "asks_shown [work ids]: it may ask nova.shown(work) the keys of the documents that work's agent was shown.",
     "input has record (ref, key, type, state, finished, fields), today, now, params, settings. Return any of: set {field: value}, "
     "notice {text: [..words and {\"key\": ref}], urgent}, output {..the outputs named}."],
    {"id": "mark-seen", "title": "Mark as seen", "record": "Item", "reads": ["due"], "writes": {"notice": True},
     "code": "def run(input):\n    task = input['record']\n    return {'notice': {'text': [{'key': task['ref']}, ' was looked at']}}\n"})

VIEW = (
    ["A view is a title and widgets. Saving it puts it in force at once. A view of a space lists what is kept there (source records).",
     "widget: title, kind (count, table, list, board, chart, line, tree, timeline, calendar), source \"records\", type, where (a condition over "
     "record and today), columns [field names], sort, descending, group_by (board and chart; a state is \"status\").",
     "where takes ==, !=, <, >, in [..], and, or, not (never && or ||). record is open: not finished.",
     "A state is written as its id or as '<workflow>/<state>'; what a record reads as its state is right to copy.",
     "Sum by stage, open ones only: {\"kind\": \"chart\", \"group_by\": \"status\", \"measure\": \"sum(amount)\", "
     "\"where\": \"record is open and record.status != 'order-way/held'\"}."],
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
     "default; choice: choices [..]; words (a list of short texts): choices [..] where they are ticked; number: min, max}]."],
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
                                 "line, or nobody can open a space that follows it.",
                                 "Where a type has work for an agent, move lists the agents' group beside the people's: \"everyone\" is every person, "
                                 "never an agent."],
    specifications.WORKFLOWS: ["workflows [{type, workflow}]: the workflow each type follows in the space; one not named follows its own.",
                              "A workflow is approved before the next version of a specification names it: the two do not go in one call. Where "
                              "records of the type are there already, what becomes of them is said by a person on the specification's page."],
    specifications.SCREENS: ["panel: what the space's left panel lists, [{shows: heading, text}, {shows: views}, {shows: outline}, {shows: kinds}].",
                            "screens [{type, action, screen}]: a line of the type Record, action beside, is a card beside the page of every record."]}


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


# -------------------------------------------------------------------------------------- the actions a step may name, but the organization's own
def step_actions(hub) -> dict:
    """Each action Nova or a module installed here brings, as a step names it, with its function."""
    pack = hub.pack
    return {a: CORE_ACTIONS[a] for a in sorted(core_actions(pack))} | dict(sorted((pack.actions if pack else {}).items()))


def _does(aid: str, fn) -> str:
    """What the action does and writes, in words: Nova's from ``CORE_ACTION_DOES``, a module's from its function's docstring."""
    if aid in CORE_ACTION_DOES:
        return CORE_ACTION_DOES[aid][0]
    first = (inspect.getdoc(fn) or "").split("\n\n")[0]
    said = " ".join(re.sub(r":\w+:`~?|``|`", "", first).split())
    return re.sub(rf"^{re.escape(aid)}[:,]\s*", "", said)


def _answers(aid: str, fn) -> list[str]:
    """The keys of what it answers: of a module's action, those of the dicts its function returns (it is read, never run)."""
    if aid in CORE_ACTION_DOES:
        return CORE_ACTION_DOES[aid][1]
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError):
        return []
    keys = [k.value for r in ast.walk(tree) if isinstance(r, ast.Return) and isinstance(r.value, ast.Dict)
            for k in r.value.keys if isinstance(k, ast.Constant)]
    return list(dict.fromkeys(keys))


def action_line(hub, aid: str, fn) -> dict:
    """Its entry in the list of actions: one line, and whose it is."""
    said = CORE_ACTION_WORDS.get(aid)
    if not said:  # the first clause of what it does, without what is in brackets
        said = re.split(r"(?<=[.;:]) ", re.sub(r"\s*\([^()]*\)", "", _does(aid, fn)))[0].rstrip(".;:")
        said = said[:1].upper() + said[1:]
    return {"id": aid, "label": said if len(said) <= 160 else said[:157] + "...", "version": None, "waiting": [],
            "from": hub.action_origin(aid) or "Nova"}


def _stands(spec: dict):
    """A value of a parameter's shape, for the example step."""
    kind, label = spec.get("type", "string"), f"<{spec.get('label') or spec['name']}>"
    if kind == "choice":
        return (spec.get("choices") or [label])[0]
    if kind == "rows":
        return fields.rows_shape(spec)
    return {"record": "{{run.record}}", "member": "{{run.started_by}}", "number": 1, "boolean": True,
            "object": {"<field>": "<value>"}}.get(kind, label)


def _example(specs: list) -> dict:
    """What the example step gives: every parameter that is needed, and the first table (else, with neither, the first object)."""
    shown = [s for s in specs if s.get("required")]
    more = next((s for s in specs if s.get("type") == "rows"), None) or (None if shown else
                                                                          next((s for s in specs if s.get("type") == "object"), None))
    return {s["name"]: _stands(s) for s in [*shown, *([more] if more and more not in shown else [])]}


# how what a step answers is read further on, said with every action
ANSWERS = ("A later step reads an answer as {{<the step's id>.<key>}}. A text that is only that placeholder keeps the value as it is (a list "
           "stays a list, a table a table), so a whole one may be passed on as a parameter; among other words it is written as text. "
           "An action of the organization's own answers the fields of its output, by their names. One of its output may be a table "
           "(a list of rows with the columns `tables` names): a later task names it in its context (<the step's id>.<key>) and may work "
           "through it a row at a time (in_parts over that entry, key a column). For a parameter written as a table of name = value, a text "
           "field of the output can hold it (run returns the object, which is kept as its JSON) where the parameter's help says that its "
           "action takes that text.")


def of_own_action(hub, aid: str, row: dict) -> dict:
    """With the text of one of the organization's actions: what its steps answer."""
    try:
        outputs = hub.action(actionsmod.id_of(aid))[0].output
    except (NotFound, DefinitionError):
        return {}
    tables = {o["name"]: [f"{c['name']} ({c['type']})" for c in o["columns"]] for o in outputs if o["type"] == "table"}
    return {"answers": [f"{{{{<the step's id>.{o['name']}}}}}" for o in outputs], **({"tables": tables} if tables else {}), "using_answers": ANSWERS}


def of_action(hub, aid: str, fn) -> dict:
    """What a step of the action is given and answers, from the parameters the workflow editor's form is drawn from."""
    specs, is_open = hub.pack.action_param_specs(aid) if hub.pack else (None, False)
    keys = ("name", "label", "type", "required", "help", "choices", "labels", "of", "columns", "key", "value")
    params = None if specs is None else [{**{k: s[k] for k in keys if k in s}, **({"written": fields.rows_shape(s)} if s.get("type") == "rows" else {})}
                                         for s in specs]
    shown = _example(specs or [])
    line = action_line(hub, aid, fn)
    answers = _answers(aid, fn)
    out = {"kind": "action", "id": aid, "from": line["from"], "does": _does(aid, fn), "params": params, "takes_other_names": is_open,
           "answers": [f"{{{{<the step's id>.{k}}}}}" for k in answers], "using_answers": ANSWERS,
           "example": {"id": "do-it", "title": line["label"], "action": aid, **({"params": shown} if shown else {})}}
    if unread := (hub.pack.unread_read if hub.pack else {}).get(aid):
        out["may_send_unread"] = unread
    return out
