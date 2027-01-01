"""Gates in the browser (#603): each in words ("Only the keeper", "Only the Yard lead group", "Due is filled in"), what the
workflow editor picks them from, and the library's pages (``/define/gates``) with the form an organization writes its own in.
The one place a gate with its settings becomes a sentence. What a refusal says is the gate's own (``nova/gates.py``).
"""

from __future__ import annotations

import inspect
import json
from html import escape as e

from .. import context_actions
from .. import expr, gates, person_paths, remarks, replaced, schema, text_files
from .. import workflows as wfmod
from ..bpmn import slug
from ..hub import Denied, Invalid, NotFound
from .. import pack as packmod
from ..pack import parse_skill
from ..workflows import DefinitionError
from .picker import Choice, from_attr, mark, option

ASKS_OF = {"filled": "is filled in", "empty": "is empty", "equals": "is", "not": "is not", "above": "is above", "below": "is below",
           "at-least": "is at least", "at-most": "is at most", "matches": "looks like", "one": "holds exactly one",
           "changed": "has changed since it came here"}


def _or(words) -> str:
    return " or ".join(w for w in words if w)


def key(x: dict) -> str:
    """A gate with its settings as the editor's script writes it (``JSON.stringify``): what its words are looked up by."""
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False)


def _tables(v) -> list[dict]:
    """The tables of a list in a document that may be written wrongly: the check says so, its words do not fail."""
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def deep(listed):
    """Every entry of a list of gates and the groups in it, however deep."""
    for x in _tables(listed):
        yield x
        for k in gates.GROUPS:
            yield from deep(x.get(k))


def with_check(source: str, action: str) -> str:
    """A skill's text with ``action`` as its check, or with none, written as it was (Markdown or JSON)."""
    data = remarks.raw(source)
    data.pop("check", None)
    if action:
        data["check"] = action
    written = text_files.write(data) if text_files.is_markdown(source) else None
    return written or json.dumps(data, indent=2, ensure_ascii=False) + "\n"


class _Names:
    """What the words of one workflow's gates name: its record's fields, its states and its work, as its text has them."""

    def __init__(self, app, data: dict):
        states = _tables(data.get("state"))
        self.rt = app.hub.record_type(data["record"]) if isinstance(data.get("record"), str) else None
        self.states = {str(s.get("id")): s.get("label") or app.human(str(s.get("id"))) for s in states}
        self.works = {str(w.get("id")): w.get("title") or app.human(str(w.get("id"))) for s in states for w in _tables(s.get("work"))}
        self.app = app

    def field(self, n) -> str:
        f = self.rt.field(n) if self.rt and isinstance(n, str) else None
        if f is None and self.rt and isinstance(n, str) and (who := person_paths.words(self.rt, n, self.app.hub.record_type)):
            return schema.sentence(who.removeprefix("the "))   # a person reached through the record: "Reporter's manager"
        return f["label"] if f else self.app.human(str(n))

    def many(self, n) -> bool:
        f = self.rt.field(n) if self.rt and isinstance(n, str) else None
        return bool(f and f.get("list"))

    def state(self, s) -> str:
        return f"“{self.states.get(s) or (self.rt.state_label(s) if self.rt and s in self.rt.states() else self.app.human(str(s)))}”"


class GatePages:
    """Mixed into the web App."""

    def gate_said(self, x: dict, names: _Names) -> str:
        """One entry of a list of gates, in words. A gate whose settings are not all there yet is said by its title."""
        for k, lead in (("any", "Any one of these"), ("all", "All of these")):
            if k in x:
                inner = [self.gate_said(y, names) for y in _tables(x[k])]
                return f"{lead}: {'; '.join(inner)}" if inner else lead
        g = self.hub.gate(x.get("gate")) if isinstance(x.get("gate"), str) else None
        if g is None:
            return self.human(str(x.get("gate") or "a gate"))
        if any(s.get("required") and x.get(s["name"]) in (None, "", []) for s in g.settings):
            return g.title
        try:
            said = _SAYS[g.code](self, x, names) if g.id in gates.stock() else ""
        except (TypeError, AttributeError, ValueError, KeyError):   # a setting of the wrong shape: the check says so
            said = ""
        if said or g.id in gates.stock():
            return said or g.title
        set_ = [f"{s.get('label') or self.human(s['name'])}: {self._setting_said(s, x[s['name']], names)}" for s in g.settings
                if x.get(s["name"]) not in (None, "", [])]
        return g.title + (f" ({', '.join(set_)})" if set_ else "")

    def _setting_said(self, s: dict, v, names: _Names) -> str:
        say = {"field": names.field, "state": names.state, "work": lambda w: f"“{names.works.get(w, w)}”",
               "group": lambda r: self.hub.group_words(r), "yes": lambda b: "yes" if b else "no"}.get(s["type"], str)
        return _or(say(one) for one in (v if isinstance(v, list) else [v]))

    def gate_words(self, data) -> dict[str, str]:
        """Each gate and group a workflow's document lists, on its ways out and its work, in words, by ``key``. What work says of who
        may take it in the older words is said as the gates it is read as."""
        if not isinstance(data, dict):
            return {}
        names = _Names(self, data)
        listed = [e.get("gates") for e in _tables(data.get("edge"))]
        listed += [gates.of_work(w) for s in _tables(data.get("state")) for w in _tables(s.get("work"))
                   if all(isinstance(w.get(k), (list, type(None))) for k in ("gates", "not_by"))]
        return {key(x): self.gate_said(x, names) for L in listed for x in deep(L)}

    def gates_on(self, wf, edge: dict) -> list[str]:
        """The gates of a workflow's way out, in words."""
        data = {"record": wf.record, "state": [{"id": s["id"], "label": s.get("label"), "work": [{"id": w, "title": wf.step(w).title} for w in s["work"]]}
                                                for s in wf.shape["states"]]}
        names = _Names(self, data)
        return [self.gate_said(x, names) for x in edge.get("gates") or []]

    # -------------------------------------------------------------------------------------------- a module's gate, and one's own
    def gate_stands_html(self, me: dict, did: str, source: str) -> str:
        """For whoever approves a version that stands in for a module's gate: what the module's refuses, what this one sees instead,
        and every way and step it will guard."""
        hub = self.hub
        theirs = hub.module_gate(did)
        try:
            yours = gates.parse(source)
        except DefinitionError:
            return ""
        if theirs is None or yours.code == theirs.code:
            return ""
        fn = hub.module_gate_code(did)
        said = " ".join((inspect.getdoc(fn) or "").split("\n\n")[0].split()) if fn else ""
        out = (f'<p><b>This stands in for the module’s own gate “{e(theirs.title)}”</b>, which is code. The module’s refuses with: '
               f'“{e(theirs.message)}”' + (f' {e(theirs.summary)}' if theirs.summary else "") + "</p>"
               + (f"<p>What the module’s code says of itself: <q>{e(said)}</q></p>" if said else ""))
        if yours.action:
            try:
                a = hub.action(yours.action)[0]
                rt = hub.record_type(a.record)
                seen = ", ".join((rt.field(n) or {}).get("label") or n for n in a.reads) or "no field of it"
            except (NotFound, DefinitionError):
                seen = "what its action lists"
            out += (f"<p>Yours is the action <a href=\"/actions/{e(yours.action)}\">{e(self._action_title(yours.action))}</a>: of the record "
                    f"it is given only {e(seen)}, and the module’s code reads whatever it needs. A move yours refuses is still offered "
                    f"to people, and refused when they take it.</p>")
        else:
            out += f"<p>Yours is a condition: {e(expr.words(yours.must))}. The module’s code may look further than that.</p>"
        where, shut = [], set()
        for words, href in self.gates_used().get(did, []):
            wid = href.rsplit("/", 1)[-1]
            if hub.definition_shut(me, "workflow", wid):
                shut.add(wid)
            else:
                where.append(f'<li><a href="{e(href)}">{e(words)}</a></li>')
        if shut:
            where.append(f"<li>{e(schema.counted(len(shut), 'workflow'))} you may not open</li>")
        out += (f"<p>From then on yours guards:</p><ul>{''.join(where)}</ul>" if where else "<p>No workflow asks it yet.</p>")
        return f'<div class="flash warning gate-stands">{out}</div>'

    def gate_try_html(self, req, did: str, v: dict) -> str:
        """Beside a waiting version of a module's gate: what the module's and this one each say of a record, for a policy owner."""
        hub, me = self.hub, req["me"]
        if hub.module_gate(did) is None or not replaced.may_try(hub, me) or not self.gate_stands_html(me, did, v["source"]):
            return ""
        asked = req["query"].get("record", "") if req["query"].get("try") == str(v["version"]) else ""
        got = ""
        if asked:
            try:
                found = hub.try_gate(me, did, v["version"], asked)
                say = lambda words: f"refuses: “{e(words)}”" if words else "lets it"  # noqa: E731
                mine = e(found["unseen"]) if "unseen" in found else f'Version {v["version"]} {say(found["yours"])}'
                got = f'<ul><li>The module’s gate {say(found["theirs"])}</li><li>{mine}</li></ul>'
            except (Invalid, Denied) as exc:
                got = f'<div class="flash error" role="alert"><p>{e(str(exc))}</p></div>'
        return (f'<form method="get" action="/define/gates/{e(did)}#try-{v["version"]}" id="try-{v["version"]}" class="card">'
                f'<h4>Try it on a record</h4><p class="muted">Both are asked about the record as it stands. Nothing is changed.</p>'
                f'<input type="hidden" name="try" value="{v["version"]}"><label>A record, by its key or as Type/id'
                f'<input name="record" value="{e(asked)}" required></label><button class="secondary">Try it</button>{got}</form>')

    # -------------------------------------------------------------------------------------------- where each is used
    def gates_used(self) -> dict[str, list[tuple[str, str]]]:
        """The ways out and the work that ask each gate, in the workflows in force: ``{gate id: [(words, href)]}``. What an older
        workflow says in its own words is read as gates, so it is listed too."""
        out: dict[str, list] = {}
        for w in self.hub.workflows():
            wf = w["workflow"]
            on = [(x["gate"], e["label"]) for e in gates.entered(wf.shape or {}) for x in gates.each(e.get("gates"))]
            on += [(x["gate"], s.title) for s in wf.steps for x in s.gates]
            for gid, where in dict.fromkeys(on):
                out.setdefault(gid, []).append((f"{wf.title}: {where}", f"/workflows/{wf.id}"))
        return out

    def gate_used_html(self, gid: str, used: dict | None = None) -> str:
        where = (self.gates_used() if used is None else used).get(gid, [])
        return "<br>".join(f'<a href="{e(href)}">{e(words)}</a>' for words, href in where) if where else \
            '<span class="muted">nowhere yet</span>'

    # -------------------------------------------------------------------------------------------- the library's pages
    _ASKED = {"field": "a field", "group": "a group", "work": "earlier work", "state": "a state", "state_above": "a state of what it is under",
              "value": "a value", "number": "a number", "yes": "yes or no"}

    def gate_summary(self, g, version: str = "") -> str:
        """What a gate asks, for which records, what a refusal says and where it is used: the head of its page."""
        types = [self.hub.record_type(t) or schema.bases().get(t) for t in g.types]
        on = "any record" if schema.ROOT in g.types else _or(rt.label for rt in types if rt)
        set_ = "<br>".join(f"{e(s.get('label') or self.human(s['name']))}: "
                           f"{e(_or(ASKS_OF.get(c) or str(c) for c in s['choices']) if s.get('choices') else self._ASKED[s['type']])}"
                           f"{'' if s.get('required') else ' (may be left out)'}" for s in g.settings)
        return (f'<div class="section"><h2>{e(version or "Always there: Nova brings it")}</h2>' + (f"<p>{e(g.summary)}</p>" if g.summary else "")
                + f'<table class="kv"><tr><th scope="row">Asks about</th><td>{"who makes the move" if g.about == "person" else "the record"}</td></tr>'
                f'<tr><th scope="row">For</th><td>{e(on)}</td></tr>'
                + (f'<tr><th scope="row">Holds when</th><td>{e(expr.words(g.must))}<br><code>{e(g.must)}</code></td></tr>' if g.must else "")
                + (f'<tr><th scope="row">Holds when</th><td>The action <a href="/actions/{e(g.action)}">{e(self._action_title(g.action))}</a> '
                   f'answers yes. It is asked when a record is moved, not before.</td></tr>' if g.action else "")
                + (f'<tr><th scope="row">Is set to</th><td>{set_}</td></tr>' if set_ else "")
                + (f'<tr><th scope="row">Holds when</th><td>A module’s code says so.</td></tr>' if g.code and g.id not in gates.stock() else "")
                + f'<tr><th scope="row">Otherwise it says</th><td>{e(g.message)}</td></tr>'
                f'<tr><th scope="row">Used on</th><td>{self.gate_used_html(g.id)}</td></tr></table>{self._modules_code_html(g)}</div>')

    def _modules_code_html(self, g) -> str:
        """Under a gate a module shipped as code: the code, and making one's own version of it (or that this is one)."""
        if not (shipped := self.hub.module_gate(g.id)):
            return ""
        fn = self.hub.module_gate_code(g.id)
        code = (f'<details><summary>The module’s code</summary><pre class="code">{e((packmod.code_of(fn) or "").rstrip())}</pre></details>'
                if fn else "<p>The module’s code is not running.</p>")
        if g.code == shipped.code:
            return (f'{code}<p>You can put your own in its place, everywhere a workflow asks it: a condition, or an action of your own that '
                    f'only answers. Another policy owner approves it.</p><a class="btn secondary" href="/define/gates/{e(g.id)}/edit">'
                    f'Make your own version</a>')
        return f"<p>This is your version, standing in for the module’s.</p>{code}"

    def page_stock_gate(self, req, g) -> str:
        return self.layout(req, g.title, self.gate_summary(g), crumbs=[("/define/gates", "Gates")])

    def _action_title(self, aid: str) -> str:
        from ..hub import NotFound
        try:
            return self.hub.action(aid)[0].title
        except (NotFound, DefinitionError):
            return f"{aid} (not in force)"

    def gate_actions(self) -> list[tuple[str, str]]:
        """The organization's own actions in force that a gate may name, each ``(id, title)``."""
        out = []
        for x in self.hub.actions():
            a = x["action"]
            if a is not None and x["row"]["status"] == "active" and "." not in a.id and not gates.unfit(a):
                out.append((a.id, a.title))
        return sorted(out, key=lambda x: x[1].lower())

    def action_gates_html(self, aid: str) -> str:
        """On an action's page: the gates that ask it."""
        out = ""
        if shows := context_actions.asking(self.hub, aid):
            items = "".join(f'<li>Shown to whoever does a step of <a href="{e(page)}">{e(wf)}</a>: {e(step)}</li>' for step, wf, page in shows)
            out += (f'<div class="section"><h2>Shown on a step</h2><ul>{items}</ul><p class="muted">Each time, it works with what that person or agent may read. '
                    f'While one does, a new version may only answer, and the action is not retired.</p></div>')
        for heading, rows in (("Gates that ask it", [(g.title, f"/define/gates/{g.id}") for g in self.hub.gates_asking(aid)]),
                              ("What has it check", list(dict.fromkeys((w, page) for w, page, _, _ in self.hub.checks_asking(aid))))):
            if rows:
                items = "".join(f'<li><a href="{e(page)}">{e(words)}</a></li>' for words, page in rows)
                out += (f'<div class="section"><h2>{heading}</h2><ul>{items}</ul><p class="muted">While one does, a new version may '
                        f'only answer, and the action is not retired.</p></div>')
        return out

    def checked_note(self, kind: str, source: str) -> str:
        """For whoever approves a skill or a workflow: which actions check it, by their titles."""
        if kind not in ("skill", "workflow"):
            return ""
        try:
            d = (parse_skill if kind == "skill" else wfmod.parse)(source)
        except Exception:  # noqa: BLE001 - one that cannot be read says its problems elsewhere
            return ""
        return "".join(f'<p class="flash warning">{e(x[0].upper() + x[1:])}.</p>' for x in self.hub.checked_by_words(kind, d))

    def skill_check_section(self, me: dict, sid: str, source: str) -> str:
        """On a skill's page: which action checks its answers, and the form that proposes another."""
        try:
            now = parse_skill(source).check
        except wfmod.DefinitionError:
            return ""
        offered = self.hub.may_check(gates.ANSWER)
        if not offered and not now:
            return ""
        said = f"the action “{self.hub.action_title(now)}”" if now else "no action"
        options = "".join(f'<option value="{e(a)}"{" selected" if a == now else ""}>{e(t)}</option>' for a, t in offered)
        return (f'<div class="section"><h2>What checks its answers</h2><p>An agent\'s answer is checked by {e(said)}.</p>'
                f'<form method="post" action="/define/skills/{e(sid)}/check" class="inline"><label>Check answers with '
                f'<select name="check"><option value="">no action</option>{options}</select></label>'
                f'<button class="secondary">Propose</button></form></div>')

    def post_skill_check(self, req, did):
        """Proposes the skill in force with another action as its check, or none."""
        row = next((v for v in self.hub.definition_versions("skill", did) if v["status"] == "active"), None)
        if row is None:
            raise NotFound(f"there is no skill {did!r} in force")
        chosen = str(self.form(req).get("check") or "").strip()
        source = with_check(schema.own_text(row["source"]), chosen)
        self.hub.propose("skill", req["me"], source,
                         f"Answers are checked by {self.hub.action_title(chosen)}" if chosen else "Answers are checked by no action")
        raise self._redirect(f"/define/skills/{did}")

    # the keys of an own gate the form has a control for; any other it was given is kept as it is
    OWN = ("title", "id", "summary", "types", "about", "must", "action", "message")

    def gate_form(self, req, did: str | None, doc: dict, *, note: str = "", problems=None) -> str:
        """The form an organization writes its own gate in: what it asks (a condition, or an action) and what a refusal says."""
        val = lambda k: str(doc.get(k) or "")  # noqa: E731
        listed = doc.get("types") if isinstance(doc.get("types"), list) else []
        types = [(schema.ROOT, "Any record"), *((t["id"], t["label"]) for t in self._workflow_types(req["me"]))]
        types += [(t, t) for t in listed if t not in dict(types)]
        rows = "".join(f'<label class="radio multi" data-pick-row="{e(label)}" data-pick-about="{e(t)}"{from_attr(by)}><input type="checkbox" name="types" '
                       f'value="{e(t)}"{" checked" if t in listed else ""}>{e(label)}{mark(by)}</label>'
                       for t, label in types for by in [self.hub.origin("type", t)])
        about = "".join(f'<label class="radio"><input type="radio" name="about" value="{k}" required{" checked" if val("about") == k else ""}>{w}</label>'
                        for k, w in (("person", "who makes the move"), ("record", "the record, as the move would leave it")))
        says = f'<small class="wf-says">Reads as: {e(expr.words(val("must")))}</small>' if val("must") else ""
        probs = ('<div class="flash error" role="alert"><p>It was not saved. Fix these first:</p><ul>'
                 + "".join(f"<li>{e(p)}</li>" for p in self.told(problems)) + "</ul></div>") if problems else ""
        kept = {k: v for k, v in doc.items() if k not in self.OWN}
        asked = val("action")
        actions = self.gate_actions()
        if asked and asked not in dict(actions):
            actions.append((asked, self._action_title(asked)))
        asks = "".join(f'<label class="radio"><input type="radio" name="ask" value="{k}"{" checked" if (k == "action") == bool(asked) else ""}>{w}</label>'
                       for k, w in (("must", "A condition"), ("action", "An action"))) if actions else ""
        pick = (f'<label>The action<select name="action"><option value="">Choose one</option>'
                + "".join(option(Choice(i, t, origin=self.hub.action_origin(i)), i == asked) for i, t in actions)
                + f'</select><small>One of your own actions that only answers: <code>{{"ok": true}}</code>, or '
                  f'<code>{{"ok": false, "message": "..."}}</code>. It is asked when a record is moved.</small></label>') if actions else ""
        begun = self._begun(req, "gate", did)
        body = (f'<p class="muted">{self.then_approved(req["me"])}</p>{self._draft_said(req["me"], "gate", did, begun)}{probs}'
                f'<form method="post" action="/define/gates/propose" class="card">{self._begun_field(begun)}'
                f'<label>What has to hold, in a few words *<input name="title" value="{e(val("title"))}" required placeholder="The keeper agrees"></label>'
                + (f'<input type="hidden" name="did" value="{e(did)}">' if did else
                   f'<label>Id<input name="id" value="{e(val("id"))}" pattern="[a-z0-9\\-]+"><small>lower-case letters, digits and dashes; '
                   f'left empty, it is made of the words above</small></label>')
                + f'<fieldset class="choices options"><legend>Records it is for</legend><div class="pick-from" data-pick-list="Types *" '
                f'data-pick-hint="Search types">{rows}</div></fieldset>'
                f'<fieldset class="choices"><legend>It asks about *</legend>{about}</fieldset>'
                + (f'<fieldset class="choices"><legend>What it asks *</legend>{asks}</fieldset>{pick}' if actions else "")
                + f'<label>The condition it holds when<textarea name="must" rows="2" class="code" spellcheck="false"{"" if actions else " required"} aria-describedby="gate-must">'
                f'{e(val("must"))}</textarea>{says}<small id="gate-must">A condition over the record, as <code>record.keeper == me</code>. '
                f'<code>me</code> is who makes the move and <code>me.groups</code> their groups (<code>\'yard-lead\' in me.groups</code>), only in a gate '
                f'about who makes it; <code>run.today</code> is today.</small></label>'
                f'<label>What it says when it does not hold *<input name="message" value="{e(val("message"))}" required '
                f'placeholder="Only the keeper may close it."><small>to whoever tries the move: name no person and no value in it</small></label>'
                f'<label>What it is for<input name="summary" value="{e(val("summary"))}"></label>'
                f'<input type="hidden" name="kept" value="{e(json.dumps(kept))}">'
                f'<label>What changes and why *<input name="note" value="{e(note)}" required></label>'
                f'<div class="actions"><button class="primary">Propose</button>'
                f'<button class="secondary" name="keep" value="1" formnovalidate>Keep as a draft</button>'
                f'<a class="btn secondary" href="?as=json{f"&amp;draft={begun}" if begun else ""}">Edit as text</a></div></form>')
        crumbs = [("/define/gates", "Gates")] + ([(f"/define/gates/{did}", val("title") or did)] if did else [])
        return self.layout(req, f"Propose a change: {val('title') or did}" if did else "New gate", body, crumbs=crumbs)

    def gate_from_form(self, f: dict) -> dict:
        """The gate the form says, in the order its text is written in, with what the form has no control for as it was."""
        def one(k: str) -> str:
            v = f.get(k)
            return str((v[-1] if v else "") if isinstance(v, list) else v or "").strip()
        try:
            kept = json.loads(one("kept") or "{}")
        except ValueError:
            kept = {}
        types = f.get("types") or []
        said = {"id": one("did") or one("id") or slug(one("title")), "title": one("title"), "summary": one("summary"), "about": one("about"),
                "types": [str(t) for t in (types if isinstance(types, list) else [types])], "must": "" if one("ask") == "action" else one("must"),
                "action": one("action") if one("ask") == "action" else "", "message": one("message")}
        return {**{k: v for k, v in said.items() if v or k == "types"}, **{k: v for k, v in (kept.items() if isinstance(kept, dict) else ()) if k not in self.OWN}}

    # -------------------------------------------------------------------------------------------- what the editor offers
    def gate_catalog(self, me, wid: str | None) -> dict:
        """What the editor picks gates from and sets them with: ``list`` (each gate, its settings, a choice as ``[value, words]``, and
        the types it is for), ``groups``, ``fields`` and ``above`` by record type (``only``: the gate that one group, or one field
        naming people, makes by itself, in words; ``through``: a person reached through the record, "reporter.manager", whom named-in
        alone takes), ``goes`` (which kinds of field each comparison is for), and who takes a way out
        as the access lists say it now: ``own`` by way out, ``move`` by record type; ``also``: what the type itself says of a move."""
        from ..hub import NotFound
        hub, types = self.hub, self.hub.record_types()
        shown = [types[t["id"]] for t in self._workflow_types(me) if t["id"] in types]
        listed = [{"id": g.id, "title": g.title, "summary": g.summary, "about": g.about, "work": g.id in gates.ON_WORK, "from": hub.origin("gate", g.id),
                   "settings": [{**s, "choices": [[c, ASKS_OF.get(c) or self.human(str(c))] for c in s["choices"]]} if s.get("choices") else s
                                for s in g.settings],
                   "for": [rt.id for rt in shown if any(hub.is_a(rt.id, t) for t in g.types)]}
                  for g in sorted(hub.gates_now().values(), key=lambda g: (g.id not in gates.stock(), g.title.lower()))]
        people = [p.removeprefix("record.") for p, _ in person_paths.offered(hub)]
        fields, above, also, move = {}, {}, {}, {}
        for rt in shown:
            hidden = {f["name"] for f in hub.fields_not_named(me, rt)}
            names = _Names(self, {"record": rt.id})
            fields[rt.id] = [{"name": f["name"], "label": f["label"], "type": f["type"],
                              **({"only": self.gate_said({"gate": "named-in", "fields": [f["name"]]}, names)} if f["type"] == "member" else {}),
                              **({"choices": [[c, schema.choice_words(f, c)] for c in f["choices"]]} if f.get("choices") else {})}
                             for f in rt.fields if "*" not in f["path"] and f["name"] not in hidden and not (rt.lifecycle and f["path"] == rt.lifecycle["path"])]
            fields[rt.id] += [{"name": p, "label": names.field(p), "type": "member", "through": True,
                               "only": self.gate_said({"gate": "named-in", "fields": [p]}, names)}
                              for p in people if person_paths.reaches(rt, p) and p.split(".")[0] not in hidden]
            above[rt.id] = list(hub.states_above(rt).items())
            move[rt.id] = schema.mid_sentence(rt.plural)   # who may move them is each space's to say: no group is named
            also[rt.id] = [{"from": t["from"], "to": t["to"], "says": says} for t in (rt.lifecycle or {}).get("transition") or []
                           if (says := self._type_says(rt, t))]
        try:
            edges = (hub.workflow(wid)[0].shape or {}).get("edges") or [] if wid else []
        except NotFound:
            edges = []
        own = {e["id"]: hub.group_words(groups) for e in edges if (groups := hub.exit_groups(wid, e["id"]))}
        roles = [r["id"] for r in hub.roles()]
        only = _Names(self, {})
        return {"list": listed, "groups": {r: self.gate_said({"gate": "in-group", "groups": [r]}, only) for r in roles}, "fields": fields,
                "above": above, "goes": {k: list(v) for k, v in gates.KINDS_FOR.items()}, "compared": list(gates.COMPARED), "later": list(gates.NOT_AT_START), "own": own,
                "move": move, "also": also, "access": f"/workflows/{wid}/access" if wid and self._may_review_access(me) else ""}

    def _type_says(self, rt, t: dict) -> list[str]:
        """What a record type's own move asks for, in words: who makes it by hand (``only_by``) and its checks."""
        out = []
        if by := t.get("only_by"):
            esc = self.hub.organization.get("escalation_role") if by.get("escalation") else None
            names = _Names(self, {"record": rt.id})
            who = [self.gate_said(x, names) for x in gates.of_only_by(by, *([esc] if esc else []))["any"]]
            out.append(f"Made by hand: {who[0]}{''.join(f', or {w[0].lower()}{w[1:]}' for w in who[1:])}")
        return out + [c["message"].rstrip(".") for c in t.get("check") or [] if c.get("message")]


# ---------------------------------------------------------------------------------------------- Nova's own, each in words
def _named_in(app, x, names) -> str:
    return "Only " + _or(f"someone in {names.field(n)}" if names.many(n) else f"the {schema.mid_sentence(names.field(n))}" for n in x["fields"])


def _in_group(app, x, names) -> str:
    who = [f"the {app.hub.role_name(x['groups'])}"] if x.get("groups") else []
    who += [f"someone in the group named in {_or(names.field(n) for n in x['fields'])}"] if x.get("fields") else []
    return "Only " + _or(who) if who else ""


def _not_earlier(app, x, names) -> str:
    did = [f"did {_or(f'“{names.works.get(w, w)}”' for w in x['work'])}"] if x.get("work") else []
    did += (["wrote or changed the record"] if x.get("wrote") is True else []) + (["started this"] if x.get("started") is True else [])
    did += [f"is named in {_or(names.field(n) for n in x['fields'])}"] if x.get("fields") else []
    did += [f"wrote or changed what {_or(names.field(n) for n in x['wrote_in'])} names"] if x.get("wrote_in") else []
    return f"Nobody who {_or(did)}" if did else ""


def _field_value(app, x, names) -> str:
    how, v = x["is"], x.get("value")
    if how in gates.COMPARED and v in (None, ""):
        return ""
    f = names.rt.field(x["field"]) if names.rt else None
    v = ("yes" if v else "no") if isinstance(v, bool) else schema.choice_words(f, v) if f and f.get("choices") else v
    return f"{names.field(x['field'])} {ASKS_OF[how]}{f' {v}' if how in gates.COMPARED else ''}"


def _date_compared(app, x, names) -> str:
    other, n = names.field(x["than"]) if x.get("than") else "today", x.get("days")
    days = f"{n} day{'' if n == 1 else 's'}"
    if x["is"] == "within":
        return f"{names.field(x['field'])} is within {days} of {other}" if n is not None else ""
    return f"{names.field(x['field'])} is {f'at least {days} ' if n else ''}{x['is']} {other}"


def _been_in(app, x, names) -> str:
    return f"It has {'never ' if x.get('never') is True else ''}been in {_or(map(names.state, x['states']))}"


def _place_in_state(app, x, names) -> str:
    over = app.hub.states_above(names.rt) if names.rt else {}
    return f"What it is under is in {_or(f'“{over.get(s, s)}”' for s in x['states'])}"


def _signed(app, x, names) -> str:
    n = x["count"]
    return (f"It is signed by {n} {'person' if n == 1 else 'people'}" + (f" of the {app.hub.role_name(x['groups'])}" if x.get("groups") else "")
            + (f" as “{x['meaning']}”" if x.get("meaning") else ""))


_SAYS = {"named-in": _named_in, "in-group": _in_group, "not-earlier": _not_earlier, "field-value": _field_value, "date-compared": _date_compared,
         "been-in": _been_in, "place-in-state": _place_in_state, "signed": _signed,
         "a-person": lambda app, x, names: "Only a person, never an agent",
         "may": lambda app, x, names: f"Only someone who may {x['may']} it",
         "only-nova": lambda app, x, names: "Nobody by hand: only Nova",
         "under-finished": lambda app, x, names: "Everything under it is finished"}
