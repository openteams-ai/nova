"""The canvas: one editor for documents that are a list of blocks, made from a palette, set up in a popup, checked as
they are changed, with their text beside them. What is edited is said by a :class:`CanvasKind` here and, in the browser, by
what its script gives ``PH.canvas`` (``canvas_assets.py``): views are one (``dashboard_pages.py``).
"""

from __future__ import annotations

import json
from html import escape as e

from ..workflows import DefinitionError


class CanvasKind:
    """What one kind of document says for itself. The canvas knows nothing else of it, and keeps the keys it does not know."""

    root = ""       # the id of the editor's element, which the kind's script takes up
    blocks = ""     # the document's key for its list of blocks
    drawn = ""      # the draft's key for them as they are drawn
    save_path = ""  # where the form that saves goes: ``source`` (the text), ``note``, and the kind's own hidden fields
    words: dict = {}  # of the page: palette, palette_help, canvas, empty, code, noscript
    not_a_document = ""  # what is said of a draft that sends neither the document nor its text

    def read(self, source: str) -> dict:
        """The document from its text, as the canvas holds it (a block's ``grid`` when the blocks have positions).
        Text that cannot be read raises ``DefinitionError``."""
        raise NotImplementedError

    def write(self, doc: dict) -> str:
        """The document's text. ``DefinitionError`` when it cannot be written."""
        raise NotImplementedError

    def space(self, req, body: dict):
        """What the draft is of, if anything, from its body: nothing the person may not work in."""
        return None

    def check(self, req, source: str, space) -> list[str]:
        """Every problem with the text, in plain words."""
        raise NotImplementedError

    def draw(self, req, source: str, space) -> list[dict]:
        """Each block as this person sees it now: ``{html, ...}``, or ``{problems: [...]}``."""
        raise NotImplementedError


def canvas_draft(kind: CanvasKind, req, body: dict) -> dict:
    """A draft from the canvas: its text (from the document, or the document from the text), whether it is accepted, and
    each block drawn."""
    from ..hub import Invalid
    out: dict = {"problems": []}
    space = kind.space(req, body)
    if isinstance(body.get("source"), str):
        source = body["source"]
        try:
            doc = kind.read(source)
        except DefinitionError as exc:
            return {"source": source, "problems": exc.problems, kind.drawn: []}
        out["doc"] = doc
    else:
        doc = body.get("doc")
        if not isinstance(doc, dict) or not isinstance(doc.get(kind.blocks, []), list):
            raise Invalid(kind.not_a_document)
        try:
            source = kind.write(doc)
        except DefinitionError as exc:
            return {"source": "", "problems": exc.problems, kind.drawn: []}
    out["source"] = source
    out["problems"] = kind.check(req, source, space)
    out[kind.drawn] = kind.draw(req, source, space)
    return out


def _foot(kind: CanvasKind, text_link: str, hidden: str, note: str, actions: str) -> str:
    """The form that saves."""
    required = " required" if kind.words.get("note_required") else ""
    return (
        f'<form method="post" action="{kind.save_path}" id="dz-propose" class="dz-foot card">'
        f'<input type="hidden" name="source">{hidden}'
        f'<label>What changes and why<input name="note" value="{e(note)}"{required}></label>'
        f'<div class="actions"><button class="primary">{kind.words.get("save", "Save")}</button>{actions}'
        f'<a class="btn subtle" href="{text_link}">Edit as text instead</a></div></form>')


def canvas_html(kind: CanvasKind, *, boot: dict, text_link: str, hidden: str = "", note: str = "", attrs: str = "",
                actions: str = "", save: bool = True) -> str:
    """The editor: the bar, the palette, the canvas, the text, and the form that saves. ``boot``: what the
    script starts from, with ``doc``. ``text_link``, ``hidden``, ``attrs``, ``actions`` are HTML as they stand. ``save``: False for a
    document that is only shown. ``words`` may name the button that saves (``save``) and ask for the note (``note_required``)."""
    w = kind.words
    data = json.dumps(boot, default=str).replace("</", "<\\/")
    return (
        f'<div id="{kind.root}" class="dz" data-text="{text_link}"{attrs}>'
        '<div class="dz-bar">'
        '<div class="seg dz-mode" role="group" aria-label="Show"><button type="button" data-mode="canvas" '
        'aria-pressed="true">Canvas</button><button type="button" data-mode="code" aria-pressed="false">Code'
        '</button></div><button type="button" class="secondary" id="dz-settings"></button>'
        '<span class="dz-hist"><button type="button" class="secondary" id="dz-undo" aria-keyshortcuts="Control+Z Meta+Z" disabled>Undo</button>'
        '<button type="button" class="secondary" id="dz-redo" aria-keyshortcuts="Control+Shift+Z Meta+Shift+Z" disabled>Redo</button></span>'
        '<span class="dz-grow"></span><div class="status" id="dz-status" aria-live="polite"></div>'
        '</div>'
        '<div class="dz-main" id="dz-main">'
        f'<aside class="dz-palette" aria-labelledby="dz-pal-h"><h2 id="dz-pal-h">{w["palette"]}</h2>'
        f'<div id="dz-palette" class="dz-kinds"></div><p class="muted small">{w["palette_help"]}</p></aside>'
        f'<div class="dz-stage"><div id="dz-canvas" class="dz-canvas" role="list" aria-label="{w["canvas"]}"></div>'
        f'<p class="dz-empty" id="dz-empty">{w["empty"]}</p></div></div>'
        f'<div class="dz-code" id="dz-code" hidden><label for="dz-toml">{w["code"]}</label><textarea id="dz-toml" class="code" '
        'rows="26" spellcheck="false"></textarea></div>'
        + (_foot(kind, text_link, hidden, note, actions) if save else "") + '</div>'
        f'<noscript><p>The canvas needs JavaScript. <a href="{text_link}">{w["noscript"]}</a></p></noscript>'
        f'<script type="application/json" id="dz-boot">{data}</script>')
