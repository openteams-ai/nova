"""The page of an installed module is its record's (``nova/module_records.py``), as a definition's is. Its content, for a policy owner, is what
puts the module into force, reviews it and takes it out (``RecordPages._module_says``); for everybody, what it brings, each part a link to its own
record. What only policy owners were ever told of a module, that somebody asked to remove it and what was given as a reason, is said to them alone."""
from __future__ import annotations

import html

from ..definition_records import type_of
from .draft_pages import Says

e = html.escape


class InstalledPages:
    """Mixed into the web App."""

    def module_said(self, req, ref: str) -> Says | None:
        """What there is to say of the module whose record ``ref`` is, for that record's page. None for any other record."""
        me, mid = req["me"], self.hub.module_at(ref)
        if mid is None:
            return None
        owner, about = self._owner(me), str((self._seen(me, ref) or {}).get("about") or "")
        said = self._module_says(req, mid, recorded=True) if owner else Says("", "", ("/modules", "Modules"))
        return said._replace(body=(f"<p>{e(about)}</p>" if about else "") + said.body + self.asks_section(mid) + self.brings_section(me, mid)
                             + (self._module_removal_html(me, mid) if owner and mid in self.hub.installed_modules() else ""))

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
        hub, rows = self.hub, ""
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
            if kind == "action":
                links += [f'<li><a href="/actions/{e(k)}">{e(k)}</a></li>' for k in code]
            if links:
                rows += (f'<h3>{e(rt.plural)} <span class="count">{len(links)}</span></h3><ul class="plain">{"".join(links)}</ul>')
        return f'<div class="section" id="brings"><h2>What it brings</h2>{rows}</div>' if rows else ""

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
            said.append(f'Version {e(str(other["version"]))} waits for a policy owner ' + ("who did not review it to put it in force." if seen_by else "to review it."))
            yours = owner and (me["id"] not in seen_by or len(seen_by) > 1 or hub.may_approve_alone(me, "you reviewed it"))
        if owner and (asked := hub.module_removal_request(mid)):
            mine = asked["by"] == me["id"]
            said.append(f'{"You" if mine else self.who(asked["by"])} asked to remove it: a second policy owner approves that.')
            yours = yours or not mine or hub.may_approve_alone(me, "you asked for it")
        return " ".join(said), bool(yours)

    def modules_section(self, me: dict) -> str:
        """The modules in Setup's own page: each with its version and where it stands."""
        hub, rt = self.hub, self.hub.module_record_type()
        if rt is None or not self._may_read(me, rt.id):
            return ""
        recs = sorted(hub.search_records(me, rt.id, limit=None), key=lambda r: str(r.get("name") or r["id"]).lower())
        rows = "".join(f'<tr><th scope="row"><a href="/records/{e(rt.id)}/{e(r["id"])}">{e(str(r.get("name") or r["id"]))}</a></th>'
                       f'<td>{e(str(r.get("version") or ""))}</td><td>{self._status_of(rt, r)}</td><td>{e(str(r.get("brings") or ""))}</td></tr>' for r in recs)
        table = (f'<div class="tablewrap"><table><thead><tr><th scope="col">{e(rt.label)}</th><th scope="col">Version in force</th><th scope="col">Status</th>'
                 f'<th scope="col">What it brings</th></tr></thead><tbody>{rows}</tbody></table></div>') if rows else '<p class="muted">Nothing is installed yet.</p>'
        return (f'<section class="children contents" id="installed" aria-labelledby="installed-h"><h2 id="installed-h"><a href="/records/{e(rt.id)}">{e(rt.plural)}</a> '
                f'<span class="count">{len(recs)}</span></h2>{table}{f"<p>{more}</p>" if (more := self.setup_new(me, rt.id, "btn secondary")) else ""}</section>')
