"""A record type as people will meet it, before anyone has made a record of it: the states it moves through and its create
form, drawn by the create form's own code (``RecordPages._inputs``) as controls nobody can fill in. Below the form, in groups
of their own, is what the form does not ask for: what the workflow writes, what a move asks for, and what is only kept.

It is drawn from the type alone, so it reads the same for everyone: it looks up no person and no record (a field that names
one says what it takes), and it shows a field the reader may not fill in themselves. Several may stand on one page: every id
in it is new each time.

A proposed version (``Hub.draft_type``) is drawn the same way, with what it changes from the version in force said on each field
(``nova/type_changes.py``), in its label, so it is read with the control.
"""

from __future__ import annotations

from html import escape as e

from .. import schema
from .. import states as statesmod
from .. import type_changes


class TypePreview:
    """Mixed into the web App."""

    def type_preview(self, rt, was=None) -> str:
        """The type ``rt`` as a preview: its states, its create form, and what that form does not ask for. ``was``: the type it
        would replace: each field that differs says how, and the fields it no longer has are listed after the form."""
        changes = type_changes.compare(was, rt, self.hub.screen_for) if was is not None else None
        drawn: set[str] = set()   # the fields that have a control in it, where their marks are read

        def field(f: dict, mode: str, *notes: str) -> dict:
            drawn.add(f["name"])
            return self._as_preview(rt, f, mode, *notes, mark=changes.mark(f["name"]) if changes else "")
        verb = "add" if rt.part_of else "create"
        title = f"Preview: {verb} {schema.a_an(self._lower(rt.label))}"
        form, asked = self._preview_form(rt, field)
        rest = self._preview_rest(rt, asked, field)
        return (f'<section class="type-preview"><h3>Preview</h3>'
                f'<p class="muted">What people will see. Nothing here can be filled in.{e(self._preview_who(rt))}</p>'
                f'{self._preview_states(rt)}<fieldset class="card preview-form" disabled><legend>{e(title)}</legend>'
                f'{form}</fieldset>{rest}{self._preview_changes(rt, changes, drawn) if changes else ""}</section>')

    def _preview_changes(self, rt, changes, drawn: set[str]) -> str:
        """What the marks on the controls cannot say: the fields the version no longer has, and a change to one with no control
        of its own (the state, the record it is part of, one whose parts are fields)."""
        gone = "".join(f'<li>{e(f["label"])} <span class="muted">({e(schema.field_type_words(f))}'
                       f'{", required" if f.get("required") else ""})</span></li>' for f in changes.removed)
        other = "".join(f'<li>{e(f["label"])} {self.mark_html(changes.mark(f["name"]))}</li>' for f in rt.fields
                        if f["name"] not in drawn and (f["name"] in changes.new or f["name"] in changes.changed))
        return (f"<h4>Removed fields</h4><ul>{gone}</ul>" if gone else "") + (
            f"<h4>Changed, with no control in the form</h4><ul>{other}</ul>" if other else "")

    def _preview_who(self, rt) -> str:
        """Why nobody meets this form as it stands, for a type whose records are not made on it; else nothing."""
        if rt.abstract:
            return " No record is made of this type itself: the types that build on it have these fields."
        if why := schema.made_only_by_workflow(rt):
            return f" Its records are made by a workflow, not by hand: {why}"
        return ""

    def _preview_states(self, rt) -> str:
        """The states a record moves through, as the strip on its page draws them with none marked as the one it is at:
        those of the type's workflow in force, else the type's own, saying which. A state off the main course is named
        under them."""
        if not (rt.lifecycle and rt.lifecycle.get("states")):
            return ""
        stages, _ = self.workflow_stages(rt, None)
        try:
            wf = self.hub._own_workflow(rt)
        except Exception:  # noqa: BLE001 - a workflow that cannot be read: the stages are the type's own (``workflow_stages``)
            wf = None
        drawn = wf is not None and bool((wf.shape or {}).get("states"))   # else the stages are the type's own
        if drawn:
            said = f'The states of its workflow, <a href="/workflows/{e(wf.id)}">{e(wf.title)}</a>.'
        else:
            said = "The type's own states: " + (
                "it names no workflow." if not rt.workflow else "its workflow is not in force." if wf is None else
                "its workflow is not written as states.")
        statuses = rt.states()
        shown = {s for x in stages for s in x["states"]}
        if drawn:   # a stop only the workflow keeps is inside a status: that status is shown
            first = rt.lifecycle.get("initial")
            shown |= {statesmod.status_inside(wf.shape, s, statuses, first) for s in shown if s not in statuses}
        others = [rt.state_label(s) for s in rt.lifecycle["states"] if s not in shown and not statesmod.passes_through(wf, s)]
        also = f" It can also be: {e(', '.join(others))}." if others else ""
        return (f'<h4>Where it can be</h4><ol class="wfs wfs-stages">'
                f'{"".join(self.stage_html(x, "any") + "</li>" for x in stages)}</ol><p class="muted">{said}{also}</p>')

    @staticmethod
    def _as_preview(rt, f: dict, mode: str, *notes: str, mark: str = "") -> dict:
        """A field of ``rt`` for ``_input`` to draw in a preview, its help ending with ``notes``. ``mode``: ``form`` (the form
        asks for it) or ``kept`` (it does not); ``mark``: what is new of it, said in its label. A key in its help is no link: a
        preview looks up no record. The type goes with it (``_of``): a draft's is not the one in force."""
        helps = " · ".join(str(h) for h in (f.get("help"), *notes) if h)
        return {**{k: v for k, v in f.items() if k != "help_links"}, "help": helps, "_preview": mode, "_mark": mark, "_of": rt}

    def _preview_pick(self, f: dict, name: str) -> str:
        """A field that names a person or a record: an empty list, and in words what it takes."""
        if f["type"] == "member":
            takes = "A person or an agent" if f.get("agents") else "A person"
        elif f["type"] == "list":
            takes = "People and groups"
        elif any(t == "*" for t in f["target"]):
            takes = "Links to any record"
        else:
            types = [(t, f["_of"] if t == f["_of"].id else self.hub.record_type(t)) for t in f["target"]]
            takes = "Links to " + " or ".join(rt.label if rt else schema.default_label(t) for t, rt in types)
        if f.get("list") or f["path"].endswith(".*"):
            takes += " (several)"
        cid, ids = self._control_id(name, True)
        req = " required" if f.get("required") else ""
        return self._labelled(f, f'<select name="{e(name)}"{ids}{req}><option value=""></option></select>', cid,
                              ([f["help"]] if f.get("help") else []) + [takes])

    def _preview_form(self, rt, field) -> tuple[str, set[str]]:
        """The empty create form as controls, and the names of the fields it asks for. A choice or a yes or no starts where
        the form starts it (``default``); a date or person that depends on the day and the reader is said in words.
        ``field``: a field as the preview draws it (``_as_preview``)."""
        asked: set[str] = set()
        seed: dict | None = None
        for f in rt.fields:
            want = f.get("form_default")
            if want is not None and f["type"] in ("boolean", "choice"):
                seed = schema.put(seed or {}, f["path"], want)
        starts = {"today": "Starts as today", "me": "Starts as whoever makes the record"}

        def draw(f: dict) -> str:
            note = "" if f["type"] in ("boolean", "choice") else starts.get(f.get("form_default"), "")
            html = self._form_input(rt, field(f, "form", note), seed, None)
            if html:
                asked.add(f["name"])
            return html

        files = ""
        for f in self._new_files(rt, None, preview=True):
            asked.add(f["name"])
            blank = not f["path"].endswith(".*") and self._blanks_for(f)
            files += self._input(field(f, "form", f"at most {self.hub.MAX_FILE // (1024 * 1024)} MB",
                                       "or started from a blank file" if blank else ""), None, None)
        of = self._owner_field(rt)
        inputs = self._inputs(rt, seed, None, "create", skip=(of["name"],) if of else (), files=files, draw=draw)
        if of:   # which record it is part of is not asked: it is added from that record's page
            asked.add(of["name"])
            inputs = f'<p class="part-of">Part of {e(schema.a_an(self._owner_label(rt)))}</p>{inputs}'
        return self._req_note(inputs) + (inputs or '<p class="muted">The form asks for nothing.</p>'), asked

    def _preview_rest(self, rt, asked: set[str], field) -> str:
        """What the form does not ask for, in groups below it. The field that holds the state is the strip's, and a field whose
        parts are fields of their own is those."""
        moves = (rt.lifecycle or {}).get("transition", [])
        by_move = schema.decided_by_move(rt)
        edit = self._on_screen(rt, "edit")
        edited = {f["name"] for f in self._editable(rt)} if edit is None else \
            {f["name"] for t in edit for f in t["fields"]} | {f["name"] for f in self._advanced_off_screen(rt, "edit")}
        groups: dict[str, list[str]] = {"Written by the workflow": [], "Asked for in a move": [], "Kept, not shown": []}
        for f in rt.fields:
            if (f["name"] in asked or (rt.lifecycle and f["path"] == rt.lifecycle["path"])
                    or any(g["path"].startswith(f["path"] + ".") for g in rt.fields)):
                continue
            unseen = f.get("show", True) is False
            labels = list(dict.fromkeys(by_move.get(f["name"]) or [t["label"] for t in moves if f["name"] in t["asks"]]))
            writer = schema.written_by(rt, f)
            if writer == "workflow" or f["type"] == "table" and self._grid_fixed(f):
                stamps = list(dict.fromkeys(t["label"] for t in moves if f["name"] in t.get("stamp", [])))
                group = "Written by the workflow"
                notes = ["Given to the record as its number" if rt.number and rt.number["field"] == f["name"] else "",
                         f"Set by the move: {', '.join(stamps)}" if stamps else "",
                         "Not shown on the record" if unseen else ""]
            elif writer == "move" or labels:
                group = "Asked for in a move"
                notes = [f"Asked for in: {', '.join(labels)}" if labels else "No move asks for it yet"]
            else:
                group = "Kept, not shown"
                notes = ["Follows from where the record is kept" if f["path"] == rt.parent and self._one_place(rt, None)
                         else "Shown on no page" if unseen else "Filled in when the record is edited" if f["name"] in edited
                         else "Not on this form"]
            groups[group].append(self._input(field(f, "kept", *notes), None, None))
        below = "".join(f'<fieldset class="tabpanel"><legend>{name}</legend>{"".join(drawn)}</fieldset>'
                        for name, drawn in groups.items() if drawn)
        return (f'<fieldset class="card preview-form" disabled><legend>Preview: what the form does not ask for</legend>'
                f'{below}</fieldset>' if below else "")
