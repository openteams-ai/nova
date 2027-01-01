"""The page on which a space specification and what it names that was never in force are read and approved as one
(``nova/specification_set.py``): each part in words, who may do what with each type, which workflow and screens each type gets, and the one
approval. Whoever may not open a part that waits gets no page; one that is shared and shut to them is not named and nothing it says is
shown. Mixed into the site."""
from __future__ import annotations

import html
import urllib.parse

from .. import approved, permission_lines, schema, specification_effects as effects, specification_set, specifications, workflow_naming, written_for
from ..hub import Denied, Invalid, NotFound
from .permission_pages import LABELS
from .specification_screens import SLOTS

e = html.escape
PAGE = "/specification-sets"


class SpecificationSetPages:
    def specification_set_routes(self, R) -> None:
        R("GET", PAGE + r"/(?P<rid>[\w.-]+)", self.page_specification_set)
        R("POST", PAGE + r"/(?P<rid>[\w.-]+)/(?P<verb>send|approve)", self.post_specification_set)

    def set_href(self, ref: str) -> str:
        return f"{PAGE}/{urllib.parse.quote(ref.partition('/')[2])}"

    def set_link(self, me: dict, ref: str) -> str:
        """On the page of a space specification that names what is not in force yet: the way to the one approval."""
        hub = self.hub
        if waits := workflow_naming.pending(hub, ref):
            return (f'<p class="flash info spec-set-link">It waits with a workflow that was proposed with a line of it. '
                    f'<a class="btn secondary" href="/define/together/{e(waits["together"])}">Approve them together</a></p>')
        if ref.partition("/")[0] != specifications.SPACE:
            return ""
        more = len(specification_set.parts(hub, ref)) - 1
        if not (more or specification_set.sent(hub, ref)) or self._record_closed(me, ref):
            return ""
        said = f"It names {schema.counted(more, 'specification')} not in force yet. " if more else ""
        return (f'<p class="flash info spec-set-link">{e(said)}<a class="btn secondary" href="{e(self.set_href(ref))}">'
                'Approve all together</a></p>')

    def _set_parts(self, me: dict, ref: str) -> list[str]:
        """The parts of a set, each of which the reader may open: what would go together now, and what was sent."""
        hub = self.hub
        if hub.records.read(*ref.split("/", 1)) is None or self._record_closed(me, ref):
            raise NotFound(f"there is no {ref}")
        got = specification_set.sent(hub, ref)
        out = list(dict.fromkeys([*(got["parts"] if got else ()), *specification_set.parts(hub, ref)]))
        if any(self._record_closed(me, p) for p in out):
            raise Denied("it names a specification you may not open, so it is not yours to read here")
        return sorted(out, key=lambda p: (p == ref, [*specification_set.ORDER, specifications.SPACE].index(p.partition("/")[0])))

    def page_specification_set(self, req, rid: str, error: Exception | None = None):
        me, hub = req["me"], self.hub
        ref = f"{specifications.SPACE}/{rid}"
        all_ = self._set_parts(me, ref)
        rec = hub.records.read(specifications.SPACE, rid)
        named = specification_set.named(hub, ref)
        err = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error else ""
        body = (err + self._set_list(me, ref, all_, named) + self._set_who(me, named) + self._set_flows(me, named)
                + (self.specification_over(me, hub.record_type(specifications.SPACE), ref, rec) if specifications.says(hub, ref)
                   else self._copies_by(me, rec))
                + self._set_acts(me, ref, all_))
        title = f"{rec.get('name') or specifications.KINDS[specifications.SPACE].label}: approve all together"
        crumbs = self.setup_crumbs([("/records", "Records"), (f"/records/{specifications.SPACE}", self.hub.record_type(specifications.SPACE).plural),
                                    (self.record_href(ref), str(rec.get("name"))), (None, "Approve all together")])
        return self.layout(req, title, body, crumbs=crumbs)

    def _set_list(self, me: dict, ref: str, all_: list[str], named: dict[str, str]) -> str:
        hub, rows = self.hub, ""
        for p in all_:
            kind, _, pid = p.partition("/")
            got = hub.records.read(kind, pid) or {}
            state = hub.record_type(kind).state_label(got.get(approved.STATUS))
            words = self._set_names(me, named) if kind == specifications.SPACE else ". ".join(specifications.in_words(hub, kind, got))
            about = f'<p>{e(str(got.get("about")))}</p>' if got.get("about") else ""
            rows += (f'<li data-part="{e(p)}"><h3>{e(specifications.KINDS[kind].label)}: {self.record_link(p)} '
                     f'<span class="muted">{e(state)}</span></h3>{self.written_in_a_chat(p, got)}{about}<p>{words if kind == specifications.SPACE else e(words)}</p></li>')
        return f'<section class="children" aria-labelledby="set-h"><h2 id="set-h">What goes together</h2><ul class="plain">{rows}</ul></section>'

    def _set_names(self, me: dict, named: dict[str, str]) -> str:
        """The four a space specification names, each by name, a shared one marked."""
        hub = self.hub
        out = []
        for kind in specification_set.ORDER:
            label = specifications.KINDS[kind].label
            p = named.get(kind)
            if not p:
                said = e(specifications.KINDS[kind].usual or "none")
            elif written_for.unborn(hub, p):
                said = self.record_link(p)
            else:
                said = (e(specifications.choice(hub, me, p)) if self._record_closed(me, p) else self.record_link(p)) + " (shared, in force)"
            out.append(f"{e(label)}: {said}")
        return "<br>".join(out)

    def _set_said(self, me: dict, named: dict[str, str], kind: str) -> dict | None:
        """What the one of a kind that the set names says, for a reader who may open it: {} for a kind it names none of."""
        p = named.get(kind)
        if not p:
            return {}
        return None if self._record_closed(me, p) else written_for.said(self.hub, p)

    def _set_types(self, me: dict, named: dict[str, str]) -> list:
        records = self._set_said(me, named, specifications.RECORDS)
        types = written_for.types_of(self.hub, records) if records else []
        return [rt for t in types if (rt := self.hub.record_type(t)) is not None]   # (every line that is signed, as on its own page)

    def _set_who(self, me: dict, named: dict[str, str]) -> str:
        said = self._set_said(me, named, specifications.PERMISSIONS)
        types = self._set_types(me, named)
        if said is None or not types:
            table = "<p>It is written for, or names, what you may not open.</p>"
        else:
            of = permission_lines.by_type_of(said.get("lines") or [])
            head = "".join(f'<th scope="col">{e(LABELS[a])}</th>' for a in permission_lines.ACTS)
            rows = ""
            for rt in types:
                line = of(rt)
                cells = (f'<td colspan="{len(permission_lines.ACTS)}">No line: nobody may open these</td>' if line is None else
                         "".join(f"<td>{self._line_cell(line, a, me)}</td>" for a in permission_lines.ACTS))
                rows += f'<tr><th scope="row">{e(rt.plural)}</th>{cells}</tr>'
            table = f'<div class="tablewrap"><table class="list set-who"><thead><tr><th scope="col">Type</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
        return f'<section class="children" aria-labelledby="set-who-h"><h2 id="set-who-h">Who may do what</h2>{table}</section>'

    def _set_flows(self, me: dict, named: dict[str, str]) -> str:
        flows, screens = (self._set_said(me, named, k) for k in (specifications.WORKFLOWS, specifications.SCREENS))
        types = self._set_types(me, named)
        rows = ""
        for rt in types:
            flow = "you may not open the specification"
            if flows is not None:
                given = next((r.get("workflow") for r in effects.rows(flows, "workflows") if r["type"] == rt.id), None)
                flow = self._flow_named(me, given or effects.usual_workflow(rt))
            shown = "you may not open the specification"
            if screens is not None:
                shown = "; ".join(f"{e(SLOTS.get(r.get('action'), r.get('action')))}: {e(self._screen_called(me, r['screen']))}"
                                  for r in effects.rows(screens, "screens") if r["type"] == rt.id) or "The usual ones"
            rows += f'<tr><th scope="row">{e(rt.plural)}</th><td>{flow}</td><td>{shown}</td></tr>'
        table = (f'<div class="tablewrap"><table class="list space-chain set-flows"><thead><tr><th scope="col">Type</th><th scope="col">Workflow</th>'
                 f'<th scope="col">Screens</th></tr></thead><tbody>{rows}</tbody></table></div>') if rows else "<p>No type to show.</p>"
        return f'<section class="children" aria-labelledby="set-flow-h"><h2 id="set-flow-h">Workflows and screens</h2>{table}</section>'

    def _set_acts(self, me: dict, ref: str, all_: list[str]) -> str:
        """Below what was read: the approval, or why it is not this reader's, and the way to send what is not sent as it is."""
        hub, url = self.hub, self.set_href(ref)
        wait = specification_set.waiting(hub, ref)
        moved = specification_set.changed(hub, ref)
        out = ""
        if wait and not moved:
            why, alone = specification_set.judged(hub, me, ref)
            seen = "".join(f'<input type="hidden" name="seen:{e(p)}" value="{e(hub._record_digest(hub.records.read(*p.split("/", 1))))}">' for p in wait)
            if why is None:
                meaning = specifications.APPROVED
                out += (f'<form method="post" action="{e(url)}/approve" class="card stack">{seen}'
                        f'<label>Comment<textarea name="comment" rows="2"></textarea></label><p class="sign">Approving is your electronic '
                        f'signature on each of the {schema.counted(len(wait), "specification")}: <b>“{e(meaning)}”</b>.</p>'
                        f'<label class="check"><input type="checkbox" name="_sign_ok" value="1" required> I have read it all, and I sign it</label>'
                        f'{self._sign_prompt(me)}<div class="filters"><button class="primary">Approve all</button></div></form>')
            else:
                out += f'<p class="flash warning" role="status">{e(why[:1].upper() + why[1:])}.</p>'
                if alone and hub.may_approve_alone(me, why):
                    out += self._alone_form(me, f"{url}/approve", seen)
        elif permission_lines.holds(hub, me, "editor") and len(all_) > 1:
            said = ('<p class="flash warning" role="status">Changed since it was sent: send it again.</p>' if wait and moved else
                    "<p>Send them for approval together. Another policy owner approves them.</p>")
            out += f'{said}<form method="post" action="{e(url)}/send"><button class="primary">Send all for approval</button></form>'
        return f'<section class="children" aria-labelledby="set-act-h"><h2 id="set-act-h">Approval</h2>{out or "<p>Nothing waits.</p>"}</section>'

    def post_specification_set(self, req, rid: str, verb: str):
        from .server import Rendered
        me, hub = req["me"], self.hub
        ref = f"{specifications.SPACE}/{rid}"
        self._set_parts(me, ref)
        f = self.form(req)
        try:
            if verb == "send":
                specification_set.send(hub, me, ref)
                raise self._redirect(self.set_href(ref))
            seen = {k[len("seen:"):]: str(v) for k, v in f.items() if k.startswith("seen:")}
            alone = self._alone_reason(req, f)
            if not alone:
                if not f.get("_sign_ok"):
                    raise Invalid("tick that you have read it all and sign it")
                self._confirm_signer(req, f)
            specification_set.approve(hub, me, ref, seen, str(f.get("comment") or ""), alone)
        except (Denied, Invalid) as exc:
            page = self.page_specification_set(req, rid, error=exc)
            raise Rendered(403 if isinstance(exc, Denied) else 422, page) from None
        raise self._redirect(self.record_href(ref))
