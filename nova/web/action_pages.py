"""The pages of the actions that are records, whoever brought them (docs/plans/actions-editor.md, Phase C2): the list, the create form that opens a
skeleton, the code editor and the review page, under the admin area beside the block pages.

The editor is CodeMirror (``nova/web/vendor``, loaded only by these two pages) over a plain textarea: without the script
the textarea saves the same text. Autocomplete words and "Check" come from Nova (``/api/actions/words``, ``/api/actions/check``);
checking runs nothing. Saving is a proposal (``Hub.propose_action``): a different policy owner approves it on the review page."""

from __future__ import annotations

import difflib
import html
import json
import re
import textwrap

from .. import agent_reads, actions as actionsmod
from .. import remarks
from .. import provided, replaced
from .. import schema
from .. import pack as packmod
from .. import workflows as wfmod
from ..hub import Denied, Invalid, NotFound
from ..people import names_all
from . import action_rows
from . import from_file
from .draft_pages import Says
from .picker import picker
from .module_actions import said_by
from .records_pages import multipart

e = html.escape

WRITE_WORDS = actionsmod.WRITE_WORDS  # the keys an action's code returns
INPUT_KEYS = ("params", "settings", "record", "today", "now")  # what ``actions.sandbox_input`` gives the code
RECORD_KEYS = ("ref", "key", "type", "state", "finished", "fields")
ASK_WORDS = {"nova.records.one": "one record, by its address, or None", "nova.records.find": "those that match, as in find(\"Task\", {\"status\": \"open\"})",
             "nova.text": "the words of the file in a field of a record, or None",
             "nova.change": "change fields of a record, made when the action has ended: change(ref, {field: value})",
             "nova.keep": "keep where it stopped, for the next time this step runs on this record", "nova.kept": "what it kept the last time, or None",
             "nova.limited": "whether a limit on who may see holds for a record: limited(\"Report/report-3\")",
             "nova.group": "the names of the people and agents in a group the definition names (groups): group(\"manager\")",
             "nova.agent_for": "whether an agent here can do a work of the workflow, and search the web there (asks_agents): agent_for(\"dossier\")",
             "nova.shown": "the keys of the documents the agent of a work was shown (asks_shown): shown(\"draft\") gives {\"keys\", \"others\"}",
             "nova.changes": "for an action that gives a list, the tracked changes still open in the files of its record and of what the record holds, "
                             "of those the person looking may open: changes() gives [{\"ref\", \"own\", \"by\", \"agent\", \"count\"}]",
             "nova.later": "not done: run this step again in so many minutes: later(5, \"40 of 300 read\"), in a definition with goes_on"}
# every key an action's definition has: a file that says anything else is refused, so nothing stands in one that no page shows
FILE_KEYS = ("id", "title", "summary", "record", "params", "output", "settings", "reads", "organization", "asks", "writes", "fetches",
             "groups", "asks_agents", "asks_shown", "limits_from", "within", "goes_on", "outside", "gives", "refuses", "agent_reads", "code", "remark")
# what few actions say: under "More about what it may do" on the form
MORE_NAMES = (("groups", "Groups whose people it may ask the names of", "separated by commas"),
              ("asks_agents", "Workflow steps it may ask whether an agent here can do, and search the web there", "their ids, separated by commas; yes or no, never who"),
              ("asks_shown", "Workflow steps whose agent's shown documents it may ask the keys of", "their ids, separated by commas; keys only"),
              ("limits_from", "Spaces whose limits a space it makes may take", "each as Type/id, separated by commas"),
              ("outside", "Where its words from outside the organization come from", "for one that shows a step what people outside wrote: what, and who wrote it"),
              ("agent_reads", "File field it stands for where agents are concerned", "the name of one file field of its record: agents are given what this action answers, not the file"),
              ("creates", "Most records one run may make", f"a whole number from 1 to {actionsmod.MOST_CREATES}, for one that may create records; left empty, {actionsmod.MAX_CREATES}"))
MORE_TICKS = (("within", "Of what it asks for, it is given only records of the space the work is in"),
              ("goes_on", "Its step may stay open and run it again later"),
              ("gives", "It only gives a list, and changes nothing"),
              ("refuses", "It may refuse, with words the person sees: it then writes nothing, and that is no fault"))
# of "More about what it may do", what a version of a module's provider is refused for, and so is not asked of it
STAGE_WORDS = ('<p class="muted">Of the record it is shown on, it is also told whether that is where its workflow starts and, when it is shown to '
               'a person, the stage of its workflow as their page says it.</p>')
NOT_OF_A_PROVIDER = ("groups", "asks_agents", "asks_shown", "goes_on", "gives", "refuses", "agent_reads", "creates")
LINE = re.compile(r"\bline (\d+)\b")
AID = r"[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)?"   # an id in an address: the organization's own, or a module's


def skeleton(title: str, rt, fields: list[str]) -> str:
    """What a new action's code starts as: a short header, a function that reads ``input`` and returns writes that do
    nothing. The record type's field names are listed in a comment."""
    named = textwrap.fill(f"Fields of {rt.label}: {', '.join(fields) or 'none'}", 96, initial_indent="# ",
                          subsequent_indent="#   ", break_long_words=False, break_on_hyphens=False)
    return (f"# {title or 'An action'}: say here what it does, in a sentence.\n"
            f"# It works on {schema.a_an(rt.label)} record. input[\"params\"] holds its parameters and\n"
            f"# input[\"record\"][\"fields\"] the fields it reads; return what to write:\n"
            f"# \"set\" (fields to set), \"create\" (records to make), \"comment\", \"notice\" and \"output\".\n"
            f"{named}\n"
            f"def run(input):\n"
            f"    return {{\"set\": {{}}, \"comment\": None}}\n")


def marks_of(problems: list[str]) -> list[dict]:
    """The problems that name a line of the code, as ``{line, message}`` marks for the editor."""
    out = []
    for p in problems:
        m = LINE.search(p) if p.startswith("code:") else None
        if m:
            out.append({"line": int(m.group(1)), "message": p})
    return out


def words(rt, fields: list[str], params: list[str]) -> list[dict]:
    """The words the editor offers: ``input`` and its keys (``actions.sandbox_input``), the action's parameters, the
    type's fields, the write keys."""
    out = [{"label": "input", "type": "variable", "detail": "what the action is given"}]
    out += [{"label": k, "type": "property", "detail": f"input[\"{k}\"]"} for k in INPUT_KEYS]
    out += [{"label": k, "type": "property", "detail": f"input[\"record\"][\"{k}\"]"} for k in RECORD_KEYS]
    out += [{"label": p, "type": "property", "detail": "a parameter, in input[\"params\"]"} for p in params]
    out += [{"label": k, "type": "function", "detail": f"with run(input, nova): {about}"} for k, about in ASK_WORDS.items()]
    out += [{"label": f, "type": "property", "detail": f"a field of {rt.label}"} for f in fields]
    out += [{"label": k, "type": "keyword", "detail": "a write the action returns"} for k in WRITE_WORDS]
    return out


def read_files(files: list) -> dict:
    """An action's definition as data, its code under ``code``, from the files a person chose: ``add-up-deals.json`` with
    ``add-up-deals.py`` beside it, as a module ships one, or one ``.json`` that holds its code. ``files``: ``(name, type, bytes)``.
    Raises Invalid, saying what is wrong; nothing is saved."""
    def no(why, problems=()):
        raise Invalid(why, list(problems) or [why])
    named = {}
    for name, _, data in files:
        end = str(name).rpartition(".")[2].lower()
        if end not in ("json", "py"):
            no(f"{name} is not part of an action: choose its definition (a .json) and its code (a .py)")
        if end in named:
            no(f"choose one action: there are two .{end} files here")
        named[end] = (name, from_file.text_of(name, data, *(
            (actionsmod.MAX_SOURCE, "a definition") if end == "json" else (actionsmod.MAX_CODE, "the code"))))
    if "json" not in named:
        no("choose the action's definition too: the .json that says what it is called, reads and writes" if named else
           "choose an action's files: its definition (a .json) and its code (a .py)")
    name, text = named["json"]
    try:
        doc = remarks.raw(text) if remarks.is_json(text) else None
    except remarks.TextError as exc:
        no(f"{name} is {exc}")
    if not isinstance(doc, dict):
        no(f"{name} is not an action's definition: it is not a JSON object")
    from_file.right_kind(name, text, "action")
    if other := [k for k in doc if k not in FILE_KEYS]:
        no(f"{name} says {', '.join(sorted(other))}, which an action's definition has no place for: take it out. Who wrote and approved "
           f"an action, and its version, are what Nova records, never what a file says")
    if "py" in named:
        if "code" in doc:
            no(f"{name} holds code of its own, and {named['py'][0]} is code too: choose one of them")
        doc["code"] = named["py"][1]
    elif not doc.get("code"):
        no(f"choose its code too: the .py that goes with {name}")
    try:
        actionsmod.parse(json.dumps(doc))
    except wfmod.DefinitionError as exc:
        if other := [p for p in exc.problems if not p.startswith("code")]:   # what is wrong with the code is put right on the form
            no(f"{name} is not an action Nova can read", other)
    except RecursionError:
        no(f"{name} is nested too deeply")
    return doc


def code_editor_script(prefix: str, check: str, accepts: str, words: str, more: str = "") -> str:
    """The script of a page whose form holds code: CodeMirror over the textarea ``<prefix>-code`` and the button ``<prefix>-check``,
    which sends the form to ``check`` and marks the lines its answer names. ``words`` declares ``words()``, what is offered as
    the person types, and ``load()``, which is awaited first; ``more`` is the page's own (``val()`` and ``put(text)`` are the code)."""
    return ('<script>window.addEventListener("load",function(){'
            f'const t=document.getElementById("{prefix}-code"),f=document.getElementById("{prefix}-form"),'
            f's=document.getElementById("{prefix}-status"),btn=document.getElementById("{prefix}-check");'
            'let ed=null;const val=()=>ed?ed.get():t.value,put=x=>{if(ed)ed.set(x);else t.value=x};'
            f'{words}'
            'async function check(){const body={};for(const el of f.elements){if(!el.name)continue;'
            'body[el.name]=el.type==="checkbox"?el.checked:el.value}body.code=val();'
            f'try{{const r=await fetch("{check}",{{method:"POST",credentials:"same-origin",'
            'headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const j=await r.json();'
            's.textContent="";if(ed)ed.mark(j.marks||[]);'
            'const note=()=>{if(j.note){const p=document.createElement("p");p.className="muted";p.textContent=j.note;s.append(p)}};'
            f'if(j.ok){{s.innerHTML=\'<span class="loz done">ready</span> {accepts}\';note();return}}'
            'const ul=document.createElement("ul");ul.className="ed-problems";'
            'for(const p of j.problems||[]){const li=document.createElement("li");li.textContent=p;ul.append(li)}'
            'const b=document.createElement("span");b.className="loz bad";'
            'b.textContent=(j.problems||[]).length+" problem"+((j.problems||[]).length===1?"":"s");s.append(b,ul);note()}'
            'catch(x){s.textContent="Could not reach Nova to check."}}'
            'load().then(()=>{if(window.NovaCodeMirror){ed=window.NovaCodeEditor=window.NovaCodeMirror.create(t.parentNode,'
            '{doc:t.value,words:words,label:"Code (Python)"});t.hidden=true;'
            f'const box=ed.view.dom;box.id="{prefix}-editor";t.parentNode.insertBefore(box,t.nextSibling)}}}});'
            'btn.addEventListener("click",check);'
            f'f.addEventListener("submit",()=>{{t.value=val()}});{more}}});</script>')


def _comparable(then: str, now: str) -> tuple[str, str]:
    """Two texts of one action as they are compared: what one of them writes out as empty and the other leaves unsaid is the same
    action said twice (the editor writes every part, a module only what it uses), and is in neither."""
    try:
        a, b = remarks.raw(then), remarks.raw(now)
    except remarks.TextError:
        return then, now

    def level(x: dict, y: dict):
        for key in sorted(x.keys() ^ y.keys()):
            for d in (x, y):
                if key in d and d[key] in ([], {}, False, ""):
                    del d[key]
    level(a, b)
    if isinstance(a.get("writes"), dict) and isinstance(b.get("writes"), dict):
        level(a["writes"], b["writes"])   # (and no deeper: below it stand types, and one named with no field is one more it writes)
    return remarks.dumps(a), remarks.dumps(b)


def _redirect(to: str):
    from .server import Redirect
    return Redirect(to)


class ActionPages:
    def action_page_routes(self, R) -> None:
        R("GET", r"/api/actions/words", self.api_action_words)
        R("POST", r"/api/actions/check", self.api_action_check)
        R("GET", r"/actions/new", self.page_action_new)
        R("POST", r"/actions/propose", self.post_action_propose)
        R("POST", r"/actions/try", self.post_action_try)
        R("POST", r"/actions/from-file", self.post_action_from_file)
        R("GET", rf"/actions/(?P<aid>{AID})", self.page_action)
        R("GET", rf"/actions/(?P<aid>{AID})/edit", self.page_action_edit)
        R("POST", rf"/actions/(?P<aid>{AID})/(?P<ver>\d+)/(?P<verb>approve|withdraw|rollback|send|drop)",
          self.post_action_verb)
        R("GET", r"/actions/(?P<aid>[A-Za-z0-9_.\-]+)", self.page_action)   # a package's action may be keyed otherwise than a record

    # ------------------------------------------------------------------------------------------ what a person may name
    def _readable_fields(self, me, rt) -> list[str]:
        """The record type's field names an action may read, and the person may: not the lifecycle, a stamp, the number or
        a file, and none the person is not offered."""
        banned = actionsmod.unsettable(rt)
        hidden = {f["name"] for f in self.hub.fields_not_named(me, rt)}
        return [f["name"] for f in rt.fields if f["name"] not in banned and f["name"] not in hidden] if self.hub.may_name_type(me, rt.id) else []

    def _types_to_ask(self, me) -> list:
        """The record types an action may ask for, of those the person may name."""
        types = [rt for t, rt in self.hub.record_types().items()
                 if not rt.abstract and t not in self.hub.types_not_automated() and self.hub.may_name_type(me, t)]
        return self.types_to_choose(sorted(types, key=lambda t: t.label))

    def _asked_fields(self, me, rt) -> list[list[str]]:
        """``[name, label]`` of each field an action may ask for of ``rt``, of those the person is offered."""
        if not self.hub.may_name_type(me, rt.id):
            return []
        banned, hidden = actionsmod.unsettable(rt), {f["name"] for f in self.hub.fields_not_named(me, rt)}
        return [[f["name"], f.get("label") or f["name"]] for f in rt.fields
                if f["name"] not in hidden and (f["name"] not in banned or f["type"] == "attachment")]

    def _type_for(self, me, name: str):
        rt = self.hub.record_type(name) if name else None
        if rt is None or rt.abstract and not names_all(rt) or not self.hub.may_name_type(me, rt.id):
            raise NotFound(f"there is no record type {name!r} you can read")
        return rt

    # ------------------------------------------------------------------------------------------ the two API calls
    def api_action_words(self, req):
        me, q = req["me"], req["query"]
        try:
            rt = self._type_for(me, q.get("type", ""))
        except NotFound:
            return {"words": words(type("T", (), {"label": "the record"}), [], []), "fields": []}
        fields = self._readable_fields(me, rt)
        params = [p for p in q.get("params", "").split(",") if re.fullmatch(r"\w+", p)]
        return {"words": words(rt, fields, params), "fields": fields, "asked": self._asked_fields(me, rt),
                "states": [[st, rt.state_label(st)] for st in (rt.states() if rt.lifecycle else ())]}

    def api_action_check(self, req):
        """Parse and check an action, as it would be proposed; nothing is run. ``marks`` are the lines the code's problems name."""
        b = self.body_json(req)
        try:
            source = str(b["source"]) if "source" in b else self._source_of(b)
            a = self.hub.check_action(source)
            would = a.fetches_in_words()   # a check runs nothing, so it fetches nothing
            return {"ok": True, "problems": [], "marks": [],
                    **({"note": "Checking fetches nothing. Run, it may ask: " + "; ".join(would)} if would else {})}
        except Invalid as exc:
            return {"ok": False, "problems": exc.problems, "marks": marks_of(exc.problems)}

    # ------------------------------------------------------------------------------------------ the text from a form
    @staticmethod
    def _name_list(text) -> list[str]:
        return [n for n in re.split(r"[,\s]+", str(text or "")) if n]

    def _source_of(self, f: dict) -> str:
        """The action's text (JSON) from the editor's fields. The version the editor opened (``base``) is where it starts:
        what the form has no field for (a ``remark``) is kept."""
        problems, lists = [], {}
        for key, what in (("params", "parameters"), ("output", "outputs"), ("settings", "settings"), ("asks", "records it asks for"), ("change", "records it changes"), ("move", "records it moves"), ("fetches", "places it fetches from")):
            try:
                lists[key] = json.loads(f.get(key) or ("{}" if key in ("asks", "change", "move") else "[]"))
            except (ValueError, TypeError, RecursionError):
                problems.append(f"{key}: the {what} are not valid JSON")
        if problems:
            raise Invalid("the action has problems", problems)
        doc = self._base_doc(str(f.get("id", "")).strip(), f.get("base"), f.get("from_file"))
        writes = doc.get("writes") if isinstance(doc.get("writes"), dict) else {}
        tells = {k: named for k in ("groups", "people") if (named := self._name_list(f.get("tell_" + k)))}
        doc.update({"id": str(f.get("id", "")).strip(), "title": str(f.get("title", "")).strip(),
                    "summary": str(f.get("summary", "")).strip(), "record": str(f.get("record", "")).strip(),
                    "params": lists["params"], "output": lists["output"], "reads": self._name_list(f.get("reads")),
                    **({"organization": named} if (named := self._name_list(f.get("organization"))) or "organization" in doc else {}),
                    "writes": {**writes, "set": self._name_list(f.get("set")), "create": self._name_list(f.get("create")),
                               "comment": f.get("comment") in (True, "on", "true", "1"),
                               **({"notice": told} if (told := f.get("notice") in (True, "on", "true", "1")) or "notice" in writes else {}),
                               **({"comments": named} if (named := self._name_list(f.get("comments"))) or "comments" in writes else {}),
                               **({"tells": tells} if tells or "tells" in writes else {})},
                    "code": str(f.get("code", "")).replace("\r\n", "\n")})
        if "more" in f:   # the form that has these controls (an unticked box is not sent)
            said = {"groups": self._name_list(f.get("groups")), "asks_agents": self._name_list(f.get("asks_agents")),
                    "asks_shown": self._name_list(f.get("asks_shown")),
                    "limits_from": self._name_list(f.get("limits_from")),
                    "outside": str(f.get("outside") or "").strip(), "within": actionsmod.OWN_SPACE if f.get("within") else "",
                    "goes_on": bool(f.get("goes_on")), "gives": actionsmod.LIST if f.get("gives") else "",
                    "refuses": bool(f.get("refuses")), "agent_reads": str(f.get("agent_reads") or "").strip()}
            if most := str(f.get("creates") or "").strip():   # (what is no number is kept as typed, for the check to refuse)
                doc["writes"]["creates"] = int(most) if re.fullmatch(r"[0-9]{1,9}", most) else most
            else:
                doc["writes"].pop("creates", None)
            note = str(f.get("remark") or "").replace("\r\n", "\n").strip()
            if note != self._remark_words(doc):
                said["remark"] = note.split("\n") if "\n" in note else note
            for key, value in said.items():
                if value:
                    doc[key] = value
                else:
                    doc.pop(key, None)
        if "provider_gives" in f:   # the form of a version of a module's provider has it
            if told := str(f.get("provider_gives") or "").strip():
                doc["provider_gives"] = told
            else:
                doc.pop("provider_gives", None)
        for at, key in ((doc, "asks"), (doc, "settings"), (doc, "fetches"), (doc["writes"], "change"), (doc["writes"], "move")):
            if key in at or lists[key]:
                at[key] = lists[key]
        try:
            return json.dumps(doc, indent=2)
        except RecursionError:
            raise Invalid("the action has problems", ["The action is nested too deeply"]) from None

    @staticmethod
    def _remark_words(doc: dict) -> str:
        said = doc.get("remark")
        return "\n".join(map(str, said)).strip() if isinstance(said, list) else str(said or "").strip()

    def _base_doc(self, aid: str, base, from_file=None) -> dict:
        """The text of the version the editor opened, or of the file the form was filled from, as data with its remarks;
        empty for a new action."""
        if from_file:
            try:
                doc = json.loads(from_file)
            except (ValueError, TypeError, RecursionError):
                doc = None
            if not isinstance(doc, dict):
                raise Invalid("the action has problems", ["The file's definition was lost: choose the files again"])
            if other := [k for k in doc if k not in FILE_KEYS]:   # the form carries it: no more than a file may say
                raise Invalid("the action has problems", [f"{', '.join(sorted(other))}: an action's definition has no place for that"])
            return doc
        for v in self.hub.action_versions(aid) if base else []:
            if str(v["version"]) == str(base):
                return remarks.raw(v["source"])
        return {}

    # ------------------------------------------------------------------------------------------ the list
    # ------------------------------------------------------------------------------------------ create
    def page_action_new(self, req):
        q = req["query"]
        if q.get("record"):
            try:
                rt = self._type_for(req["me"], q["record"])
            except NotFound as exc:
                return self._action_new_form(req, [str(exc)])
            if not actionsmod.ID.fullmatch(q.get("id", "")):
                return self._action_new_form(req, ["id: give the action an id of lower-case letters, digits and dashes, "
                                                   "up to 48 long (a workflow step names it own.<id>)"])
            if self.hub.action_versions(q["id"]):
                return self._action_new_form(req, [f"There is already an action {q['id']!r}: edit that one."])
            title = q.get("title", "").strip() or q["id"]
            return self._action_editor(req, {"id": q["id"], "title": title, "record": rt.id, "summary": "", "params": "[]", "output": "[]",
                                             "reads": "", "set": "", "create": "", "comment": False,
                                             "code": skeleton(title, rt, self._readable_fields(req["me"], rt))}, new=True)
        return self._action_new_form(req, [])

    def _action_new_form(self, req, problems):
        me = req["me"]
        types = [rt for rt in self.hub.record_types().values() if (not rt.abstract or names_all(rt)) and self.hub.may_name_type(me, rt.id)]
        which = picker("record", self.types_to_choose(sorted(types, key=lambda t: t.label)), blank=None, required=True)
        probs = ("<div class='error'><ul>" + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        note = ("<div class='warn'>Code is written by a person: an agent does not propose an action.</div>"
                if me["kind"] != "person" else "")
        body = (f'{note}{probs}<form method="get" action="/actions/new" class="card">'
                f'<label>Name (an id)<input name="id" required pattern="[a-z][a-z0-9\\-]*" maxlength="48" '
                f'placeholder="flag-overdue"></label><label>Title<input name="title" required></label>'
                f'<label>Record type it works on{which}</label>'
                f'<button>Start writing</button></form>{self._file_form()}')
        return self.layout(req, "New action", body, crumbs=[("/actions", "Actions")])

    # ------------------------------------------------------------------------------------------ from a file
    @staticmethod
    def _file_form(aid: str = "") -> str:
        """Choosing an action's files, which fill the form. ``aid``: the action whose new version this is."""
        held = f'<input type="hidden" name="aid" value="{e(aid)}">' if aid else ""
        return from_file.card("/actions/from-file", "action", new=not aid, hidden=held).replace(
            'class="card from-file"', 'class="card from-file" id="ac-from-file"', 1)

    def post_action_from_file(self, req):
        """The files of an action, shown in the form: nothing is saved until it is proposed there, as any action is."""
        form = multipart(req)
        me, got = req["me"], form.get("file")
        aid = str(form.get("aid") or "")
        seen = {**req, "method": "GET"}   # the form is drawn as the page that opens it draws it
        if aid and not self.hub.action_versions(aid):
            raise NotFound(f"there is no action {aid!r}")
        try:
            doc = read_files([f for f in (got if isinstance(got, list) else [got]) if isinstance(f, tuple) and f[0]])
            named, record = str(doc.get("id", "")), str(doc.get("record", ""))
            if aid and named != aid:
                raise Invalid("", [f"This is the action {aid}, and the file is the action {named}: an action keeps its id"])
            if not aid and self.hub.action_versions(named):
                raise Invalid("", [f"There is already an action {named}: open it, choose Edit action, then From a file there"])
            if not aid and "." in named:
                raise Invalid("", [f"{named} is the id of a module's action: give yours an id of lower-case letters, digits and dashes"])
            try:
                self._type_for(me, record)
            except NotFound as exc:
                raise Invalid("", [f"The file's record type: {exc}"]) from None
        except Invalid as exc:
            problems = exc.problems or [str(exc)]
            if not aid:
                return self._action_new_form(seen, problems)
            v, note = self._opened(seen, aid)
            return self._action_editor(seen, v, note=note, problems=problems)
        base = self._opened(seen, aid)[0].get("base", "") if aid else ""
        v = {**self._values_written(doc, base), "from_file": json.dumps({k: x for k, x in doc.items() if k != "code"})}
        try:
            self.hub.check_action(self._source_of({**v, "more": "1", "base": ""}))
            problems = []
        except Invalid as exc:
            problems = exc.problems
        filled = "The form below is filled from your files. Nothing is saved yet: read it, then propose it."
        return self._action_editor(seen, v, new=not aid, problems=problems, filled=filled)

    # ------------------------------------------------------------------------------------------ the editor
    def _own_version_start(self, me, aid: str) -> dict:
        """What the editor opens with for a first version of a module's Python action: what the module says goes in and comes out."""
        used = replaced.uses(self.hub, aid)
        if not (self.may_read_actions(me) and self.hub.replaced(aid) and used and replaced.cannot(self.hub, aid) is None):
            raise NotFound(f"there is no action {aid!r} to make a version of")
        outputs = self.hub.pack.action_outputs[aid]
        back = ", ".join(f'"{f["name"]}": None' for f in outputs)
        code = (f"# Your version of {aid}. It stands in for the module's once approved.\n"
                f"def run(input):\n"
                f'    return {{"output": {{{back}}}}}\n')
        return {"id": aid, "title": self.human(aid.split(".")[-1]), "record": used[0][0].record or "", "reads": "", "set": "", "create": "",
                "summary": said_by(self.hub.pack.actions[aid], aid), "params": json.dumps(self.hub.pack.action_params[aid]),
                "output": json.dumps(outputs), "comment": False, "code": code}

    def _own_provider_start(self, me, aid: str, name: str) -> dict:
        """What the editor opens with for a first version of a module's data provider: an action that shows a step."""
        hub = self.hub
        used = replaced.uses(hub, aid)
        if not (self.may_read_actions(me) and used and not self._provider_bar(me, name)):
            raise NotFound(f"there is no provider {name!r} to make a version of")
        said = hub.pack.provider_gives[name]
        code = (f"# Your version of what a step is given as “{provided.words(hub, name)}”. It stands in for the module's once approved.\n"
                f"def run(input):\n"
                f'    return {{"sections": []}}\n')
        return {"id": aid, "title": self.human(name), "record": next((w.record for w, _, _ in used if w.record), said["of"][0]), "reads": "",
                "set": "", "create": "", "summary": "", "params": "[]", "output": "[]", "comment": False, "code": code,
                "provider_gives": "", "outside": (hub.pack.outside or {}).get(name, "")}

    def page_action_edit(self, req, aid):
        if (name := provided.name_of(aid)) and not self.hub.action_versions(aid):
            return self._action_editor(req, self._own_provider_start(req["me"], aid, name), new=True)
        if self.hub.replaced(aid) and not self.hub.action_versions(aid):
            return self._action_editor(req, self._own_version_start(req["me"], aid), new=True)
        v, note = self._opened(req, aid)
        return self._action_editor(req, v, note=note)

    def _opened(self, req, aid) -> tuple[dict, str]:
        """What the editor of ``aid`` opens with: the reader's draft, else what is in force; and its note."""
        versions = self.hub.action_versions(aid)
        if not versions:
            raise NotFound(f"there is no action {aid!r}")
        written, note, version = self._draft_opened(req, "action", aid)
        if written is not None:
            return self._values_written(remarks.raw(written), version), note
        try:
            row = self.hub.action(aid)[1]
        except NotFound:
            row = next(v for v in versions if v["status"] != "draft")
        return self._values_of(row), ""

    @staticmethod
    def _values_more(doc: dict) -> dict:
        given = {"provider_gives": str(doc.get("provider_gives") or "")} if provided.name_of(str(doc.get("id") or "")) else {}
        """The fields of the controls under "More about what it may do", and the notes."""
        def names(x) -> str:
            return ", ".join(map(str, x)) if isinstance(x, list) else str(x or "")
        return {**given, "groups": names(doc.get("groups")), "asks_agents": names(doc.get("asks_agents")), "asks_shown": names(doc.get("asks_shown")),
                "limits_from": names(doc.get("limits_from")), "outside": str(doc.get("outside") or ""),
                "within": bool(doc.get("within")), "goes_on": bool(doc.get("goes_on")), "gives": bool(doc.get("gives")),
                "refuses": bool(doc.get("refuses")), "agent_reads": str(doc.get("agent_reads") or ""),
                "creates": str((doc["writes"].get("creates") if isinstance(doc.get("writes"), dict) else None) or ""),
                "remark": ActionPages._remark_words(doc)}

    @staticmethod
    def _values_written(doc: dict, version: int) -> dict:
        """The editor's fields for a draft, as far as it goes: it may have mistakes that stop it being read as an action."""
        writes = doc.get("writes") if isinstance(doc.get("writes"), dict) else {}

        def names(x) -> str:
            return ", ".join(map(str, x)) if isinstance(x, list) else str(x or "")
        return {**{k: str(doc.get(k) or "") for k in ("id", "title", "record", "summary", "code")}, "base": version,
                **{k: json.dumps(doc.get(k) or []) for k in ("params", "output", "settings")}, "asks": json.dumps(doc.get("asks") or {}), "change": json.dumps(writes.get("change") or {}), "reads": names(doc.get("reads")),
                "fetches": json.dumps(doc.get("fetches") or []), "organization": names(doc.get("organization")),
                "move": json.dumps(writes.get("move") or {}), "comments": names(writes.get("comments")),
                **{f"tell_{k}": names((writes.get("tells") if isinstance(writes.get("tells"), dict) else {}).get(k)) for k in ("groups", "people")},
                "set": names(writes.get("set")), "create": names(writes.get("create")), "comment": bool(writes.get("comment")), "notice": bool(writes.get("notice")),
                **ActionPages._values_more(doc)}

    @staticmethod
    def _values_of(row) -> dict:
        """The editor's fields for a stored version. Parameters and outputs are shown as written (with their remarks)."""
        a, doc = actionsmod.parse(row["source"]), remarks.raw(row["source"])
        return {"id": a.id, "base": row["version"], "title": a.title, "record": a.record, "summary": a.summary,
                "params": json.dumps(doc.get("params") or []), "output": json.dumps(doc.get("output") or []), "settings": json.dumps(doc.get("settings") or []),
                "asks": json.dumps(doc.get("asks") or {}), "change": json.dumps(a.change), "fetches": json.dumps(doc.get("fetches") or []), "reads": ", ".join(a.reads), "organization": ", ".join(a.organization), "set": ", ".join(a.set), "create": ", ".join(a.create),
                "move": json.dumps(a.move), "comments": ", ".join(a.comments), "tell_groups": ", ".join(a.tell_groups), "tell_people": ", ".join(a.tell_people),
                "comment": a.comment, "notice": a.notice, "code": a.code, **ActionPages._values_more(doc)}

    def _action_editor(self, req, v: dict, *, new: bool = False, note: str = "", problems=(), filled: str = "", tried: str = ""):
        me = req["me"]
        rt = self.hub.record_type(v["record"])
        fields = self._readable_fields(me, rt) if rt else []
        probs = ("<div class='error'><ul>" + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        agent_note = ("<div class='warn'>Code is written by a person: an agent does not propose an action.</div>"
                      if me["kind"] != "person" else "")
        aid = v["id"]
        prov = bool(provided.name_of(aid))
        begun = self._begun(req, "action", aid)

        def text(name, label, help_=""):
            return (f'<label>{label}<input name="{name}" value="{e(str(v.get(name, "")))}">'
                    f'{f"<span class=muted>{help_}</span>" if help_ else ""}</label>')

        def tick(name, label):
            return f'<label><input type="checkbox" name="{name}"{" checked" if v.get(name) else ""}> {label}</label>'
        more = ('<input type="hidden" name="more" value="1">'
                + f'<details{" open" if any(v.get(k) for k, *_ in (*MORE_NAMES, *MORE_TICKS)) else ""}><summary>More about what it may do</summary>'
                + "".join(text(*x) for x in MORE_NAMES if not prov or x[0] not in NOT_OF_A_PROVIDER)
                + "".join(tick(*x) for x in MORE_TICKS if not prov or x[0] not in NOT_OF_A_PROVIDER) + "</details>"
                + f'<label>Notes kept in the definition (Nova does nothing with them)<textarea name="remark" rows="'
                f'{3 if v.get("remark") else 1}">{e(v.get("remark") or "")}</textarea></label>')
        said = f'<div class="flash info" role="status"><p>{e(filled)}</p></div>' if filled else ""
        held = f'<input type="hidden" name="from_file" value="{e(v["from_file"])}">' if v.get("from_file") else ""
        body = (f'<p class="muted">{self.then_approved(me, "any workflow uses it")} Check shows what Nova would refuse, and runs nothing.</p>{self._draft_said(me, "action", aid, begun)}{agent_note}{said}{probs}'
                f'{"" if new else self._file_form(aid)}'
                f'<form method="post" action="/actions/propose" class="card" id="ac-form">'
                f'<input type="hidden" name="id" value="{e(aid)}"><input type="hidden" name="record" value="{e(v["record"])}">'
                f'<input type="hidden" name="base" value="{e(str(v.get("base", "")))}">{held}{self._begun_field(begun)}'
                f'<p>Works on <b>{e(rt.label if rt else v["record"])}</b> records. In a step: <code>{e(actionsmod.key_of(aid))}</code></p>'
                f'{text("title", "Title")}{text("summary", "What it does")}'
                + (f'<p class="muted">{e(provided.cannot_reach(self.hub, name))}</p>'
                   + text("provider_gives", "What yours gives a step", "one line; its approver reads it beside the module’s")
                   if (name := provided.name_of(aid)) else "") +
                f'{text("reads", "Fields it reads", "separated by commas; the code is given these")}'
                + ("" if prov else
                   f'{text("set", "Fields it may set", "separated by commas")}'
                   f'{text("organization", "Settings of the organization it is given", "each as group.field of a settings form, separated by commas")}'
                   f'{text("create", "Records it may create", "record types, separated by commas")}'
                   f'<label><input type="checkbox" name="comment"{" checked" if v.get("comment") else ""}> It may comment on the '
                   f'record (add a parameter <code>by</code> of type <code>member</code>)</label>'
                   f'<label><input type="checkbox" name="notice"{" checked" if v.get("notice") else ""}> It may tell whoever has the record (a notice)</label>'
                   f'{text("comments", "Record types it may comment on", "separated by commas; the step that calls it names them in writes")}'
                   f'{text("tell_groups", "Groups it may tell", "separated by commas")}'
                   f'{text("tell_people", "Person fields whose people it may tell", "fields it reads, separated by commas")}'
                   + action_rows.block("settings", "Settings", 'What it is set to, which the code reads as <code>input["settings"]</code>.',
                                       "Add a setting", v.get("settings") or "[]")
                   + action_rows.block("move", "Records it may move",
                                       "Each record type, and the states it is moved to. The code answers with <code>moves</code>.",
                                       "Add a record type", v.get("move") or "{}")
                   + action_rows.block("params", "Parameters", "What the step that calls it gives it, which the code reads as <code>input[\"params\"]</code>.",
                                       "Add a parameter", v.get("params", "[]"), brought="." in aid)
                   + action_rows.block("output", "Outputs", "What it gives back to the steps after it (the code returns them as <code>output</code>).",
                                       "Add an output", v.get("output", "[]")))
                + action_rows.block("asks", "Records it may ask Nova for while it runs",
                                    "Each record type, and the fields it is given of it. The code asks through <code>run(input, nova)</code>.",
                                    "Add a record type", v.get("asks") or "{}")
                + ("" if prov else
                   action_rows.block("change", "Records it may change while it runs",
                                     "Each record type, and the fields it changes. The code changes one with <code>nova.change(ref, values)</code>.",
                                     "Add a record type", v.get("change") or "{}")
                   + action_rows.block("fetches", "Places it may fetch from",
                                       'Each with its address (https, a <code>{value}</code> only after the host) and why. The code fetches one with '
                                       '<code>nova.fetch(id)</code>, once a policy owner has approved it under Settings, Where data goes.',
                                       "Add a place", v.get("fetches") or "[]"))
                + f'{more}'
                f'<label for="ac-code">Code (Python)</label>'
                f'<textarea name="code" id="ac-code" rows="22" class="code" spellcheck="false" data-record="{e(v["record"])}">'
                f'{e(v["code"])}</textarea>'
                f'<div class="filters"><button type="button" class="secondary" id="ac-check">Check</button></div>'
                f'<div class="status" id="ac-status" role="status"></div>'
                f'{self._try_part(me, v, tried)}'
                f'<label>What changes, and why<input name="note" value="{e(note)}" required></label>'
                f'<button>Propose action</button>{self._keep_button("action")}</form>{action_rows.script(self._types_to_ask(me))}{self._editor_script()}')
        title = f"New action: {aid}" if new else f"Edit action: {aid}"
        crumbs = [("/actions", "Actions")] + ([] if new else [(f"/actions/{aid}", aid)])
        return self.layout(req, title, body, crumbs=crumbs, scripts=("codemirror.js",))

    @staticmethod
    def _editor_script() -> str:
        return code_editor_script(
            "ac", "/api/actions/check", "Nova accepts this action.",
            'let list=[];const words=()=>list,names=n=>(f.elements[n].value||"").split(/[,\\s]+/).filter(Boolean);'
            'async function load(){try{let ps=[];try{ps=JSON.parse(f.elements.params.value||"[]").map(p=>p.name).filter(Boolean)}catch(x){}'
            'const r=await fetch("/api/actions/words?type="+encodeURIComponent(t.dataset.record)+"&params="+encodeURIComponent(ps.join(",")),'
            '{credentials:"same-origin"});list=(await r.json()).words||[]}catch(x){}}')

    def _try_part(self, me, v: dict, tried: str) -> str:
        """In the editor of a version of a module's action: running it on a record before it is proposed, for whoever may approve it."""
        if replaced.of_module(self.hub, v["id"]) is None or not replaced.may_try(self.hub, me):
            return ""
        return (f'<fieldset id="try"><legend>Try it on a record</legend><p class="muted">It reads what you may read and changes nothing.</p>'
                f'<label>Record (its key, or Type/id)<input name="try_ref" value="{e(str(v.get("try_ref") or ""))}"></label>'
                f'<label>Parameters for this try (JSON)<textarea name="try_params" rows="2" class="code" spellcheck="false">'
                f'{e(str(v.get("try_params") or "{}"))}</textarea></label>'
                f'<button class="secondary" formaction="/actions/try#try" formnovalidate>Try it</button>{tried}</fieldset>')

    def post_action_try(self, req):
        f = self.form(req)
        shown, problems = "", []
        try:
            try:
                params = json.loads(f.get("try_params") or "{}")
            except (ValueError, RecursionError):
                params = None
            if not isinstance(params, dict):
                raise Invalid("Parameters for this try: a table of name and value, as JSON")
            done = replaced.try_on(self.hub, req["me"], self._source_of(f), f.get("try_ref", ""), params)
            lines = "".join(f"<dt>{e(what)}</dt><dd><code>{e(words)}</code></dd>" for what, words in replaced.in_words(done))
            missing = (f'<p class="warn">The module’s action gives back {e(", ".join(done["missing"]))}, and this try gave nothing for '
                       f'it.</p>') if done["missing"] else ""
            shown = (f'<div class="flash info" role="status"><p><b>Nothing was changed.</b> On {e(self.hub.key_of(done["ref"]) or done["ref"])}:</p>'
                     f'<dl>{lines or "<dt>It would write and give back nothing</dt>"}</dl>{missing}'
                     f'{f"<pre class=code>{e(done["log"])}</pre>" if done["log"] else ""}</div>')
        except (Invalid, actionsmod.ActionRefused) as exc:
            problems = getattr(exc, "problems", None) or [str(exc)]
            shown = f'<div class="error" role="alert"><p>{e("; ".join(problems))}</p></div>'
        return self._editor_again(req, f, [], tried=shown)

    def _editor_again(self, req, f: dict, problems, tried: str = ""):
        """The editor as it was sent, with what there is to say of it."""
        return self._action_editor(req, {**f, **{k: f.get(k) == "on" for k in ("comment", "notice", "within", "goes_on", "gives", "refuses")}, "params": f.get("params", "[]"),
                                         "set": f.get("set", "")}, new=not self.hub.action_versions(f.get("id", "")),
                                   note=f.get("note", ""), problems=problems, tried=tried)

    def post_action_propose(self, req):
        f = self.form(req)
        try:
            source = self._source_of(f)
            out = self._kept_or_proposed(req["me"], "action", source, f.get("note", ""), self._begun(req, "action", None), bool(f.get("keep")))
        except Invalid as exc:
            return self._editor_again(req, f, exc.problems)
        raise _redirect(f"/actions/{out['action_id']}#v{out['version']}")

    # ------------------------------------------------------------------------------------------ review
    def _action_body(self, a, me: dict, version: int | None = None) -> str:
        flows = actionsmod.class_flows(self.hub, a)
        said = a.writes_in_words()
        listed = ("<h3>Data it may move to other readers</h3><ul>" + "".join(f"<li>{e(x)}</li>" for x in flows["listed"])
                  + "</ul>") if flows["listed"] else ("<p class='muted'>It moves no data to other readers.</p>")
        refused = "".join(f"<div class='error'>{e(x)}</div>" for x in flows["refused"])
        asks = f"<p>While it runs it may ask Nova for {e(a.asks_in_words(self.hub))}. It is given what whoever set it going may read, and nothing the step that calls it does not name.</p>" if a.asks else ""
        if a.within and not a.asks:
            asks = f"<p>Of the records it changes: {e(actionsmod.ONLY_OWN_SPACE)}.</p>"
        given = (f"<p>It is given these of the organization's settings, as they are when it runs: {e(a.organization_in_words(self.hub))}.</p>"
                 if a.organization else "")
        files = f"<p>{e(said_files[:1].upper() + said_files[1:])}.</p>" if (said_files := a.files_in_words(self.hub)) else ""
        settings = ('<div class="section"><h2>Settings</h2><p class="muted">What it is set to. To change one, edit the action and propose it.</p><table>'
                    + "".join(f'<tr><th>{e(s["label"])}</th><td>{e(", ".join(map(str, v)) if isinstance(v := s.get("default"), list) else str(v))}</td></tr>' for s in a.settings)
                    + "</table></div>") if a.settings else ""
        places = ("<p>It may fetch from these places on the internet, each once the organization approves it on Settings, Where data goes:</p><ul>"
                  + "".join(f"<li>{e(x)}</li>" for x in a.fetches_in_words()) + "</ul>") if a.fetches else ""
        goes = f"<p>{e(actionsmod.GOES_ON[:1].upper() + actionsmod.GOES_ON[1:])}.</p>" if a.goes_on else ""
        who = f"<p>It may ask who is in {e(a.groups_in_words(self.hub))}: their names, and which of them are agents, those whoever set it going may see.</p>" if a.groups else ""
        if said_part := a.agent_reads_in_words(self.hub):
            who += f"<p>Once approved, {e(said_part)}.</p>"
        if said_active := a.active_in_words(self.hub):
            who += f"<p>It asks {e(said_active)}.</p>"
        if a.asks_changes():
            who += f"<p>It may ask {e(actionsmod.CHANGES_IN_WORDS)}.</p>"
        if a.asks_agents:
            who += f"<p>It may ask {e(a.agents_in_words())}.</p>"
        if a.asks_shown:
            who += f"<p>It may ask {e(a.shown_in_words())}.</p>"
        limited = ""
        if a.limits_from:
            try:
                meant = self.hub.spaces_in_words(self.hub.limits_from_kept(a.id, version) if version else self.hub._limits_from_settled(me, a), me)
            except Invalid as exc:
                meant = "; ".join(exc.problems)
            limited = f"<p>A space it makes may take the limits of: {e(meant)}. Or of the space it is made in.</p>"
        if any(t in self.hub.space_types() for t in a.create):   # said to whoever approves it: never a silent choice
            limited += ("<p>A space it makes gets Standard's permission, workflow and screen specifications, unless it names others. For a record "
                        "specification other than Standard it gets the workflow and screen specification written for that one, and must name one "
                        "where there are several.</p>")
        strangers = f"<p>What it shows or gives a step holds words from outside the organization: {e(a.outside)}.</p>" if a.outside else ""
        return (f'<div class="section"><h2>What it writes</h2><p>{e(said[:1].upper() + said[1:])}.</p>'
                f'<p class="muted">Reads: {e(", ".join(a.reads) or "no fields")}. '
                f'{"It stands on the page of any record" if a.gives and not a.reads else "Works on " + e(a.record) + " records"}.</p>'
                f'{STAGE_WORDS if a.gives else ""}'
                f'{asks}{who}{limited}{files}{given}{places}{goes}{strangers}'
                f'{refused}{listed}</div>'
                f'<div class="section"><h2>Parameters</h2>{self._fields_table(a.params)}</div>'
                f'<div class="section"><h2>Outputs</h2>{self._fields_table(a.output)}</div>{settings}'
                f'<div class="section"><h2>Code</h2><pre class="code">{e(a.code.strip())}</pre>'
                f'<p class="muted">SHA-256 {e(a.code_sha256)}</p></div>')

    def _stands_in(self, me: dict, aid: str, a, *, back: bool = False) -> str:
        """For whoever approves a version ``a`` of an action that a module brings: what it gives beside the module's, and the steps that
        run it in the module's place. ``back``: it is the module's own, put back. "" for any other action."""
        hub = self.hub
        body = ""
        if a and (name := provided.name_of(aid)):
            body += "".join(f"<p>{e(line)}</p>" for line in provided.said_to_approver(hub, me, a, name))
        if replaced.of_module(hub, aid):   # nobody approves those workflows again: it is judged here
            heading = ("This is the module’s own: approving it puts it back in place of yours" if back
                       else "Once approved it runs in place of the module’s here")
            body += f'<h4>{heading}</h4>{self.action_used(me, a.key if a else aid)}<p class="muted">Work under way keeps the one it began with.</p>'
        return body

    def page_action(self, req, aid):
        if (name := provided.name_of(aid)) and not self.hub.action_versions(aid):
            return self.page_provider(req, name)
        if aid in self.python_actions() and not self.hub.action_versions(aid):   # Python in a package, and no version of it here
            return self.page_python_action(req, aid)
        if not self.hub.action_versions(aid):
            raise NotFound(f"there is no action {aid!r}")
        return self.page_of_definition(req, "action", aid)

    def _module_since(self, aid: str, versions: list, active: dict) -> str:
        """Of the organization's version in force of an action that came as text: what its module has changed since, beside theirs."""
        shipped = sorted((v for v in versions if v["module"]), key=lambda v: v["version"])
        before = [v for v in shipped if v["version"] < active["version"]]
        after = [v for v in shipped if v["version"] > active["version"]]
        if not before or not after:
            return ""
        then, now = _comparable(before[-1]["source"], after[-1]["source"])
        _, mine = _comparable(before[-1]["source"], active["source"])
        return self._three_texts(f"the action {aid}", then, now, mine, False, True)

    def _action_says(self, req, aid) -> Says:
        me, hub = req["me"], self.hub
        versions = hub.action_versions(aid)
        try:
            act, active = hub.action(aid)
        except NotFound:
            act, active = None, None
        owner = me["kind"] == "person" and hub.is_policy_owner(me)
        main = []
        theirs = hub.replaced(aid)   # a module's Python, of which these are the organization's versions
        if theirs:
            name = provided.name_of(aid)
            module = provided.part_of(hub, name).providers[name] if name else hub.pack.actions[aid]
            of = (f"what the module gives a step as “{provided.words(hub, name)}” (<code>provider:{e(name)}</code>). "
                  f"{'A step is given it in that one’s place.' if act else 'The module’s own is what a step is given.'}" if name else
                  f"the module’s action <code>{e(aid)}</code>. {'It runs in its place.' if act else 'The module’s own is what runs.'}")
            main.append(f'<p>A version of yours of {of}</p><details class="section"><summary>The module’s own code</summary>'
                        f'<pre class="code">{e((packmod.code_of(module) or "").rstrip())}</pre></details>')
        if act and "." in aid and not active["module"] and (got := replaced.of_module(hub, aid)):   # the module moved on since
            main.append(self.drift_html(replaced.drift(hub, me, got[0], hub.pack.action_params, hub.pack.action_outputs, only=aid), ""))
        if act is None and replaced.not_restored(hub, aid):
            main.append('<div class="flash warning" role="status"><p>Your version did not come back with the module: its stored text is not '
                        'the text that was approved, so the module’s own is what runs. Run <code>nova verify</code>, or propose your version again.</p></div>')
        elif act is None and replaced.aside(hub, aid):
            main.append('<div class="flash warning" role="status"><p>Its module no longer has this action, so your version was retired '
                        'with it. It comes back with the action.</p></div>')
        elif act is None and theirs and any(v["status"] == "retired" for v in versions):
            main.append('<p class="muted">Work that began with a version of yours finishes with it.</p>')
        elif act is None and any(v["status"] == "retired" for v in versions):
            main.append('<div class="flash warning" role="status"><p>This action was retired: no workflow can use it now. '
                        'Work that began with it finishes with the version it began with. A policy owner can bring it back '
                        'from its versions below.</p></div>')
        if act and "." in aid and not active["module"]:
            main.append(self._module_since(aid, versions, active))
        if act:
            main.append(f'<h2>In force (v{active["version"]})</h2><p>{e(act.summary)}</p>{self._action_body(act, me, active["version"])}')
        rows, cards = [], []
        for v in versions:
            extra = ""
            if v["status"] == "draft":
                extra = self._draft_card(me, "action", v, versions)
            elif v["status"] == "proposed" and v.get("together"):   # decided on the page of all of them, not here
                extra = self._part_of_set("action", v)
            elif v["status"] == "proposed":
                # what Approve signs is this version's own code and writes, so its card shows them, whatever is in force
                refusals = []
                try:
                    pact = actionsmod.check_definition(hub, v["source"])
                except wfmod.DefinitionError as exc:
                    refusals = exc.problems
                    try:
                        pact = actionsmod.parse(v["source"])
                    except wfmod.DefinitionError:
                        pact = None
                body = "".join(f"<div class='error'>{e(p)}</div>" for p in refusals)
                if pact and (again := agent_reads.whole_again(hub, aid, pact)):
                    body += f'<div class="flash warning"><p>Once approved, {e(again)}.</p></div>'
                if pact:
                    body += (f'<p>Version {v["version"]}: <b>{e(pact.title)}</b>. {e(pact.summary)}</p>'
                             f'{self._action_body(pact, me)}{self._impact_notes(hub.action_impact_of(act, pact))}')
                body += self._stands_in(me, aid, pact, back=bool(v["module"] and active and not active["module"]))
                then, now = _comparable(active["source"] if active else "", v["source"])
                diff = "\n".join(difflib.unified_diff(then.splitlines(), now.splitlines(), "active", f"v{v['version']}", lineterm=""))
                buttons = self.decision(me, "action", v, f"/actions/{e(aid)}/{v['version']}")
                extra = (f'<div class="card">{self.from_chat_note("action", aid, v["version"], v["author"])}<h3>Before you approve</h3>{body}<details{" open" if act else ""}><summary>'
                         f'Changes to the text</summary><pre class="diff">{self._diff(diff)}</pre></details>{self.reach_note(me, [("action", aid)])}'
                         f'<div class="filters" style="margin-top:10px">{buttons}</div>{self._join_form(me, "action", v)}</div>')
            back = ""
            if owner and v["status"] == "retired":
                back = (f'<form method="post" action="/actions/{e(aid)}/{v["version"]}/rollback" class="inline">'
                        f'<button class="secondary">Propose going back to this</button></form>')
            rows.append(f'<tr id="v{v["version"]}"><td>v{v["version"]}</td><td><span class="badge {e(v["status"])}">'
                        f'{e(v["status"])}</span></td><td>{self.who(v["author"])}</td><td>{e(v["note"])}</td>'
                        f'<td>{self.who(v["approved_by"]) if v["approved_by"] else ""}</td><td>{back}</td></tr>')
            if extra:   # under the table, not in it: what is read before approving is as wide as the page, on a phone too
                cards.append(extra)
        main.append(f'<div class="section"><h2>Versions</h2><div class="tablewrap"><table><tr><th></th><th>Status</th><th>Author</th><th>Note</th>'
                    f'<th>Approved by</th><th><span class="visually-hidden">Actions</span></th></tr>{"".join(rows)}</table></div>'
                    f'{"".join(cards)}</div>')
        main.append(self.action_gates_html(aid))
        main.append(self.retire_section(req, "actions", aid, act is not None))
        return Says(act.title if act else aid, "".join(main), ("/actions", "Actions"),
                    f'<a class="btn" href="/actions/{e(aid)}/edit">Edit action</a>')

    def post_action_verb(self, req, aid, ver, verb):
        if verb == "approve":
            self.hub.approve_action(req["me"], aid, int(ver), alone=self._alone_reason(req, f := self.form(req)), comment=f.get("comment", ""))
        elif verb == "rollback":
            out = self.hub.roll_back(req["me"], "action", aid, int(ver))
            raise _redirect(f"/actions/{aid}#v{out['version']}")
        elif verb == "send":
            self.hub.send_draft(req["me"], "action", aid, int(ver), self.form(req).get("note", ""))
        elif verb == "drop":
            self.hub.drop_draft(req["me"], "action", aid, int(ver))
        else:
            self.hub.withdraw_action(req["me"], aid, int(ver), self.form(req).get("reason", ""))
        raise _redirect(f"/actions/{aid}")
