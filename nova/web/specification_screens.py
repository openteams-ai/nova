"""What a specification says of screens and the left panel, drawn as what it means (#774): a line for each type with its screens side by side, and what the left panel
lists in a space, from top to bottom. The rules are ``nova/specifications.py`` and ``nova/space_panel.py``; as in ``specification_lines.py``,
the form sends what the tables' grids send, and a screen left to the usual says which one that is."""
from __future__ import annotations

import html
import urllib.parse

from .. import schema, screen_widgets, space_panel, specifications, written_for
from .. import screens as screensmod
from .. import screen_rows
from .. import specification_effects as effects
from .assets import ICONS
from .panel import type_icon
from .picker import Choice, mark, option

e = html.escape
USUAL_SCREENS = "Its usual screens"
SLOTS = {"create": "A new one", "view": "Its page", "edit": "A change", schema.BESIDE: "Beside its page"}
HAS = {"type": (space_panel.KIND,), "view": (space_panel.VIEW, space_panel.KIND), "text": (space_panel.HEADING,)}   # what a line of the panel may have, by what it shows
SHUT_VIEW = "a view that you may not open, or that is gone"
PANEL_ICONS = {space_panel.VIEWS: "view", space_panel.VIEW: "view", space_panel.OUTLINE: "structure", space_panel.KINDS: "records"}


class SpecificationScreens:
    """Mixed into the web App, with ``SpecificationLines``."""

    # ------------------------------------------------------------------------------------------ the screens of each type
    def _usual_screen(self, me: dict, rt, name: str) -> str:
        """The screen a type has under a name where nothing else is said, in words."""
        sid = rt.shared_screens.get(name)
        if not sid and name == schema.BESIDE:
            return "as the kind above it, or nothing"
        if not sid and name not in schema.OPS:   # a move's or a piece of work's is looked up in Standard (``specifications.screen_of``)
            hub = self.hub
            standard = specifications.says(hub, f"{specifications.kind_of(hub, specifications.SCREENS)}/{specifications.STANDARD}")
            sid = next((r.get("screen") for r in effects.rows(standard, "screens") if r["type"] == rt.id and r.get("action") == name), None)
        if sid:
            return self._screen_called(me, sid)
        return "the type's own" if rt.own_screen(name) is not None else "built from its fields"

    def _screen_called(self, me: dict, sid: str) -> str:
        if self._shut_definition(me, "screen", sid):
            return "a screen you may not open"
        sc = self.hub.screen(sid)
        return sc.title if sc is not None else f"{sid}, which is not in force"

    def _type_screens(self, me: dict, rt) -> str:
        """On a record type's page: for each specification of screens that a space follows, which screens its records are shown on there."""
        hub, out = self.hub, []
        kind = specifications.kind_of(hub, specifications.SCREENS)
        if rt.id in hub.kept_in_spaces() and hub.record_type(kind):
            default = specifications.default(hub, kind)
            refs = [f"{kind}/{r['id']}" for r in hub.records.search(kind, limit=None, aside=True)]
            for ref in sorted(refs, key=lambda ref: ref != default):
                said = specifications.says(hub, ref)
                if said is None or ref != default and not specifications.spaces_using(hub, ref) or self._record_closed(me, ref):
                    continue
                given = effects.rows(said, "screens")
                held = {r.get("action"): r.get("screen") for r in given if r["type"] == rt.id}
                change = self._screens_changed_in(me, hub.records.read(*ref.split("/")))
                slots = "".join(self._screen_slot(name, self._screen_linked(me, rt, name, held.get(name))
                                                  + self._type_screen_acts(me, rt, name, held.get(name), change))
                                for name in self._screen_slots(rt, rt.id, given))
                out.append(f'<li class="spec-line"><span>{self.record_link(ref)}</span><div class="spec-slots">{slots}</div></li>')
        new = ""
        if not rt.abstract and self._may_screen(me):
            new = (f'<p><a class="btn secondary" href="/define/screens/new?{e(urllib.parse.urlencode({"for": rt.id}))}">'
                   f'New screen for {e(schema.a_an(schema.mid_sentence(rt.label)))}</a></p>')
        if not out:   # no space holds it: what its text says
            slots = "".join(f'<li>{e(schema.sentence(n))}: {self._screen_linked(me, rt, n, sid)}{self._type_screen_acts(me, rt, n, sid, None)}</li>'
                            for n in hub.screen_names(rt) if (sid := hub.shared_screen_of(rt, n)[0]))
            return f"<h3>Screens</h3>{f'<ul>{slots}</ul>' if slots else ''}{new}" if slots or new else ""
        return f'<h3>Screens</h3><ul class="spec-lines">{"".join(out)}</ul>{new}'

    def _may_screen(self, me: dict, sid: str = "") -> bool:
        """Whether ``me`` may open the canvas on a new screen, or on the screen ``sid``, and save it."""
        from ..hub import HubError
        try:
            self._screen_refusal(me, sid)
        except HubError:
            return False
        return True

    def _type_screen_acts(self, me: dict, rt, name: str, held: str | None, ref: str | None) -> str:
        """``_screen_acts`` on a type's page: a space before it, and nothing for who may propose no screen."""
        acts = self._screen_acts(me, rt, name, held, ref) if self._may_screen(me) else ""
        return f" {acts}" if acts else ""

    def _screen_linked(self, me: dict, rt, name: str, held: str | None) -> str:
        """The screen a type is shown on under a name, as a link where it is one of its own that the reader may open."""
        sid = held or rt.shared_screens.get(name)
        if not sid:
            return f'<span class="spec-usual">{e(self._usual_screen(me, rt, name).capitalize())}</span>'
        said = e(self._screen_called(me, sid))
        return said if self._shut_definition(me, "screen", sid) else f'<a href="/define/screens/{e(sid)}">{said}</a>'

    def _screens_changed_in(self, me: dict, rec: dict) -> str | None:
        """The specification a new screen may be made for from its page: one that is kept, and that the reader may change."""
        return f"{specifications.kind_of(self.hub, specifications.SCREENS)}/{rec['id']}" if rec.get("id") and self.hub.may(me, "edit", rec, reach=self.reach_of(me)) else None

    def _screen_acts(self, me: dict, rt, name: str, held: str | None, ref: str | None) -> str:
        """Beside the screen a specification picks for a type: change it on the canvas, or, where ``ref`` says which specification it is
        (``_screens_changed_in``), make another to be picked there."""
        if rt is None:
            return ""
        what = f"{schema.mid_sentence(rt.label)}: {schema.mid_sentence(SLOTS.get(name, name))}"
        out, sid = [], held or rt.shared_screens.get(name)
        if sid and not self._shut_definition(me, "screen", sid) and self.hub.screen(sid) is not None and self._may_screen(me, sid):
            out.append(f'<a href="/define/screens/{e(sid)}/edit?for={e(urllib.parse.quote(rt.id))}" aria-label="Edit the screen of {e(what)}">Edit</a>')
        if ref:
            query = urllib.parse.urlencode({"for": rt.id, "use": name, "in": ref})
            out.append(f'<a href="/define/screens/new?{e(query)}" aria-label="New screen for {e(what)}">New screen for this</a>')
        return f'<span class="spec-acts small">{" ".join(out)}</span>' if out else ""

    def _screen_types(self, given: list[dict]) -> list[str]:
        """The types with a line, by their names: those a space may hold, and any a row still names."""
        return sorted(dict.fromkeys([*self.hub.kept_in_spaces(), *(r["type"] for r in given)]),
                      key=lambda t: specifications.label(self.hub, t).casefold())

    def _screen_lines(self, me: dict, rec: dict, f: dict) -> tuple[list[str], set[str]]:
        given = effects.rows(rec, f["name"])
        types, unused = self._shown_types(me, rec, (r["type"] for r in given)) or (self._screen_types(given), set())
        if self._is_standard(rec):   # which also holds where no space holds the type
            types = [*types, *(t for t, rt in ((t, self.hub.record_type(t)) for t in self.hub.screen_types())
                               if rt is not None and t not in types and self.hub.may_read(me, t))]
        return types, unused

    @staticmethod
    def _is_standard(rec: dict) -> bool:
        return rec.get("id") == specifications.STANDARD

    def _beside_any(self) -> list[str]:
        """The screens in force that can stand beside the page of any record."""
        return [c["value"] for c in self.hub.kept_screens() if screen_widgets.any_record(self.hub.screen(c["value"]))]

    def _screen_slots(self, rt, tid: str, given: list[dict]) -> list[str]:
        # (a name that is only the id of a screen in the type's text is no screen anybody is shown, so it has no line unless one gives it)
        names = [n for n in effects.names(self.hub, rt) if not screen_rows.only_an_id(self.hub, rt, n)] if rt is not None else []
        if tid == schema.ROOT:
            names = [schema.BESIDE]
        return list(dict.fromkeys([*names, *(r.get("action") for r in given if r["type"] == tid)]))

    def _screen_places(self, me: dict, f: dict, rec: dict):
        """The choices of each type's screens, by type. The rows the record has keep their places."""
        given = effects.rows(rec, f["name"])
        kind = specifications.kind_of(self.hub, specifications.SCREENS)
        unlike = self._unlike(me, kind, rec, specifications.SCREENS)
        standard = effects.comes_to(self.hub, specifications.SCREENS, specifications.says(self.hub, specifications.default(self.hub, kind))) \
            if unlike is not None else None
        held = {(r["type"], r.get("action")): (i, r.get("screen")) for i, r in enumerate(given)}
        ref, free = self._screens_changed_in(me, rec), [len(given)]

        def place(t):
            rt, slots = self.hub.record_type(t), []
            usual = "" if any(k[0] == t for k in held) else f'<p class="muted spec-usual-all">{USUAL_SCREENS}</p>'
            for name in self._screen_slots(rt, t, given):
                i, sid = held.get((t, name), (free[0], None))
                free[0] += i == free[0]
                slots.append(self._screen_slot(name, self._screen_choice(me, f"{f['path']}.{i}", t, rt, name, sid, standard)
                                               + self._screen_acts(me, rt, name, sid, ref)))
            return f'<div class="spec-slots">{usual}{"".join(slots)}</div>'
        return place

    def _screens_form(self, me: dict, f: dict, rec: dict) -> str:
        place = self._screen_places(me, f, rec)
        types, unused = self._screen_lines(me, rec, f)
        if schema.ROOT not in types and self._beside_any():
            types = [*types, schema.ROOT]
        lines = "".join(f'<li class="spec-line">{self._type_what(t, self._not_used_note(t in unused), self._is_standard(rec))}{place(t)}</li>'
                        for t in types)
        return (f'<fieldset class="spec-follows spec-screens" data-wide><legend>{e(f["label"])}</legend><input type="hidden" name="{e(f["path"])}" value="lines">'
                '<p class="muted">The screens each type of record is shown on in a space. One left as it is follows the type.</p>'
                f'<ul class="spec-lines">{lines}</ul></fieldset>')

    @staticmethod
    def _screen_slot(name: str, said: str) -> str:
        return f'<div class="spec-slot"><span class="spec-slot-name">{e(SLOTS.get(name, name))}</span>{said}</div>'

    def _screen_choice(self, me: dict, at: str, tid: str, rt, name: str, held: str | None, standard: dict | None) -> str:
        """The screen of one type under one name: a choice between the usual one and the shared screens that the type can show there. Where
        there is no other, only what the usual one is."""
        hub, usual = self.hub, rt.shared_screens.get(name) if rt is not None else None
        words = f"As usual: {self._usual_screen(me, rt, name)}" if rt is not None else "Nothing" if tid == schema.ROOT else "As usual"
        ways = [("", usual, words if usual or rt is None else "As usual: its own" if rt.own_screen(name) is not None else "As usual: its fields")]   # (short: a list is narrow)
        any_record = self._beside_any() if tid == schema.ROOT else []
        off = []   # (listed, greyed, with why: a screen for a new one that leaves out a required field)
        for c in hub.kept_screens():
            sid = c["value"]
            if sid == usual or self._shut_definition(me, "screen", sid):
                continue
            if (tid == schema.ROOT and sid in any_record) or (rt is not None and not screensmod.misfits(rt, name, hub.screen(sid))
                                                              and (name != "view" or hub.can_be_page(hub.screen(sid)))):
                ways.append((sid, sid, c["label"]))
            elif name == "create" and rt is not None and sid != held and (gone := screensmod.left_out_of_new(rt, hub.screen(sid))):
                off.append(Choice(sid, c["label"], off=f"leaves out {', '.join(gone)}, which is required", origin=hub.origin("screen", sid)))
        if held and held not in [v for v, *_ in ways]:
            ways.append((f"{self.KEPT}{at.rpartition('.')[2]}" if self._shut_definition(me, "screen", held) else held, held,
                         self._screen_called(me, held) + (", also when its usual one changes" if held == usual else "")))
        if len(ways) == 1 and not off:
            return f'<span class="spec-usual">{e(words)}</span>'
        now = next((w for w in ways if w[0] and w[1] == held), ways[0]) if held else ways[0]
        was = standard.get((tid, name), usual) if standard is not None else None
        opts = "".join(option(Choice(v, said, origin=hub.origin("screen", v and sid)), (v, sid, said) == now,
                              " data-unlike" if standard is not None and sid != was else "") for v, sid, said in ways) + "".join(map(option, off))
        what = f"{schema.mid_sentence(specifications.label(hub, tid))}: {schema.mid_sentence(SLOTS.get(name, name))}"
        return (f'<input type="hidden" name="{e(at)}.type" value="{e(tid)}"><input type="hidden" name="{e(at)}.action" value="{e(name)}">'
                f'<select name="{e(at)}.screen" aria-label="The screen of {e(what)}">{opts}</select>'
                f'{self._unlike_mark(standard is not None and now[1] != was, may=standard is not None)}')

    def _screens_of_types(self, me: dict, f: dict, rec: dict):
        """The screens of each type, by type, as a page says them."""
        given = effects.rows(rec, f["name"])
        kind = specifications.kind_of(self.hub, specifications.SCREENS)
        unlike = self._unlike(me, kind, rec, specifications.SCREENS) or ()
        held = {(r["type"], r.get("action")): r.get("screen") for r in given}
        ref = self._screens_changed_in(me, rec)

        def slot(t, rt, name):
            sid = held.get((t, name))
            said = f"<b>{e(self._screen_called(me, sid))}</b>{mark(self.hub.origin('screen', sid))}" if sid else f'<span class="spec-usual">Not set: {e(self._usual_screen(me, rt, name))}</span>'
            return self._screen_slot(name, said + self._unlike_mark((t, name) in unlike, may=False) + self._screen_acts(me, rt, name, sid, ref))

        def said(t):
            rt = self.hub.record_type(t)
            usual = "" if any(k[0] == t for k in held) else f'<p class="muted spec-usual-all">{USUAL_SCREENS}</p>'
            return f'<div class="spec-slots">{usual}{"".join(slot(t, rt, name) for name in self._screen_slots(rt, t, given))}</div>'
        return said

    def _screens_said(self, me: dict, f: dict, rec: dict) -> str:
        said = self._screens_of_types(me, f, rec)
        types, unused = self._screen_lines(me, rec, f)
        lines = "".join(f'<li class="spec-line">{self._type_what(t, self._not_used_note(t in unused), self._is_standard(rec))}{said(t)}</li>'
                        for t in types)
        linked = written_for.linked(rec)
        head = f'<p>Written for the record specification {self.record_link(linked)}.</p>' if linked else ""
        return f'{head}<h3>{e(f["label"])}</h3><ul class="spec-lines">{lines}</ul>'

    # ------------------------------------------------------------------------------------------ the left panel
    def _shut_view(self, me: dict, name: str) -> bool:
        """Whether no space this reader may open has a view of that name, so that no line names it."""
        return bool(name) and not space_panel.is_there(self.hub, name, me)

    def _panel_row(self, me: dict, f: dict, i: int, r: dict, more: str = "") -> str:
        """A line of the panel's form: what it shows, and what goes with that. What goes with something else is out of sight, by the choice
        itself (the style sheet), and is not taken from the form (``lines_sent``)."""
        at, cols = f"{f['path']}.{i}", {c["name"]: c for c in f["columns"]}
        shows = "".join(f'<option value="{e(v)}"{" selected" if v == r.get("shows") else ""}>{e(w)}</option>' for v, w in space_panel.SHOWS.items())
        kept = self.hub.kept_in_spaces()
        types = "".join(option(Choice(t, w, origin=self.hub.origin("type", t)), t == r.get("type"))
                        for t, w in {**kept, **({r["type"]: specifications.label(self.hub, r["type"])} if r.get("type") else {})}.items())
        text = lambda c: (f'<label class="p-{c}"><span>{e(cols[c]["label"])}</span><input type="text" name="{e(at)}.{c}" value="{e(str(r.get(c) or ""))}" '   # noqa: E731
                          f'maxlength="{cols[c]["max_length"]}"></label>')
        view = text("view") if not self._shut_view(me, str(r.get("view") or "")) else (
            f'<span class="p-view"><input type="hidden" name="{e(at)}.view" value="{self.KEPT}{i}">{SHUT_VIEW}</span>')
        return (f'<li{more}><label class="p-shows"><span>{e(cols["shows"]["label"])}</span><select name="{e(at)}.shows">'
                f'<option value="">Choose what it shows</option>{shows}</select></label>'
                f'<label class="p-type"><span>{e(cols["type"]["label"])}</span><select name="{e(at)}.type"><option value="">Choose one</option>{types}</select></label>'
                f'{view}{text("text")}</li>')

    def _panel_form(self, me: dict, f: dict, rec: dict) -> str:
        rows = space_panel.rows_of(rec)
        lines = "".join(self._panel_row(me, f, i, r) for i, r in enumerate(rows))
        usual = "".join(self._panel_row(me, f, i, r) for i, r in enumerate(effects.panel_usual(self.hub)))
        full = len(rows) >= space_panel.MAX_ROWS
        return (f'<fieldset class="spec-follows spec-panel-form" data-spec-panel="{e(f["path"])}" data-max="{space_panel.MAX_ROWS}" data-wide><legend>{e(f["label"])}</legend>'
                f'<input type="hidden" name="{e(f["path"])}" value="lines">'
                '<p class="muted">What the left panel lists inside a space, from top to bottom. A heading is over what comes after it. With no line here it is as Standard has it.</p>'
                f'<ol class="spec-ticks spec-panel-rows">{lines}{"" if full else self._panel_row(me, f, len(rows), {}, " data-new")}</ol>'
                f'<template>{usual}</template></fieldset>')

    def _panel_said(self, me: dict, f: dict, rec: dict) -> str:
        kind = specifications.kind_of(self.hub, specifications.SCREENS)
        rows, unlike = space_panel.rows_of(rec), self._unlike(me, kind, rec, specifications.SCREENS) or ()
        note = "" if rows else '<p class="muted">Nothing is said of it here, so it is as Standard has it:</p>'
        return (f'<h3>{e(f["label"])} {self._unlike_mark(effects.PANEL in unlike, may=False)}</h3>{note}'
                f'<ul class="spec-panel">{"".join(self._panel_entry(me, x) for x in space_panel.entries(rows or effects.panel_usual(self.hub)))}</ul>')

    def _entry_words(self, me: dict, x) -> str:
        """What a section of the panel shows, in the middle of a sentence."""
        view, rt = SHUT_VIEW if self._shut_view(me, x.view) else f"the view “{x.view}”", self.hub.record_type(x.type) if x.type else None
        if x.shows == space_panel.KIND:
            return (schema.mid_sentence(rt.plural) if rt is not None else x.type) + (f", as {view}" if x.view else "")
        return view if x.shows == space_panel.VIEW else schema.mid_sentence(space_panel.SHOWS[x.shows])

    def _panel_entry(self, me: dict, x) -> str:
        if x.shows == space_panel.HEADING:
            return f'<li class="spec-panel-head"><b>{e(x.text)}</b><ul>{"".join(self._panel_entry(me, y) for y in x.under)}</ul></li>'
        rt = self.hub.record_type(x.type) if x.type else None
        said = self._entry_words(me, x)
        icon = ICONS[type_icon(self.hub, x.type) if rt is not None else PANEL_ICONS.get(x.shows, "records")]
        return f'<li><svg viewBox="0 0 24 24" aria-hidden="true">{icon}</svg><span>{e(said[:1].upper() + said[1:])}</span></li>'
