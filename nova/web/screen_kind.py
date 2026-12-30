"""One screen of one record type, made on the canvas (``canvas_pages.py``): tabs, and on each the fields in their order, chosen
from the type's own and drawn by the form's (or the page's) own code for an empty record.

The canvas edits the screen as it is written in the type's text, this one entry of ``screen``. Saving puts it into the type's draft
(``draft_pages.py``), touching nothing else of the type: it takes effect once the type is approved. What a parent type or a module
gives a screen is shown and locked. Screens several types share (``nova/screens.py``) are edited as text.

The canvas holds it as ``{"screen": the entry, "tabs": [...], "block": [{"field", "tab", "width" or "grid"}]}``; a tab that places
its fields is marked ``$placed``, and a block written as more than a name keeps what was written under ``entry``. ``screen`` keeps every key of the
entry, with ``fields`` and ``tab`` as places (so what is written keeps the order it had); the first tab of a screen that says
``fields`` itself is marked ``$own``. A block or tab with ``locked`` is not the screen's to write. The script is ``screen_assets.py``.
"""

from __future__ import annotations

import urllib.parse
from html import escape as e

from .. import definitions, remarks, schema
from ..workflows import DefinitionError
from .canvas_pages import CanvasKind, canvas_draft, canvas_html

GLYPHS = {"string": "Aa", "text": "¶", "markdown": "¶", "number": "12", "decimal": "1.5", "boolean": "✓", "date": "31", "datetime": "31",
          "choice": "☰", "member": "@", "reference": "→", "attachment": "⎙", "table": "▦", "list": "≡"}


def shown_on(sc: dict) -> list[str]:
    """The actions a screen's entry is shown for, as it is written."""
    return [str(x) for x in schema._shown_for(sc) or []]


def new_screen(doc: dict, parent, has_create: bool, asked_of_new) -> dict:
    """The entry a new screen starts as: the create screen where there is none, with the fields a record must have."""
    if not has_create:
        return {"id": "create", "on": ["create"], "tab": [{"label": "Main", "fields": asked_of_new(doc, parent)}]}
    return {"id": "", "tab": [{"fields": []}]}


def _entries(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) or isinstance(x, dict) and isinstance(x.get("field"), str) for x in v)


def _written(tab: dict) -> list:
    """The entries of a tab that has been read (``schema.screen_tabs``), as they are written."""
    widths, at = tab.get("widths") or {}, tab.get("at") or {}
    return [{"field": n, "at": at[n]} if n in at else {"field": n, "width": widths[n]} if n in widths else n for n in tab.get("fields") or []]


def _entry(block: dict, placed: bool):
    """A block as an entry of its tab's ``fields``: a plain name where it has nothing else to say, else what it was written as,
    with the width or, on a placed tab, the place it has now."""
    was = block.get("entry")
    out = {**(was or {}), "field": str(block["field"])}
    at = block.get("grid") if placed else None
    at = {k: int(at[k]) for k in ("x", "y", "w", "h")} if at else None
    width = None if placed else block.get("width")
    for key, value in (("width", width), ("at", at)):
        if value:
            out[key] = value
        else:
            out.pop(key, None)
    return out["field"] if set(out) == {"field"} and set(was or ()) != {"field"} else out


def _blocks(entries: list, tab: int, own_name, locked: str) -> list[dict]:
    out = []
    for x in entries:
        name = schema.entry_name(x)
        b = {"field": name, "is": own_name(name), "tab": tab, **({"locked": locked} if locked else {})}
        if isinstance(x, dict):
            b["entry"] = x
            if x.get("width") is not None:
                b["width"] = x["width"]
            if isinstance(x.get("at"), dict):
                b["grid"] = dict(x["at"])
        out.append(b)
    return out


def _place(tabs: list[dict], blocks: list[dict]) -> None:
    """A tab with a placed field is a placed one; what has no place there (another's fields) stands under the rest."""
    for i, t in enumerate(tabs):
        mine = [b for b in blocks if b["tab"] == i]
        if not any("grid" in b for b in mine):
            continue
        t["$placed"] = 1
        try:
            under = max(b["grid"]["y"] + b["grid"]["h"] for b in mine if "grid" in b)
        except (KeyError, TypeError):   # (a place that is none: the check says so)
            under = 0
        for b in mine:
            if "grid" not in b:
                b["grid"] = {"x": 0, "y": under, "w": schema.SCREEN_COLUMNS, "h": 2}
                under += 2


class ScreenKind(CanvasKind):
    """A screen of a record type on the canvas. ``rt``: the type as its text reads, to draw with; ``type_doc``: the text's data,
    without what modules added; ``index``: the screen's place among ``screen`` there (None: it has none of its own yet);
    ``locked``: ``(from whom, tab)`` for what a parent type or a module gives it."""

    root, blocks, drawn = "screen-editor", "block", "widgets"
    not_a_document = "send the screen as {doc: {...}} or {source: '...'}"
    words = {"palette": "Add a field", "settings": "Settings", "canvas": "Fields on this tab", "save": "Propose", "note_required": True,
             "palette_help": "Click a field to put it on the tab shown, or drag it to its place. A field is on a screen once. On a field, "
             "the arrow keys move it and Enter goes to its settings.",
             "empty": "No field on this tab. Add one from the list of fields.",
             "code": "This screen as JSON, as the record type&#39;s text has it. Change it here and go back to the canvas to see it.",
             "noscript": "Edit the record type as text."}

    def __init__(self, app, did: str, rt, type_doc: dict, index: int | None, locked: list, sid: str):
        self.app, self.hub, self.did, self.rt, self.type_doc, self.index, self.locked, self.sid = app, app.hub, did, rt, type_doc, index, locked, sid
        self.save_path = f"/define/types/{urllib.parse.quote(did)}/screens"
        self.said: list[str] = []   # what the last check said, for the blocks it is about

    @property
    def whole_locked(self) -> str:
        """Who the screen comes from, when nothing of it is the type's own."""
        return self.locked[0][0] if self.locked and self.index is None and self.sid else ""

    def own_name(self, name: str) -> str:
        return self.rt.own_field_name(name) or name

    # ------------------------------------------------------------------------------------------ text and document
    def read(self, source: str) -> dict:
        if self.whole_locked:
            return self.doc({})
        try:
            sc = remarks.raw(source)
        except remarks.TextError as exc:
            raise DefinitionError([f"The screen is {exc}"]) from None
        tabs = sc.get("tab", [])
        if not isinstance(tabs, list) or not all(isinstance(t, dict) and _entries(t.get("fields", [])) for t in tabs) \
                or not _entries(sc.get("fields", [])):
            raise DefinitionError(['the screen: "tab" is a list of tabs, each {"label": "Details", "fields": ["title"]}'])
        return self.doc(sc)

    def doc(self, sc: dict) -> dict:
        """The entry ``sc`` as the canvas holds it, with what is locked."""
        meta, tabs, blocks = dict(sc), [], []

        def add(tab: dict, entries: list, locked: str = "") -> None:
            blocks.extend(_blocks(entries, len(tabs), self.own_name, locked))
            tabs.append(tab)
        if "fields" in sc:
            meta["fields"] = []
            add({**({"label": sc["label"]} if "label" in sc else {}), "fields": [], "$own": 1}, sc["fields"])
        if "tab" in sc:
            meta["tab"] = [] if sc["tab"] else "keep"
            for t in sc["tab"]:
                add({**t, **({"fields": []} if "fields" in t else {})}, t.get("fields", []))
        for who, t in self.locked:
            entries = _written(t) if "widths" in t or "at" in t else list(t.get("fields") or [])
            label = str(t.get("label") or "")
            same = next((i for i, x in enumerate(tabs) if str(x.get("label") or "") == label), None)
            if same is None:   # (two tabs of one label are one, as the form draws them)
                add({"label": label, "locked": who}, entries, who)
            else:
                blocks.extend(_blocks(entries, same, self.own_name, who))
        _place(tabs, blocks)
        return {"screen": meta, "tabs": tabs, "block": blocks}

    def write(self, doc: dict) -> str:
        if self.whole_locked:
            return ""
        try:
            sc, tabs = dict(doc["screen"]), []
            for i, t in enumerate(doc["tabs"]):
                if t.get("locked"):
                    continue
                names = [_entry(b, bool(t.get("$placed"))) for b in doc["block"] if b["tab"] == i and not b.get("locked")]
                tab = {k: v for k, v in t.items() if k not in ("$own", "$placed")}
                if names or "fields" in tab:
                    tab["fields"] = names
                tabs.append((tab, "$own" in t))
            if tabs and tabs[0][1]:   # the screen says its first tab itself
                first = tabs.pop(0)[0]
                sc["fields"] = first.get("fields", [])
                if "label" in first:
                    sc["label"] = first["label"]
                else:
                    sc.pop("label", None)
            elif "fields" in sc:
                del sc["fields"]
                sc.pop("label", None)
            if tabs or sc.get("tab") == "keep":
                sc["tab"] = [t for t, _ in tabs]
            else:
                sc.pop("tab", None)
            return remarks.dumps(sc)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise DefinitionError([f"the screen is not shaped as expected ({type(exc).__name__})"]) from None

    def type_with(self, source: str | None) -> dict:
        """The type's data with this screen as ``source`` says it (None: without it)."""
        screens = list(self.type_doc.get("screen") or [])
        if source is None:
            del screens[self.index]
        else:
            entry = remarks.raw(source)
            if self.index is None:
                screens.append(entry)
            else:
                screens[self.index] = entry
        out = dict(self.type_doc)
        if screens:
            out["screen"] = screens
        else:
            out.pop("screen", None)
        return out

    def taken(self, source: str) -> list[str]:
        """Why a new screen cannot have the id its text gives it."""
        if self.sid:
            return []
        sid = remarks.raw(source).get("id")
        if any(isinstance(x, dict) and x.get("id") == sid for x in self.type_doc.get("screen") or []):
            return [f"screen {sid}: the type has a screen of that id already: open that one"]
        return []

    # ------------------------------------------------------------------------------------------ checks and drawing
    def space(self, req, body):
        """The document as it was sent, when it was: each block is drawn in its place in it."""
        doc = body.get("doc")
        return doc if isinstance(doc, dict) and isinstance(doc.get("block"), list) and all(isinstance(b, dict) for b in doc["block"]) else None

    def check(self, req, source, space):
        if self.whole_locked:
            return []
        problems: list[str] = []
        try:
            problems += self.taken(source)
            self.hub.check_definition("type", self.hub.with_module_additions("type", remarks.dumps(self.type_with(source))))
        except Exception as exc:  # noqa: BLE001 - every problem, in plain words
            problems += self.app.told(getattr(exc, "problems", None) or [str(exc)])
        self.said = problems
        return problems

    def draw(self, req, source, space):
        blocks = (space or self.read(source))["block"]
        sc = remarks.raw(source) if source else {}
        on = shown_on(sc) if source else list((self.rt.screens.get(self.sid) or {}).get("on") or [])
        sid = str(sc.get("id") or self.sid)
        return [self._block(str(b.get("field") or ""), on, sid) for b in blocks]

    def _about(self, name: str, sid: str) -> list[str]:
        """Those of the check's problems that are about this field on this screen."""
        from .definitions_pages import locate
        doc = self.type_doc
        screens = [x for x in doc.get("screen") or [] if isinstance(x, dict)]
        if self.index is None:
            screens = [*screens, {"id": sid}]
        doc = {**doc, "screen": screens}
        mine = {f"b-s{i}" for i, x in enumerate(screens) if x.get("id") == sid}
        fields = {f"b-f{i}" for i, x in enumerate(x for x in doc.get("field") or [] if isinstance(x, dict)) if x.get("name") == name}
        out = []
        for p in self.said:
            where = locate(p, doc)
            if where and (where in mine and (f"'{name}'" in p or f": {name} " in p) or any(where == f or where.startswith(f + "-") for f in fields)):
                out.append(p)
        return out

    def _block(self, name: str, on: list[str], sid: str) -> dict:
        rt = self.rt
        f = rt.field(self.own_name(name))
        notes = self._about(name, sid)
        said = "".join(f"<li>{e(p)}</li>" for p in notes)
        said = f'<ul class="dz-wp">{said}</ul>' if said else ""
        if f is None:
            return {"html": said or f'<ul class="dz-wp"><li>The record type has no field {e(name)}.</li></ul>', "bad": True}
        return {"html": said + (self._on_page(f) if on == ["view"] or not on and sid == "view" else self._on_form(f, on)) + self._said_of(f, on),
                "bad": bool(notes)}

    def _on_form(self, f: dict, on: list[str]) -> str:
        rt, app = self.rt, self.app
        seed: dict | None = None
        for x in rt.fields:
            if x.get("form_default") is not None and x["type"] in ("boolean", "choice"):
                seed = schema.put(seed or {}, x["path"], x["form_default"])
        starts = {"today": "Starts as today", "me": "Starts as whoever makes the record"}
        note = "" if f["type"] in ("boolean", "choice") else starts.get(f.get("form_default"), "")
        said = app._as_preview(rt, f, "form", note)
        html_ = app._input(said, None, None) if f["type"] == "attachment" else app._form_input(rt, said, seed, None)
        return html_ or '<p class="muted">The form does not ask for it.</p>'

    def _on_page(self, f: dict) -> str:
        """The row the record's page has for it, of a record that holds nothing."""
        row = self.app._kv_row({k: v for k, v in f.items() if k != "help_links"}, {"resourceType": self.rt.id})
        row = row.replace("<td></td>", f'<td class="muted">{e(f.get("empty") or "—")}</td>')
        return f'<table class="kv rec-details">{row}</table>'

    def _said_of(self, f: dict, on: list[str]) -> str:
        """What the control does not show of the field: its choices, and on a page its being required and its help."""
        words = []
        if on == ["view"]:
            words += ["Required"] if f.get("required") else []
            words += [str(f["help"])] if f.get("help") else []
        if f["type"] == "choice" and f.get("choices"):
            words.append("Choices: " + ", ".join(schema.choice_words(f, c) for c in f["choices"]))
        return f'<p class="muted small">{e(" · ".join(words))}</p>' if words else ""

    # ------------------------------------------------------------------------------------------ what the script starts from
    def fields(self) -> dict:
        """Each field of the type, by name: what the palette and the panel say of it."""
        own = [x.get("name") for x in self.type_doc.get("field") or [] if isinstance(x, dict)]
        parent = self.hub.record_types().get(self.rt.extends) if self.rt.extends else None
        out = {}
        for f in self.rt.fields:
            name = f["name"]
            if name in own:
                link = f"/define/types/{urllib.parse.quote(self.did)}/edit#b-f{own.index(name)}"
                whose = ""
            else:
                of_parent = parent is not None and parent.field(name) is not None
                link = f"/define/types/{urllib.parse.quote(parent.id if of_parent else self.did)}/edit"
                whose = f"It comes from {parent.label}." if of_parent else ""
            out[name] = {"label": f["label"], "type": f["type"], "kind": schema.field_type_words(f), "glyph": GLYPHS.get(f["type"], "Aa"),
                         "required": bool(f.get("required")), "help": str(f.get("help") or ""),
                         "choices": [schema.choice_words(f, c) for c in f.get("choices") or []], "link": link, "from": whose,
                         "offered": f.get("show", True) is not False}
        return out


class ScreenPages:
    """Mixed into the web App."""

    def screen_routes(self, R):
        R("GET", r"/define/types/(?P<did>[\w-]+)/screens/(?P<sid>[\w-]+)", self.page_screen)
        R("GET", r"/define/types/(?P<did>[\w-]+)/new-screen", self.page_screen)
        R("POST", r"/define/types/(?P<did>[\w-]+)/screens", self.post_screen)
        R("POST", r"/api/define/types/(?P<did>[\w-]+)/screen-draft", self.api_screen_draft)

    def _screen_refusal(self, me: dict, did: str) -> None:
        """Who may open a type's screen and save it: whoever may keep a change of the type, as its form asks."""
        from ..hub import Denied, NotFound
        if not self.hub.definition_versions("type", did):
            raise NotFound(f"there is no record type {did!r}")
        if me.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        self.hub._check_writer("type", me, did, "{}")
        if not self.hub.drafts("type", did, me["id"]) and (why := self.hub.begin_refusal(me, "type", did)):
            raise Denied(why)

    def _screen_kind(self, me: dict, did: str, sid: str, begun: int | None = None) -> ScreenKind:
        """The canvas's kind for the screen ``sid`` of the type ("": a new one), as the member would write it now: their draft of
        the type, else the draft they carry on (``begun``), else the version in force."""
        from ..hub import Invalid, NotFound
        hub = self.hub
        rows = hub.drafts("type", did)
        mine = next((v for v in rows if v["author"] == me["id"]), None) or next((v for v in rows if v["version"] == begun), None)
        active = next((v for v in hub.definition_versions("type", did) if v["status"] == "active"), None)
        written = mine or active or (rows[0] if rows else None)
        if written is None:
            raise NotFound(f"there is no record type {did!r}")
        text = schema.own_text(written["source"])
        try:
            doc = remarks.raw(text)
        except remarks.TextError:
            raise Invalid("the record type's text cannot be read: change it as text") from None
        rt = self._type_to_draw(did, text, doc)
        screens = doc.get("screen") if isinstance(doc.get("screen"), list) else []
        at = [i for i, x in enumerate(screens) if isinstance(x, dict) and x.get("id") == sid] if sid else []
        if len(at) > 1:
            raise self._redirect(f"/define/types/{did}/edit?as=json")   # two entries make one screen: the text says how
        locked = []
        if sid and at:
            for mid, frag in definitions.additions(active["source"] if active else ""):
                for x in frag.get("screen") or []:
                    if x.get("id") == sid:
                        own = [{"label": x.get("label", ""), "fields": x["fields"]}] if "fields" in x else []
                        locked += [(f"From the {mid} module", t) for t in [*own, *(x.get("tab") or [])]]
        elif sid:
            theirs = rt.screens.get(sid)
            if theirs is None:
                raise NotFound(f"the record type has no screen {sid!r} as you last kept it")
            parent = hub.record_types().get(rt.extends) if rt.extends else None
            who = f"From {parent.label}" if parent is not None and sid in parent.screens else "From a module"
            locked = [(who, t) for t in theirs["tabs"]]
        return ScreenKind(self, did, rt, doc, at[0] if at else None, locked, sid)

    def _type_to_draw(self, did: str, text: str, doc: dict):
        """The type to draw its fields with. A draft's screen may have a mistake that keeps the type from being read: then
        the type without its own screens, which the canvas does not draw from."""
        from ..hub import Invalid
        hub = self.hub
        bare = {k: v for k, v in doc.items() if k != "screen"}
        if isinstance(bare.get("lifecycle"), dict) and isinstance(bare["lifecycle"].get("transition"), list):
            bare["lifecycle"] = {**bare["lifecycle"], "transition": [{k: v for k, v in t.items() if k != "screen"} if isinstance(t, dict) else t
                                                                     for t in bare["lifecycle"]["transition"]]}
        why: list = []
        for source in (text, remarks.dumps(bare)):
            try:
                return hub.draft_type(hub.with_module_additions("type", source))
            except Exception as exc:  # noqa: BLE001 - try the next, and say the problems if none reads
                why = list(getattr(exc, "problems", None) or [str(exc)])
        if rt := hub.record_types().get(did):
            return rt
        raise Invalid("the record type cannot be read yet: fix these on its form first", self.told(why))

    def page_screen(self, req, did, sid: str = "", *, source=None, note="", problems=None):
        from .definitions_pages import _asked_of_new
        me = req["me"]
        self._screen_refusal(me, did)
        begun = self._begun(req, "type", did)
        kind = self._screen_kind(me, did, sid, begun)
        if not sid:
            doc = kind.type_doc
            named = doc.get("screens") if isinstance(doc.get("screens"), dict) else {}
            has = "create" in named or "create" in kind.rt.shared_screens or any(
                "create" in s["on"] or s["id"] == "create" for s in kind.rt.screens.values())
            first = new_screen(doc, self._parent_of(doc), has, _asked_of_new)
        else:
            first = None if kind.index is None else kind.type_doc["screen"][kind.index]
        if source is None:
            source = remarks.dumps(first) if first is not None else ""
        try:
            held = kind.read(source)
        except DefinitionError as exc:   # text the canvas cannot read: the type's text, with why
            return self.page_definition_edit(req, "types", did, problems=exc.problems)
        name = self._name_of("type", did, self.hub.definition_versions("type", did))
        boot = {"doc": held, "fields": kind.fields(), "problems": problems or [], "new": not sid, "whole": kind.whole_locked,
                "draft": f"/api/define/types/{urllib.parse.quote(did)}/screen-draft", "extra": {"screen": sid, "begun_from": begun}}
        probs = ('<div class="flash error" role="alert"><p>It was not saved. Fix these first:</p><ul>'
                 + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        actions = '<button class="secondary" name="keep" value="1" formnovalidate>Keep as a draft</button>' + (
            '<button class="danger-subtle" name="remove" value="1" formnovalidate>Remove screen</button>' if kind.index is not None else "")
        page = f"/define/types/{urllib.parse.quote(did)}"
        said = (f'<p class="muted">{e(kind.whole_locked)}: it is shown here and changed there.</p>' if kind.whole_locked else
                f'<p class="muted">The fields of {e(name)}, in the order they are asked. Required, help and choices belong to each '
                f'field and are changed on <a href="{e(page)}/edit">the record type</a>. Nothing takes effect until the type is '
                f'approved.</p>')
        body = said + self._draft_said(me, "type", did, begun) + probs + canvas_html(
            kind, boot=boot, text_link=f"{page}/edit?as=json", note=note, actions=actions, save=not kind.whole_locked,
            hidden=f'<input type="hidden" name="screen" value="{e(sid)}">{self._begun_field(begun)}')
        title = f"Screen: {sid}" if sid else "New screen"
        return self.layout(req, title, body, crumbs=[("/define/types", "Record types"), (page, name)])

    def post_screen(self, req, did):
        """The screen as the canvas wrote it, into the type's draft, kept or sent for approval; or taken out of it."""
        from ..hub import Invalid
        me, f = req["me"], self.form(req)
        self._screen_refusal(me, did)
        sid, begun = str(f.get("screen") or ""), self._begun(req, "type", did)
        kind = self._screen_kind(me, did, sid, begun)
        if kind.whole_locked:
            raise Invalid(f"{kind.whole_locked}: it is changed there")
        source, note, remove = str(f.get("source", "")), str(f.get("note", "")), bool(f.get("remove"))
        again = lambda why: self.page_screen({**req, "method": "GET"}, did, sid, source=None if remove else source,  # noqa: E731
                                             note=note, problems=why)
        if remove and kind.index is None:
            raise Invalid("the type has no screen of its own to remove")
        if not remove:
            try:
                entry = remarks.raw(source)
                taken = kind.taken(source)
            except (remarks.TextError, AttributeError):
                return self.page_screen({**req, "method": "GET"}, did, sid, note=note, problems=["The screen's text cannot be read."])
            if taken:
                return again(taken)
            if sid and entry.get("id") != sid:
                return again([f"screen {sid}: its id stays; change it in the type's text"])
        try:
            out = self._kept_or_proposed(me, "type", remarks.dumps(kind.type_with(None if remove else source)), note, begun,
                                         bool(f.get("keep")) or remove)
        except Invalid as exc:
            return again(self.told(exc.problems or [str(exc)]))
        except DefinitionError as exc:
            return again(self.told(exc.problems))
        raise self._redirect(f"/define/types/{out['type_id']}#v{out['version']}")

    def api_screen_draft(self, req, did):
        """A draft from the canvas (``canvas_pages.canvas_draft``): checked in the type, each field drawn as the form draws it."""
        from ..hub import Invalid
        self._screen_refusal(req["me"], did)
        body = self.body_json(req)
        sid, begun = body.get("screen"), body.get("begun_from")
        if not isinstance(sid, str):
            raise Invalid(ScreenKind.not_a_document)
        return canvas_draft(self._screen_kind(req["me"], did, sid, begun if isinstance(begun, int) else None), req, body)
