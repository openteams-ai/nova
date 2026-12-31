"""Deleting a record on the web: the dialog that asks why (or says why it is not deleted), the note on a deleted record's page,
and the Deleted list in the organization's settings, where an administrator restores one. Mixed into the web App.

There is one Delete for every record, in its "…" menu, for whoever is on its type's Delete list. What it does is
``Hub.delete_record``'s: a type whose lifecycle puts a record aside makes that move, any other is marked."""
from __future__ import annotations

import html
import urllib.parse

from .. import doable
from .. import schema
from ..hub import Conflict, Denied, Invalid

e = html.escape


class DeletionPages:
    """Mixed into the web App."""

    def deletion_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)"
        R("GET", one + "/delete", self.page_delete)
        R("POST", one + "/delete", self.post_delete)
        R("POST", one + "/undelete", self.post_undelete)
        R("GET", r"/settings/deleted", self.page_deleted)

    def delete_href(self, ref: str, back: str = "") -> str:
        return f"{self.record_href(ref)}/delete" + (f"?{urllib.parse.urlencode({'_back': back})}" if back else "")

    # ------------------------------------------------------------------------------------------ deleting one
    def page_delete(self, req, rtype, rid, problem=None, typed: str = ""):
        """The dialog of Delete: what happens, and why it is deleted, which is required; or, for a record that is not deleted now,
        why not, with no form."""
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"   # (one converted since is found by the address it had)
        rtype = ref.split("/", 1)[0]
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(rtype), rec)
        back = self.safe_back(req["query"].get("_back") or (req.get("_form") or {}).get("_back"))
        href, name, kind = self.record_href(ref), hub.short_title(rec), schema.mid_sentence(rt.label)
        crumbs = [*self.location_crumbs(me, rt, ref), (href, name), (None, "Delete")]
        why = hub.delete_refusal(me, ref) if hub.record_type(rtype) else "It belongs to a module that was removed: it is kept as it is."
        if why:
            body = (f'<div data-modal-body><div class="flash error" role="alert"><p>{e(why)}</p></div>'
                    f'<div class="filters"><a class="btn secondary" href="{e(back or href)}" data-modal-close>Back</a></div></div>')
            return self.layout(req, f"Can't delete this {kind}", body, crumbs=crumbs)
        t = hub.aside_move(rt, rec) if (rt.lifecycle or {}).get("gone") else None
        if t and (t.get("sign") or [n for n in t["asks"] if n != hub.why_field(rt, t)]):   # its move asks for more than the reason
            raise self._redirect(f"{href}/move?{urllib.parse.urlencode({'to': t['to'], **({'_back': back} if back else {})})}")
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        said = self.move_confirm(rt, t, rec) if t else ""   # what follows, as its type says it
        body = (f'<div data-modal-body>{err}'
                f'<p>{e(name)} leaves every list, search and tree. Nothing is erased: its history stays, its link still opens it, and '
                f'an administrator can restore it.</p>' + (f'<p class="move-follows">{e(said)}</p>' if said else "") +
                f'<form method="post" action="{e(href)}/delete" class="card stack">'
                f'<input type="hidden" name="_version" value="{e(str((rec.get("meta") or {}).get("versionId", "")))}">'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "")
                + f'<label>Why it is deleted<span class="req" aria-hidden="true"> *</span>'
                f'<textarea name="reason" rows="3" required maxlength="{hub.DELETE_WHY_MAX}">{e(typed)}</textarea>'
                f'<small>Kept with the record, for whoever reads its history.</small></label>'
                f'<div class="filters"><button class="danger">Delete</button>'
                f'<a class="btn secondary" href="{e(back or href)}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, f"Delete this {kind}?", body, crumbs=crumbs)

    def post_delete(self, req, rtype, rid):
        """Delete it, then on to where it was: what held it, or its type's list. Refused, the dialog says why, with what was typed."""
        from .server import Rendered
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rtype, rid = ref.split("/", 1)
        f = self.form(req)
        before = hub.records.read(rtype, rid)
        try:
            hub.delete_record(me, ref, str(f.get("reason") or ""), expected_version=f.get("_version") or None)
        except (Denied, Invalid) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_delete({**req, "_form": f}, rtype, rid, problem=exc, typed=str(f.get("reason") or ""))) from None
        rt = hub.record_type(rtype)
        up = hub.direct_owner(before, rt) or (hub.parent_of(rt, before) if rt.parent else None)
        there = up and not hub.kept_from(me, up) and self._may_read(me, up.split("/", 1)[0])
        back = self.safe_back(f.get("_back"))
        if back and urllib.parse.urlsplit(back).path.rstrip("/") == self.record_href(ref):   # its own page: on to what held it
            back = ""
        raise self._redirect(back or (self.record_href(up) if there else f"/records/{rtype}"))

    # ------------------------------------------------------------------------------------------ a deleted one's page
    def deleted_note(self, me, rt, rec: dict, ref: str) -> str:
        """The banner of a deleted record's page: when, by whom and why, that it is kept, and Restore for an administrator."""
        said = self.hub.deleted_said(rec, rt)
        if said is None:
            return ""
        why = f': “{e(said["why"])}”' if said["why"] else ""
        restore = ""
        if self.hub.may_restore(me):
            no = self.hub.restore_refusal(me, ref)
            restore = f'<p>It is not restored now. {e(no)}</p>' if no else self._restore_form(ref)
        return (f'<div class="flash warning deleted-note" role="note"><p><b>Deleted</b> {self._at(said["at"] or "")} by '
                f'{e(said["name"])}{why}</p><p>It is in no list, search or tree. Its history and signatures are kept'
                + ("." if restore else ", and an administrator can restore it.") + f'</p>{restore}</div>')

    def _restore_form(self, ref: str, back: str = "", name: str = "") -> str:
        return (f'<form method="post" action="{e(self.record_href(ref))}/undelete" class="inline">'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "")
                + f'<button class="secondary"{f" aria-label={chr(34)}Restore {e(name)}{chr(34)}" if name else ""}>{doable.title("record.restore")}</button></form>')

    def post_undelete(self, req, rtype, rid):
        me, ref = req["me"], f"{rtype}/{rid}"
        back = self.safe_back(self.form(req).get("_back"))
        try:
            self.hub.restore_record(me, ref)
        except (Denied, Invalid) as exc:
            from .server import Rendered
            body = (f'<div class="flash error" role="alert">{self.refusal_html(exc)}</div>'
                    f'<p><a class="btn secondary" href="{e(back or self.record_href(ref))}">Back</a></p>')
            raise Rendered(403 if isinstance(exc, Denied) else 422, self.layout(req, "Not restored", body)) from None
        raise self._redirect(back or self.record_href(ref))

    # ------------------------------------------------------------------------------------------ the Deleted list
    def page_deleted(self, req):
        """Every record put aside that the reader may open, the last deleted first, each with who, when, why and Restore."""
        me, hub = req["me"], self.hub
        got = hub.deleted_records(me)
        rows = "".join(
            f'<tr><td><a href="{e(self.record_href(r["ref"]))}">{e(hub.labelled(r["rec"], key_last=True))}</a></td>'
            f'<td>{e(r["rt"].label)}</td><td>{e(r["name"])}<br><span class="muted small">{self._at(r["at"] or "")}</span></td>'
            f'<td>{e(r["why"])}</td><td>'
            + (f'<span class="muted small">{e(r["refusal"])}</span>' if r["refusal"] else
               self._restore_form(r["ref"], "/settings/deleted", hub.title(r["rec"])))
            + "</td></tr>" for r in got["rows"])
        more = (f'<p class="muted">The last {len(got["rows"])} of {got["n"]}. An older one is restored from its own page.</p>'
                if got["n"] > len(got["rows"]) else "")
        kept = '<p class="muted">Some deleted records are kept from you and are not shown.</p>' if got["hidden"] else ""
        body = ('<p>What was deleted is put aside, never erased. Restoring a record puts it back where it was, with its history.</p>'
                + (f'<div class="tablewrap"><table class="deleted-list"><thead><tr><th scope="col">Record</th><th scope="col">Type</th>'
                   f'<th scope="col">Deleted by</th><th scope="col">Why</th><th scope="col"><span class="visually-hidden">Restore</span></th>'
                   f'</tr></thead><tbody>{rows}</tbody></table></div>' if rows else "<p class='muted'>Nothing is deleted.</p>") + more + kept)
        return self.layout(req, "Deleted", body, crumbs=[("/settings", "Settings"), (None, "Deleted")])
