"""What a change of a specification does to the spaces that use it, said before anybody is asked to approve it (#774): on the page of the draft,
from which it is sent for approval, and where it is approved. What holds then and not now is ``nova/specification_effects.py``; of a permission
specification it is who gains and who loses (``PermissionPages.gains_and_losses``).

A workflow, a screen or a space the reader may not open is not named, and records are counted as the reader's own lists count them."""
from __future__ import annotations

import html

from .. import approved, listing, permission_lines, schema, space_panel, specifications
from .. import specification_effects as effects
from .specification_screens import SLOTS

e = html.escape
SAME = "Nothing a space follows: its name, or what it is for."
AS_BEFORE = "It is said in another way, and what holds in a space stays the same."
AS_STANDARD = "In a space the same holds as by Standard."


class SpecificationChanges:
    """Mixed into the web App, with ``SpecificationLines``."""

    def what_a_change_does(self, me: dict, rt, ref: str, rec: dict) -> str:
        """On the page of one that is not in force as it stands: the section that says what it would do."""
        if rec.get(approved.STATUS) not in (approved.DRAFT, approved.REVIEW) or rt.id in (specifications.PERMISSIONS, specifications.SPACE):
            return ""
        return (f'<section class="children spec-does" aria-labelledby="does-h"><h2 id="does-h">What this change does</h2>{self.spaces_coming(me, ref, rec)}{self.changes_said(me, rt, ref, rec)}'
                '<p class="muted">It counts once it is approved.</p></section>'
                + (self.line_records(me, ref, rec) if rt.id in (specifications.RECORDS, specifications.WORKFLOWS) else ""))

    def changes_said(self, me: dict, rt, ref: str, rec: dict) -> str:
        """Each thing that holds otherwise by ``rec`` than now, as a sentence; and of a space specification, the copies that the permission
        specification it names would refuse at the write."""
        said = self._holds_otherwise(me, rt, ref, rec)
        return said + self._copies_by(me, rec) if rt.id == specifications.SPACE else said

    def _copies_by(self, me: dict, rec: dict) -> str:
        named = schema.ref_of(rec.get(specifications.NAMES[specifications.PERMISSIONS]))
        if not named:
            return ""
        says = specifications.says(self.hub, named)
        if says is None:   # not approved yet: what it would say, for who may open it
            if self._record_closed(me, named):
                return ""
            says = self.hub.read_record(me, named)
        return self._copies_stopped(named, says.get("lines") or [])

    def _holds_otherwise(self, me: dict, rt, ref: str, rec: dict) -> str:
        kind, (was, itself) = rt.id, effects.compared_with(self.hub, ref)
        if not itself and self._record_closed(me, f"{kind}/{specifications.STANDARD}"):
            was = None
        seen, hidden = self.spaces_told(me, specifications.spaces_using(self.hub, ref))
        said = "".join(f"<li>{self._step_said(me, step, seen, bool(seen or hidden), ref)}</li>" for step in effects.steps(self.hub, kind, was, rec))
        lead = "" if itself or was is None else '<p class="muted">Compared with Standard, which a space goes by until it is given another.</p>'
        closed = self._without_lines(me, ref, rec) if kind == specifications.RECORDS else ""
        if said:
            return f'{lead}<ul class="plain spec-steps">{said}</ul>{closed}'
        if was is None or itself and not any(specifications.changes(self.hub, kind, was, rec)):
            return f"<p>{SAME}</p>{closed}"
        return f"<p>{AS_BEFORE if itself else AS_STANDARD}</p>{closed}"

    def _without_lines(self, me: dict, ref: str, rec: dict) -> str:
        """For a type that the record specification ``ref`` adds by ``rec``: the permission specifications written for it that have no line
        for it, so that nobody may open such records until a line is approved. Only those the reader may open are named."""
        hub = self.hub
        was = specifications.says(hub, ref)
        if was is None:   # a new one: nothing names it yet
            return ""
        added = sorted((t for t in specifications.offers_of(hub, rec) - specifications.offers_of(hub, was) if hub.record_type(t)),
                       key=lambda t: hub.record_type(t).label.casefold())
        rows, hidden = "", 0
        for spec in permission_lines.written_against(hub, ref) if added else []:
            of = permission_lines.by_type_of(permission_lines.in_force(hub, spec))
            missing = [t for t in added if of(hub.record_type(t)) is None]
            if not missing:
                continue
            if self._record_closed(me, spec):
                hidden += 1
            else:
                rows += f"<li>{self.record_link(spec)} has no line for {e(self._named_types(missing, many=True))}.</li>"
        if hidden:
            rows += f"<li>{e(schema.counted(hidden, 'permission specification'))} you may not open {'has' if hidden == 1 else 'have'} no line for one of them.</li>"
        return (f'<div class="flash warning spec-no-lines" role="status"><p>Nobody may open such records until a line is approved.</p><ul class="plain">{rows}</ul></div>'
                if rows else "")

    def _step_said(self, me: dict, step: tuple, seen: list[str], used: bool, ref: str = "") -> str:
        what, *more = step
        if what in ("out", "in", "order"):
            types = more[0]
            names = e(schema.sentence(self._named_types(types, many=True)))
            if what == "in":
                return f"<b>Offered from then on:</b> {names}."
            if what == "order":
                return f"<b>In another order:</b> {names}."
            those, one = self._those_there(me, types, seen)
            stay = f" {those} {'stays' if one else 'stay'}, and can be worked on as before." if used else ""
            return f"<b>No longer offered:</b> {names}. Nobody can make one there any more.{stay}"
        if what == "workflow":
            t, was, now = more
            rt = self.hub.record_type(t)
            those, one = self._those_there(me, [t], seen)
            if now is None:   # the type has no usual workflow of its own
                kept = f"; {those[0].lower()}{those[1:]} {'keeps' if one else 'keep'} {self._flow_named(me, was)}" if used else ""
                return (f"New {e(schema.mid_sentence(rt.plural if rt is not None else t))} will have "
                        f"no workflow{kept}.")
            goes = f" {those} {'keeps the workflow it' if one else 'keep the workflow they'} began with." if used else ""
            without = "" if self._shut_definition(me, "workflow", now) else "".join(
                f'<br><span class="spec-without">{e(x)}</span>' for x in effects.lost(self.hub, t, was, now))
            return (f"<b>{e(rt.plural if rt is not None else t)}:</b> a new one follows {self._flow_named(me, now)} instead of "
                    f"{self._flow_named(me, was)}.{goes}{without}")
        if what == "screen":
            t, name, was, now = more
            rt = self.hub.record_type(t)
            usual = self._usual_screen(me, rt, name) if rt is not None else "the usual one"
            if now is None and name not in schema.OPS and rt is not None and not rt.shared_screens.get(name) and rt.own_screen(name) is None:
                standard = f"{ref.partition('/')[0]}/{specifications.STANDARD}"
                rows = (specifications.says(self.hub, standard) or {}).get("screens") or () if ref != standard else ()
                now = next((r["screen"] for r in rows if r["type"] == t and r.get("action") == name), None)
                if now is None:
                    return (f"<b>{e(rt.plural)}, {e(name)}:</b> the screen “{e(name)}” is then missing for {e(schema.mid_sentence(rt.label))}. "
                            f"A way out that asks it asks only what it names itself.")
            called = lambda sid: f"<b>{e(self._screen_called(me, sid))}</b>" if sid else e(f"the one {usual}" if usual.startswith("built") else usual)   # noqa: E731
            return (f"<b>{e(rt.plural if rt is not None else t)}, {e(schema.mid_sentence(SLOTS.get(name, name)))}:</b> shown on {called(now)} instead of {called(was)}"
                    f"{', also those there now' if used and name != 'create' else ''}.")
        gone, new = ([self._entry_words(me, x) for x in space_panel.every(more[i]) if x not in space_panel.every(more[1 - i])] for i in (0, 1))
        said = ([f"no longer lists {e(self._listed_words(gone))}"] if gone else []) + ([f"lists {e(self._listed_words(new))} from then on"] if new else [])
        return f"<b>Left panel:</b> it {' and '.join(said) if said else 'has other headings, or another order'}."

    def _flow_named(self, me: dict, wid: str | None) -> str:
        if wid is None:
            return "no workflow"
        if self._shut_definition(me, "workflow", wid):
            return "a workflow you may not open"
        wf = self.hub._active_workflow(wid)
        return f"<b>{e(wf.title if wf is not None else wid)}</b>"

    def _those_there(self, me: dict, types: list[str], seen: list[str]) -> tuple[str, bool]:
        """The records of these types in the spaces ``seen``, by how many of them the reader may open, and whether that is one. Without a
        number where it is none: there may be others."""
        hub, n = self.hub, 0
        names = hub.places_under(me, seen) if seen else None
        for t in types if names else ():
            rt = hub.record_type(t)
            match = listing.kept_in(hub, me, rt, names) if rt is not None else None
            n += hub.count_records(me, t, match=match) if match is not None else 0
        return f"The {'one' if n == 1 else n} you may open there" if n else "Those there", n == 1
