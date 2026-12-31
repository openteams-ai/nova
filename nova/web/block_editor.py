"""The editor of a Python block and what its page says of the record it takes (#597, phase 5).

The code is written in the same editor as an own action's (``nova/web/action_pages.py``), its inputs and outputs beside it. Check
marks the lines Nova would refuse and runs nothing. A field picked from a record type is written into the class by Nova
(``protocols.with_field``), as the type has it. A block with no code is written as JSON (``page_block_edit``)."""

from __future__ import annotations

import html
import json

from .. import blocks as blockmod
from .. import protocols, remarks, schema, visibility
from .. import workflows as wfmod
from ..hub import Invalid, NotFound
from ..people import names_all
from .action_pages import code_editor_script, marks_of
from .picker import Choice, option

e = html.escape


class BlockEditor:
    def block_editor_routes(self, R) -> None:
        R("GET", r"/api/blocks/fields", self.api_block_fields)
        R("POST", r"/api/blocks/class", self.api_block_class)

    # ------------------------------------------------------------------------------------------ what a class may name
    def _asked_types(self, me) -> list:
        types = [rt for rt in self.hub.record_types().values() if (not rt.abstract or names_all(rt)) and self.hub.may_name_type(me, rt.id)]
        return sorted(types, key=lambda t: t.label)

    @staticmethod
    def _offered(rt) -> dict[str, protocols.Want]:
        """The fields of ``rt`` a block's class may name, as a class writes them. Not one kept in a scheme other than the type's:
        code is never given it (``Hub.block_carries``). So what is left is what everyone who may read the type may read, and
        whether this person may is asked of the type (``_asked_type``)."""
        out = {}
        for f in rt.fields:
            w = protocols.offered(f)
            if w and not visibility.taken_classes(rt, protocols.Protocol("Record", (w,)))[w.name] - {rt.scheme}:
                out[w.name] = w
        return out

    def _asked_type(self, me, name: str):
        rt = self.hub.record_type(name) if name else None
        if rt is None or rt.abstract and not names_all(rt) or not self.hub.may_name_type(me, rt.id):
            raise NotFound(f"there is no record type {name!r} you can read")
        return rt

    def _offered_to(self, me, rt) -> dict[str, protocols.Want]:
        """:meth:`_offered`, for this person: where they may not read the type's records, without the fields they are not offered."""
        offered = self._offered(rt)
        if not self.hub.may_read(me, rt.id):
            for f in self.hub.fields_not_named(me, rt):
                offered.pop(f["name"], None)
        return offered

    def api_block_fields(self, req):
        rt = self._asked_type(req["me"], req["query"].get("type", ""))
        return {"fields": [{"name": n, "label": rt.field(n).get("label") or n, "line": w.written}
                           for n, w in self._offered_to(req["me"], rt).items()]}

    def api_block_class(self, req):
        """The code with the line of one field of a record type in its class. Nothing is saved, and nothing is run."""
        b = self.body_json(req)
        want = self._offered_to(req["me"], self._asked_type(req["me"], str(b.get("type", "")))).get(str(b.get("field", "")))
        if want is None:
            raise NotFound("that record type has no such field a block may take")
        try:
            code, line = protocols.with_field(str(b.get("code", "")), want)
        except ValueError as exc:
            return {"ok": False, "problem": str(exc)}
        return {"ok": True, "code": code, "line": line}

    # ------------------------------------------------------------------------------------------ the text from the form
    def _block_source(self, f: dict) -> str:
        """The block's text (JSON) from the editor's fields. The version it opened (``base``) is where it starts: what the form
        has no field for (a ``remark``) is kept."""
        doc, lists, problems = {}, {}, []
        for v in self.hub.block_versions(str(f.get("id", ""))) if f.get("base") else []:
            if str(v["version"]) == str(f["base"]):
                doc = remarks.raw(v["source"])
        for key, what in (("input", "inputs"), ("output", "outputs")):
            try:
                lists[key] = json.loads(f.get(key) or "[]")
            except (ValueError, TypeError, RecursionError):
                problems.append(f"{key}: the {what} are not valid JSON")
        if problems:
            raise Invalid("the block has problems", problems)
        doc.update({**{k: str(f.get(k, "")).strip() for k in ("id", "title", "summary")}, "runtime": "python",
                    "code": str(f.get("code", "")).replace("\r\n", "\n"), **lists})
        if not doc["summary"]:
            del doc["summary"]
        return json.dumps(doc, indent=2)

    def api_check_block(self, req):
        """Read and check a block as it would be proposed (its text as ``source``, or the editor's fields); nothing is run.
        ``marks`` are the lines of the code that a problem names; ``note`` says so when the types could not be checked."""
        b = self.body_json(req)
        try:
            source = str(b["source"]) if "source" in b or "code" not in b else self._block_source(b)
            wfmod.no_comments(source)
            found = blockmod.types(blockmod.parse(source, self.hub.pack))
            problems, note = found.said, found.unchecked
        except (wfmod.DefinitionError, Invalid) as exc:
            problems, note = exc.problems, ""
        return {"ok": not problems, "problems": problems, "marks": marks_of(problems), "note": note}

    # ------------------------------------------------------------------------------------------ the editor
    @staticmethod
    def _block_values(row_source: str, base="") -> dict | None:
        """The editor's fields for a Python block's text; None for a block with no code, or a text that can't be read."""
        try:
            doc = remarks.raw(row_source)
        except remarks.TextError:
            return None
        if not isinstance(doc, dict) or doc.get("runtime") != "python":
            return None
        return {**{k: str(doc.get(k) or "") for k in ("id", "title", "summary", "code")}, "base": base,
                **{k: json.dumps(doc.get(k) or [], indent=1, ensure_ascii=False) for k in ("input", "output")}}

    def _block_editor(self, req, v: dict, *, new: bool, head: str = "", note: str = "", begun: int | None = None) -> str:
        types = self._asked_types(req["me"])
        opts = "".join(option(Choice(rt.id, rt.label, origin=self.hub.origin("type", rt.id))) for rt in types)

        def text(name, label, more=""):
            return f'<label>{label}<input name="{name}" value="{e(str(v.get(name, "")))}"{more}></label>'

        def fields(name, label):
            return (f'<label>{label}<textarea name="{name}" rows="5" class="code" spellcheck="false">{e(v.get(name) or "[]")}'
                    '</textarea></label>')
        pick = ('<fieldset class="bk-pick"><legend>What the record must have</legend>'
                '<p class="muted">Pick a field to write its line in the class. The block then fits every record type that has a '
                'field of that name and kind.</p><div class="filters">'
                f'<label>Record type <select id="bk-type"><option value="">Choose…</option>{opts}</select></label>'
                '<label>Field <select id="bk-field" disabled><option value="">Choose a record type first</option></select></label>'
                '<button type="button" class="secondary" id="bk-add" disabled>Add to the class</button></div>'
                '<div class="status" id="bk-added" role="status"></div></fieldset>') if types else ""
        ident = (text("id", "Name (an id)", ' required pattern="[a-z][a-z0-9\\-]*" maxlength="48"') if new else
                 f'<input type="hidden" name="id" value="{e(v["id"])}">')
        return (f'{head}<form method="post" action="/blocks/propose" class="card" id="bk-form">'
                f'<input type="hidden" name="base" value="{e(str(v.get("base", "")))}">{self._begun_field(begun)}{ident}'
                f'{text("title", "Title", " required")}{text("summary", "What it does")}'
                f'{fields("input", "Inputs (JSON): what a workflow fills in, as <code>params</code>")}'
                f'{fields("output", "Outputs (JSON): what it answers")}{pick}'
                f'<label for="bk-code">Code (Python)</label>'
                f'<textarea name="code" id="bk-code" rows="22" class="code" spellcheck="false">{e(v["code"])}</textarea>'
                f'<div class="filters"><button type="button" class="secondary" id="bk-check">Check</button></div>'
                f'<div class="status" id="bk-status" role="status"></div>'
                f'<label>What changes, and why<input name="note" value="{e(note)}" required></label>'
                f'<button>Propose block</button>{self._keep_button("block")}</form>'
                + code_editor_script("bk", "/api/blocks/check", "Nova accepts this block.", _WORDS, _PICK if types else ""))

    # ------------------------------------------------------------------------------------------ the record it takes
    def _record_of(self, me, blk) -> str:
        """What a block's record must have, the record types that fit, and for each other what it lacks: of the types this person
        may read, and in words that tell of no field they may not (``Hub.block_lacks``)."""
        if blk.protocol is None:
            return ""
        rows = "".join(f'<tr><td><code>{e(w.name)}</code></td><td>{e(w.said)}</td><td>{"may be empty" if w.optional else ""}</td></tr>'
                       for w in blk.protocol.fields)
        fit, others = [], []
        for rt in self._asked_types(me):
            lacks = self.hub.block_lacks(blk, rt, me)
            others.append((rt, lacks)) if lacks else fit.append(rt)

        def link(rt):
            return f'<a href="/define/types/{e(rt.id)}">{e(rt.label)}</a>'
        what = (f'<p>Fits: {", ".join(link(rt) for rt in fit)}.</p>' if fit else
                "<p>No record type you can read has all of this yet.</p>")
        if others:
            what += (f'<details{"" if fit else " open"}><summary>What the {schema.counted(len(others), "other record type")} '
                     f'{"lacks" if len(others) == 1 else "lack"}</summary><ul class="bk-lacks">'
                     + "".join(f'<li><b>{link(rt)}</b>: {e("; ".join(lacks))}</li>' for rt, lacks in others) + "</ul></details>")
        return (f'<div class="section"><h2>The record it takes</h2><p class="muted">A workflow can use this block when its records have '
                f'these fields. The block is given these and nothing else of the record.</p>'
                f'<table><tr><th>Field</th><th>Kind</th><th></th></tr>{rows}</table>{what}</div>')


# the words the editor offers: the names of the inputs and outputs as they are written now
_WORDS = ('const words=()=>{const out=[{label:"input",type:"variable",detail:"what a workflow filled in"}];'
          'for(const[k,d]of[["input","an input"],["output","an output"]]){try{for(const x of JSON.parse(f.elements[k].value||"[]"))'
          'if(x&&x.name)out.push({label:String(x.name),type:"property",detail:d})}catch(x){}}return out};const load=async()=>{};')
_PICK = ('const ty=document.getElementById("bk-type"),fi=document.getElementById("bk-field"),add=document.getElementById("bk-add"),'
         'said=document.getElementById("bk-added");'
         'const option=(v,t)=>{const o=document.createElement("option");o.value=v;o.textContent=t;return o};'
         'const kept=fi.firstElementChild.textContent;'
         'ty.addEventListener("change",async()=>{const asked=ty.value;fi.disabled=add.disabled=true;said.textContent="";'
         'fi.replaceChildren(option("",kept));if(!asked)return;'
         'try{const r=await fetch("/api/blocks/fields?type="+encodeURIComponent(asked),{credentials:"same-origin"});'
         'const got=(await r.json()).fields||[];if(ty.value!==asked)return;'
         'fi.replaceChildren(...(got.length?got.map(x=>option(x.name,x.line)):[option("","No field a block may take")]));'
         'fi.disabled=add.disabled=!got.length}catch(x){said.textContent="Could not reach Nova for the fields."}});'
         'add.addEventListener("click",async()=>{try{const r=await fetch("/api/blocks/class",{method:"POST",credentials:"same-origin",'
         'headers:{"Content-Type":"application/json"},body:JSON.stringify({code:val(),type:ty.value,field:fi.value})});'
         'const j=await r.json();if(!j.ok){said.textContent=j.problem||j.error||"Nova could not add it.";return}'
         'put(j.code);said.textContent="Line "+j.line+" of the code: "+fi.selectedOptions[0].textContent}'
         'catch(x){said.textContent="Could not reach Nova to add it."}});')
