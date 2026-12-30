"""A record that came with a module and was changed here, on the web: the note on its page that the module has a newer text, and the
page that shows the differences, where whoever may edit the record takes that text or keeps theirs (``nova/shipped.py``). Mixed
into the web App."""
from __future__ import annotations

import html

from .. import visibility
from ..hub import Conflict, Denied, Invalid

e = html.escape


class ShippedPages:
    """Mixed into the web App."""

    def shipped_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)"
        R("GET", one + "/offered", self.page_offered)
        R("POST", one + "/offered", self.post_offered)

    def _part_named(self, module: str) -> str:
        part = next((p for p in self.hub.pack.all_parts() if p.id == module and p is not self.hub.pack), None) if module else None
        return f"the {part.organization.get('name') or module} module" if part else f"the {module} module" if module else "the organization's own files"

    def offered_note(self, ref: str) -> str:
        """The note that a record's module has a newer text for it, for the page to show whoever may edit the record."""
        offer = self.hub.shipped_offer(ref)
        if offer is None:
            return ""
        name = self._part_named(offer["module"])
        return (f'<div class="flash info offered-note" role="note"><p>{e(name[0].upper() + name[1:])} has a newer text for this, in version '
                f'{e(offer["version"])}. It was changed here, so it was left as it is. '
                f'<a href="{e(self.record_href(ref))}/offered">See the differences</a></p></div>')

    def page_offered(self, req, rtype, rid, problem=None):
        me, hub, ref = req["me"], self.hub, f"{rtype}/{rid}"
        rec = hub.read_record(me, ref)
        rt = hub.type_for(hub._type(rtype), rec)
        if not hub.may(me, "edit", ref):
            raise Denied(f"only someone who may edit {hub.records_words(rtype)} sees what its module offers")
        href, name, offer = self.record_href(ref), hub.short_title(rec), hub.shipped_offer(ref)
        crumbs = [*self.location_crumbs(me, rt, ref), (href, name), (None, "Newer text")]
        if offer is None:
            return self.layout(req, f"Newer text for {name}", '<p class="muted">There is no newer text to take.</p>', crumbs=crumbs)
        unseen = visibility.hidden_keys(hub, me, rtype, where=ref)
        new = {**rec, **{k: v for k, v in offer["data"].items() if k not in unseen}}
        diff = self.fields_diff(me, rt, rec, {k: v for k, v in new.items() if v is not None})
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        said = self._part_named(offer["module"])
        ver = e(str((rec.get("meta") or {}).get("versionId", "")))

        def button(what: str, words: str, kind: str, sure: str) -> str:
            return (f'<form method="post" action="{e(href)}/offered" class="inline"><input type="hidden" name="_version" value="{ver}">'
                    f'<input type="hidden" name="do" value="{what}"><button class="{kind}" data-confirm="{e(sure)}">{words}</button></form>')
        body = (f'{err}<p>What would change if this took the text of version {e(offer["version"])} of {e(said)}.</p>'
                '<p class="muted diff-key">Taken out: <del>like this</del>. Put in: <ins>like this</ins>.</p>'
                + (diff or "<p class='muted'>The two say the same.</p>")
                + (f'<p>It is for {e(hub.group_words(offer["for"]))}: with the text, that and the policy owners become who may see it.</p>' if offer["for"] else "")
                + '<div class="filters">' + button("take", "Take the newer text", "primary", "Take the newer text? What was changed here stays in the history.")
                + button("keep", "Keep ours", "secondary", "Keep it as it is here? This version is not offered again.")
                + f'<a class="btn secondary" href="{e(href)}">Back</a></div>')
        return self.layout(req, f"Newer text for {name}", body, crumbs=crumbs)

    def post_offered(self, req, rtype, rid):
        from .server import Rendered
        me, ref, f = req["me"], f"{rtype}/{rid}", self.form(req)
        try:
            if f.get("do") == "take":
                self.hub.take_shipped(me, ref, expected_version=f.get("_version") or None)
            elif f.get("do") == "keep":
                self.hub.keep_ours(me, ref)
            else:
                raise Invalid("say whether to take the newer text or keep yours")
        except (Denied, Invalid) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_offered(req, rtype, rid, problem=exc)) from None
        raise self._redirect(self.record_href(ref))
