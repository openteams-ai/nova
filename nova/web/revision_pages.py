"""Dropping a revision on the web: the button on the record's page, and the dialog that says what follows and asks why (or says why it is
not dropped). What it does is ``Hub.drop_revision``'s (nova/revisions.py). Mixed into the web App."""
from __future__ import annotations

import html

from .. import schema
from ..hub import Conflict, Denied, Invalid

e = html.escape


class RevisionPages:
    """Mixed into the web App."""

    def revision_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/drop-revision"
        R("GET", one, self.page_drop_revision)
        R("POST", one, self.post_drop_revision)

    def drop_offer(self, me, rt, ref: str) -> tuple[str, str]:
        """``(the button, why not)`` for a record that is a revision its type lets people drop: one of them is "", and both are for
        any other record."""
        hub = self.hub
        if not ((rt.lifecycle or {}).get("drop_revision") and hub.droppable(rt, hub.records.read(*ref.split("/", 1)))):
            return "", ""
        label, why = rt.lifecycle["drop_revision"]["label"], hub.drop_refusal(me, ref)
        if why:
            return "", f"<li><b>{e(label)}</b>: {e(why)}</li>"
        return f'<a class="btn danger-subtle" href="{e(self.record_href(ref))}/drop-revision" data-modal>{e(label)}…</a>', ""

    def page_drop_revision(self, req, rtype, rid, problem=None, typed: str = ""):
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.split("/", 1)[0]), rec)
        href, kind = self.record_href(ref), schema.mid_sentence(rt.label)
        says = (rt.lifecycle or {}).get("drop_revision") or {"label": "Drop this revision"}
        crumbs = [*self.location_crumbs(me, rt, ref), (href, hub.short_title(rec)), (None, says["label"])]
        why = hub.drop_refusal(me, ref)
        if why:
            why = why[:1].upper() + why[1:] + ("" if why[-1:] in ".!?" else ".")
            body = (f'<div data-modal-body><div class="flash error" role="alert"><p>{e(why)}</p></div>'
                    f'<div class="filters"><a class="btn secondary" href="{e(href)}" data-modal-close>Back</a></div></div>')
            return self.layout(req, "Can't drop this revision", body, crumbs=crumbs)
        live = schema.mid_sentence(rt.state_label(rt.lifecycle["in_use"]))
        n = schema.first(hub.droppable(rt, rec)["data"], rt.version) if rt.version else None
        back = f"revision {n}" if n not in (None, "") else "the last one"
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        body = (f'<div data-modal-body>{err}<p>This draft is put aside, and the {e(kind)} is {e(live)} again as {e(back)} says it: its text, '
                f'its file and its approval are as they were.</p>'
                f'<p>The work on the draft ends. Nothing is erased: the draft stays in the history.</p>'
                f'<form method="post" action="{e(href)}/drop-revision" class="card stack">'
                f'<input type="hidden" name="_version" value="{e(str((rec.get("meta") or {}).get("versionId", "")))}">'
                f'<label>Why it is dropped<span class="req" aria-hidden="true"> *</span>'
                f'<textarea name="reason" rows="3" required maxlength="{hub.DROP_WHY_MAX}">{e(typed)}</textarea>'
                f'<small>Kept with the record, for whoever reads its history.</small></label>'
                f'<div class="filters"><button class="danger">{e(says["label"])}</button>'
                f'<a class="btn secondary" href="{e(href)}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, f"{says['label']}?", body, crumbs=crumbs)

    def post_drop_revision(self, req, rtype, rid):
        from .server import Rendered
        f = self.form(req)
        ref = self.hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        why = str(f.get("reason") or "")
        try:
            self.hub.drop_revision(req["me"], ref, why, expected_version=f.get("_version") or None)
        except (Denied, Invalid) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_drop_revision(req, *ref.split("/", 1), problem=exc, typed=why)) from None
        raise self._redirect(self.record_href(ref))
