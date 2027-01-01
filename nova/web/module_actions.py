"""The actions that are Python in a package (a module's, a connector's or the overlay's: ``Pack.actions``), to be read and not changed
(#769): the table under the list of the organization's action records, and a page each at ``/actions/{key}``.

Whoever may read the organization's own action definitions reads these (:meth:`ModuleActionPages.may_read_actions`), asked on each way in:
the list, the page, a module's page, Setup's search and its column. A workflow the reader may not open is not named among an action's uses,
nor counted. The code shown is that of the loaded package (``packmod.code_of``): the action is looked up by its key among the installed ones,
and nothing is read by a path that comes from the address. The core's own actions are not listed."""
from __future__ import annotations

import html
import inspect
import re

from .. import actions as actionsmod, pack as packmod, workflows as wfmod
from .. import gates, provided, replaced, schema
from ..hub import NotFound
from ..setup_space import SETUP_REF

e = html.escape
SOME = "some you may not open"   # said of the uses in workflows the reader may not open, with no number


def said_by(fn, key: str = "") -> str:
    """What the code of an action says it does: the first paragraph of its docstring, as one line, or nothing. The action's own name in
    front of it (``key: ...``) is not said twice."""
    doc = inspect.getdoc(inspect.unwrap(fn)) or ""
    words = " ".join(doc.split("\n\n")[0].split()).replace("``", "").removeprefix(f"{key}: ")
    return words[:1].upper() + words[1:] if words and not words.startswith(key or " ") else words


def _declared(params, outputs) -> str:
    """What a module's table says its Python action takes and gives back, as lines above its code."""
    said = lambda fields: ", ".join(f"{f['name']} ({f.get('type', 'string')})" for f in fields) or "nothing"  # noqa: E731
    return "".join(f"# {word}: {said(fields)}\n" for word, fields in (("takes", params), ("gives back", outputs)) if fields is not None)


class ModuleActionPages:
    def may_read_actions(self, me) -> bool:
        """Whether ``me`` may read action definitions: the records of them, where the organization keeps such records."""
        if (t := self.list_type("action")) is None:
            return True   # every member reads the definitions the organization runs
        return self._may_read(me, t) and not (self.hub.setup_type() is not None and self.hub.kept_from(me, SETUP_REF))

    def python_actions(self) -> dict:
        """Every action that is Python in a package that runs here, by the key a step names it by."""
        return dict(self.hub.pack.actions) if self.hub.pack else {}

    def _part_of_action(self, key: str):
        pack = self.hub.pack
        return next((p for p in (*pack.modules, *pack.connectors) if key in p.actions), pack)

    def _action_from(self, me, key: str) -> str:
        """The package an action comes from, as a link to its page where it has one that ``me`` may open (HTML)."""
        part = self._part_of_action(key)
        if part is self.hub.pack:
            return "The organization's own package"
        name = e(str(part.organization.get("name") or part.id))
        if part.kind == "connector":
            return f"{name} (a connector)"
        if ref := self.hub.module_ref(part.id):
            if self._record_closed(me, ref):
                return "A module you may not open"
            return f'<a href="{e(self.record_href(ref))}">{name}</a>'
        return f'<a href="/modules/{e(part.id)}">{name}</a>' if self._owner(me) else name

    def _action_uses(self, me) -> dict[str, tuple[list, set]]:
        """For each action a step of a workflow in force names: ``([(workflow, step, on cancel)], shut)``, of the workflows ``me``
        may open; ``shut``: the ids of those they may not open that name it too."""
        out: dict[str, tuple[list, set]] = {}
        closed: dict[str, bool] = {}
        for w in self.hub.workflows():
            wf = w["workflow"]
            for steps, cancel in ((wf.steps, False), (wf.on_cancel, True)):
                for step in steps:
                    if not step.action:
                        continue
                    if wf.id not in closed:
                        closed[wf.id] = self._shut_definition(me, "workflow", wf.id)
                    uses, shut = out.get(step.action, ([], set()))
                    if not closed[wf.id]:
                        uses.append((wf, step, cancel))
                    out[step.action] = (uses, shut | {wf.id} if closed[wf.id] else shut)
        return out

    def python_actions_table(self, me) -> str:
        """The table "From modules" under the list of the organization's action records, for ``me``; nothing for who may not read them."""
        if not self.may_read_actions(me) or not (actions := self.python_actions()):
            return ""
        uses, rows = self._action_uses(me), ""
        for key in sorted(actions):
            found, shut = uses.get(key, ([], set()))
            used = (schema.counted(len(found), "step") + (f", and {SOME}" if shut else "") if found
                    else SOME.capitalize() if shut else "No step")
            does = re.split(r"(?<=\.)\s", said_by(actions[key], key))[0]
            rows += (f'<tr><td><a href="/actions/{e(key)}"><code style="white-space:nowrap">{e(key)}</code></a></td>'
                     f'<td>{e(does) if does else "<span class=muted>Its code says nothing of it</span>"}</td>'
                     f'<td>{self._action_from(me, key)}</td><td style="white-space:{"nowrap" if len(used) < 12 else "normal"}">{e(used)}</td></tr>')
        return ('<section class="section" id="from-modules" aria-labelledby="from-modules-h"><h2 id="from-modules-h">From modules</h2>'
                '<p class="muted">Code that came in a package.</p><div class="tablewrap"><table><thead><tr>'
                '<th scope="col">Action</th><th scope="col">What it does</th><th scope="col">From</th><th scope="col">Used by</th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div></section>')

    def page_python_action(self, req, key: str):
        me = req["me"]
        fn = self.python_actions().get(key)
        if fn is None or not self.may_read_actions(me):
            raise NotFound(f"there is no action {key!r}")
        specs, is_open = self.hub.pack.action_param_specs(key)
        if specs is None:
            given = '<p class="muted">Its package declares nothing of what it is given.</p>'
        else:
            rows = "".join(
                f'<tr><td>{e(f.get("label") or f["name"])} <code>{e(f["name"])}</code></td><td>{e(schema.field_type_words(f))}'
                f'{" (" + e(", ".join(map(str, f["choices"]))) + ")" if f.get("choices") else ""}</td>'
                f'<td>{"Needed" if f.get("required") and f.get("default") is None else "May be left out"}'
                f'{f", otherwise {e(str(f["default"]))}" if f.get("default") is not None else ""}</td>'
                f'<td class="muted">{e(f.get("help") or "")}</td></tr>' for f in specs)
            given = (('<div class="tablewrap"><table><thead><tr><th scope="col">Parameter</th><th scope="col">Kind</th>'
                      f'<th scope="col">Needed</th><th scope="col">What it is</th></tr></thead><tbody>{rows}</tbody></table></div>'
                      if specs else '<p>It takes no parameters.</p>') + ("<p>It keeps any other name it is given.</p>" if is_open else ""))
        used = self.action_used(me, key, counted=False)
        code = packmod.code_of(fn)
        shown = f'<pre class="code">{e(code.rstrip())}</pre>' if code else '<p class="muted">Nova cannot show this one\'s code.</p>'
        does = said_by(fn, key)
        body = (f'<p>{e(does) if does else "<span class=muted>Its code says nothing of what it does.</span>"}</p>'
                f'<p class="muted">From: {self._action_from(me, key)}. In a step: <code>{e(key)}</code>.</p>'
                f'{self.own_version_offer(me, key)}'
                f'<div class="section"><h2>What it is given</h2>{given}</div>'
                f'<div class="section"><h2>What it gives back</h2>{self._given_back(key)}</div>'
                f'<div class="section"><h2>Where it is used</h2>{used}</div>'
                f'<div class="section"><h2>Code</h2>{shown}</div>')
        return self.layout(req, key, body, crumbs=[("/actions", "Actions")])

    def _given_back(self, key: str) -> str:
        outputs = self.hub.pack.action_outputs.get(key)
        if outputs is None:
            return '<p class="muted">Its package does not declare what it gives back.</p>'
        if not outputs:
            return "<p>It gives nothing back to the steps after it.</p>"
        rows = "".join(f'<tr><td>{e(f.get("label") or f["name"])} <code>{e(f["name"])}</code></td>'
                       f'<td>{e(schema.field_type_words({"type": "string", **f}))}</td></tr>' for f in outputs)
        return f'<div class="tablewrap"><table><thead><tr><th scope="col">Name</th><th scope="col">Kind</th></tr></thead><tbody>{rows}</tbody></table></div>'

    def action_used(self, me, key: str, *, counted: bool = True) -> str:
        """The steps that name an action, as HTML: those of workflows ``me`` may open by name, the others only counted."""
        found, shut = self._action_uses(me).get(key, ([], set()))
        lines = ""
        for wf, step, cancel in found:
            way = next((x.get("label") for x in (wf.shape or {}).get("edges", []) if x.get("id") == step.on_edge), None) if step.on_edge else None
            said = "when the work is cancelled" if cancel else f"on the way “{way}”" if way else ""
            lines += (f'<li><a href="/workflows/{e(wf.id)}">{e(wf.title)}: {e(step.title or step.id)}</a>'
                      f'{f" <span class=muted>({e(said)})</span>" if said else ""}</li>')
        more = f"{schema.counted(len(shut), 'workflow')} you may not open"
        more = (("Also in " if lines else "In ") + more) if counted else "Also " + SOME if lines else SOME.capitalize()
        return (f'<ul class="plain">{lines}</ul>' if lines else "") + (
            f'<p class="muted">{more}.</p>' if shut else
            "" if lines else '<p class="muted">No step uses it.</p>')

    def drift_html(self, found: list, when: str) -> str:
        """What is said of the organization's versions that no longer take or give what the module's actions do (``replaced.drift``)."""
        return "".join(f'<div class="warn"><p><b>Your version of {e(aid)} no longer fits the module’s</b>{e(when)}. '
                       f'{e("; ".join(differs))}.</p>' + (f'<ul>{"".join(f"<li>{e(x)}</li>" for x in steps)}</ul>' if steps else "")
                       + f'<p><a href="/actions/{e(aid)}">Change yours, or go back to the default</a></p></div>' for aid, differs, steps in found)

    def _own_versions_html(self, me, mid: str, look, plan: dict) -> str:
        """On the review of a module's version: what it means for the organization's versions of its actions."""
        coming = {}
        for wid, src in look.workflow_sources.items():
            try:
                coming[wid] = wfmod.parse(src)
            except wfmod.DefinitionError:   # (what it needs of the version is not here yet: the one in force is read)
                pass
        gone = "".join(f'<div class="warn"><p><b>Your version of {e(aid)} goes with it</b>: this version no longer says it has the '
                       f'action. Where it has not, yours is retired and comes back with a version that has it.</p></div>'
                       for aid in plan.get("own_aside") or ())
        back = ""
        for aid, whole, has, differs, steps in replaced.coming_back(self.hub, me, look, look.action_params, look.action_outputs, coming):
            if not whole:
                back += (f'<div class="warn"><p><b>Your version of {e(aid)} does not come back</b>: its stored text is not the text that was '
                         f'approved. The module’s own runs. Run <code>nova verify</code>.</p></div>')
                continue
            back += (f'<div class="warn"><p><b>Your version of {e(aid)} comes back in force</b> '
                     + ("with this version, and runs in place of the module’s." if has else "if this version has the action.") + "</p></div>")
            if differs:
                back += self.drift_html([(aid, differs, steps)], ", as it is coming")
        return gone + back + self.drift_html(replaced.drift(self.hub, me, look, look.action_params, look.action_outputs, coming), ", as it is coming")

    def _three_texts_html(self, me, mid: str, look) -> str:
        """On the review of a module's version: where the module changed an action or a gate that the organization has its own version
        of, the module's before, the module's now and the organization's."""
        hub = self.hub
        part = next((p for p in (hub.pack.modules if hub.pack else ()) if p.id == mid), None)
        if part is None or not self.may_read_actions(me):
            return ""
        folder = hub._module_look(mid).folder
        out = []
        for aid, row in sorted(replaced.ours(hub, mid).items()):
            fn, mine = part.actions.get(aid), row["source"]
            if name := provided.name_of(aid):
                if (fn := part.providers.get(name)) is None:
                    continue
                a = actionsmod.parse(mine)
                code, differs = packmod.function_in(folder, fn)
                gives = lambda table: f"# gives: {(table.get(name) or {}).get('gives', 'not said')}\n"   # noqa: E731
                before = gives(part.provider_gives) + (packmod.code_of(fn) or "")
                now = None if code is None else gives(look.provider_gives) + code
                out.append(self._three_texts(f"what is given as {provided.words(hub, name)}", before, now,
                                             f"# gives: {a.provider_gives}\n{a.code}", differs, name in look.provider_gives))
                continue
            if fn is not None:
                now, differs = packmod.function_in(folder, fn)
                before = _declared(part.action_params.get(aid), part.action_outputs.get(aid)) + (packmod.code_of(fn) or "")
                if aid in look.action_sources:   # it moved into files: yours is read as they are
                    now = look.action_sources[aid]
                else:
                    a = actionsmod.parse(mine)   # (beside a function, yours reads as one too)
                    mine = _declared(a.params, a.output) + a.code
                if now is not None and aid not in look.action_sources:
                    now = _declared(look.action_params.get(aid), look.action_outputs.get(aid)) + now
            else:
                before, now, differs = hub._text_last_shipped("action", aid, mid), look.action_sources.get(aid), False
                if before is None:
                    continue
            out.append(self._three_texts(f"the action {aid}", before, now, mine, differs, aid in look.action_params))
        for gid, src in sorted(part.gate_sources.items()):
            row = hub._active_row("gate", gid)
            if row is None or row["module"] == mid:
                continue
            before, now, differs = src, look.gate_sources.get(gid), False
            if fn := hub.module_gate_code(gid):
                code, differs = packmod.function_in(folder, fn)
                before += "\n" + (packmod.code_of(fn) or "")
                now = now and code and now + "\n" + code
            mine = row["source"]
            if asked := gates.parse(mine).action:
                try:
                    mine += "\n" + hub.action(asked)[0].code
                except (NotFound, wfmod.DefinitionError):
                    pass
            out.append(self._three_texts(f"the gate {gid}", before, now, mine, differs, gid in look.gate_sources))
        return "".join(out)

    @staticmethod
    def _three_texts(what: str, before: str, now: str | None, mine: str, differs: bool, has: bool) -> str:
        """The three texts of one, or nothing where the module's reads as it did; ``differs``: other code of the module changed."""
        if now is not None and now.strip() == before.strip():
            return (f'<p class="muted">The module’s {e(what)}, which you have your own version of, reads as before. Other code of the '
                    f'module changed, which it may call.</p>') if differs else ""
        if now is None:
            now = ("Not found by reading the new files: read the module’s code." if has
                   else "This version does not say it has it.")
        texts = "".join(f'<h4>{title}</h4><pre class="code">{e(text.rstrip())}</pre>' for title, text in
                        (("The module’s before", before), ("The module’s now", now), ("Yours", mine)))
        return f'<details class="section"><summary>The module changed {e(what)}: compare it with yours</summary>{texts}</details>'

    def _provider_bar(self, me, name: str) -> str:
        """Why there is no version to make of the provider ``name``, as ``me`` may be told, or ""."""
        hub = self.hub
        if why := provided.cannot(hub, name):
            return why
        bars = [f"“{wf.title if not self._shut_definition(me, 'workflow', wf.id) else 'a workflow you may not open'}” {said}"
                for wf, step in provided.uses(hub, name) if (said := provided.barred(hub, step, name))]
        if bars:
            return f"No version of yours can stand in for it while {'; '.join(dict.fromkeys(bars))}"
        return "" if provided.uses(hub, name) else "No step uses it, so a version of yours would change nothing"

    def providers_table(self, me) -> str:
        """The table of what modules give a step, under the actions that came in packages."""
        hub = self.hub
        names = sorted(n for part in (*hub.pack.modules, *hub.pack.connectors) for n in part.providers) if hub.pack else []
        if not self.may_read_actions(me) or not names:
            return ""
        rows = ""
        for name in names:
            used = len(provided.uses(hub, name))
            said = (hub.pack.provider_gives.get(name) or {}).get("gives") or ""
            rows += (f'<tr><td><a href="/actions/{e(provided.aid(name))}">{e(provided.words(hub, name))}</a></td>'
                     f'<td>{e(said) if said else "<span class=muted>Its module does not say</span>"}</td>'
                     f'<td style="white-space:nowrap">{e(schema.counted(used, "step") if used else "No step")}</td></tr>')
        return ('<section class="section" id="given" aria-labelledby="given-h"><h2 id="given-h">What modules give a step</h2>'
                '<p class="muted">Code that came in a package and works out what a step is shown.</p><div class="tablewrap"><table><thead><tr>'
                '<th scope="col">What it is</th><th scope="col">What it gives</th><th scope="col">Used by</th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div></section>')

    def page_provider(self, req, name: str):
        me, hub = req["me"], self.hub
        part = provided.part_of(hub, name)
        if part is None or not self.may_read_actions(me):
            raise NotFound(f"there is no provider {name!r}")
        key, said = provided.aid(name), hub.pack.provider_gives.get(name)
        why = self._provider_bar(me, name)
        offer = ('<p class="muted">Only a person writes one.</p>' if me["kind"] != "person" else f"<p>{e(why)}.</p>" if why else
                 f'<p>You can write your own, which is given in its place on every step that names it once another policy owner has '
                 f'approved it. {e(provided.cannot_reach(hub, name))}</p><a class="btn" href="/actions/{e(key)}/edit">Make your own version</a>')
        steps = "".join(
            f'<li><a href="/workflows/{e(wf.id)}">{e(wf.title)}: {e(s.title or s.id)}</a></li>' for wf, s in provided.uses(hub, name)
            if not self._shut_definition(me, "workflow", wf.id))
        hidden = any(self._shut_definition(me, "workflow", wf.id) for wf, _ in provided.uses(hub, name))
        used = (f'<ul class="plain">{steps}</ul>' if steps else "") + (
            '<p class="muted">Some you may not open.</p>' if hidden else "" if steps else '<p class="muted">No step uses it.</p>')
        code = packmod.code_of(part.providers[name])
        shown = f'<pre class="code">{e(code.rstrip())}</pre>' if code else '<p class="muted">Nova cannot show this one\'s code.</p>'
        body = (f'<p class="muted">From: {e(str(part.organization.get("name") or part.id))}. In a step: <code>provider:{e(name)}</code>.</p>'
                f'<div class="section"><h2>What it gives</h2><p>{e(said["gives"]) if said else "Its package does not say."}</p></div>'
                f'<div class="section"><h2>Your own version</h2>{offer}</div>'
                f'<div class="section"><h2>Where it is used</h2>{used}</div>'
                f'<div class="section"><h2>Code</h2>{shown}</div>')
        return self.layout(req, provided.words(hub, name), body, crumbs=[("/actions", "Actions")])

    def own_version_offer(self, me, key: str) -> str:
        """On the page of a module's Python action: making a version of it that stands in for it, or why there is none to make."""
        if not self.hub.replaced(key) or me["kind"] != "person":
            return ""
        why = replaced.cannot(self.hub, key)
        bars = [f"“{wf.title if not self._shut_definition(me, 'workflow', wf.id) else 'a workflow you may not open'}” {said}"
                for wf, step, cancel in replaced.uses(self.hub, key) if (said := replaced.barred(step, cancel))]
        if why is None and bars:
            why = f"No version of yours can stand in for it while {'; '.join(dict.fromkeys(bars))}."
        if why is None and not replaced.uses(self.hub, key):
            why = "No step uses it, so a version of yours would change nothing."
        if why is not None:
            return f'<div class="section"><h2>Your own version</h2><p>{e(why.rstrip("."))}.</p></div>'
        return (f'<div class="section"><h2>Your own version</h2><p>You can write your own, which runs in its place everywhere a step '
                f'names it once another policy owner has approved it. It does only what its definition names.</p>'
                f'<a class="btn" href="/actions/{e(key)}/edit">Make your own version</a></div>')
