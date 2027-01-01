"""The page of an installed module is its record's (``nova/module_records.py``), as a definition's is. Its content, for a policy owner, is what
puts the module into force, reviews it and takes it out (``RecordPages._module_says``); for everybody, what it brings, each part a link to its own
record. What only policy owners were ever told of a module, that somebody asked to remove it and what was given as a reason, is said to them alone."""
from __future__ import annotations

import ast
import html
import os

from .. import connectors, remarks, schema
from ..setup_flow import MODULES, second
from ..definition_records import type_of
from ..module_records import CONNECTOR_TYPE, MODULE_TYPE
from .draft_pages import Says

e = html.escape


def _declared_of(look, table: str, key: str) -> dict | None:
    """``{id: its <key>}`` of a table a connector's pack.py writes out (PAGES, PANELS), read as text and never run; an entry
    that is built rather than written is said by its id. None where the file does not read."""
    path, out = look.dir / "pack.py", {}
    if not path.is_file():
        return out
    try:
        tree = ast.parse(path.read_bytes())
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == table for t in node.targets) \
                and isinstance(node.value, ast.Dict):
            for k, v in zip(node.value.keys, node.value.values):
                if not isinstance(k, ast.Constant):
                    continue
                said = next((x.value for kk, x in zip(v.keys, v.values) if isinstance(kk, ast.Constant) and kk.value == key
                             and isinstance(x, ast.Constant)), k.value) if isinstance(v, ast.Dict) else k.value
                out[k.value] = str(said)
    return out


class InstalledPages:
    """Mixed into the web App."""

    def module_said(self, req, ref: str) -> Says | None:
        """What there is to say of the module whose record ``ref`` is, for that record's page. None for any other record."""
        me, mid = req["me"], self.hub.module_at(ref)
        if mid is None:
            return None
        owner, about = self._owner(me), str((self._seen(me, ref) or {}).get("about") or "")
        attached = self.hub.attached_connectors().get(mid)
        among = self.installed_among(mid)
        if attached:
            said = Says(str(attached.organization.get("name") or mid),
                        '<p class="flash info" role="note">Attached by the organization\'s overlay (pack.json): it is upgraded and '
                        'removed with the overlay, not here.</p>', among)
        else:
            said = self._module_says(req, mid, recorded=True) if owner else Says("", "", among)
        return said._replace(body=(f"<p>{e(about)}</p>" if about else "") + said.body + self.asks_section(mid) + self.brings_section(me, mid)
                             + (self._module_removal_html(me, mid) if owner and not attached and mid in self.hub.installed_modules() else ""))

    def installed_among(self, mid: str) -> tuple[str, str]:
        """The list a module's or a connector's page is one of."""
        return ("/connectors", "Connectors") if self.hub.part_kind(mid) == "connector" else ("/modules", "Modules")

    # ------------------------------------------------------------------------------------------ a connector's page
    def connector_told(self, look) -> str:
        """What a connector is, in plain words, before it is installed and after: what its code may do, the addresses it says
        it reaches, what it adds and to what, and the groups it brings. None of its code is run for this."""
        reaches = [f"the address in its setting <b>{e(self._setting_label(look, r['setting']))}</b>" if isinstance(r, dict)
                   else f"<code>{e(r)}</code>" for r in look.reaches]
        out = [f'<div class="section" id="reaches"><h2>What its code may do</h2><p>Its code runs with Nova\'s own rights and may '
               f'talk to the outside.</p>' + (f'<p>It says it reaches:</p><ul>{"".join(f"<li>{x}</li>" for x in reaches)}</ul>'
                                             '<p class="muted">The pages that show it may load from, connect to and frame these, '
                                             'and no others.</p>' if reaches else "<p>It says it reaches no address.</p>") + "</div>"]
        adds = []
        for (kind, did), text in look.extensions.items():
            fields = [str(f.get("label") or f.get("name")) for f in remarks.loads(text).get("field") or [] if isinstance(f, dict)] \
                if kind == "type" else []
            adds.append(f"<li>{e(f"field{'s' if len(fields) > 1 else ''} {', '.join(fields)} to" if fields else 'to')} the {kind} <b>{e(did)}</b></li>")
        pages, panels = _declared_of(look, "PAGES", "title"), _declared_of(look, "PANELS", "of")
        if pages is None or panels is None:
            adds.append("<li>Its code could not be read here</li>")
        adds += [f"<li>the page <b>{e(t)}</b></li>" for t in (pages or {}).values()]
        adds += [f"<li>a panel on the pages of <b>{e(t)}</b></li>" for t in (panels or {}).values()]
        adds += [f"<li>the record type <b>{e(t)}</b></li>" for t in look.type_sources]
        adds += [f"<li>the view <b>{e(v)}</b></li>" for v in look.view_sources]
        if editor := getattr(look, "organization", {}).get("editor"):
            adds.append(f"<li>editing of {e(', '.join('.' + x for x in editor['extensions']))} files in the browser</li>")
        if adds:
            out.append(f'<div class="section" id="adds"><h2>What it adds</h2><ul>{"".join(adds)}</ul></div>')
        if look.roles:
            out.append('<div class="section" id="groups-brought"><h2>Groups it brings</h2><ul>'
                       + "".join(f"<li>{e(str(r.get('name') or r['id']))}</li>" for r in look.roles) + "</ul></div>")
        return "".join(out)

    @staticmethod
    def _setting_label(look, name: str) -> str:
        return next((s["label"] for s in look.asked_settings if s["name"] == name), name)

    def settings_beside(self, mid: str, look) -> str:
        """The settings that are signed for with the button beside them, addresses and all."""
        kept = self.hub.connector_values(mid)
        said = "".join(f"<li>{e(s['label'])}: <b>{e(str(kept.get(s['name'], 'not given')))}</b></li>"
                       for s in look.asked_settings if not s["secret"])
        return (f'<div class="settings-signed"><p>{e(look.organization.get("name", mid))} is put into force with these '
                f'settings:</p><ul>{said}</ul></div>')

    def connector_settings_html(self, me: dict, mid: str, look, asked_with: str = "") -> str:
        """The settings a connector declares: given by a policy owner after its review and changed here later. A secret is
        said as the variable that holds it, and whether it is set; nothing of its value."""
        hub = self.hub
        if not look.asked_settings:
            return ""
        server = connectors.set_on_server(look)
        installed = mid in hub.installed_modules()
        kept, asked = hub.connector_values(mid), hub.connector_values_asked(mid)
        secrets = "".join(
            f'<li><b>{e(s["label"])}</b>: the environment variable <code>{e(s["env"])}</code>, '
            f'{"set" if os.environ.get(s["env"]) else "not set"}. Whoever runs Nova sets it.</li>'
            for s in look.asked_settings if s["secret"])
        out = ['<div class="section" id="settings"><h2>Settings</h2>']
        secrets += "".join(f'<li><b>{e(s["label"])}</b>: set on the server (<code>{e(s["env"])}</code>): '
                           f'<code>{e(server[s["name"]])}</code></li>' for s in look.asked_settings if s["name"] in server)
        if asked:
            said = "".join(f"<li>{e(self._setting_label(look, k))}: {e(str(v))}</li>" for k, v in asked["values"].items())
            seen = f'<input type="hidden" name="settings_digest" value="{hub.values_digest(asked["values"])}">'
            two, may = hub.second_person_asked({"rule": asked.get("rule")})
            barred = hub.ask_refusal(me, MODULES)
            refused = two and bool(hub.no_second_person(me["id"], asked["by"]))
            out.append(f'<div class="flash warning" role="status"><p>{self.who(asked["by"])} asked to change them. '
                       f'{e(schema.sentence(second(two)))} approves it.</p><ul>{said}</ul>'
                       + (f'<p class="muted">{e(held)}</p>' if two and (held := hub.held_words(me["id"], asked["by"])) else "")
                       + ("" if refused or barred else f'<form method="post" action="/modules/{e(mid)}/approve-settings" class="inline">{seen}'
                          '<button class="primary" data-confirm="Approve the new settings?">Approve them</button></form> ')
                       + (self._alone_form(me, f"/modules/{e(mid)}/approve-settings", seen) if refused and may and not barred and hub.may_approve_alone(me, "you asked for it") else "")
                       + f'<form method="post" action="/modules/{e(mid)}/withdraw-settings" class="inline">'
                         '<button class="secondary">Withdraw the ask</button></form></div>')
        if secrets:
            out.append(f"<ul>{secrets}</ul>")
        fields = [s for s in look.asked_settings if not s["secret"] and s["name"] not in server]
        if not fields or asked_with:   # (with a module's upgrade it takes the server's; others are given once it is in)
            return "".join(out) + "</div>"
        if not installed and not hub.module_code_reviewers(mid, look):
            return "".join(out) + ('<p class="muted">Asked once it has been reviewed: ' + e(", ".join(s["label"] for s in fields)) + ".</p></div>")
        inputs = []
        for s in fields:
            name, value = e(s["name"]), kept.get(s["name"], "")
            req = " required" if s.get("required") and s["name"] not in server else ""
            if s["type"] == "boolean":
                control = f'<label class="radio"><input type="checkbox" name="{name}" value="1"{" checked" if value else ""}> {e(s["label"])}</label>'
            else:
                if s["type"] == "choice":
                    box = f'<select name="{name}"{req}>' + "".join(
                        f'<option{" selected" if c == value else ""}>{e(str(c))}</option>' for c in s.get("choices") or []) + "</select>"
                else:
                    kind = {"url": "url", "number": "number"}.get(s["type"], "text")
                    box = f'<input type="{kind}" name="{name}" value="{e(str(value))}"{req}>'
                control = f'<label>{e(s["label"])}{" *" if req else ""}{box}</label>'
            inputs.append(f'<div class="field">{control}' + (f'<small class="help">{e(s["help"])}</small>' if s.get("help") else "") + "</div>")
        note = (f'<p class="muted">A new address takes the approval of {second(hub.ask_rule(MODULES)[0])} before it is used.</p>'
                if installed and connectors.address_settings(look) else "")
        return "".join(out) + (f'<form method="post" action="/modules/{e(mid)}/settings" class="stack">{note}{"".join(inputs)}'
                               '<button class="secondary">Save the settings</button></form></div>')

    def asks_section(self, mid: str) -> str:
        """What a module that runs here asks to reach outside, and whether the organization approved it: what Where data goes tells everybody, where
        it is decided."""
        asks = next((m.asks for m in getattr(self.hub.pack, "modules", None) or () if m.id == mid), None) or {}
        named = {*(["search"] if asks.get("search") else []), *(f"mcp:{s['id']}" for s in asks.get("mcp") or ())}
        said = {"asked": "not approved: no agent reaches it", "approved": "approved: an agent may be given it", "overlay": "the overlay says it itself"}
        rows = "".join(f'<li><b>{e(x["title"])}</b>: {e(x["about"])} <span class="muted">({said[x["state"]]})</span></li>'
                       for x in self.hub.internet_asked() if x["name"] in named) if named else ""
        return (f'<div class="section" id="asks"><h2>What it asks to reach</h2><ul>{rows}</ul><p class="muted">The organization approves each under '
                '<a href="/settings/data-location#modules-ask">Where data goes</a>.</p></div>') if rows else ""

    def brings_section(self, me: dict, mid: str) -> str:
        """The definitions a module brought here, by kind, each a link to its record; those that are no longer in force say so."""
        hub, rows, changed = self.hub, "", []
        brought = dict(hub.module_brought(mid))
        code = sorted({k for m in getattr(hub.pack, "modules", None) or () if m.id == mid for k in m.actions}) if self.may_read_actions(me) else []
        if code:
            brought.setdefault("action", [])
        for kind, ids in brought.items():
            rt = hub.record_type(type_of(kind))
            if rt is None or not self._may_read(me, rt.id):
                continue
            stands = {r["id"]: r["data"] for r in hub.db.records.find({"type": rt.id, "id": {"$in": ids}}, fields=["id", "data"])}
            links = [f'<li><a href="/records/{e(rt.id)}/{e(did)}">{e(str(r.get("name") or did))}</a>'
                     + ("" if r.get("version") else f' <span class="muted">({e(rt.state_label(r["status"]).lower())})</span>') + "</li>"
                     for did, r in sorted(stands.items(), key=lambda x: str(x[1].get("name") or x[0]).lower()) if not hub.kept_from(me, f"{rt.id}/{did}")]
            changed += [f'<li><a href="/records/{e(rt.id)}/{e(did)}">{e(str(r.get("name") or did))}</a> <span class="muted">{e(rt.label.lower())}</span></li>'
                        for did, r in sorted(stands.items()) if hub.brought(kind, did)[1] and not hub.kept_from(me, f"{rt.id}/{did}")]
            if kind == "action":
                links += [f'<li><a href="/actions/{e(k)}">{e(k)}</a></li>' for k in code]
                own = hub.own_action_keys()
                changed += [f'<li><a href="/actions/{e(k)}">{e(k)}</a> <span class="muted">a version of yours runs in its place</span></li>'
                            for k in code if k in own]
            if links:
                rows += (f'<h3>{e(rt.plural)} <span class="count">{len(links)}</span></h3><ul class="plain">{"".join(links)}</ul>')
        here = f'<div class="section" id="changed-here"><h2>Changed here</h2><ul class="plain">{"".join(changed)}</ul></div>' if changed else ""
        return here + (f'<div class="section" id="brings"><h2>What it brings</h2>{rows}</div>' if rows else "")

    def module_waits(self, me: dict, ref: str) -> tuple[str, bool]:
        """What the strip of a module's record says of the version that waits, as the list of modules says it to everybody, and to a policy
        owner of an ask to remove the module; and whether there is something here for this reader to do."""
        hub, mid = self.hub, self.hub.module_at(ref)
        if mid is None:
            return "", False
        owner, said, yours = self._owner(me), [], False
        try:
            other = hub.module_other_version(mid)
            look = hub.module_looked_at(mid) if other and other["waits"] else None
        except (OSError, ValueError):   # (its page says what is wrong with it)
            other = look = None
        if look is not None:
            seen_by = hub.module_code_reviewers(mid, look)
            two, may = hub.review_rule("module", mid, look)
            said.append(f'Version {e(str(other["version"]))} waits for a policy owner '
                        + (("who did not review it to put it in force." if two else "to put it in force.") if seen_by else "to review it."))
            yours = owner and not hub.ask_refusal(me, MODULES) and (not seen_by or hub.review_stands(me, seen_by, (two, may))
                                                                   or may and hub.may_approve_alone(me, "you reviewed it"))
        if owner and (asked := hub.module_removal_request(mid)):
            mine = asked["by"] == me["id"]
            two, may = hub.second_person_asked({"rule": asked.get("rule")})
            said.append(f'{"You" if mine else self.who(asked["by"])} asked to remove it: {second(two)} approves that.')
            yours = yours or not hub.ask_refusal(me, MODULES) and (not two or not hub.no_second_person(me["id"], asked["by"])
                                                                  or may and hub.may_approve_alone(me, "you asked for it"))
        if owner and (asked := hub.connector_values_asked(mid)):
            mine = asked["by"] == me["id"]
            two, may = hub.second_person_asked({"rule": asked.get("rule")})
            said.append(f'{"You" if mine else self.who(asked["by"])} asked to change its settings: {second(two)} approves that.')
            yours = yours or not hub.ask_refusal(me, MODULES) and (not two or not hub.no_second_person(me["id"], asked["by"])
                                                                  or may and hub.may_approve_alone(me, "you asked for it"))
        return " ".join(said), bool(yours)

    def modules_section(self, me: dict) -> str:
        """What is installed, in Setup's own page: the modules, and the connectors beside them, each with its version and where it stands."""
        return (self._installed_section(me, MODULE_TYPE, "installed", "Nothing is installed yet.")
                + self._installed_section(me, CONNECTOR_TYPE, "connectors", "No connector is installed."))

    def _installed_section(self, me: dict, tid: str, anchor: str, none: str) -> str:
        hub = self.hub
        rt = hub.module_record_type(tid)
        if rt is None or not self._may_read(me, rt.id):
            return ""
        attached = hub.attached_connectors() if tid == CONNECTOR_TYPE else {}
        recs = sorted(hub.search_records(me, rt.id, limit=None), key=lambda r: str(r.get("name") or r["id"]).lower())
        rows = "".join(f'<tr><th scope="row"><a href="/records/{e(rt.id)}/{e(r["id"])}">{e(str(r.get("name") or r["id"]))}</a></th>'
                       f'<td>{e(str(r.get("version") or ""))}</td><td>{self._status_of(rt, r)}'
                       + (' <span class="muted">(attached by the overlay)</span>' if r["id"] in attached else "")
                       + f'</td><td>{e(str(r.get("brings") or ""))}</td></tr>' for r in recs)
        table = (f'<div class="tablewrap"><table><thead><tr><th scope="col">{e(rt.label)}</th><th scope="col">Version in force</th><th scope="col">Status</th>'
                 f'<th scope="col">What it brings</th></tr></thead><tbody>{rows}</tbody></table></div>') if rows else f'<p class="muted">{e(none)}</p>'
        return (f'<section class="children contents" id="{anchor}" aria-labelledby="{anchor}-h"><h2 id="{anchor}-h"><a href="/records/{e(rt.id)}">{e(rt.plural)}</a> '
                f'<span class="count">{len(recs)}</span></h2>{table}{f"<p>{more}</p>" if (more := self.setup_new(me, rt.id, "btn secondary")) else ""}</section>')
