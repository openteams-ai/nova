"""What a specification says, drawn as what it means, on its page and in its form (#774): of a record specification each type it offers with
its workflow and its screens (#785; the screens: ``specification_screens.py``), and what the two kinds before it said, where they are read. The rules are ``nova/specifications.py`` and what it comes to is
``nova/specification_effects.py``; this only shows it, and takes a form back.

* **The form sends what a table's grid sends** (``RecordPages._table_grid``: ``workflows.0.type``, ``workflows.0.workflow``), so what is
  saved is the same record. A table with a line for each type says so (:data:`LINES` in place of ``rows``), for then a line left to the usual is
  no row (:meth:`lines_sent`). The rows the record has keep their places, and what is new comes after them.
* **What the reader may not open is not named**: a workflow in force that they may not open is not offered, and one that a row gives is sent
  back as :data:`KEPT`, never by its id.
* **A field it does not know is drawn by the form every record has**, below, and so is a table that somebody gave another column.
* Without the script everything is a box to tick or a choice. The script (``specification_assets.py``) puts the types in an order, with a search
  to add one, and says a choice where it was made."""
from __future__ import annotations

import html
import re
import urllib.parse

from .. import approved, permission_lines, plain, schema, space_panel, specifications, written_for
from .. import specification_effects as effects
from ..hub import Invalid
from .assets import ICONS
from .panel import type_icon
from .specification_screens import HAS
from .picker import from_attr, mark

e = html.escape
LINES, KEPT = "lines", "="   # what a form with a line for each type says of its table; and before the place of a row, what a cell sends that holds what the reader may not open
SHUT = ("workflow", "screen", "view")   # the columns that may say so
UNLIKE = "Differs from Standard"
DRAFT_MARK = "draft"
DRAFT_SAID = "A draft is approved together with this one."   # under the field that offers one: a choice has room for the mark only
NOT_USED = "Not used: the record specification doesn't list this type"
USUAL_WORKFLOW = "Its usual workflow:"


class SpecificationLines:
    """Mixed into the web App."""
    KEPT = KEPT

    def _drawn_as(self, rt, f: dict):
        """How this draws a field of a specification, as ``(in its form, on its page)``, or None: a table it does not know, or that has a
        column it does not know."""
        records, flows, screens, panel = specifications.RECORDS, specifications.WORKFLOWS, specifications.SCREENS, space_panel.FIELD["name"]
        nothing = lambda me, f, rec: ""   # noqa: E731
        if rt.id == records and f["name"] in ("workflows", "moves", "screens", panel) and not specifications.joined(self.hub):
            return (self._moves_kept, nothing)   # another specification says it here: neither the form nor the page has it
        joined = rt.id == records and specifications.joined(self.hub)
        cells = {"workflows": {"type", "workflow"}, "moves": {"type", "from", "to"}, "screens": {"type", "action", "screen"},
                 panel: {c["name"] for c in space_panel.FIELD["column"]}}
        # one list of types with all about each: not where a column somebody added needs one of the two grids
        whole = joined and all({c["name"] for c in (rt.field(n) or {}).get("columns", ())} == cells[n] for n in ("workflows", "screens"))
        known = {(records, "types"): ({"type"}, self._chain_form, self._chain_said) if whole else ({"type"}, self._types_form, self._types_said),
                 (flows, "workflows"): (cells["workflows"], self._workflows_form, self._workflows_said),
                 (screens, "screens"): (cells["screens"], self._screens_form, self._screens_said),
                 # said in its own section of the page (``state_move_pages``): the form only keeps what is there
                 (flows, "moves"): (cells["moves"], self._moves_kept, nothing),
                 (screens, panel): (cells[panel], self._panel_form, self._panel_said),
                 # of a record specification, each type's workflow and screens stand in its own row (``_chain_form``)
                 **({(records, n): (cells[n], self._rows_marker, nothing) for n in ("workflows", "screens")} if whole else {}),
                 (records, "moves"): (cells["moves"], self._moves_kept, nothing),
                 (records, panel): (cells[panel], self._panel_form, self._panel_said)}
        cols, form, said = known.get((rt.id, f["name"]), (None, None, None))
        return (form, said) if cols is not None and f["type"] == "table" and {c["name"] for c in f["columns"]} == cols else None

    def drawn_here(self, rt) -> list[dict]:
        """The fields of a specification that its page says in lines, so that no table repeats them."""
        if rt.id == specifications.SPACE:   # said as the four, each with a line of what it says
            return [f for f in rt.fields if f["name"] in specifications.NAMES.values() or f["name"] == "moves"]
        return [f for f in rt.fields if rt.id in specifications.KINDS and (self._drawn_as(rt, f) or f["name"] == "offers")]

    def specification_input(self, rt, f: dict, rec: dict | None, me: dict) -> str:
        """The control of a field of a specification's form, where it has one of its own; "" for any other field, and in a type's preview,
        which draws each field as the form every record has and names no record."""
        if rt.id == specifications.SPACE and f["name"] in specifications.NAMES.values() and not f.get("_preview"):
            return self._named_input(me, rt, f, rec or {})
        if rt.id in specifications.REPLACED and f["name"] == written_for.LINK and not f.get("_preview") and specifications.split(self.hub):
            return self._link_input(me, rt, f, rec or {})
        drawn = self._drawn_as(rt, f) if rt.id in specifications.KINDS and not f.get("_preview") else None
        return drawn[0](me, f, rec or {}) if drawn else ""

    # ------------------------------------------------------------------------------------------ the record specification it is written for
    def _written_for(self, me: dict, rec: dict) -> dict | None:
        """What the record specification that ``rec`` names says, for a reader who may open it."""
        records = written_for.linked(rec)
        return None if not records or self._record_closed(me, records) else written_for.said(self.hub, records)

    def _shown_types(self, me: dict, rec: dict, with_lines) -> tuple[list[str], set[str]] | None:
        """The types a workflow or screen specification shows: those of its record specification, in its order, then any other with a line
        (``with_lines``); and of those, the ones whose line is not used. None: it names none that the reader may open."""
        said = self._written_for(me, rec)
        if said is None:
            return None
        listed, left = written_for.types_of(self.hub, said), written_for.unlisted(self.hub, said)
        more = [t for t in dict.fromkeys(with_lines) if t not in listed]
        return [*listed, *more], {t for t in more if left(t)}

    @staticmethod
    def _not_used_note(on: bool) -> str:
        return f'<small class="spec-not-used">{e(NOT_USED)}.</small>' if on else ""

    def written_for_it(self, me: dict, rt, ref: str) -> str:
        """On a record specification's page: the specifications of each kind written for it, and the way to write one where there is none.
        Those the reader may not open are counted and not named."""
        hub = self.hub
        if rt.id != specifications.RECORDS or not specifications.split(hub):
            return ""
        rows, offer = "", approved.in_force(hub, ref) is not None
        for kind in (specifications.PERMISSIONS, *specifications.REPLACED):
            if hub.record_type(kind) is None or not written_for.linkable(hub, kind):
                continue
            label = specifications.KINDS[kind].label
            found = [r for r in hub.records.search(kind, limit=None, aside=True)
                     if written_for.linked(r) == ref and r.get(approved.STATUS) != approved.RETIRED]
            refs = [f"{kind}/{r['id']}" for r in found]
            opened = sorted((r for r in refs if not self._record_closed(me, r)), key=lambda r: str((self._seen(me, r) or {}).get("name")).casefold())
            shut = len(refs) - len(opened)
            said = [f'{self.record_link(r)}{"" if approved.in_force(hub, r) else " <span class=muted>not in force yet</span>"}' for r in opened]
            if shut:
                said.append(e(f"{shut} you may not open"))
            if not refs:
                write = (f' <a class="btn subtle" href="/records/{kind}/new?{e(urllib.parse.urlencode({written_for.LINK: ref}))}" data-modal '
                         f'aria-label="Write a {e(schema.mid_sentence(label))} for it">Write one</a>') if offer and hub.may_create(me, kind) else ""
                said.append(f'<span class="muted">None yet.</span>{write}')
            rows += f'<li><b>{e(label)}:</b> {", ".join(said)}</li>'
        return (f'<section class="children written-for" aria-labelledby="for-h"><h2 id="for-h">Written for it</h2><ul class="plain">{rows}</ul></section>'
                if rows else "")

    def _records_field(self, f: dict, records: str, choices: list[str], help_: str, new: str = "") -> str:
        """The record specification as a field of a form: a choice among those one may write for, ``new`` beside it, its help under it. What
        it brings with it is drawn by the server: the script sends the form as the choice changes, and without it the button does."""
        options = "".join(f'<option value="{e(r)}"{" selected" if r == records else ""}>{e(self._spec_name(r))}</option>' for r in choices)
        # (a button that Enter in the form presses, in front of the others: Enter saves)
        return (f'<button class="visually-hidden" tabindex="-1" aria-hidden="true">Save</button>'
                f'<div class="spec-new"><label><span>{e(f["label"])}</span><select name="{e(f["path"])}" data-redraws required>{options}</select></label>{new}</div>'
                f'<p class="muted">{help_}{self._drafts_said(choices)}</p><button class="btn subtle spec-redraw" name="_redraw" value="1" formnovalidate>Show its types</button>')

    def _link_input(self, me: dict, rt, f: dict, rec: dict) -> str:
        """The record specification in the form. Chosen when the specification is made: a new one offers a choice, and the way to copy the
        lines of one there is; afterwards it is told, and the form sends nothing of it, so nothing changes it."""
        ref = written_for.linked(rec)
        if rec.get("id"):
            return (f'<div class="spec-link" data-wide><p><b>{e(f["label"])}:</b> {self.record_link(ref)}</p>'
                    '<p class="muted">It was chosen when this one was made, and does not change.</p></div>') if ref else ""
        choices = self._record_choices(me)
        if ref not in choices:
            return ""   # (the form every record has: nothing to choose among that the reader may open)
        base = f"/records/{rt.id}/new"
        copies = "".join(f'<li><a href="{base}?{e(urllib.parse.urlencode({written_for.LINK: ref, "copy": r}))}" data-modal>{e(self._spec_name(r))}</a></li>'
                         for r in specifications.in_force_of(self.hub, rt.id) if not self._record_closed(me, r))
        copies = (f'<details><summary>Copy the lines of another</summary><p class="muted">For the types both have. What is filled in below is '
                  f'replaced.</p><ul class="plain">{copies}</ul></details>') if copies else ""
        field = self._records_field(f, ref, choices, "The types it has a line for. It does not change once it has been approved.")
        return f'<div class="spec-link" data-wide>{field}{copies}</div>'

    def _named_input(self, me: dict, rt, f: dict, rec: dict) -> str:
        """One of the four in the form of a space specification. Each is a choice: the record specification among those one may write for,
        the three others among what is written for it, and the one there is where there is just one."""
        hub = self.hub
        kind = next(k for k, name in specifications.NAMES.items() if name == f["name"])
        records = written_for.linked(rec)
        choices = self._record_choices(me)
        name = lambda r: self._spec_name(r)   # noqa: E731
        new = (f'<button class="btn subtle" name="_new" value="{e(kind)}" formnovalidate '
               f'aria-label="New {e(schema.mid_sentence(specifications.KINDS[kind].label))}">New</button>'
               if permission_lines.holds(hub, me, "editor") else "")
        if kind == specifications.RECORDS:
            if records not in choices:
                return ""   # (the form every record has)
            field = self._records_field(f, records, choices, "The types a space holds. The three below are those written for it.", new)
            return f'<div class="spec-link" data-wide>{field}</div>'
        if not records:
            return ""
        waiting = [f"{kind}/{r['id']}" for r in hub.records.search(kind, limit=None, aside=True) if written_for.linked(r) == records]
        offered = [r for r in dict.fromkeys([*written_for.written_against(hub, kind, records), *waiting])
                   if not hub.kept_from(me, r) and (specifications.says(hub, r) or written_for.unborn(hub, r) and not self._record_closed(me, r))]
        picked = schema.ref_of(rec.get(f["name"]))
        if picked not in offered:
            picked = offered[0] if len(offered) == 1 else ""
        usual = specifications.KINDS[kind].usual if kind in specifications.REPLACED else "Choose…"
        options = f'<option value="">{e(usual)}</option>' + "".join(
            f'<option value="{e(r)}"{" selected" if r == picked else ""}>{e(name(r))}</option>' for r in offered)
        required = " required" if kind in specifications.NEEDED else ""
        none = "" if offered else '<p class="muted">None in force is written for it.</p>'
        return (f'<div class="spec-link" data-wide><div class="spec-new"><label><span>{e(f["label"])}</span><select name="{e(f["path"])}"{required}>{options}</select>'
                f'</label>{new}</div>{none}</div>')

    def _drafts_said(self, choices) -> str:
        """What the help under a choice of specifications adds where one of ``choices`` was never in force."""
        return f" {DRAFT_SAID}" if any(written_for.unborn(self.hub, r) for r in choices) else ""

    def _spec_name(self, ref: str) -> str:
        """A specification by name, in a form: one that was never in force says so."""
        said = written_for.said(self.hub, ref)
        if said is None:
            return ref
        return str(said.get("name")) + (f" ({DRAFT_MARK})" if written_for.unborn(self.hub, ref) else "")

    def _standard_screens(self, me: dict, seed: dict) -> list[dict]:
        """Standard's lines for screens, of the types the record specification of ``seed`` has and a space may hold: what a new one starts
        with, to keep, change or take out. None for a reader who may not open Standard."""
        hub = self.hub
        standard = f"{specifications.kind_of(hub, specifications.SCREENS)}/{specifications.STANDARD}"
        if self._record_closed(me, standard):
            return []
        records = written_for.said(hub, written_for.linked(seed)) if written_for.linked(seed) else None
        left = written_for.unlisted(hub, records) if records else lambda t: False
        may = specifications.screened(hub)
        return [dict(r) for r in effects.rows(specifications.says(hub, standard), "screens") if may(r["type"]) and not left(r["type"])]

    def specification_seed(self, me: dict, rt, seed: dict | None, kept: dict | None, q: dict) -> dict | None:
        """What a new workflow or screen specification's form starts with: the record specification named in the address, else Standard, else
        the first there is; and the lines copied from another (``?copy=``), else, for the screens, Standard's."""
        screens = rt.id == specifications.kind_of(self.hub, specifications.SCREENS)
        if rt.id not in (*specifications.REPLACED, specifications.SPACE) or not specifications.split(self.hub):
            if screens and kept is None and not (seed or {}).get("screens") and (rows := self._standard_screens(me, seed or {})):
                return {**(seed or {}), "resourceType": rt.id, "screens": rows}
            return seed
        seed = dict(seed or {})
        if not written_for.linked(seed):
            choices = self._record_choices(me)
            ref = next((r for r in (q.get(written_for.LINK), written_for.STANDARD_RECORDS, *choices) if r in choices), None)
            if ref:
                seed[written_for.LINK] = {"reference": ref}
        like = q.get("copy") if rt.id != specifications.SPACE else None
        if kept is None and like in specifications.in_force_of(self.hub, rt.id) and not self._record_closed(me, like):
            seed.update(written_for.copied(self.hub, rt.id, like, written_for.linked(seed)))
        elif screens and kept is None and not seed.get("screens") and (rows := self._standard_screens(me, seed)):
            seed["screens"] = rows
        return {"resourceType": rt.id, **seed} if seed else None

    def _moves_kept(self, me: dict, f: dict, rec: dict) -> str:
        """Nothing of the rows is in the form, and so nothing of them is changed by it (``_from_form``): what becomes of the records is said
        in its own section of the page."""
        return "<span hidden></span>"

    @staticmethod
    def _rows_marker(me: dict, f: dict, rec: dict) -> str:
        """What says that the form's lines for this table stand elsewhere in it."""
        return f'<span hidden><input type="hidden" name="{e(f["path"])}" value="{LINES}"></span>'

    def specification_says(self, me: dict, rt, rec: dict, draft: bool = False) -> str:
        """What one says, on its page. ``draft``: it is a change of the one in force."""
        if rt.id == specifications.SPACE:
            this = f"{rt.id}/{rec['id']}"
            rows = "".join(
                f'<li><b>{e(specifications.KINDS[k].label)}:</b> '
                f'{self._specification(me, ref) if (ref := schema.ref_of(rec.get(name))) else e(specifications.KINDS[k].usual)}</li>'
                for k, name in specifications.NAMES.items())
            return (f'<section class="children spec-says" aria-labelledby="says-h"><h2 id="says-h">{"What the draft says" if draft else "What it says"}'
                    f'</h2><ul class="plain">{rows}</ul></section>' + self.new_version_says(me, this, rec)
                    + (self.line_records(me, this, rec) if rec.get(approved.STATUS) in (approved.DRAFT, approved.REVIEW) else "")
                    + self._permissions_waiting(me, lambda r: r["payload"]["to"] == this))
        said = "".join(drawn[1](me, f, rec) for f in rt.fields if (drawn := self._drawn_as(rt, f)))
        return f'<section class="children spec-says" aria-labelledby="says-h"><h2 id="says-h">{"What the draft says" if draft else "What it says"}</h2>{said}</section>' if said else ""

    def lines_sent(self, f: dict, form: dict, before) -> dict:
        """A form as a table's grid would have sent it: without the lines left to the usual, each cell that says :data:`KEPT` holding what the
        row of the record says there, and a line of the left panel without what goes with something else than it shows."""
        name = f["path"]
        if form.get(name) != LINES:
            return form
        out, rows = {}, {}
        for k, v in form.items():
            m = re.fullmatch(re.escape(name) + r"\.(\d{1,4})\.(\w+)", k)
            if m:
                rows.setdefault(m.group(1), {})[m.group(2)] = v
            else:
                out[k] = v
        offered = None   # of a record specification's one form: a line for a type that is not offered is not said
        if f["name"] in ("workflows", "screens") and form.get("offers") == specifications.LISTED:
            offered = {v for k, v in form.items() if re.fullmatch(r"types\.\d{1,4}\.type", k)}
        for i, row in rows.items():
            left = row.pop("left", None)   # one the record holds for a type it does not offer, sent back as it is
            if offered is not None and not left and row.get("type") not in offered:
                continue
            if f["name"] == space_panel.FIELD["name"]:
                row = {c: v for c, v in row.items() if c not in HAS or row.get("shows") in HAS[c]}
            kept = [int(v[1:]) for c, v in row.items() if c in SHUT and isinstance(v, str) and re.fullmatch(KEPT + r"\d{1,4}", v)]
            told = {c: v for c, v in row.items() if c not in SHUT}
            if kept:
                was = [*(before or [])[kept[0]:][:1], *(before or [])]   # the row it was drawn for; that one may have another place since
                held = next((r for r in was if all((r.get(c) or "") == v for c, v in told.items())), None)
                if held is None:
                    raise Invalid(f"{f['label']}: somebody has changed it since. Open the page again")
                row = {c: held.get(c) or "" for c in row}
            if all(row.get(c["name"]) for c in f["columns"] if c.get("required")):
                out.update({f"{name}.{i}.{c}": v for c, v in row.items()})
        return out

    # ------------------------------------------------------------------------------------------ what every line has
    def _shut_definition(self, me: dict, kind: str, did: str) -> bool:
        """Whether a definition is not for this reader to open, so that no line names it."""
        ref = self.hub.definition_ref(kind, did)
        return bool(self.hub.definition_types()) if ref is None else self._record_closed(me, ref)

    def _type_what(self, tid: str, also: str = "", anywhere: bool = False) -> str:
        """A type at the head of its line: its icon, its name, and one line on what it is."""
        rt = self.hub.record_type(tid)
        if tid == schema.ROOT:
            return (f'<span class="spec-what"><span><b>{e(specifications.EVERY_RECORD)}</b>'
                    f'<small>What stands beside the page of any record.</small>{also}</span></span>')
        if rt is None:
            return f'<span class="spec-what"><span><b>{e(tid)}</b><small>No type of record any more</small></span></span>'
        gone = "" if anywhere or tid in self.hub.kept_in_spaces() else "Not a type of record a space may hold. "
        about = f"{gone}{rt.summary or ''}".strip()
        return (f'<span class="spec-what"><svg viewBox="0 0 24 24" aria-hidden="true">{ICONS[type_icon(self.hub, tid)]}</svg>'
                f'<span><b>{e(rt.label)}</b>{mark(self.hub.origin("type", tid))}{f"<small>{e(about)}</small>" if about else ""}{also}</span></span>')

    def _unlike(self, me: dict, kind: str, rec: dict, part: str | None = None) -> set | None:
        """What a specification says otherwise than Standard does; None where there is nothing to compare: it is Standard, or the reader may
        not open that. Of a record specification, ``part``: its types offered (None), its workflows by type, or its screens by type and
        name, with the left panel."""
        standard = f"{kind}/{specifications.STANDARD}"
        if rec.get("id") == specifications.STANDARD or self._record_closed(me, standard) or specifications.says(self.hub, standard) is None:
            return None
        out = effects.unlike_standard(self.hub, kind, rec)
        if kind != specifications.RECORDS:
            return out
        if part is None:
            return {k for k in out if isinstance(k, str) and k != effects.PANEL}
        if part == specifications.WORKFLOWS:
            return {k[1] for k in out if isinstance(k, tuple) and k[0] == "workflow"}
        return {k[1:] for k in out if isinstance(k, tuple) and k[0] == "screen"} | ({effects.PANEL} & out)

    @staticmethod
    def _unlike_mark(on: bool, may: bool = True) -> str:
        """The mark of a line that says otherwise than Standard: there and hidden where the script may show it (``may``)."""
        return f'<span class="spec-mark"{"" if on else " hidden"}>{UNLIKE}</span>' if on or may else ""

    def _named_types(self, types, many: bool = False) -> str:
        """Types by their names, in a sentence."""
        return self._listed_words([schema.mid_sentence(rt.plural if many else rt.label) if (rt := self.hub.record_type(t)) else schema.mid_sentence(specifications.label(self.hub, t)) for t in types])

    @staticmethod
    def _listed_words(words: list[str]) -> str:
        return f"{', '.join(words[:-1])} and {words[-1]}" if len(words) > 1 else "".join(words)

    # ------------------------------------------------------------------------------------------ the types a space offers
    def _types_form(self, me: dict, f: dict, rec: dict, more=None) -> str:
        """Every type a space may hold, those that are in first, in their order, each with a box: ticked, it is in. ``more``: what stands
        in a type's row under its name."""
        listed = [r["type"] for r in effects.rows(rec, f["name"])]
        about = lambda t: (rt.summary or "") if (rt := self.hub.record_type(t)) is not None else ""   # noqa: E731
        rows = "".join(
            f'<li data-name="{e(specifications.label(self.hub, t))}" data-about="{e(about(t))}"{from_attr(self.hub.origin("type", t))}><label class="spec-tick">'
            f'<input type="checkbox" name="{e(f["path"])}.{i}.type" value="{e(t)}"{" checked" if i < len(listed) else ""}>{self._type_what(t)}</label>'
            f'{more(t) if more else ""}</li>'
            for i, t in enumerate([*listed, *(t for t in self.hub.kept_in_spaces() if t not in listed)]))
        return (f'<fieldset class="spec-types" data-spec-types="{e(f["path"])}" data-wide><legend>{e(f["label"])}</legend>'
                f'<input type="hidden" name="{e(f["path"])}" value="rows">'
                '<p class="muted when-every">Every type is offered, also one that a module brings later. Those chosen here come first, in this order.</p>'
                '<p class="muted when-listed">The space offers these, in this order, and no others.</p>'
                f'<ol class="spec-ticks">{rows}</ol></fieldset>')

    def _types_said(self, me: dict, f: dict, rec: dict, more=None) -> str:
        every, unlike = rec.get("offers") != specifications.LISTED, self._unlike(me, specifications.RECORDS, rec)
        types = effects.offered(self.hub, rec)
        more = more or (lambda t: "")
        head = ("Every type of record a space may hold, also one that a module brings later. They are offered in this order." if every else
                "These types of record, in this order, and no others.")
        out = [t for t in self.hub.kept_in_spaces() if t in (unlike or ()) and t not in types]
        left = f'<p class="spec-left">{self._unlike_mark(True)} Standard offers {e(self._named_types(out, many=True))} too.</p>' if out else ""
        return (f'<p>{head}</p>{left}<ol class="spec-lines spec-offered">'
                + "".join(f'<li class="spec-line">{self._type_what(t)}{self._unlike_mark(t in (unlike or ()), may=False)}{more(t)}</li>' for t in types) + "</ol>")

    # ------------------------------------------------------------------------------------------ a record specification: the whole of each type
    def _chain_form(self, me: dict, f: dict, rec: dict) -> str:
        """One list of the types, each row opening to its workflow and its screens."""
        rt = self.hub.record_type(specifications.RECORDS)
        flows, screens = rt.field("workflows"), rt.field("screens")
        kept = self.hub.kept_in_spaces()
        offered = specifications.offers_of(self.hub, rec) if rec.get("offers") else set(kept)
        workflow = self._flow_and_spaces(me, flows, rec)
        screen = self._screen_places(me, screens, rec)

        def more(t):
            return (f'<details class="spec-of"><summary>Workflow and screens<span class="visually-hidden"> of '
                    f'{e(schema.mid_sentence(specifications.label(self.hub, t)))}</span></summary>'
                    f'<h4>Workflow</h4>{workflow(t)}<h4>Screens</h4>{screen(t)}</details>')
        # what it holds for a type it does not offer goes back as it is: the upgrade brought it, and records there go by it
        left = ""
        held = specifications.says(self.hub, f"{specifications.RECORDS}/{rec['id']}") if rec.get("id") else None
        outside = set(kept) - specifications.offers_of(self.hub, held) if held else set()
        for field in (flows, screens):
            for i, row in enumerate(effects.rows(rec, field["name"])):
                if row["type"] in outside - offered:
                    cells = {c["name"]: row.get(c["name"]) or "" for c in field["columns"]}
                    shut = "workflow" if "workflow" in cells else "screen"
                    if self._shut_definition(me, shut, cells[shut]):
                        cells[shut] = f"{KEPT}{i}"
                    left += "".join(f'<input type="hidden" name="{e(field["path"])}.{i}.{c}" value="{e(v)}">'
                                    for c, v in {**cells, "left": "1"}.items())
        return self._types_form(me, f, rec, more) + (f"<span hidden>{left}</span>" if left else "")

    def _chain_said(self, me: dict, f: dict, rec: dict) -> str:
        """Each type it offers with its workflow and its screens; then, of those it does not offer, the ones it has lines for."""
        rt = self.hub.record_type(specifications.RECORDS)
        flows, screens = rt.field("workflows"), rt.field("screens")
        workflow = self._workflow_said(me, flows, rec)
        screen = self._screens_of_types(me, screens, rec)
        more = lambda t: f'<div class="spec-of">{workflow(t)}{screen(t)}</div>'   # noqa: E731
        offered = effects.offered(self.hub, rec)
        rows = [*effects.rows(rec, "workflows"), *effects.rows(rec, "screens")]
        left = [t for t in dict.fromkeys(r["type"] for r in rows) if t not in offered]
        return self._types_said(me, f, rec, more) + ((
            '<h3>Types it does not offer</h3><p class="muted">Records of these that are in a space go by what is said here.</p>'
            '<ul class="spec-lines">' + "".join(f'<li class="spec-line">{self._type_what(t)}{more(t)}</li>' for t in left) + "</ul>") if left else "")

    # ------------------------------------------------------------------------------------------ the workflow each type follows
    def _flow_said(self, me: dict, tid: str, wid: str | None, note: str = "") -> str:
        """A workflow as a line says it: its name, why it is this one (``note``), and its states in a row."""
        lead, note = (f"<small>{USUAL_WORKFLOW}</small> ", "") if note == "its usual one" else ("", f" <small>{e(note)}</small>" if note else "")
        if wid is None:
            rt = self.hub.record_type(tid)
            f = next((x for x in rt.fields if x["path"] == rt.lifecycle["path"]), None) if rt is not None and rt.lifecycle else None
            states = [(rt.state_label(s), self._state_tone(s, rt)) for s in (f or {}).get("choices") or []]
            return f'<span class="spec-name"><b>No workflow</b> <small>moved from state to state by hand</small></span>{self._states_row(states)}'
        if self._shut_definition(me, "workflow", wid):
            return f'<span class="spec-name">{lead}<b>A workflow you may not open</b>{note}</span>'
        wf = self.hub._active_workflow(wid)
        if wf is None:
            return f'<span class="spec-name"><b>{e(wid)}</b> <small>not in force: the usual one is followed</small></span>'
        states = [(st.get("label") or schema.state_words(st["id"]), self.TONE_CLASS.get(st.get("tone") or "", "default")) for st in (getattr(wf, "shape", None) or {}).get("states") or []]
        return f'<span class="spec-name">{lead}<b>{e(wf.title)}</b>{mark(self.hub.origin("workflow", wid))}{note}</span>{self._states_row(states)}'

    @staticmethod
    def _states_row(states: list[tuple[str, str]]) -> str:
        return ('<span class="spec-states"><span class="visually-hidden">Its states: </span>' + "".join(
            f'<span class="spec-state {tone}">{e(label)}</span>' for label, tone in states) + "</span>") if states else ""

    def _types_without(self, shown) -> str:
        """Under the lines: the types that have none, and why."""
        types = [(t, self.hub.record_type(t)) for t in self.hub.kept_in_spaces() if t not in shown]
        own, none = [t for t, rt in types if schema.scope_of(rt)], [t for t, rt in types if not schema.scope_of(rt)]
        said = ([f"The workflow of {self._named_types(own, many=True)} is said by the record that holds them."] if own else []) \
            + ([f"No workflow is about {self._named_types(none, many=True)}."] if none else [])
        return f'<p class="muted spec-without">{e(" ".join(said))}</p>' if said else ""

    def _flow_and_spaces(self, me: dict, f: dict, rec: dict):
        """The choice of each type's workflow, by type. Those the specification says are the first places, as the record has them."""
        given = effects.rows(rec, f["name"])
        types = [*(r["type"] for r in given), *(t for t in effects.followers(self.hub) if t not in {r["type"] for r in given})]
        if rec.get("id") == specifications.STANDARD:
            types += [t for t in plain.addable(self.hub) if t not in types]
        kind = specifications.kind_of(self.hub, specifications.WORKFLOWS)
        unlike = self._unlike(me, kind, rec, specifications.WORKFLOWS)
        standard = effects.comes_to(self.hub, specifications.WORKFLOWS, specifications.says(self.hub, specifications.default(self.hub, kind))) \
            if unlike is not None else {}

        def place(t):
            if t not in types:
                own = schema.scope_of(self.hub.record_type(t))
                return f'<p class="muted">{"Its workflow is said by the record that holds it." if own else "No workflow is about it."}</p>'
            i = types.index(t)
            return self._workflow_line(me, f, i, t, given[i].get("workflow") if i < len(given) else None,
                                       standard.get(t) if unlike is not None else None, unlike is not None)
        place.types = types
        return place

    def _workflows_form(self, me: dict, f: dict, rec: dict) -> str:
        """A line for each type that can follow a workflow, whether or not the specification says one for it; the lines stand by the types'
        names."""
        place = self._flow_and_spaces(me, f, rec)
        shown = self._shown_types(me, rec, (r["type"] for r in effects.rows(rec, f["name"])))
        types, unused = shown or (sorted(place.types, key=lambda t: specifications.label(self.hub, t).casefold()), set())
        if shown and rec.get("id") == specifications.STANDARD:   # and those no space holds, whose line only Standard can say
            types = [*types, *(t for t in plain.addable(self.hub) if t not in types)]
        lines = "".join(f'<li class="spec-line">{self._type_what(t, self._not_used_note(t in unused), anywhere=rec.get("id") == specifications.STANDARD)}{place(t)}</li>' for t in types)
        return (f'<fieldset class="spec-follows" data-wide><legend>{e(f["label"])}</legend><input type="hidden" name="{e(f["path"])}" value="{LINES}">'
                '<p class="muted">Which workflow a new record of each type follows. One made before keeps the workflow it began with.</p>'
                f'<ul class="spec-lines">{lines}</ul>{"" if shown else self._types_without(place.types)}</fieldset>')

    def _workflow_line(self, me: dict, f: dict, i: int, tid: str, held: str | None, standard: str | None, compared: bool) -> str:
        """What one type follows, which opens to what else it may, and what it may not and why."""
        hub, at = self.hub, f"{f['path']}.{i}"
        usual, told = effects.usual_workflow(hub.record_type(tid)), [wf for wf in effects.about(hub, tid) if not self._shut_definition(me, "workflow", wf.id)]
        why = {wf.id: hub.other_workflow_problems(tid, wf.id) for wf in told}
        ways = [("", usual, "its usual one" if usual else "")]
        ways += [(wf.id, wf.id, "") for wf in told if not why[wf.id] and wf.id != usual]
        if held and held not in [v for v, *_ in ways]:   # its usual one, said, is kept as said; so is one that is not offered
            ways.append((f"{KEPT}{i}" if self._shut_definition(me, "workflow", held) else held, held, "also when its usual one changes" if held == usual else ""))
        now = next((w for w in ways if w[1] == held and w[0]), ways[0]) if held else ways[0]
        unlike = compared and now[1] != standard
        nots = "".join(f'<li><b>{e(wf.title)}</b>: {e("; ".join(self._why_not_followed(wf, p) for p in self.told(why[wf.id])))}</li>' for wf in told if why[wf.id] and wf.id not in (usual, held))
        nots = f'<div class="spec-not"><p>Not offered here</p><ul>{nots}</ul></div>' if nots else ""
        said = self._flow_said(me, tid, now[1], now[2])
        hidden = f'<input type="hidden" name="{e(at)}.type" value="{e(tid)}">'
        if len(ways) == 1 and not nots:
            return f'<div class="spec-follow">{hidden}<div class="spec-now">{said}</div></div>'
        name = specifications.label(hub, tid)
        opts = "".join(
            f'<label class="spec-opt"><input type="radio" name="{e(at)}.workflow" value="{e(v)}"{" checked" if (v, wid, note) == now else ""}'
            f'{" data-unlike" if compared and wid != standard else ""}><span class="spec-said">{self._flow_said(me, tid, wid, note)}</span></label>' for v, wid, note in ways)
        return (f'<div class="spec-follow">{hidden}<details class="spec-pick"><summary><span class="spec-now">{said}</span>{self._unlike_mark(unlike, may=compared)}'
                f'<span class="spec-change">Change<span class="visually-hidden"> the workflow of {e(schema.mid_sentence(name))}</span></span></summary>'
                f'<fieldset><legend class="visually-hidden">The workflow of {e(schema.mid_sentence(name))}</legend>{opts}</fieldset>{nots}</details></div>')

    @staticmethod
    def _why_not_followed(wf, problem: str) -> str:
        """Why a type cannot follow a workflow, without the workflow's name, which stands before it."""
        return re.sub(r"^:?\s+", "", problem.removeprefix(f"the workflow {wf.title}"))

    def _workflow_said(self, me: dict, f: dict, rec: dict):
        """What each type follows, by type, as a page says it."""
        kind = specifications.kind_of(self.hub, specifications.WORKFLOWS)
        unlike = self._unlike(me, kind, rec, specifications.WORKFLOWS) or ()
        given = {r["type"]: r.get("workflow") for r in effects.rows(rec, f["name"])}

        def said(t):
            if t not in given and t not in effects.followers(self.hub):
                return ""
            usual = effects.usual_workflow(self.hub.record_type(t))
            note = "its usual one" if usual and not given.get(t) else "also when its usual one changes" if given.get(t) == usual else ""
            return (f'<div class="spec-follow"><div class="spec-now">{self._flow_said(me, t, given.get(t) or usual, note)}</div>'
                    f'{self._unlike_mark(t in unlike, may=False)}</div>')
        return said

    def _workflows_said(self, me: dict, f: dict, rec: dict) -> str:
        given = [r["type"] for r in effects.rows(rec, f["name"])]
        shown = self._shown_types(me, rec, given)
        types, unused = shown or (sorted(dict.fromkeys([*effects.followers(self.hub), *given]),
                                         key=lambda t: specifications.label(self.hub, t).casefold()), set())
        said = self._workflow_said(me, f, rec)

        def line(t):
            none = "Its workflow is said by the record that holds it." if (rt := self.hub.record_type(t)) and schema.scope_of(rt) \
                else "No workflow is about it."
            return said(t) or f'<p class="muted">{none}</p>'
        lines = "".join(f'<li class="spec-line">{self._type_what(t, self._not_used_note(t in unused), anywhere=rec.get("id") == specifications.STANDARD)}{line(t)}</li>' for t in types)
        linked = written_for.linked(rec)
        head = f'<p>Written for the record specification {self.record_link(linked)}.</p>' if linked else ""
        return f'{head}<ul class="spec-lines">{lines}</ul>{"" if shown else self._types_without(types)}'
