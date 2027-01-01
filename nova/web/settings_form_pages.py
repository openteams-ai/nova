"""The form a settings page is made in (``nova/settings_forms.py``, #770): its title, a line of help and its fields in order, with no JSON
to write. The text stays available, as for every definition. Mixed into ``App`` through ``DefinitionPages``."""

from __future__ import annotations

from html import escape as e

from .. import remarks, settings_forms
from ..policy import RULES

READ_BY = "Everybody here can read these settings."
_DEFAULT_OF = {"text": "text", "url": "url", "long": "long", "number": "number", "amount": "amount", "date": "date", "yes_no": "yes_no",
               "choice": "choice", "words": "words", "person": "person", "group": "group"}
_INPUT = {"text": 'maxlength="300"', "url": 'type="url" maxlength="300" placeholder="https://"', "number": 'type="number" step="any"',
          "amount": 'type="number" step="0.01"', "date": 'type="date"', "choice": 'maxlength="300"'}


def _number(said: str):
    """What was typed in Smallest or Largest; left as typed where it is no number, which the check says."""
    try:
        n = float(said)
    except ValueError:
        return said
    return int(n) if abs(n) < 10 ** 15 and n == int(n) else n


class SettingsFormPages:
    def settings_form_page(self, req, did: str | None, doc: dict, *, note: str = "", problems=None):
        hub, me = self.hub, req["me"]
        self.hub.require(me, "policy_owner", "organization:main", "make a settings page")
        probs = ('<div class="flash error" role="alert"><p>It was not saved. Fix these first:</p><ul>'
                 + "".join(f"<li>{e(p)}</li>" for p in self.told(problems)) + "</ul></div>") if problems else ""
        fields = [f for f in doc.get("field") or [] if isinstance(f, dict)]
        rows = "".join(self._settings_field(i, f, len(fields)) for i, f in enumerate(fields))
        begun = self._begun(req, "settings", did)
        hidden = f'<input type="hidden" name="did" value="{e(did)}">' if did else ""
        if "remark" in doc:
            hidden += f'<input type="hidden" name="remark" value="{e(str(doc["remark"]))}">'
        body = (f'<p class="muted">{self.then_approved(me)} {READ_BY} Passwords and keys are not kept here.</p>'
                f'{self._draft_said(me, "settings", did, begun)}{probs}'
                f'<form method="post" action="/define/settings/propose" class="card fb stack" style="max-width:760px">{self._begun_field(begun)}{hidden}'
                # (what Enter presses is the first button of a form: not one that takes a field away)
                '<button class="visually-hidden" tabindex="-1" aria-hidden="true">Propose</button>'
                f'<label>Title *<input name="title" value="{e(str(doc.get("title") or ""))}" maxlength="80" required></label>'
                f'<label>What these settings are for<input name="summary" value="{e(str(doc.get("summary") or ""))}" maxlength="300"></label>'
                + ("" if did else f'<label>Id<input name="id" value="{e(str(doc.get("id") or ""))}" pattern="[a-z][a-z0-9_]*">'
                                  '<small class="help">Lower-case letters, digits and underscores; left empty, it is made of the title.</small></label>')
                + f'<h2 class="fb-h">Fields</h2>{rows}<div class="actions">'
                '<button class="secondary" name="op" value="add" formaction="/define/settings/build" formnovalidate>Add a field</button></div>'
                f'<label>What changes and why *<input name="note" value="{e(note)}" required></label>'
                '<div class="actions"><button class="primary">Propose</button>' + self._keep_button("settings")
                + '<button class="subtle" name="op" value="text" formaction="/define/settings/build" formnovalidate>Edit as text</button></div></form>')
        name = str(doc.get("title") or did or "")
        crumbs = [("/define/settings", "Settings pages")] + ([(f"/define/settings/{did}", name)] if did else [])
        return self.layout(req, f"Propose a change: {name}" if did else "New settings page", body, crumbs=crumbs)

    def _settings_field(self, i: int, f: dict, n: int) -> str:
        p, kind = f"f.{i}.", str(f.get("kind") or "text")
        label = str(f.get("label") or "")
        value = f.get("default")
        said = label or "new field"

        def box(kinds: str, on: bool, body: str) -> str:
            return f'<div class="fb-when" data-fb-for="{kinds}"{"" if on else " hidden"}>{body}</div>'

        def begins(k: str) -> str:
            v, name, words = (value if _DEFAULT_OF.get(kind) == k else None), f"{p}default_{k}", "Value to begin with"
            if k == "person":
                on = [m for m in self.hub.members("person") if m["status"] == "active"]
                ctl = self.person_picker(name, on, v if isinstance(v, str) else None)
            elif k in ("group", "yes_no"):
                opts = [("yes", "Yes"), ("no", "No")] if k == "yes_no" else [(r["id"], r.get("name") or r["id"]) for r in self.hub.roles()]
                now = ("yes" if v else "no") if k == "yes_no" and isinstance(v, bool) else v
                ctl = (f'<select name="{name}"><option value="">None</option>'
                       + "".join(f'<option value="{e(o)}"{" selected" if o == now else ""}>{e(t)}</option>' for o, t in opts) + "</select>")
            elif k in ("long", "words"):
                if k == "words":
                    words, v = words + ", one on each line", "\n".join(str(x) for x in v) if isinstance(v, list) else v
                ctl = f'<textarea name="{name}" rows="3">{e(str(v or ""))}</textarea>'
            else:
                ctl = f'<input name="{name}" {_INPUT[k]} value="{e("" if v is None else str(v))}">'
            return box(k, kind == k, f'<div class="field"><label>{words}{ctl}</label></div>')

        def button(op: str, words: str, aria: str) -> str:
            return (f'<button class="subtle" name="op" value="{op}:{i}" formaction="/define/settings/build" formnovalidate '
                    f'aria-label="{e(aria)}">{words}</button>')
        options = "".join(f'<option value="{k}"{" selected" if k == kind else ""}>{e(w)}</option>' for k, w in settings_forms.KINDS.items())
        hidden = "".join(f'<input type="hidden" name="{p}{k}" value="{e(str(f[k]))}">' for k in ("name", "remark") if f.get(k))
        choices = "\n".join(str(c) for c in f.get("choices") or [])
        return (f'<fieldset class="fb-field"><legend>{e(label or f"Field {i + 1}")}</legend>{hidden}<div class="fb-grid">'
                f'<div class="field"><label>Label *<input name="{p}label" value="{e(label)}" required></label></div>'
                f'<div class="field"><label>Kind<select name="{p}kind" data-fb-type>{options}</select></label></div>'
                f'<div class="field fb-req"><label class="switch-row"><input type="checkbox" class="switch" name="{p}required" value="1"'
                f'{" checked" if f.get("required") else ""}> Required</label></div></div>'
                f'<div class="field"><label>Help<input name="{p}help" value="{e(str(f.get("help") or ""))}" maxlength="300"></label></div>'
                + box("choice words", kind in ("choice", "words"),
                      f'<div class="field"><label>Choices, one on each line<textarea name="{p}choices" rows="3">{e(choices)}</textarea>'
                      '<small class="help">A list of short texts with no choices holds whatever is written in it.</small></label></div>')
                + box("number", kind == "number", '<div class="fb-grid">' + "".join(
                    f'<div class="field"><label>{w}<input name="{p}{k}" type="number" step="any" value="{e(str(f.get(k, "")))}"></label></div>'
                    for k, w in (("min", "Smallest"), ("max", "Largest"))) + "</div>")
                + "".join(begins(k) for k in dict.fromkeys(_DEFAULT_OF.values()))
                + '<div class="actions fb-row-actions">' + (button("up", "Move up", f"Move {said} up") if i else "")
                + (button("down", "Move down", f"Move {said} down") if i < n - 1 else "")
                + button("del", "Remove", f"Remove {said}") + "</div></fieldset>")

    def settings_from_form(self, f: dict) -> dict:
        """The settings page the form says, in the order its text is written in."""
        def one(k: str) -> str:
            v = f.get(k)
            return str((v[-1] if v else "") if isinstance(v, list) else v or "").strip()
        rows = sorted({int(k.split(".")[1]) for k in f if k.startswith("f.") and k.split(".")[1].isdecimal()})
        taken = {one(f"f.{i}.name") for i in rows}
        fields = []
        for i in rows:
            p, label, kind = f"f.{i}.", one(f"f.{i}.label"), one(f"f.{i}.kind") or "text"
            name = one(p + "name")
            if not name and label:
                name = settings_forms.name_of(label, taken)
                taken.add(name)
            row = {"name": name, "label": label, "kind": kind}
            if one(p + "help"):
                row["help"] = one(p + "help")
            if one(p + "required"):
                row["required"] = True
            choices = [c.strip() for c in one(p + "choices").splitlines() if c.strip()]
            if kind == "choice" or kind == "words" and choices:
                row["choices"] = choices
            for k in ("min", "max") if kind == "number" else ():
                if said := one(p + k):
                    row[k] = _number(said)
            if value := one(f"{p}default_{_DEFAULT_OF.get(kind, 'text')}"):
                row["default"] = (value == "yes" if kind == "yes_no" else
                                  [x.strip() for x in value.splitlines() if x.strip()] if kind == "words" else value)
            if one(p + "remark"):
                row["remark"] = one(p + "remark")
            fields.append(row)
        title = one("title")
        doc = {"id": one("did") or one("id") or (settings_forms.name_of(title) if title else ""), "title": title, "summary": one("summary"),
               "field": fields}
        return {**({"remark": one("remark")} if one("remark") else {}), **{k: v for k, v in doc.items() if v or k == "field"}}

    def post_settings_build(self, req):
        """A field added, moved or taken away, or the text asked for: the form drawn again with what it holds, nothing saved."""
        f = self.form(req)
        doc, op, at = self.settings_from_form(f), *(str(f.get("op", "")).partition(":")[::2])
        fields, i = doc["field"], int(at) if at.isdecimal() else -1
        did = str(f.get("did") or "") or None
        if op == "add":
            fields.append({"kind": "text"})
        elif op == "del" and 0 <= i < len(fields):
            del fields[i]
        elif op in ("up", "down"):
            j = i - 1 if op == "up" else i + 1
            if 0 <= i < len(fields) and 0 <= j < len(fields):
                fields[i], fields[j] = fields[j], fields[i]
        elif op == "text":
            return self.page_definition_edit({**req, "method": "GET"}, "settings", did, source=remarks.dumps(doc), note=str(f.get("note", "")))
        return self.settings_form_page({**req, "query": {}}, did, doc, note=str(f.get("note", "")))

    def settings_form_summary(self, me, did: str, source: str, version: int) -> str:
        """What a settings page in force asks, on its definition's page."""
        form, hub = settings_forms.parse(source), self.hub
        rows = "".join(f'<tr><th scope="row">{e(f["label"])}<div class="muted small">{e(f["help"])}</div></th>'
                       f'<td>{e(settings_forms.KINDS[f["kind"]])}{": " + e(", ".join(f["choices"])) if f.get("choices") else ""}</td>'
                       f'<td>{"Required" if f["required"] else ""}</td>'
                       f'<td>{e(hub.setting_value_text(f, f["default"])) if "default" in f else ""}</td></tr>' for f in form.fields)
        here = f' <a href="/settings/declared/{e(did)}">Open it under Settings</a>.' if did in hub.declared_groups() else ""
        return (f'<div class="section"><h2>In force: v{version}</h2><p>{e(form.summary)}</p><p class="muted">{READ_BY} A policy owner proposes a '
                f'change to a value, and {e(hub.approver_of(RULES))} approves it.{here}</p><div class="tablewrap"><table><thead><tr>'
                '<th scope="col">Field</th><th scope="col">Kind</th><th scope="col">Required</th><th scope="col">Value to begin with</th>'
                f'</tr></thead><tbody>{rows}</tbody></table></div></div>')
