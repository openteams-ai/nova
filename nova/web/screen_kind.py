"""A screen (``nova/screens.py``) made on the canvas (``canvas_pages.py``): tabs, and on each the fields in their order, chosen
from those of the record type it is for and drawn by the form's (or the page's) own code for an empty record.

The canvas edits the screen's own definition, and never a record type. Saving keeps a draft of the screen or sends it for approval,
as any definition. What a type adds to a screen it takes from its parent is shown and locked. A field the person may not read is not
in the palette; one the screen has is said to be there, without its name (``~0``, ``~1``), and stays.

The canvas holds it as ``{"screen": the text without its tabs, "tabs": [...], "block": [{"field", "tab", "width" or "grid"}]}``; a
tab that places its fields is marked ``$placed``, and a block written as more than a name keeps what was written under ``entry``. A
block or tab with ``locked`` is not to be changed, and one with ``added`` is not the screen's to write. A viewer widget is
``{"widget": "<connector>.viewer", "title", "of": as written, "shows": the type's own name, ...}``. A widget is a block too,
``{"widget", "title", "fields": as written, "names": {written: the type's own}, "tab", "width" or "grid"}``; a list, a board or a
number has ``said`` (what it says of the records it shows) in place of the fields. The script is
``screen_assets.py``.
"""

from __future__ import annotations

import re
import urllib.parse
from html import escape as e

from .. import hooks, pictures, remarks, schema, screen_widgets, specifications, views_query, visibility
from .. import screens as screensmod
from .. import specification_effects as effects
from ..workflows import DefinitionError
from .picker import option
from .. import list_actions
from .canvas_pages import CanvasKind, canvas_draft, canvas_html
from .records_pages import details_widget

GLYPHS = {"string": "Aa", "text": "¶", "markdown": "¶", "number": "12", "decimal": "1.5", "boolean": "✓", "date": "31", "datetime": "31",
          "choice": "☰", "member": "@", "reference": "→", "attachment": "⎙", "table": "▦", "list": "≡"}
UNSEEN = "A field you can't see"
ADDRESS = "/define/screens"


def _is_widget(x) -> bool:
    return isinstance(x, dict) and "widget" in x


def _entries(v) -> bool:
    def named(x):
        if _is_widget(x):
            return isinstance(x["widget"], str) and isinstance(x.get("fields", []), list) and all(isinstance(n, str) for n in x.get("fields", []))
        return isinstance(x, str) or isinstance(x, dict) and isinstance(x.get("field"), str)
    return isinstance(v, list) and all(named(x) for x in v)


def _entry(block: dict, placed: bool):
    """A block as an entry of its tab's ``fields``: a plain name where it has nothing else to say, else what it was written as,
    with the width or, on a placed tab, the place it has now."""
    was = block.get("entry")
    if "widget" in block:
        name = str(block["widget"])
        says = screen_widgets.SAYS.get(name)
        if schema.viewer_part(name):
            out = {**(was or {}), "widget": name, "of": str(block["of"])}
        elif says is None:
            out = {**(was or {}), "widget": name, "fields": [str(n) for n in block["fields"]]}
        else:   # a list, a board or a number: what it says, without what was emptied
            said = block.get("said") or {}
            out = {**{k: v for k, v in (was or {}).items() if k not in says}, "widget": name,
                   **{k: said[k] for k in says if said.get(k) not in (None, "", [], False)}}
        if block.get("title"):
            out["title"] = str(block["title"])
        elif (was or {}).get("title") != "":
            out.pop("title", None)
        if str(block.get("when") or "").strip():
            out["when"] = str(block["when"]).strip()
        else:
            out.pop("when", None)
    else:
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


def _blocks(entries: list, tab: int, own_name, more: dict) -> list[dict]:
    out = []
    for x in entries:
        if _is_widget(x) and x["widget"] in screen_widgets.KINDS:
            said = {k: x[k] for k in screen_widgets.SAYS[x["widget"]] if k in x}
            b = {"widget": x["widget"], "title": str(x.get("title") or ""), "said": said, "tab": tab, **more}
        elif _is_widget(x) and schema.viewer_part(x["widget"]):
            of = str(x.get("of") or "")
            b = {"widget": x["widget"], "title": str(x.get("title") or ""), "of": of, "shows": own_name(of), "tab": tab, **more}
        elif _is_widget(x):
            names = [str(n) for n in x.get("fields") or []]
            b = {"widget": x["widget"], "title": str(x.get("title") or ""), "fields": names, "names": {n: own_name(n) for n in names},
                 "tab": tab, **more}
        else:
            name = schema.entry_name(x)
            b = {"field": name, "is": own_name(name), "tab": tab, **more}
        if isinstance(x, dict):
            b["entry"] = x
            if _is_widget(x) and x.get("when") is not None:
                b["when"] = x["when"]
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


OF = re.compile(r"(?<![\w.])of\.(~?\w+)")   # a field of the page's own record, in a widget's condition
ON_PAGE = re.compile(r"(?<![\w.])record\.(~?\w+)")   # and in its ``when``, which is asked of that record


def _renamed(sc: dict, names: dict, conditions: dict | None = None, when: dict | None = None) -> dict:
    """The text's data with the fields of ``names`` called as it says; ``conditions``: what a widget's condition calls the fields
    of the page's record (else ``names``); ``when``: what its ``when`` does, which reads a field by either word (else as ``conditions``)."""
    of = names if conditions is None else conditions
    asked = of if when is None else when

    def entry(x):
        if _is_widget(x) and isinstance(x.get("when"), str):
            x = {**x, "when": ON_PAGE.sub(lambda m: f"record.{asked.get(m.group(1), m.group(1))}", x["when"])}
        if _is_widget(x) and isinstance(x.get("where"), str):
            x = {**x, "where": OF.sub(lambda m: f"of.{of.get(m.group(1), m.group(1))}", x["where"])}
        if _is_widget(x):
            if "of" in x:
                return {**x, "of": names.get(x["of"], x["of"])}
            return {**x, "fields": [names.get(n, n) for n in x["fields"]]} if "fields" in x else x
        if isinstance(x, str):
            return names.get(x, x)
        return {**x, "field": names.get(x["field"], x["field"])}
    tabs = sc.get("tab")
    if not isinstance(tabs, list):
        return sc
    return {**sc, "tab": [{**t, "fields": [entry(x) for x in t["fields"]]} if isinstance(t, dict) and _entries(t.get("fields")) else t
                          for t in tabs]}


class ScreenKind(CanvasKind):
    """A screen on the canvas, for the record type ``rt``. ``sid``: its id ("": a new one). ``base``: the text it is opened from
    ("" for a new one). ``uses``: the names ``rt`` has it under, or is meant to have it under. ``unseen``: the fields of ``rt`` the
    person may not read."""

    root, blocks, drawn = "screen-editor", "block", "widgets"
    save_path = f"{ADDRESS}/canvas"
    not_a_document = "send the screen as {doc: {...}} or {source: '...'}"
    words = {"palette": "Add a field", "canvas": "Fields on this tab", "save": "Propose", "note_required": True,
             "palette_help": "Click a field to put it on the tab shown, or drag it to its place. A field is on a screen once. On a field, "
             "the arrow keys move it and Enter opens its settings.",
             "empty": "No field on this tab. Add one from the list of fields.",
             "code": "This screen as JSON. Change it here and go back to the canvas to see it.",
             "noscript": "Edit the screen as text."}

    def __init__(self, app, me: dict, rt, sid: str, base: str, used: tuple = (), intended: str = ""):
        self.app, self.hub, self.me, self.rt, self.sid, self.base = app, app.hub, me, rt, sid, base
        self.used, self.intended = tuple(used), intended   # the names the type has it under now; the one it is made for
        self.uses = tuple(dict.fromkeys([*used, *([intended] if intended else ())]))
        gone = {f["name"] for f in (*app.hub.fields_not_named(me, rt), *visibility.from_files(app.hub, me, rt))}
        self.unseen = {n: f"~{i}" for i, n in enumerate(sorted(gone))}
        self.seen_as = {v: k for k, v in self.unseen.items()}
        # a condition reads a field where it is kept, which may be another word than its name
        self.kept_at = {rt.field(n)["path"]: f"~p{sign[1:]}" for n, sign in self.unseen.items()}
        self.at_seen = {v: k for k, v in self.kept_at.items()}
        self.said: list[str] = []   # what the last check said, for the blocks it is about

    def own_name(self, name: str) -> str:
        return self.rt.own_field_name(name) or name

    # ------------------------------------------------------------------------------------------ what a reader may not be told
    def mask(self, source: str) -> str:
        """The text with each field the person may not read called by a sign in place of its name."""
        if not self.unseen or not source:
            return source
        sc = remarks.raw(source)
        names = {n: self.unseen[own] for t in sc.get("tab") or [] for n in schema.entry_names(t.get("fields"))
                 if (own := self.own_name(n)) in self.unseen}
        read = {p for t in sc.get("tab") or [] for x in t.get("fields") or [] if _is_widget(x) and isinstance(x.get("where"), str)
                for p in OF.findall(x["where"])} & set(self.kept_at)
        when = {**self.unseen, **self.kept_at}
        read |= {p for t in sc.get("tab") or [] for x in t.get("fields") or [] if _is_widget(x) and isinstance(x.get("when"), str)
                 for p in ON_PAGE.findall(x["when"])} & set(when)
        return remarks.dumps(_renamed(sc, names, self.kept_at, when)) if names or read else source

    def unmask(self, source: str) -> str:
        if not self.seen_as or "~" not in source:
            return source
        try:
            sc = remarks.raw(source)
        except remarks.TextError:
            return source
        return remarks.dumps(_renamed(sc, self.seen_as, self.at_seen, {**self.seen_as, **self.at_seen}))

    def scrubbed(self, words: list[str]) -> list[str]:
        """Problems, with no field the person may not read named in them."""
        gone = [w for n, sign in self.unseen.items() for w in (n, sign, str(self.rt.field(n)["label"]))]
        out = []
        for p in words:
            for w in sorted(gone, key=len, reverse=True):
                p = re.sub(rf"(?<![\w-])'?{re.escape(w)}'?(?![\w-])", UNSEEN.lower(), p)
            out.append(p)
        return list(dict.fromkeys(out))

    # ------------------------------------------------------------------------------------------ text and document
    def read(self, source: str) -> dict:
        try:
            sc = remarks.raw(source)
        except remarks.TextError as exc:
            raise DefinitionError([f"The screen is {exc}"]) from None
        tabs = sc.get("tab", [])
        if not isinstance(tabs, list) or not all(isinstance(t, dict) and _entries(t.get("fields", [])) for t in tabs):
            raise DefinitionError(['the screen: "tab" is a list of tabs, each {"label": "Details", "fields": ["title"]}'])
        return self.doc(remarks.raw(self.mask(source)))

    def doc(self, sc: dict) -> dict:
        """The text's data as the canvas holds it, with what is locked."""
        meta, tabs, blocks = dict(sc), [], []
        for t in meta.pop("tab", []):
            for b in _blocks(t.get("fields", []), len(tabs), self.own_name, {}):
                if b.get("field") in self.seen_as or b.get("of") in self.seen_as:
                    b["locked"] = f"{UNSEEN}: it stays as it is."
                blocks.append(b)
            tabs.append({**t, **({"fields": []} if "fields" in t else {})})
        for who, t in self._added():
            label = str(t.get("label") or "")
            same = next((i for i, x in enumerate(tabs) if str(x.get("label") or "") == label), None)
            if same is None:   # (two tabs of one label are one, as the form draws them)
                same = len(tabs)
                tabs.append({"label": label, "locked": who})
            entries = schema.written_entries(t) if "widths" in t or "at" in t else list(t.get("fields") or [])
            entries = [self.unseen.get(self.own_name(schema.entry_name(x)), x) for x in entries]
            blocks.extend(_blocks(entries, same, self.own_name, {"locked": who, "added": 1}))
        _place(tabs, blocks)
        return {"screen": meta, "tabs": tabs, "block": blocks}

    def _added(self) -> list[tuple[str, dict]]:
        """The tabs that the type and those it extends add to this screen under the names it has there."""
        parent = self.hub.record_types().get(self.rt.extends) if self.rt.extends else None
        who = f"Added by {self.rt.label}" + (f" or {parent.label}" if parent is not None else "")
        tabs = []
        for name in self.uses:
            tabs += [t for t in self.rt.screen_adds.get(name, []) if t not in tabs]
        return [(who, t) for t in tabs]

    def write(self, doc: dict) -> str:
        """The text, with a sign for each field the person may not read. Nothing changed: the text as it was. Changed: it says
        what type it is for."""
        try:
            sc, tabs = dict(doc["screen"]), []
            for i, t in enumerate(doc["tabs"]):
                if t.get("locked"):
                    continue
                names = [_entry(b, bool(t.get("$placed"))) for b in doc["block"] if b["tab"] == i and not b.get("added")]
                tab = {k: v for k, v in t.items() if k != "$placed"}
                if names or "fields" in tab:
                    tab["fields"] = names
                tabs.append(tab)
            sc["tab"] = tabs
            sc = self._kept(_renamed(sc, self.seen_as, self.at_seen))
            was = remarks.raw(self.base) if self.base else None
            if was is not None and {k: v for k, v in sc.items() if k != "for"} == {k: v for k, v in was.items() if k != "for"}:
                return self.mask(self.base)
            return self.mask(remarks.dumps(self._for(sc)))
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise DefinitionError([f"the screen is not shaped as expected ({type(exc).__name__})"]) from None

    def _kept(self, sc: dict) -> dict:
        """``sc`` with every field it had that the person may not read, whatever was sent: each goes back on its tab."""
        if not self.unseen or not self.base:
            return sc
        there = {self.own_name(schema.entry_name(x)) for t in sc["tab"] for x in t.get("fields") or [] if not _is_widget(x)}
        for i, t in enumerate(remarks.raw(self.base).get("tab") or []):
            for x in t.get("fields") or []:
                if _is_widget(x) and "of" in x:
                    self._kept_viewer(sc, i, t.get("label", ""), x)
                elif _is_widget(x):
                    self._kept_in_widget(sc, i, t.get("label", ""), x)
                elif (own := self.own_name(schema.entry_name(x))) in self.unseen and own not in there:
                    if not sc["tab"]:
                        sc["tab"].append({"label": t.get("label", "")})
                    into = sc["tab"][min(i, len(sc["tab"]) - 1)]
                    into["fields"] = [*(into.get("fields") or []), x]
        return sc

    def _kept_viewer(self, sc: dict, at_tab: int, label: str, was: dict) -> None:
        """A viewer of a file the person may not read stays on its tab."""
        own = self.own_name(was["of"])
        if own not in self.unseen or any(_is_widget(x) and "of" in x and self.own_name(x["of"]) == own
                                         for t in sc["tab"] for x in t.get("fields") or []):
            return
        if not sc["tab"]:
            sc["tab"].append({"label": label})
        tab = sc["tab"][min(at_tab, len(sc["tab"]) - 1)]
        entries = tab.get("fields") or []
        new = {k: v for k, v in was.items() if k != "at"}
        if places := [x["at"] for x in entries if isinstance(x, dict) and "at" in x]:   # a placed tab: under what is there
            new.pop("width", None)
            new["at"] = {"x": 0, "y": max(p["y"] + p["h"] for p in places), "w": schema.SCREEN_COLUMNS, "h": 2}
        tab["fields"] = [*entries, new]

    def _kept_in_widget(self, sc: dict, at_tab: int, label: str, was: dict) -> None:
        """The fields of a widget that the person may not read stay in it: in the one sent that is most like it, else in one of
        its own on its tab."""
        hidden = [n for n in was.get("fields") or [] if self.own_name(n) in self.unseen]
        if not hidden:
            return
        mine = {self.own_name(n) for n in was["fields"]} - set(self.unseen)   # alike by what can be seen, or by the title
        like = lambda w: (len(mine & {self.own_name(n) for n in w.get("fields") or []}), w.get("title") == was.get("title"))  # noqa: E731
        sent = [x for t in sc["tab"] for x in t.get("fields") or [] if _is_widget(x) and like(x) > (0, False)]
        if sent:
            into = max(sent, key=like)
            has = {self.own_name(n) for n in into.get("fields") or []}
            into["fields"] = [*(into.get("fields") or []), *(n for n in hidden if self.own_name(n) not in has)]
            return
        if not sc["tab"]:
            sc["tab"].append({"label": label})
        tab = sc["tab"][min(at_tab, len(sc["tab"]) - 1)]
        entries = tab.get("fields") or []
        new = {**{k: v for k, v in was.items() if k != "at"}, "fields": hidden}
        if places := [x["at"] for x in entries if isinstance(x, dict) and "at" in x]:   # a placed tab: under what is there
            new.pop("width", None)
            new["at"] = {"x": 0, "y": max(p["y"] + p["h"] for p in places), "w": schema.SCREEN_COLUMNS, "h": 2}
        tab["fields"] = [*entries, new]

    def _for(self, sc: dict) -> dict:
        if "for" in sc:
            return sc
        out = {}
        for k in ("id", "title", "summary"):
            if k in sc:
                out[k] = sc[k]
        return {**out, "for": self.rt.id, **{k: v for k, v in sc.items() if k not in out}}

    def taken(self, source: str) -> list[str]:
        """Why a new screen cannot have the id its text gives it, or an old one another."""
        sid = str(remarks.raw(source).get("id") or "")
        if self.sid:
            return [] if sid == self.sid else [f"screen {self.sid}: its id stays; change it in the screen's text"]
        if sid and self.hub.definition_versions("screen", sid):
            return [f"screen {sid}: there is a screen of that id already: open that one, or give this one another"]
        return []

    # ------------------------------------------------------------------------------------------ checks and drawing
    def space(self, req, body):
        """The document as it was sent, when it was: each block is drawn in its place in it."""
        doc = body.get("doc")
        return doc if isinstance(doc, dict) and isinstance(doc.get("block"), list) and all(isinstance(b, dict) for b in doc["block"]) else None

    def check(self, req, source, space):
        real = self.unmask(source)
        problems: list[str] = []
        try:
            problems += self.taken(real)
            made = self.hub.check_definition("screen", real)
            screen_widgets.kept(self.hub, self.me, made.id, real)   # a picture they may name
        except Exception as exc:  # noqa: BLE001 - every problem, in plain words
            problems += getattr(exc, "problems", None) or [str(exc)]
        try:
            sc = screensmod.parse(real)
        except DefinitionError:
            sc = None
        if sc is not None and self.intended and self.intended not in self.used:
            problems += [p for p in screensmod.misfits(self.rt, self.intended, sc)
                         if not ("has no field" in p and any("has no field" in q for q in problems))]
        self.said = self.scrubbed(self.app.told(problems))
        return self.said

    def draw(self, req, source, space):
        blocks = (space or self.read(self.unmask(source)))["block"]
        sc = remarks.raw(source) if source else {}
        page = self.is_page(sc)
        sid = str(sc.get("id") or self.sid)
        return [self._listing(req, b, sid) if b.get("widget") in screen_widgets.KINDS else self._viewer(b) if "of" in b
                else self._widget(b) if "widget" in b else self._block(str(b.get("field") or ""), page) for b in blocks]

    def is_page(self, sc: dict) -> bool:
        """Whether the screen is drawn as a record's page: it says it is shown, or, written before it could, is used as one."""
        if "shows" in sc:
            return sc["shows"] is True
        return bool(self.sid) and (self.hub.used_as_view(self.sid) or "view" in self.uses)

    def _about(self, name: str) -> list[str]:
        """Those of the check's problems that are about this field."""
        n = re.escape(name)
        return [p for p in self.said if re.search(rf"'{n}'|^{n} |\btab: {n} |\b{n} (?:of|is) ", p)]

    def _block(self, name: str, page: bool) -> dict:
        if name in self.seen_as:
            return {"html": f'<p class="muted">{e(UNSEEN)}</p>'}
        rt = self.rt
        f = rt.field(self.own_name(name))
        notes = self._about(name)
        said = "".join(f"<li>{e(p)}</li>" for p in notes)
        said = f'<ul class="dz-wp">{said}</ul>' if said else ""
        if f is None:
            return {"html": said or f'<ul class="dz-wp"><li>The record type has no field {e(name)}.</li></ul>', "bad": True}
        if f["name"] in self.unseen:   # (written into the text by name: said no more of than one that was there)
            return {"html": f'<p class="muted">{e(UNSEEN)}</p>'}
        return {"html": said + (self._on_page(f) if page else self._on_form(f)) + self._said_of(f, page), "bad": bool(notes)}

    def _viewer(self, block: dict) -> dict:
        """A viewer widget as a box that says whose file is shown there: the file is a record's, and this is no record."""
        name, app = str(block.get("of") or ""), self.app
        if name in self.seen_as:
            return {"html": f'<p class="muted">{e(UNSEEN)}</p>'}
        f = self.rt.field(self.own_name(name))
        if f is not None and f["name"] in self.unseen:
            return {"html": f'<p class="muted">{e(UNSEEN)}</p>'}
        about = [p for p in self.said if "viewer" in p] + self._about(name)
        said = "".join(f"<li>{e(p)}</li>" for p in dict.fromkeys(about))
        said = f'<ul class="dz-wp">{said}</ul>' if said else ""
        if f is None:
            return {"html": said or f'<ul class="dz-wp"><li>The record type has no field {e(name)}.</li></ul>', "bad": True}
        part = schema.viewer_part(block.get("widget"))
        how = "is shown here" if part in hooks.viewer_parts(app.hub.pack) else \
            "has its name and a download here, until the connector that shows it is installed"
        title = f'<h3 class="det-title">{e(block["title"])}</h3>' if str(block.get("title") or "").strip() else ""
        return {"html": f'{said}{title}<p class="muted">The file in {e(f["label"])} {how}.</p>', "bad": bool(about)}

    def viewers(self) -> list[dict]:
        """The viewer widgets the palette offers: one for each part that shows files here, under its name."""
        parts = hooks.viewer_parts(self.hub.pack)
        named = {m.id: m.name for m in self.hub.pack.modules}
        return [{"id": f"{p}.viewer", "label": "Document viewer" if len(parts) == 1 else f"Document viewer ({named.get(p, p)})"}
                for p in parts]

    def _widget(self, block: dict) -> dict:
        """A widget as the page draws it, for a record that holds nothing."""
        names = [str(n) for n in block.get("fields") or []]
        cells, gone = [], []
        for n in names:
            f = None if n in self.seen_as else self.rt.field(self.own_name(n))
            if n in self.seen_as or f is not None and f["name"] in self.unseen:
                cells.append((UNSEEN, "", False))
            elif f is None:
                gone.append(f"The record type has no field {n}.")
            else:
                cells.append((f["label"], f'<span class="muted">{e(f.get("empty") or "—")}</span>', False))
        about = [p for p in self.said if "details widget" in p] + [p for n in names for p in self._about(n)]
        said = "".join(f"<li>{e(p)}</li>" for p in dict.fromkeys(about or gone))
        said = f'<ul class="dz-wp">{said}</ul>' if said else ""
        drawn = details_widget({"title": str(block.get("title") or "")}, cells)
        return {"html": said + (drawn or '<p class="muted">No field in it yet: tick some in its settings.</p>'), "bad": bool(about or gone)}

    def _picture_block(self, block: dict) -> dict:
        """A picture as the canvas shows it: drawn as on a view's canvas, with no frame."""
        said, me = block.get("said") or {}, self.me
        if said.get("closed"):
            return {"html": f'<p class="muted">{pictures.NOT_OPEN.capitalize()}. It stays as it is.</p>'}
        ref, version = str(said.get("picture") or ""), said.get("version")
        rec = pictures.at_version(self.hub, me, ref, version) if version is None or type(version) is int else None
        if rec is None:
            return {"html": '<p class="muted">There is no picture that you may open here: choose one in its settings.</p>', "bad": True}
        one = {"picture": ref, "title": str(block.get("title") or "").strip() or self.hub.title(rec), "rec": rec}
        return {"html": self.app.picture_tile(me, one, "Picture", live=False)}

    def _listing(self, req, block: dict, sid: str) -> dict:
        """A list, a board or a number as the page of an example record draws it: the first record of the type that the person
        may open."""
        name, app, me = block["widget"], self.app, self.me
        about = [p for p in self.said if f"{name} widget" in p]
        if about:
            return {"html": "".join(f'<ul class="dz-wp"><li>{e(p)}</li></ul>' for p in about), "bad": True}
        if name == "picture":
            return self._picture_block(block)
        if self.hub.may_read(me, self.rt.id) and (found := self.hub.search_records(me, self.rt.id, limit=1)):
            example = found[0]
            said = dict(block.get("said") or {})
            if isinstance(said.get("where"), str):
                said["where"] = OF.sub(lambda m: f"of.{self.at_seen.get(m.group(1), m.group(1))}", said["where"])
            if "action" in said and said.get("empty") == "hide":   # in the editor the card is there to be set up
                del said["empty"]
            one = {"widget": name, "title": str(block.get("title") or "").strip(), "said": said}
            ref = f"{example.get('resourceType') or self.rt.id}/{example['id']}"
            drawn = app._listing_block(req, me, self.hub.record_type(ref.partition("/")[0]), one, ref, sid)
            return {"html": f'<p class="muted small">As on the page of {e(self.hub.title(example))}.</p>{drawn}'}
        return {"html": f'<p class="muted">There is no {e(app._lower(self.rt.label))} yet to draw it for.</p>'}

    def lists(self) -> list[dict]:
        """The record types a list, a board or a number on this page can show, each with what its short form offers: only types
        and fields the person may name (``Hub.may_name_type``). Those with a field made to point at this page's type come first (``points``)."""
        out = []
        here = {self.rt.id, *self.rt.ancestors}
        for t in sorted(self.hub.record_types().values(), key=lambda t: (t.label.casefold(), t.id)):
            if t.abstract or not self.hub.may_name_type(self.me, t.id):
                continue
            gone = {f["name"] for f in (*self.hub.fields_not_named(self.me, t), *visibility.from_files(self.hub, self.me, t))}
            fields = [f for f in t.fields if f["name"] not in gone and f.get("show", True) is not False]
            refs = [(f["name"], f["label"], f.get("target")) for f in fields if f["type"] == "reference"] + \
                [(x["rel"], x["label"], x["to"]) for x in t.links]
            refs.sort(key=lambda r: not here & set(r[2] or ()))
            points = any(here & set(r[2] or ()) for r in refs)
            lc = t.lifecycle or {}
            state = next((f for f in fields if f["path"] == lc.get("path")), None)
            groups = [(state["name"], state["label"])] if state else []
            groups += [(f["name"], f["label"]) for f in fields if f is not state and f["type"] in ("choice", "boolean", "member", "reference")]
            out.append({"id": t.id, "label": t.label, "points": points,
                        "via": [list(r[:2]) for r in refs if views_query.via_problem(self.hub.record_type, t, r[0], self.rt.id) is None],
                        "columns": [[f["name"], f["label"]] for f in fields if f["name"] != "title" and f["type"] != "table"],
                        "groups": [list(g) for g in groups],
                        "totals": [[f"sum({f['name']})", f"Total of {schema.mid_sentence(f['label'])}"] for f in fields
                                   if f["type"] in ("number", "decimal")]})
        return sorted(out, key=lambda t: not t["points"])

    def _on_form(self, f: dict) -> str:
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

    def _said_of(self, f: dict, page: bool) -> str:
        """What the control does not show of the field: its choices, and on a page its being required and its help."""
        words = []
        if page:
            words += ["Required"] if f.get("required") else []
            words += [str(f["help"])] if f.get("help") else []
        if f["type"] == "choice" and f.get("choices"):
            words.append("Choices: " + ", ".join(schema.choice_words(f, c) for c in f["choices"]))
        return f'<p class="muted small">{e(" · ".join(words))}</p>' if words else ""

    # ------------------------------------------------------------------------------------------ what the script starts from
    def fields(self) -> dict:
        """Each field of the type that the person may read, by name: what the palette and the panel say of it."""
        row = self.hub.definition_versions("type", self.rt.id)
        source = next((v["source"] for v in row if v["status"] == "active"), "")
        own = [x.get("name") for x in (remarks.raw(schema.own_text(source)).get("field") or [] if source else []) if isinstance(x, dict)]
        parent = self.hub.record_types().get(self.rt.extends) if self.rt.extends else None
        out = {}
        for f in self.rt.fields:
            name = f["name"]
            if name in self.unseen:
                continue
            if name in own:
                link = f"/define/types/{urllib.parse.quote(self.rt.id)}/edit#b-f{own.index(name)}"
                whose = ""
            else:
                of_parent = parent is not None and parent.field(name) is not None
                link = f"/define/types/{urllib.parse.quote(parent.id if of_parent else self.rt.id)}/edit"
                whose = f"It comes from {parent.label}." if of_parent else ""
            out[name] = {"label": f["label"], "type": f["type"], "kind": schema.field_type_words(f), "glyph": GLYPHS.get(f["type"], "Aa"),
                         "required": bool(f.get("required")), "help": str(f.get("help") or ""),
                         "choices": [schema.choice_words(f, c) for c in f.get("choices") or []], "link": link, "from": whose,
                         "offered": f.get("show", True) is not False}
        return out


class ScreenPages:
    """Mixed into the web App."""

    def screen_routes(self, R):
        R("POST", r"/define/screens/canvas", self.post_screen)
        R("POST", r"/api/define/screen-draft", self.api_screen_draft)
        R("GET", r"/api/define/workflow-screens", self.api_workflow_screens)
        R("POST", r"/define/types/(?P<did>[\w-]+)/make-screen", self.post_make_screen)
        # a record type's screens had pages of their own under it
        for method, at in (("GET", r"screens/(?P<vid>[\w-]+)"), ("GET", "new-screen"), ("POST", "screens")):
            R(method, rf"/define/types/(?P<did>[\w-]+)/{at}", self.page_screen_moved)

    def page_screen_moved(self, req, did, vid=""):
        raise self._redirect(ADDRESS)

    # ------------------------------------------------------------------------------------------ which screen, for which type
    def _screen_refusal(self, me: dict, did: str) -> None:
        """Who may open a screen on the canvas and save it: whoever may keep a change of it."""
        from ..hub import Denied
        if me.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        if did:
            self.hub._check_writer("screen", me, did, "{}")
            if not self.hub.drafts("screen", did, me["id"]) and (why := self.hub.begin_refusal(me, "screen", did)):
                raise Denied(why)

    def screen_types(self) -> list:
        """The record types a new screen can be for, by their names."""
        return sorted((rt for rt in self.hub.record_types().values() if not rt.abstract), key=lambda rt: (rt.label.casefold(), rt.id))

    def _screen_users(self, sid: str) -> list:
        """The record types that use a screen: those that name it, and those a specification gives it."""
        types = self.hub.record_types()
        named = [rt.id for rt, _ in self.hub.shown_as(sid)]
        given = [g["type"] for g in specifications.screens_given(self.hub) if g["screen"] == sid]
        return [types[t] for t in dict.fromkeys([*named, *given]) if t in types]

    def _screen_opened(self, req, did: str, begun: int | None) -> tuple[str, str, dict]:
        """``(text, note, its row)`` of the screen as the member would write it now: their draft, else the one they carry on, else
        the version in force, else the newest."""
        from ..hub import NotFound
        rows = self.hub.definition_versions("screen", did)
        if not rows:
            raise NotFound(f"there is no screen {did!r}")
        drafts = self.hub.drafts("screen", did)
        mine = next((v for v in drafts if v["author"] == req["me"]["id"]), None) or next((v for v in drafts if v["version"] == begun), None)
        row = mine or next((v for v in rows if v["status"] == "active"), None) or max(rows, key=lambda v: v["version"])
        [row] = screen_widgets.rows_told(self.hub, req["me"], [row])
        return schema.own_text(row["source"]), (mine or {}).get("note", ""), row

    def _screen_kind(self, req, sid: str, tid: str, use: str, begun: int | None) -> ScreenKind:
        """The canvas's kind for the screen ``sid`` ("": a new one) on the type ``tid``, meant to be used there as ``use``."""
        from ..hub import Invalid
        rt = self.hub.record_types().get(tid)
        if rt is None:
            raise Invalid(f"there is no record type {tid!r} in force")
        base = self._screen_opened(req, sid, begun)[0] if sid else ""
        used = [*(n for n in self.hub.screen_names(rt) if rt.shared_screens.get(n) == sid),
                *(g["action"] for g in specifications.screens_given(self.hub) if g["screen"] == sid and g["type"] == tid)] if sid else []
        return ScreenKind(self, req["me"], rt, sid, base, tuple(dict.fromkeys(used)), use)

    # ------------------------------------------------------------------------------------------ the page
    def page_screen(self, req, did: str = "", *, source=None, note="", problems=None, asked=None):
        asked = asked or req["query"]
        me = req["me"]
        did = did or ""
        self._screen_refusal(me, did)
        begun = self._begun(req, "screen", did or None)
        tid, use, spec = (str(asked.get(k) or "") for k in ("for", "use", "in"))
        types = self.hub.record_types()
        row = None
        if did:
            text, kept_note, row = self._screen_opened(req, did, begun)
            note = note or kept_note
            try:
                said = str(remarks.raw(text).get("for") or "")
            except remarks.TextError:
                return self.page_definition_edit({**req, "query": {**req["query"], "as": "json"}}, "screens", did)
            if said == schema.ROOT:   # beside the page of any record: there is no type whose fields a canvas could offer
                return self.page_definition_edit({**req, "query": {**req["query"], "as": "json"}}, "screens", did)
            users = self._screen_users(did)
            tid = said if said in types else tid if tid in types else users[0].id if len(users) == 1 else ""
            if pick := row.get("pick"):
                use, spec = use or pick["name"], spec or pick["spec"]
            if not tid:
                return self.page_screen_type(req, did, users, begun)
        elif tid not in types:
            return self.page_screen_type(req, "", [])
        kind = self._screen_kind(req, did, tid, use, begun)
        if source is None:
            source = kind.mask(kind.base) if did else remarks.dumps(self._new_screen(kind.rt, use))
        try:
            held = kind.read(kind.unmask(source))
        except DefinitionError as exc:   # text the canvas cannot read: the text, with why
            return self.page_definition_edit({**req, "query": {**req["query"], "as": "json"}}, "screens", did or None, problems=exc.problems)
        boot = {"doc": held, "fields": kind.fields(), "problems": problems or [], "new": not did, "for": kind.rt.label,
                "page": kind.is_page(held["screen"]), "draft": "/api/define/screen-draft",
                "extra": {"screen": did, "for": tid, "use": use, "begun_from": begun},
                "lists": kind.lists(), "subject": tid in self.hub.subject_types(), "gives": list_actions.offered(self.hub, tid),
                "viewers": kind.viewers(), "pictures": self._pictures(me, None)}
        probs = ('<div class="flash error" role="alert"><p>It was not saved. Fix these first:</p><ul>'
                 + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        name = self._name_of("screen", did, self.hub.definition_versions("screen", did)) if did else ""
        picked = ""
        if spec and use and not self._record_closed(me, spec):
            picked = (f'<p class="muted">Once it is approved, it is put into {self.record_link(spec)} as the screen of '
                      f'{e(kind.rt.label)} for {e(specifications.ACTIONS.get(use, use))}, and that change waits for its own approval.</p>')
        said = (f'<p class="muted">The fields of {e(kind.rt.label)}, in the order this screen asks them. Required, help and choices belong '
                f'to each field and are changed on <a href="/define/types/{urllib.parse.quote(tid)}/edit">the record type</a>, which this '
                f'leaves as it is. Nothing takes effect until the screen is approved.</p>')
        hidden = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">' for k, v in (("screen", did), ("for", tid), ("use", use), ("in", spec)))
        body = said + picked + self._draft_said(me, "screen", did or None, begun) + probs + canvas_html(
            kind, boot=boot, text_link=f"{ADDRESS}/{urllib.parse.quote(did) or 'new'}{'/edit' if did else ''}?as=json", note=note,
            actions='<button class="secondary" name="keep" value="1" formnovalidate>Keep as a draft</button>',
            hidden=hidden + self._begun_field(begun))
        crumbs = [(ADDRESS, "Screens")] + ([(f"{ADDRESS}/{did}", name)] if did else [])
        return self.layout(req, f"Screen: {name}" if did else "New screen", body + self.definition_file_card("screen", did or None),
                           crumbs=crumbs, room="closed")

    def page_screen_type(self, req, did: str, users: list, begun: int | None = None):
        """Which type a screen is for, asked before the canvas opens: a new one, or one written before it said."""
        offered = users or self.screen_types()
        options = "".join(option(c) for c in self.types_to_choose(offered))
        words = ("Several types of record use this screen. Choose the one whose fields to make it with." if len(users) > 1 else
                 "A screen is for one type of record: its fields are what the screen can show.")
        at = f"{ADDRESS}/{urllib.parse.quote(did)}/edit" if did else f"{ADDRESS}/new"
        text = f"{at}?as=json" + (f"&draft={begun}" if begun else "")
        kept = f'<input type="hidden" name="draft" value="{begun}">' if begun else ""
        body = (f'<p class="muted">{words}</p><form method="get" action="{at}" class="card">{kept}<label>Type of record '
                f'<select name="for" required>{options}</select></label><div class="actions"><button class="primary">Continue</button>'
                f'<a class="btn subtle" href="{text}">Edit as text instead</a></div></form>')
        return self.layout(req, "Screen: which type of record" if did else "New screen", body + self.definition_file_card("screen", did or None),
                           crumbs=[(ADDRESS, "Screens")])

    def _new_screen(self, rt, use: str) -> dict:
        """What a new screen starts as: for making a record, with the fields a record must have; else empty."""
        sid = base = re.sub(r"[^a-z0-9-]+", "-", f"{rt.id}-{use or 'screen'}".lower())
        n = 1
        while self.hub.definition_versions("screen", sid):
            n += 1
            sid = f"{base}-{n}"
        words = specifications.ACTIONS.get(use, use)
        fields = schema.left_off_create(rt.fields, rt.lifecycle, set()) if use == "create" else []
        return {"id": sid, "title": f"{rt.label}: {words}" if use else f"{rt.label} screen", "for": rt.id,
                **({"shows": use in ("view", schema.BESIDE)}), "tab": [{"label": "Main", "fields": fields}]}

    # ------------------------------------------------------------------------------------------ saving
    def post_screen(self, req):
        """The screen as the canvas wrote it, kept as a draft or sent for approval."""
        from ..hub import Invalid
        me, f = req["me"], self.form(req)
        did, tid, use, spec = (str(f.get(k) or "") for k in ("screen", "for", "use", "in"))
        self._screen_refusal(me, did)
        begun = self._begun(req, "screen", did or None)
        source, note = str(f.get("source", "")), str(f.get("note", ""))
        kind = self._screen_kind(req, did, tid, use, begun)
        again = lambda why: self.page_screen({**req, "method": "GET"}, did, source=source, note=note,  # noqa: E731
                                             problems=kind.scrubbed(why), asked={"for": tid, "use": use, "in": spec})
        try:
            real = kind.unmask(kind.write(kind.read(kind.unmask(source))))   # (a field that is kept stays, whatever was sent)
            if taken := kind.taken(real):
                return again(taken)
            out = self._kept_or_proposed(me, "screen", real, note, begun, bool(f.get("keep")))
        except Invalid as exc:
            return again(self.told(exc.problems or [str(exc)]))
        except DefinitionError as exc:
            return again(self.told(exc.problems))
        if spec and use and spec.partition("/")[0] == specifications.kind_of(self.hub, specifications.SCREENS) and not self._record_closed(me, spec):
            self.hub.screen_to_pick(out["screen_id"], out["version"], spec, tid, use)
        raise self._redirect(f"{ADDRESS}/{out['screen_id']}#v{out['version']}")

    def api_screen_draft(self, req):
        """A draft from the canvas (``canvas_pages.canvas_draft``): checked, each field drawn as the form draws it."""
        from ..hub import Invalid
        body = self.body_json(req)
        sid, tid, use, begun = (body.get(k) for k in ("screen", "for", "use", "begun_from"))
        if not isinstance(sid, str) or not isinstance(tid, str):
            raise Invalid(ScreenKind.not_a_document)
        self._screen_refusal(req["me"], sid)
        kind = self._screen_kind(req, sid, tid, use if isinstance(use, str) else "", begun if isinstance(begun, int) else None)
        if isinstance(body.get("source"), str):
            body = {**body, "source": body["source"]}
        return canvas_draft(kind, req, body)

    # ------------------------------------------------------------------------------------------ beside a screen's name in a workflow
    def api_workflow_screens(self, req):
        """What the workflow editor asks again when its window is come back to: a screen may have been proposed meanwhile."""
        tid, me = str(req["query"].get("for") or ""), req["me"]
        return self.workflow_screens(me, [t for t in self._workflow_types(me) if t["id"] == tid])

    def workflow_screens(self, me: dict, types: list[dict]) -> dict:
        """For each of the record types ``types`` (of ``_workflow_types``): the names its screens go by, with those a screen has
        been proposed under for Standard; and, for a person who may propose screens, where each is changed and where one is made."""
        hub, out = self.hub, {}
        known = hub.record_types()
        kind = specifications.kind_of(hub, specifications.SCREENS)
        standard = f"{kind}/{specifications.STANDARD}"
        for rt in (known[t["id"]] for t in types if t["id"] in known):
            names = list(dict.fromkeys([*hub.screen_names(rt), *hub.screen_names_proposed(rt.id)]))
            said = {"names": names, "from": {n: hub.type_screen_origin(rt, n) for n in names}}
            if me.get("kind") == "person" and not rt.abstract and hub.record_type(kind) and self._may_screen(me):
                said["new"] = "/define/screens/new?" + urllib.parse.urlencode({"for": rt.id, "in": standard})
                said["edit"] = {n: f"/define/screens/{sid}/edit?{urllib.parse.urlencode({'for': rt.id})}"
                                for n in names if (sid := hub.shared_screen_of(rt, n)[0]) and hub.screen(sid) is not None
                                and not self._shut_definition(me, "screen", sid) and self._may_screen(me, sid)}
                said.update(self._screens_of_their_own(me, rt, standard))
            out[rt.id] = said
        return out

    def _screens_of_their_own(self, me: dict, rt, standard: str) -> dict:
        """Which spaces ``me`` can read show a screen of their own under a name instead of Standard's (``own``: by name), and
        whether some space or specification is not theirs to read (``hidden``), so that nothing is said of it."""
        hub, own, hidden = self.hub, {}, False
        kind = standard.partition("/")[0]
        for row in hub.records.search(kind, limit=None, aside=True):
            ref = f"{kind}/{row['id']}"
            spaces = [] if ref == standard else specifications.spaces_using(hub, ref)
            given = [r for r in effects.rows(specifications.says(hub, ref) or {}, "screens") if r["type"] == rt.id] if spaces else []
            if not given:
                continue
            seen = [hub.face_of(me, hub.records.read(*s.split("/", 1))) for s in spaces if not self._record_closed(me, s)]
            if self._record_closed(me, ref) or len(seen) < len(spaces):
                hidden = True
                continue
            for r in given:
                own.setdefault(r.get("action"), []).extend(x.get("name") or x["id"] for x in seen if x)
        return {"own": {n: sorted(set(v), key=str.casefold) for n, v in own.items()}, "hidden": hidden}

    # ------------------------------------------------------------------------------------------ a screen written in a type
    def post_make_screen(self, req, did):
        """A screen written in a record type's text as a definition of its own, proposed: the same fields, tabs, widths and places.
        The type keeps its own."""
        from ..hub import Invalid, NotFound
        me, sid = req["me"], str(self.form(req).get("make") or "")
        rt = self.hub.record_types().get(did)
        sc = rt.own_screen(sid) if rt is not None else None
        if sc is None:
            raise NotFound(f"there is no screen {sid!r} written in a record type {did!r} in force")
        base = new = re.sub(r"[^a-z0-9-]+", "-", f"{did}-{sid}".lower())
        n = 1
        while rows := self.hub.definition_versions("screen", new):
            if any(remarks.raw(schema.own_text(v["source"])).get("for") == did for v in rows):
                raise self._redirect(f"{ADDRESS}/{new}")   # made already
            n += 1
            new = f"{base}-{n}"
        on = set(rt.screens[sid].get("on") or [])
        tabs = [{**({"label": t["label"]} if t.get("label") else {}), "fields": schema.written_entries(t)} for t in sc.tabs if t["fields"]]
        doc = {"id": new, "title": f"{rt.label}: {sid}", "for": did,
               **({"shows": True} if "view" in on or sid == "view" or schema.placed(sc.tabs) else {}), "tab": tabs}
        try:
            out = self.hub.propose("screen", me, remarks.dumps(doc), f"The {sid} screen of {rt.label}, as a screen of its own")
        except Invalid as exc:
            raise Invalid("it cannot be made a screen of its own", self.told(exc.problems or [str(exc)])) from None
        raise self._redirect(f"{ADDRESS}/{out['screen_id']}#v{out['version']}")
