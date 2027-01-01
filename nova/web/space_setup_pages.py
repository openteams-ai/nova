"""What a space's page says of how the space works, and the one pick of the form that makes a space (#785). Mixed into the site beside
``SpecificationPages``, which shows what a specification's own page says."""
from __future__ import annotations

import html

from .. import approved, permission_lines, schema, space_choice, specifications, state_moves, visibility
from .. import specification_effects as effects
from ..hub import Invalid
from .specification_screens import SLOTS

e = html.escape
TYPES = 8   # as many types are named under a pick


class SpaceSetupPages:
    def space_section(self, me: dict, rt, ref: str, rec: dict) -> str:
        """The section of a space's page. Empty for a record that is set up by no specification."""
        fields = specifications.fields_of(rt)
        one = specifications.SPACE in fields   # which names the four: the page shows the five
        chain = one or specifications.through_permissions(fields)
        said = [(kind, f["label"]) for kind, f in fields.items() if kind not in specifications.replaced(self.hub)]
        if one:
            said += [(k, rt_.label) for k in specifications.NAMES if (rt_ := self.hub.record_type(k)) is not None]
        elif chain and self.hub.record_type(specifications.RECORDS) is not None:   # which the permission specification names; the three are written for it
            said.insert(0, (specifications.RECORDS, self.hub.record_type(specifications.RECORDS).label))
        rows = "".join(f'<li data-kind="{e(kind)}"><b>{e(label)}:</b> {self._in_the_space(me, kind, specifications.followed(self.hub, kind, rec))}'
                       f'{self._other_permissions(me, ref) if kind == (specifications.SPACE if one else specifications.PERMISSIONS) else ""}</li>'
                       for kind, label in said)
        return (f'<section class="children specifications" aria-labelledby="specs-h"><h2 id="specs-h">How it works</h2>'
                f'<ul class="{"plain space-five" if one else "plain"}">{rows}</ul>{self._starts_here(me, ref)}{self._chain(me, rec) if chain else ""}{self._no_line_yet(me, rec) if chain else ""}'
                f'{self._shown_to_nobody(me, ref) if specifications.set_up_by(fields) else ""}'
                f'{self._permissions_waiting(me, lambda r: r["key"] == ref)}</section>') if rows else ""

    def _chain(self, me: dict, rec: dict) -> str:
        """What comes of the two in a space: each type it offers that the reader may open, the workflow of a new one there, and its
        screens. A workflow or a screen they may not open is not named, and nothing is shown to who may not open the record specification
        that says it."""
        hub = self.hub
        ref = specifications.followed(hub, specifications.RECORDS, rec)
        records = None if self._record_closed(me, ref) else specifications.says(hub, ref)
        rows = ""
        for t in effects.offered(hub, records) if records else []:
            rt = hub.record_type(t)
            if rt is None or not hub.may_read(me, t):
                continue
            flow = specifications.workflow_of(hub, rt, rec) or effects.usual_workflow(rt)
            screens = "; ".join(f"{e(SLOTS.get(n, n))}: {e(self._screen_called(me, sid))}" for n in effects.names(hub, rt)
                                if (sid := specifications.screen_of(hub, rt, n, rec)))
            rows += (f'<tr><th scope="row">{e(rt.plural)}</th><td>{self._flow_named(me, flow)}</td>'
                     f'<td>{screens or "The usual ones"}</td></tr>')
        return (f'<table class="list space-chain"><thead><tr><th scope="col">Type</th><th scope="col">Workflow</th>'
                f'<th scope="col">Screens</th></tr></thead><tbody>{rows}</tbody></table>') if rows else ""

    def _starts_here(self, me: dict, ref: str) -> str:
        """Below the specifications: which workflows start in the space by the clock, and when next (#788)."""
        return self.clock_here(me, ref)

    def _in_the_space(self, me: dict, kind: str, ref: str) -> str:
        if not ref and kind == specifications.WORKFLOWS:
            return "None: every type is on its usual workflow"
        if not ref and kind == specifications.SCREENS:
            return "None: every type is on the screens Standard names, with the usual left panel"
        if not ref or ref == specifications.closed(kind):
            return "None in force: nobody may do anything here"
        return self._specification(me, ref)

    def _no_line_yet(self, me: dict, rec: dict) -> str:
        """The types the space holds that its permission specification has no line for, those the reader may open."""
        hub = self.hub
        records, ref = (specifications.followed(hub, k, rec) for k in (specifications.RECORDS, specifications.PERMISSIONS))
        if self._record_closed(me, records) or self._record_closed(me, ref):
            return ""
        of = permission_lines.by_type_of(permission_lines.in_force(hub, ref))
        missing = [rt.plural for t in permission_lines.types_of(hub, specifications.says(hub, records) or {})
                   if (rt := hub.record_type(t)) is not None and of(rt) is None and hub.may_read(me, t)]
        return f'<p class="flash warning" role="status">No line yet: {e(", ".join(missing))}. Nobody may open such records here.</p>' if missing else ""

    def _named_for(self, me: dict, ref: str) -> str:
        """A specification by name, for who may open it."""
        if not ref:
            return "none"
        if self._record_closed(me, ref):
            return e(specifications.choice(self.hub, me, ref))
        return f"<b>{e(str((specifications.says(self.hub, ref) or {}).get('name') or 'one that is not in force'))}</b>"

    def then_picked(self, rt, form: dict, data: dict) -> dict:
        """The form that makes a space: the workflow and screen specification picked beside the permission specification that was picked."""
        fields = specifications.fields_of(rt)
        perm = schema.ref_of(schema.first(data, fields[specifications.PERMISSIONS]["path"])) if specifications.PERMISSIONS in fields else None
        for kind in specifications.REPLACED:
            if (f := fields.get(kind)) and perm and (got := form.get(f"then:{perm}:{kind}")):
                data = schema.put(data, f["path"], {"reference": str(got)})
        return data

    def _then(self, me: dict, rt, perm: str, chosen: dict) -> str:
        """What comes beside one permission specification, of the workflow and the screen specifications written for its record
        specification: the one there is, a choice where there are several, or the usual. ``chosen``: what is picked already, by kind."""
        hub, fields = self.hub, specifications.fields_of(rt)
        if not specifications.split(hub):
            return ""
        records = permission_lines.linked(specifications.says(hub, perm)) or specifications.default(hub, specifications.RECORDS)
        out = ""
        for kind in specifications.REPLACED:
            if (f := fields.get(kind)) is None:
                continue
            found = specifications.written_for.written_against(hub, kind, records)
            usual = "every type on its usual workflow" if kind == specifications.WORKFLOWS else "every type on its usual screens"
            if len(found) < 2:
                out += f'<p class="muted">{e(f["label"])}: {self._named_for(me, found[0]) if found else usual}</p>'
                continue
            options = "".join(
                f'<option value="{e(r)}"{" selected" if chosen.get(kind) == r else ""}>'
                f'{e(specifications.choice(hub, me, r) if self._record_closed(me, r) else str(specifications.says(hub, r).get("name")))}</option>' for r in found)
            out += (f'<label class="space-then-pick"><span>{e(f["label"])}</span><select name="then:{e(perm)}:{e(kind)}">'
                    f'<option value="">Choose…</option>{options}</select></label>')
        return f'<div class="space-then">{out}</div>'

    def space_pick(self, me: dict, rt, f: dict, rec: dict | None) -> str:
        """The one pick of the form that makes a space: the permission specifications in force, Standard first, each with the types that
        come with it. "" for any other field, for a space that is there, and where a space also names a record specification."""
        hub, fields = self.hub, specifications.fields_of(rt)
        if (s := fields.get(specifications.SPACE)) and f["path"] == s["path"]:
            return "" if (rec or {}).get("id") or f.get("_preview") or not visibility.may_field(hub, me, rt, f, write=True) \
                else self._one_pick(me, f, rec)
        if (rec or {}).get("id") or f.get("_preview") or not specifications.through_permissions(fields) \
                or f["path"] != fields[specifications.PERMISSIONS]["path"] or not visibility.may_field(hub, me, rt, f, write=True):
            return ""
        offered = sorted(specifications.in_force_of(hub, specifications.PERMISSIONS), key=lambda r: r != permission_lines.STANDARD)
        chosen = schema.ref_of(schema.first(rec or {}, f["path"]))
        chosen = chosen if chosen in offered else offered[0] if offered else ""
        names = {r: str(specifications.says(hub, r).get("name")) for r in offered}
        for r, name in list(names.items()):   # two of one name are told apart by the end of their address
            if list(names.values()).count(name) > 1:
                names[r] = f"{name} · {r[-6:]}"
        picked = {k: specifications.named(rt, rec, k) for k in specifications.REPLACED} if rec else {}
        rows = "".join(
            f'<div class="space-pick-one"><label class="radio multi"><input type="radio" class="opt-input" name="{e(f["path"])}" value="{e(r)}" '
            f'required{" checked" if r == chosen else ""}> {e(names[r])}</label>'
            f'{self._comes_with(me, r)}{self._then(me, rt, r, picked)}</div>' for r in offered)
        return (f'<fieldset class="choices options space-pick"><legend>{e(f["label"])}</legend>{rows}'
                '<p class="muted">It says who may do what, and brings the types, their workflows and screens.</p></fieldset>')

    def _one_pick(self, me: dict, f: dict, rec: dict | None) -> str:
        """The space specifications in force that the reader is not kept from, Standard first, each with the types that come with it."""
        hub = self.hub
        standard = f"{specifications.SPACE}/{specifications.STANDARD}"
        offered = sorted((r for r in specifications.in_force_of(hub, specifications.SPACE) if not hub.kept_from(me, r)), key=lambda r: r != standard)
        chosen = schema.ref_of(schema.first(rec or {}, f["path"]))
        chosen = chosen if chosen in offered else offered[0] if offered else ""
        names = {r: str(specifications.says(hub, r).get("name")) for r in offered}
        for r, name in list(names.items()):   # two of one name are told apart by the end of their address
            if list(names.values()).count(name) > 1:
                names[r] = f"{name} · {r[-6:]}"
        rows = "".join(
            f'<div class="space-pick-one"><label class="radio multi"><input type="radio" class="opt-input" name="{e(f["path"])}" value="{e(r)}" '
            f'required{" checked" if r == chosen else ""}> {e(names[r])}</label>'
            f'{self._types_with(me, schema.ref_of(specifications.says(hub, r).get(specifications.NAMES[specifications.RECORDS])))}</div>'
            for r in offered)
        return (f'<fieldset class="choices options space-pick"><legend>{e(f["label"])}</legend>{rows}'
                '<p class="muted">It brings the types, their workflows and screens, and says who may do what.</p></fieldset>')

    def _comes_with(self, me: dict, ref: str) -> str:
        """The types that come with a permission specification, those the reader may open; none for who may not open the record
        specification that lists them."""
        named = permission_lines.linked(specifications.says(self.hub, ref)) or specifications.default(self.hub, specifications.RECORDS)
        return self._types_with(me, named)

    def _types_with(self, me: dict, named: str) -> str:
        """The types of the record specification ``named``, those the reader may open."""
        hub = self.hub
        if not named or self._record_closed(me, named):
            return ""
        records = specifications.says(hub, named)
        if records is None:
            return '<p class="muted">Nothing new can be made with it: its record specification is not in force.</p>'
        types = [hub.record_type(t).plural for t in permission_lines.types_of(hub, records) if hub.may_read(me, t)]
        more = f" and {len(types) - TYPES} more" if len(types) > TYPES else ""
        return f'<p class="muted">{e(", ".join(types[:TYPES]))}{more}</p>' if types else ""

    def space_setup_changes(self, me: dict, row: dict) -> str:
        """Of a proposed change of what a space uses, beside who gains and who loses: the specifications, the types, the workflows, screens
        and left panel that change, and what becomes of the records."""
        hub, ref, p = self.hub, row["key"], row["payload"]
        if ref == space_choice.ORGANIZATION:
            return ""
        try:
            was, now = hub.space_setup(ref, p["to"], {k: new for k, (new, _) in (p.get("also") or {}).items()})
        except Invalid as exc:
            return f"<p>It cannot be approved as it stands: {e(str(exc))}</p>"
        rt = hub.record_type(ref.partition("/")[0])
        told = "".join(f"<li><b>{e(specifications.KINDS[k].label)}:</b> {self._named_for(me, new)} instead of {self._named_for(me, old)}.</li>"
                       for k, (new, old) in (p.get("also") or {}).items())
        if hub.names_one(ref):
            told = "".join(f"<li><b>{e(specifications.KINDS[k].label)}:</b> {self._named_for(me, new)} instead of {self._named_for(me, old)}.</li>"
                           for k in specifications.NAMES
                           if (new := specifications.followed(hub, k, now)) != (old := specifications.followed(hub, k, was)))
        choice = state_moves.choice_of_rows(p.get("records"))
        groups = state_moves.of_space(hub, ref, was, now)
        records = self._records_there(me, groups, None if choice is None else choice["move"], (choice or {}).get("map") or {},
                                      lambda g: (g.type, g.key), lambda g: f"{g.type}|{g.key}", "") if groups else ""
        return f'<ul class="plain spec-steps">{told}{self._setup_steps(me, ref, was, now)}</ul>{records}'

    def new_version_says(self, me: dict, ref: str, rec: dict) -> str:
        """Of a new version of a space specification that waits, for who reads who may do what: in each space that uses it, who gains and
        who loses, how much open work changes hands, and what else holds otherwise. Spaces the reader may not open are counted, not
        named."""
        hub, said = self.hub, specifications.says(self.hub, ref)
        if said is None or rec.get(approved.STATUS) in (approved.IN_FORCE, approved.RETIRED) or not self._may_review_access(me):
            return ""
        of = lambda data: {k: schema.ref_of(data.get(name)) or specifications.closed(k) for k, name in specifications.NAMES.items()}   # noqa: E731
        was, now = of(said), of(rec)
        spaces = [s for s, rt, data in specifications.linked_spaces(hub) if specifications.named(rt, data, specifications.SPACE) == ref]
        if was == now or not spaces:
            return ""
        before, after = ((specifications.says(hub, x[specifications.PERMISSIONS]) or {}).get("lines") or [] for x in (was, now))
        gains = "".join(f"<li>{x}</li>" for x in self._compared(before, after))
        gains = f'<ul class="plain">{gains}</ul>' if gains else "<p>Nobody may do more, or less.</p>"
        keep = "<p>Records that are there keep the workflow they have; only new ones take the new one.</p>" \
            if was[specifications.WORKFLOWS] != now[specifications.WORKFLOWS] and not state_moves.of_specification(hub, ref, rec) else ""
        seen, hidden = self.spaces_told(me, spaces)
        out = ""
        for s in seen:
            steps = self._steps_between(me, s, was, now)
            out += (f'<li><h3>{self.record_link(s)}</h3>{gains}{self._work_that_goes(hub.kept_there(s), before, after)}'
                    f'{f"<ul class=plain>{steps}</ul>" if steps else ""}</li>')
        if hidden:
            under = [x for s in spaces if s not in seen for x in hub.kept_there(s)["scope"]["$in"]]
            out += (f'<li><h3>{e(schema.counted(hidden, "space"))} you may not open</h3>{gains}'
                    f'{self._work_that_goes({"scope": {"$in": under}}, before, after)}</li>')
        return f'<h3>In the spaces that use it, once it is approved</h3>{keep}<ul class="plain new-version">{out}</ul>' if out else ""

    def _setup_steps(self, me: dict, ref: str, was: dict, now: dict) -> str:
        """What holds otherwise in the space, as sentences; nothing of a record specification the reader may not open."""
        of = lambda data: {k: specifications.followed(self.hub, k, data) for k in specifications.NAMES}   # noqa: E731
        return self._steps_between(me, ref, of(was), of(now))

    def _steps_between(self, me: dict, ref: str, was: dict, now: dict) -> str:
        """The same from the four specifications ``was``, by kind, to the four ``now``."""
        hub = self.hub
        old, new = was[specifications.RECORDS], now[specifications.RECORDS]
        if self._record_closed(me, old) or self._record_closed(me, new):
            return ""
        offered = set(effects.offered(hub, specifications.says(hub, new)))
        steps = [(what, [t for t in types if hub.may_read(me, t)]) for what, types in
                 (effects.steps(hub, specifications.RECORDS, specifications.says(hub, old), specifications.says(hub, new)) if old != new else ())
                 if what in ("in", "out")]
        steps = [(what, types) for what, types in steps if types]
        for kind in specifications.REPLACED:
            said = (specifications.says(hub, x[kind]) or {} for x in (was, now))
            steps += [s for s in effects.steps(hub, kind, *said) if s[0] == "panel" or s[1] in offered and hub.may_read(me, s[1])]
        seen = [] if self._record_closed(me, ref) else [ref]
        return "".join(f"<li>{self._step_said(me, s, seen, s[0] == 'screen')}</li>" for s in steps)

    def spaces_coming(self, me: dict, ref: str, rec: dict) -> str:
        """Of the first workflow or screen specification for a record specification: the spaces that come to use it when it is approved,
        those the reader may not open as a number."""
        seen, hidden = self.spaces_told(me, specifications.takes_on(self.hub, ref, rec))
        if not seen and not hidden:
            return ""
        more = f" and {hidden} you may not open" if seen and hidden else f"{schema.counted(hidden, 'space')} you may not open" if hidden else ""
        names = ", ".join(self.record_link(s) for s in seen)
        return f'<p class="spaces-coming"><b>From its approval, these use it:</b> {names}{more}.</p>'
