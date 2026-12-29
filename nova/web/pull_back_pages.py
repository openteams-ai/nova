"""Taking a record back on the web: the button on its page for whoever sent it on, and the dialog that says what follows. What it does is
``Hub.take_back``'s (nova/pull_back.py). Pulling a finished record back is a move like any other, asked why in its own dialog. Mixed into the web
App."""
from __future__ import annotations

import html

from .. import schema
from ..hub import Conflict, Denied, Invalid

e = html.escape


class PullBackPages:
    """Mixed into the web App."""

    def pull_back_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/take-back"
        R("GET", one, self.page_take_back)
        R("POST", one, self.post_take_back)

    def take_back_offer(self, me, ref: str) -> tuple[str, str]:
        """``(the button, why not)`` for whoever sent the record where it is: one of them is "", and both are for anyone else."""
        offer = self.hub.take_back_offer(me, ref)
        if offer is None:
            return "", ""
        if offer["why"]:
            return "", f"<li><b>Take back</b>: {e(offer['why'])}</li>"
        return f'<a class="btn secondary" href="{e(self.record_href(ref))}/take-back" data-modal>Take back…</a>', ""

    def under_note(self, me, rt, rec: dict) -> str:
        """What a finished record's page says when something right under it was pulled back since: how many, each a link."""
        back = self.hub.pulled_back_under(me, rt, rec)
        if not back:
            return ""
        links = ", ".join(self._family_link(r, me=me) for r in back[:5]) + (f" and {len(back) - 5} more" if len(back) > 5 else "")
        said = "1 item under it was pulled back" if len(back) == 1 else f"{len(back)} items under it were pulled back"
        return f'<p class="wfs-waits">{said}: {links}</p>'

    def page_take_back(self, req, rtype, rid, problem=None, typed: str = ""):
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.split("/", 1)[0]), rec)
        href, kind = self.record_href(ref), schema.mid_sentence(rt.label)
        crumbs = [*self.location_crumbs(me, rt, ref), (href, hub.short_title(rec)), (None, "Take back")]
        offer = hub.take_back_offer(me, ref)
        why = offer["why"] if offer else "you did not send it where it is now, or nobody is waited for there"
        if why:
            why = why[:1].upper() + why[1:] + ("" if why[-1:] in ".!?" else ".")
            body = (f'<div data-modal-body><div class="flash error" role="alert"><p>{e(why)}</p></div>'
                    f'<div class="filters"><a class="btn secondary" href="{e(href)}" data-modal-close>Back</a></div></div>')
            return self.layout(req, "Can't take it back", body, crumbs=crumbs)
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        body = (f'<div data-modal-body>{err}<p>The {e(kind)} goes back to {e(offer["to_label"])}, and the work there is yours again. '
                f'Whoever was to go on with it no longer has it.</p>'
                f'<form method="post" action="{e(href)}/take-back" class="card stack">'
                f'<input type="hidden" name="_version" value="{e(str((rec.get("meta") or {}).get("versionId", "")))}">'
                f'<label>Note<textarea name="comment" rows="2">{e(typed)}</textarea>'
                f'<small>If you want to say why. It is kept in the history.</small></label>'
                f'<div class="filters"><button>Take back</button>'
                f'<a class="btn secondary" href="{e(href)}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, "Take it back?", body, crumbs=crumbs)

    def post_take_back(self, req, rtype, rid):
        from .server import Rendered
        f = self.form(req)
        ref = self.hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        said = str(f.get("comment") or "")
        try:
            self.hub.take_back(req["me"], ref, said, expected_version=f.get("_version") or None)
        except (Denied, Invalid) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_take_back(req, *ref.split("/", 1), problem=exc, typed=said)) from None
        raise self._redirect(self.record_href(ref))
