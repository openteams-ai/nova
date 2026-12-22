"""Markdown written as a Word document (.docx), and Nova's note at its start, with the standard library.

``document(markdown, note=..., title=..., link=...)`` makes a new Word file in the house style (Calibri 11, headings in
navy, tables ruled in grey with a shaded header row): headings ``#`` to ``####``, paragraphs, ``**bold**``, ``*italic*``,
```code```, ``~~struck~~``, bullet and numbered lists with one nested level, pipe tables, ``> quotes``, rules,
``[text](https://...)`` links and ``[[KEY]]`` record links. A record link is written as its key (or its ``[[KEY|words]]``)
and is a hyperlink when ``link(key)`` gives an address for it (the record's page in Nova); otherwise it is plain text.
The same markdown gives the same bytes: every date in the package is fixed.

The note is the file's first block: a content control tagged ``nova_note`` holding paragraphs in the Nova Note style.
``put_note`` rewrites only the note and leaves every other byte of the document part where it was. It finds the note
by its tag (Collabora keeps the tag on a control in the note's first paragraph), else by the Nova Note style of the
leading paragraphs; with neither it puts a new note first. ``insert_after_note`` writes a section (its heading and paragraphs, from markdown)
right after the note, adding what it needs to the file's styles, numbering and relationships without changing what is
there. ``fill_place`` writes a body (markdown) into a template's place for one, a fill-in field tagged for it. A part is edited as text, never parsed and written back, so what Word or Collabora wrote stays as written; the
parts are read through ``office_flip`` (well-formed, no DTD or entity, within the size bounds)."""

import io
import re
import zipfile
from xml.sax.saxutils import escape as _escape

NOTE_TAG = "nova_note"
NOTE_ALIAS = "Nova note"
NOTE_STYLE = "NovaNote"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

FONT = "Calibri"            # Word's own; Collabora reads it as Carlito, its metric twin
CODE_FONT = "Consolas"
BODY_SIZE = 22              # half-points: 11 pt
INK = "1F3A5F"              # headings
RULE = "8C8C8C"             # table borders, rules
HEAD_FILL = "DCE3EC"        # a table's header row
NOTE_FILL = "F1F3F6"        # the note's shading
NOTE_INK = "4A4A4A"         # the note's words
MARK = "{REQUIRES INPUT}"   # what a person or a model could not answer writes in a red run (as the fill-in fields do)
RED = "FF0000"
LINK_INK = "0563C1"
BULLET, SUB_BULLET = "\u2022", "\u25e6"
PAGE_W, PAGE_H, MARGIN = 12240, 15840, 1440   # US Letter, 1 inch margins (twips)
TEXT_W = PAGE_W - 2 * MARGIN                  # 9360
FIXED_DATE = "2026-01-01T00:00:00Z"
ZIP_DATE = (2026, 1, 1, 0, 0, 0)

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
STYLES_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
NUMBERING_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"
SETTINGS_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"

_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_ESCAPED = re.compile(r"\\([\\`*_\[\]()#+\-.!|~>{}])")   # \* is a star, not emphasis
_HIDDEN = re.compile("[\ue000-\ue07f]")
_INLINE = re.compile(
    r"(?P<code>`[^`\n]+`)"
    r"|(?P<mention>\[\[(?P<mk>[^\[\]\n|]{1,200})(?:\|(?P<mw>[^\[\]\n]{1,200}))?\]\])"
    r"|(?P<link>\[(?P<lt>[^\[\]\n]{1,300})\]\((?P<lu>[^()\s]{1,2000})\))"
    r"|(?P<bold>\*\*(?P<bt>[^*\n]+?)\*\*|__(?P<bu>[^_\n]+?)__)"
    r"|(?P<strike>~~(?P<st>[^~\n]+?)~~)"
    r"|(?P<em>(?<![\w*])\*(?P<et>[^*\s][^*\n]*?)\*(?![\w*])|(?<![\w_])_(?P<eu>[^_\s][^_\n]*?)_(?![\w_]))")
_SAFE_URL = re.compile(r"(?:https?://|mailto:)[^\s\"'<>\\]+\Z", re.I)
_HEAD = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$")
_RULE_LINE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")


def esc(text: str) -> str:
    return _escape(_BAD.sub("", text), {'"': "&quot;"})


def _hide(text: str) -> str:
    return _ESCAPED.sub(lambda m: chr(0xE000 + ord(m.group(1))), text)


def _show(text: str) -> str:
    return _HIDDEN.sub(lambda m: chr(ord(m.group(0)) - 0xE000), text)


def _as_typed(text: str) -> str:
    """Hidden escapes back as they were typed (in code, a backslash is a backslash)."""
    return _HIDDEN.sub(lambda m: "\\" + chr(ord(m.group(0)) - 0xE000), text)


def _t(text: str) -> str:
    space = ' xml:space="preserve"' if text != text.strip() or "  " in text else ""
    return f"<w:t{space}>{esc(text)}</w:t>"


# ------------------------------------------------------------------------------------------------ what a write gathers
class _Ctx:
    """What writing one piece of markdown gathers: its hyperlinks (relationship ids, kept clear of the file's own), its
    lists (numbering ids after the file's own) and the styles it used. (A plain class: lib code is not importable.)"""

    def __init__(self, link=None, taken=(), first_num: int = 1, first_abstract: int = 0):
        self.link = link
        self.taken = set(taken)
        self.rels: list[tuple[str, str]] = []
        self._by_url: dict[str, str] = {}
        self.abs_bullet, self.abs_number = first_abstract, first_abstract + 1
        self.bullet = first_num
        self.next_num = first_num + 1
        self.numbered: list[tuple[int, int]] = []
        self.lists = False
        self.styles: set[str] = set()

    def rel(self, url: str) -> str:
        if url not in self._by_url:
            n = 1
            while f"rIdNovaLink{n}" in self.taken:
                n += 1
            rid = f"rIdNovaLink{n}"
            self.taken.add(rid)
            self.rels.append((rid, url))
            self._by_url[url] = rid
        return self._by_url[url]

    def free_id(self) -> str:
        n = 1
        while f"rIdNova{n}" in self.taken:
            n += 1
        self.taken.add(f"rIdNova{n}")
        return f"rIdNova{n}"

    def number_list(self, level: int) -> int:
        n = self.next_num
        self.next_num += 1
        self.numbered.append((n, level))
        self.lists = True
        return n


# ------------------------------------------------------------------------------------------------------------ runs
def _rpr(fmt: frozenset, style: str = "") -> str:
    props = [f'<w:rStyle w:val="{style}"/>'] if style else []
    if "code" in fmt:
        props.append(f'<w:rFonts w:ascii="{CODE_FONT}" w:hAnsi="{CODE_FONT}" w:cs="{CODE_FONT}"/>')
    if "b" in fmt:
        props.append("<w:b/><w:bCs/>")
    if "i" in fmt:
        props.append("<w:i/><w:iCs/>")
    if "s" in fmt:
        props.append("<w:strike/>")
    if "red" in fmt:
        props.append(f'<w:color w:val="{RED}"/>')
    return f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""


def _run(text: str, fmt: frozenset, style: str = "") -> str:
    """The run of some text; each ``{REQUIRES INPUT}`` in it is a red run of its own, wherever it stands in a body."""
    if not text:
        return ""
    shown = _show(text)
    if MARK not in shown:
        return f"<w:r>{_rpr(fmt, style)}{_t(shown)}</w:r>"
    out = []
    for n, part in enumerate(shown.split(MARK)):
        if n:
            out.append(f"<w:r>{_rpr(fmt | {'red'}, style)}{_t(MARK)}</w:r>")
        if part:
            out.append(f"<w:r>{_rpr(fmt, style)}{_t(part)}</w:r>")
    return "".join(out)


def _plain(text: str) -> str:
    return f"<w:r>{_t(text)}</w:r>" if text else ""


def _hyperlink(ctx: _Ctx, url: str, inner: str) -> str:
    ctx.styles.add("Hyperlink")
    return f'<w:hyperlink r:id="{ctx.rel(url)}" w:history="1">{inner}</w:hyperlink>'


def _runs(text: str, ctx: _Ctx, fmt: frozenset = frozenset(), in_link: bool = False) -> str:
    """The runs of one line of (hidden-escape) markdown."""
    out, pos = [], 0
    style = "Hyperlink" if in_link else ""
    for m in _INLINE.finditer(text):
        out.append(_run(text[pos:m.start()], fmt, style))
        pos = m.end()
        if m.group("code"):
            code = _as_typed(m.group("code")[1:-1])
            out.append(f"<w:r>{_rpr(fmt | {'code'}, style)}{_t(code)}</w:r>")
        elif m.group("mention"):
            key = _show(m.group("mk")).strip()
            words = (m.group("mw") or "").strip() or m.group("mk").strip()
            url = None if in_link or ctx.link is None else ctx.link(key)
            if url and _SAFE_URL.match(url):
                out.append(_hyperlink(ctx, url, _run(words, fmt, "Hyperlink")))
            else:
                out.append(_run(words, fmt, style))
        elif m.group("link"):
            url = _show(m.group("lu"))
            if not in_link and _SAFE_URL.match(url):
                out.append(_hyperlink(ctx, url, _runs(m.group("lt"), ctx, fmt, in_link=True)))
            else:
                out.append(_runs(m.group("lt"), ctx, fmt, in_link))
        elif m.group("bold"):
            out.append(_runs(m.group("bt") or m.group("bu"), ctx, fmt | {"b"}, in_link))
        elif m.group("strike"):
            out.append(_runs(m.group("st"), ctx, fmt | {"s"}, in_link))
        elif m.group("em"):
            out.append(_runs(m.group("et") or m.group("eu"), ctx, fmt | {"i"}, in_link))
    out.append(_run(text[pos:], fmt, style))
    return "".join(out)


def _para(body: str, ctx: _Ctx, style: str = "", extra: str = "") -> str:
    if style:
        ctx.styles.add(style)
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + extra
    return f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{body}</w:p>"


def text_runs(text, ctx: _Ctx | None = None, *, props: str = "", link: str = "") -> str:
    """The runs of some plain words, a line break at each new line, the characters XML cannot hold left out; "" for no
    words. ``props`` is what each run's properties hold (``<w:b/>``, a size). With ``link``, an ``http``, ``https`` or
    ``mailto`` address, and ``ctx`` (from :func:`edit`), the runs are a hyperlink to it; any other address is left out."""
    lines = re.split(r"\r\n|\r|\n", _BAD.sub("", str(text or "")))
    linked = bool(link and ctx is not None and _SAFE_URL.match(link) and any(lines))
    if linked:
        ctx.styles.add("Hyperlink")
        props = '<w:rStyle w:val="Hyperlink"/>' + props
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    body = "".join(("<w:r><w:br/></w:r>" if n else "") + (f"<w:r>{rpr}{_t(line)}</w:r>" if line else "")
                   for n, line in enumerate(lines))
    return f'<w:hyperlink r:id="{ctx.rel(link)}" w:history="1">{body}</w:hyperlink>' if linked else body


# ----------------------------------------------------------------------------------------------------------- blocks
def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _blocks(markdown: str) -> list[tuple]:
    """The blocks of markdown, each a tuple: ("h", level, text), ("p", text), ("li", number, level, text),
    ("table", rows), ("quote", text), ("code", lines), ("rule",). Text keeps its inline markdown, escapes hidden."""
    raw = (markdown or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = [_hide(x.rstrip()) for x in raw]
    out: list[tuple] = []
    i, n = 0, len(lines)

    def starts_block(k: int) -> bool:
        s = lines[k]
        return bool(_HEAD.match(s) or _ITEM.match(s) or _FENCE.match(s) or _RULE_LINE.match(s)
                    or s.lstrip().startswith(">") or (k + 1 < n and "|" in s and "|" in lines[k + 1]
                                                       and "-" in lines[k + 1] and _SEP.match(lines[k + 1])))
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        fence = _FENCE.match(line)
        if fence:
            code, i = [], i + 1
            while i < n and not lines[i].strip().startswith(fence.group(1)):
                code.append(raw[i].rstrip())
                i += 1
            out.append(("code", code))
            i += 1
            continue
        head = _HEAD.match(line)
        if head:
            out.append(("h", min(len(head.group(1)), 4), head.group(2)))
            i += 1
            continue
        if i + 1 < n and "|" in line and "|" in lines[i + 1] and "-" in lines[i + 1] and _SEP.match(lines[i + 1]):
            rows = [_cells(line)]
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(_cells(lines[i]))
                i += 1
            width = len(rows[0])
            out.append(("table", [(r + [""] * width)[:width] for r in rows]))
            continue
        if _RULE_LINE.match(line):
            out.append(("rule",))
            i += 1
            continue
        item = _ITEM.match(line)
        if item:
            level = 1 if len(item.group(1).replace("\t", "    ")) >= 2 else 0
            text = item.group(3).strip()
            i += 1
            while i < n and lines[i].strip() and not starts_block(i):
                text += " " + lines[i].strip()
                i += 1
            out.append(("li", item.group(2)[0].isdigit(), level, text))
            continue
        if line.lstrip().startswith(">"):
            text = []
            while i < n and lines[i].lstrip().startswith(">"):
                text.append(lines[i].lstrip()[1:].strip())
                i += 1
            out.append(("quote", " ".join(t for t in text if t)))
            continue
        text = [line.strip()]
        i += 1
        while i < n and lines[i].strip() and not starts_block(i):
            text.append(lines[i].strip())
            i += 1
        out.append(("p", " ".join(text)))
    return out


def _borders() -> str:
    sides = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="{RULE}"/>'
                    for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return f"<w:tblBorders>{sides}</w:tblBorders>"


def _widths(rows: list[list[str]]) -> list[int]:
    """Column widths in twips across the text width: by how much each column holds, and never narrower than its
    longest word (plus padding) unless the longest words of all the columns do not fit side by side."""
    cols = len(rows[0])
    weight = [max(6, min(60, max(len(r[c]) for r in rows))) for c in range(cols)]
    floor = [max(TEXT_W // 12, 240 + 120 * max(len(w) for r in rows for w in (r[c].split() or [""])))
             for c in range(cols)]
    if sum(floor) >= TEXT_W:
        out = [TEXT_W * f // sum(floor) for f in floor]
    else:
        out = [max(f, TEXT_W * w // sum(weight)) for f, w in zip(floor, weight)]
        over = sum(out) - TEXT_W
        if over > 0:
            room = [o - f for o, f in zip(out, floor)]
            out = [o - over * r // max(1, sum(room)) for o, r in zip(out, room)]
    out[-1] += TEXT_W - sum(out)
    return out


def column_widths(texts: list[list[str]], weights: list[int] | None = None) -> list[int]:
    """The widths in twips of a table's columns across the page's text: by ``weights`` (one a column) when they are given,
    else by the words the columns hold (``texts``: every row's cells, as words)."""
    if weights and len(weights) == len(texts[0]) and sum(weights) > 0:
        widths = [TEXT_W * w // sum(weights) for w in weights]
        widths[-1] += TEXT_W - sum(widths)
        return widths
    return _widths(texts)


def house_table(ctx: _Ctx, header: list[str], rows: list[list[str]], widths: list[int], *, mark: str = "") -> str:
    """The XML of a table in the house style (ruled, the header row shaded and repeated on each page, no row split across
    two), followed by the small paragraph that parts it from what comes after. ``header`` and each of ``rows`` hold, for
    each cell, what its paragraph holds (runs, as :func:`text_runs` writes them, or a content control); ``widths`` are the
    columns' (:func:`column_widths`); ``mark`` is the run properties of a body cell's paragraph mark. ``ctx`` is the one
    :func:`edit` gave: it is told the styles the table needs."""
    ctx.styles.update({"HouseTable", "TableText", "TableGap"})
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    out = [f'<w:tbl><w:tblPr><w:tblStyle w:val="HouseTable"/><w:tblW w:w="{TEXT_W}" w:type="dxa"/>{_borders()}'
           '<w:tblLayout w:type="fixed"/><w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="0" '
           f'w:lastColumn="0" w:noHBand="1" w:noVBand="1"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>']
    ppr = f'<w:pPr><w:pStyle w:val="TableText"/>{f"<w:rPr>{mark}</w:rPr>" if mark else ""}</w:pPr>'
    for k, row in enumerate([header, *rows]):
        head = k == 0
        trpr = "<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>" if head else "<w:trPr><w:cantSplit/></w:trPr>"
        cells = []
        for w, cell in zip(widths, row):
            shade = f'<w:shd w:val="clear" w:color="auto" w:fill="{HEAD_FILL}"/>' if head else ""
            para = _para(cell, ctx, "TableText") if head else f"<w:p>{ppr}{cell}</w:p>"
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>{shade}</w:tcPr>{para}</w:tc>')
        out.append(f"<w:tr>{trpr}{''.join(cells)}</w:tr>")
    out.append("</w:tbl>")
    return "".join(out) + _para("", ctx, "TableGap")


def _table(rows: list[list[str]], ctx: _Ctx) -> str:
    """A markdown pipe table, its first row the header."""
    header = [_runs(cell, ctx, frozenset({"b"})) for cell in rows[0]]
    return house_table(ctx, header, [[_runs(cell, ctx) for cell in row] for row in rows[1:]], _widths(rows))


def body_xml(markdown: str, ctx: _Ctx) -> str:
    """``markdown`` as the XML of paragraphs, lists and tables to put in a body, with ``ctx`` (from :func:`edit`) told what
    they need."""
    out, cur = [], {0: None, 1: None}
    for b in _blocks(markdown):
        if b[0] != "li":
            cur = {0: None, 1: None}
        if b[0] == "h":
            out.append(_para(_runs(b[2], ctx), ctx, f"Heading{b[1]}"))
        elif b[0] == "p":
            out.append(_para(_runs(b[1], ctx), ctx))
        elif b[0] == "li":
            numbered, level, text = b[1], b[2], b[3]
            if level == 0:
                cur[1] = None
            if numbered:
                if cur[level] is None:
                    cur[level] = ctx.number_list(level)
                num = cur[level]
            else:
                cur[level] = None
                ctx.lists = True
                num = ctx.bullet
            out.append(_para(_runs(text, ctx), ctx, "ListParagraph",
                             f'<w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{num}"/></w:numPr>'))
        elif b[0] == "table":
            out.append(_table(b[1], ctx))
        elif b[0] == "quote":
            out.append(_para(_runs(b[1], ctx), ctx, "Quote"))
        elif b[0] == "code":
            out.extend(_para(_plain(line), ctx, "CodeBlock") for line in (b[1] or [""]))
        elif b[0] == "rule":
            out.append(_para("", ctx, "", f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="{RULE}"/></w:pBdr>'))
    return "".join(out)


def _note(lines, sdt_id: int, ctx: _Ctx) -> str:
    """The note: a block content control, tagged nova_note, whose paragraphs are in the Nova Note style."""
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{NOTE_ALIAS}"/><w:tag w:val="{NOTE_TAG}"/><w:id w:val="{sdt_id}"/>'
            f'<w:lock w:val="sdtContentLocked"/></w:sdtPr><w:sdtContent>{_note_paras(lines, ctx)}</w:sdtContent></w:sdt>')


def _note_paras(lines, ctx: _Ctx) -> str:
    return "".join(_para(_plain(str(x)), ctx, NOTE_STYLE) for x in (lines or [""]))


# ------------------------------------------------------------------------------------------------------ the parts
def _pstyle(sid, name, ppr="", rpr="", based="Normal", nxt="Normal", extra=""):
    b = f'<w:basedOn w:val="{based}"/>' if based else ""
    return (f'<w:style w:type="paragraph" w:customStyle="1" w:styleId="{sid}"><w:name w:val="{name}"/>{b}'
            f'<w:next w:val="{nxt}"/>{extra}<w:qFormat/><w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>')


def _heading(level, size, before, after, color=INK):
    return _pstyle(f"Heading{level}", f"heading {level}",
                   f'<w:keepNext/><w:keepLines/><w:spacing w:before="{before}" w:after="{after}"/>'
                   f'<w:outlineLvl w:val="{level - 1}"/>',
                   f'<w:b/><w:bCs/><w:color w:val="{color}"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/>',
                   extra='<w:uiPriority w:val="9"/>').replace(' w:customStyle="1"', "")


STYLES = {
    "Heading1": _heading(1, 32, 360, 120),
    "Heading2": _heading(2, 26, 240, 80),
    "Heading3": _heading(3, 22, 200, 60, "404040"),
    "Heading4": _heading(4, 22, 160, 40, "595959"),
    "ListParagraph": _pstyle("ListParagraph", "List Paragraph", '<w:spacing w:after="60"/><w:ind w:left="720"/>',
                             extra='<w:uiPriority w:val="34"/>').replace(' w:customStyle="1"', ""),
    "TableText": _pstyle("TableText", "Table text", '<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>'),
    "TableGap": _pstyle("TableGap", "Table gap", '<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>',
                        '<w:sz w:val="12"/><w:szCs w:val="12"/>'),
    "Quote": _pstyle("Quote", "Quote", f'<w:pBdr><w:left w:val="single" w:sz="12" w:space="8" w:color="{RULE}"/></w:pBdr>'
                     '<w:ind w:left="360"/>', '<w:i/><w:iCs/><w:color w:val="404040"/>',
                     extra='<w:uiPriority w:val="29"/>').replace(' w:customStyle="1"', ""),
    "CodeBlock": _pstyle("CodeBlock", "Code block", '<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>',
                         f'<w:rFonts w:ascii="{CODE_FONT}" w:hAnsi="{CODE_FONT}" w:cs="{CODE_FONT}"/><w:sz w:val="20"/>'
                         '<w:szCs w:val="20"/>'),
    NOTE_STYLE: _pstyle(NOTE_STYLE, "Nova Note",
                        f'<w:pBdr><w:left w:val="single" w:sz="18" w:space="8" w:color="{RULE}"/></w:pBdr>'
                        f'<w:shd w:val="clear" w:color="auto" w:fill="{NOTE_FILL}"/><w:spacing w:before="0" w:after="60"/>'
                        '<w:ind w:left="180"/>', f'<w:color w:val="{NOTE_INK}"/><w:sz w:val="20"/><w:szCs w:val="20"/>'),
    "Hyperlink": ('<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/>'
                  '<w:basedOn w:val="DefaultParagraphFont"/><w:uiPriority w:val="99"/><w:unhideWhenUsed/>'
                  f'<w:rPr><w:color w:val="{LINK_INK}"/><w:u w:val="single"/></w:rPr></w:style>'),
    "HouseTable": ('<w:style w:type="table" w:customStyle="1" w:styleId="HouseTable"><w:name w:val="House table"/>'
                   '<w:basedOn w:val="TableNormal"/><w:uiPriority w:val="39"/>'
                   '<w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
                   f'<w:tblPr>{_borders()}<w:tblCellMar><w:top w:w="60" w:type="dxa"/><w:left w:w="100" w:type="dxa"/>'
                   '<w:bottom w:w="60" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr>'
                   '<w:tblStylePr w:type="firstRow"><w:rPr><w:b/><w:bCs/></w:rPr><w:tcPr><w:shd w:val="clear" '
                   f'w:color="auto" w:fill="{HEAD_FILL}"/></w:tcPr></w:tblStylePr></w:style>'),
}


def _styles_xml() -> str:
    fonts = f'<w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:eastAsia="{FONT}" w:cs="{FONT}"/>'
    return (f'{DECL}<w:styles xmlns:w="{NS_W}" xmlns:r="{NS_R}">'
            f'<w:docDefaults><w:rPrDefault><w:rPr>{fonts}<w:sz w:val="{BODY_SIZE}"/><w:szCs w:val="{BODY_SIZE}"/>'
            '<w:lang w:val="en-US" w:eastAsia="en-US" w:bidi="ar-SA"/></w:rPr></w:rPrDefault>'
            '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
            '</w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
            '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default Paragraph Font"/>'
            '<w:uiPriority w:val="1"/><w:semiHidden/><w:unhideWhenUsed/></w:style>'
            '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:uiPriority w:val="99"/>'
            '<w:semiHidden/><w:unhideWhenUsed/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
            '<w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar>'
            '</w:tblPr></w:style>'
            '<w:style w:type="numbering" w:default="1" w:styleId="NoList"><w:name w:val="No List"/><w:uiPriority w:val="99"/>'
            '<w:semiHidden/><w:unhideWhenUsed/></w:style>'
            + "".join(STYLES.values()) + "</w:styles>")


def _lvl(i: int, fmt: str, text: str) -> str:
    font = f'<w:rPr><w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:hint="default"/></w:rPr>' if fmt == "bullet" else ""
    return (f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/><w:lvlText w:val="{text}"/>'
            f'<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{720 * (i + 1)}" w:hanging="360"/></w:pPr>{font}</w:lvl>')


def _abstracts(ctx: _Ctx) -> str:
    return (f'<w:abstractNum w:abstractNumId="{ctx.abs_bullet}"><w:multiLevelType w:val="hybridMultilevel"/>'
            f'{_lvl(0, "bullet", BULLET)}{_lvl(1, "bullet", SUB_BULLET)}</w:abstractNum>'
            f'<w:abstractNum w:abstractNumId="{ctx.abs_number}"><w:multiLevelType w:val="hybridMultilevel"/>'
            f'{_lvl(0, "decimal", "%1.")}{_lvl(1, "lowerLetter", "%2.")}</w:abstractNum>')


def _nums(ctx: _Ctx) -> str:
    out = [f'<w:num w:numId="{ctx.bullet}"><w:abstractNumId w:val="{ctx.abs_bullet}"/></w:num>']
    for n, level in ctx.numbered:
        out.append(f'<w:num w:numId="{n}"><w:abstractNumId w:val="{ctx.abs_number}"/>'
                   f'<w:lvlOverride w:ilvl="{level}"><w:startOverride w:val="1"/></w:lvlOverride></w:num>')
    return "".join(out)


def _hyperlink_rels(ctx: _Ctx) -> str:
    return "".join(f'<Relationship Id="{rid}" Type="{REL}/hyperlink" Target="{esc(url)}" TargetMode="External"/>'
                   for rid, url in ctx.rels)


def _core_xml(title: str) -> str:
    return (f'{DECL}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{esc(title)}</dc:title><dc:creator>Nova</dc:creator><cp:lastModifiedBy>Nova</cp:lastModifiedBy>"
            f'<cp:revision>1</cp:revision><dcterms:created xsi:type="dcterms:W3CDTF">{FIXED_DATE}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{FIXED_DATE}</dcterms:modified></cp:coreProperties>')


_APP_XML = (f'{DECL}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            "<Application>Nova</Application><DocSecurity>0</DocSecurity><ScaleCrop>false</ScaleCrop>"
            "<LinksUpToDate>false</LinksUpToDate><SharedDoc>false</SharedDoc><HyperlinksChanged>false</HyperlinksChanged>"
            "<AppVersion>16.0000</AppVersion></Properties>")
_SETTINGS_XML = (f'{DECL}<w:settings xmlns:w="{NS_W}"><w:zoom w:percent="100"/><w:defaultTabStop w:val="720"/>'
                 '<w:characterSpacingControl w:val="doNotCompress"/><w:compat><w:compatSetting w:name="compatibilityMode" '
                 'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')
_CONTENT_TYPES = (
    f'{DECL}<Types xmlns="{NS_CT}">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    f'<Override PartName="/word/document.xml" ContentType="{MAIN_TYPE}"/>'
    f'<Override PartName="/word/styles.xml" ContentType="{STYLES_TYPE}"/>'
    f'<Override PartName="/word/numbering.xml" ContentType="{NUMBERING_TYPE}"/>'
    f'<Override PartName="/word/settings.xml" ContentType="{SETTINGS_TYPE}"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    "</Types>")
_PACKAGE_RELS = (
    f'{DECL}<Relationships xmlns="{NS_REL}">'
    f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
    'Target="docProps/core.xml"/>'
    f'<Relationship Id="rId3" Type="{REL}/extended-properties" Target="docProps/app.xml"/>'
    "</Relationships>")


def _zip(parts: list[tuple[str, bytes]], base: bytes | None = None, replace: dict | None = None) -> bytes:
    """A package: ``base``'s parts copied as they are (those in ``replace`` swapped), then ``parts`` added, each with
    the fixed date."""
    replace = replace or {}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        if base is not None:
            import copy
            with zipfile.ZipFile(io.BytesIO(base)) as src:
                for info in src.infolist():
                    dst.writestr(copy.copy(info), replace[info.filename] if info.filename in replace else src.read(info))
        for name, data in parts:
            info = zipfile.ZipInfo(name, ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3
            dst.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return out.getvalue()


def document(markdown: str, *, title: str = "", note=(), link=None) -> bytes:
    """A new Word file: the note (its lines, one paragraph each) first when there is one, then the markdown.
    ``link(key)`` gives the address a ``[[KEY]]`` links to, or None (then the key is plain words)."""
    ctx = _Ctx(link=link)
    head = _note(note, 1, ctx) if note else ""
    body = head + body_xml(markdown, ctx)
    sect = (f'<w:sectPr><w:pgSz w:w="{PAGE_W}" w:h="{PAGE_H}"/><w:pgMar w:top="{MARGIN}" w:right="{MARGIN}" '
            f'w:bottom="{MARGIN}" w:left="{MARGIN}" w:header="720" w:footer="720" w:gutter="0"/><w:cols w:space="720"/>'
            "</w:sectPr>")
    doc = f'{DECL}<w:document xmlns:w="{NS_W}" xmlns:r="{NS_R}"><w:body>{body}{sect}</w:body></w:document>'
    numbering = f'{DECL}<w:numbering xmlns:w="{NS_W}">{_abstracts(ctx)}{_nums(ctx)}</w:numbering>'
    rels = (f'{DECL}<Relationships xmlns="{NS_REL}">'
            f'<Relationship Id="rIdStyles" Type="{REL}/styles" Target="styles.xml"/>'
            f'<Relationship Id="rIdNumbering" Type="{REL}/numbering" Target="numbering.xml"/>'
            f'<Relationship Id="rIdSettings" Type="{REL}/settings" Target="settings.xml"/>'
            f"{_hyperlink_rels(ctx)}</Relationships>")
    return _zip([("[Content_Types].xml", _CONTENT_TYPES.encode()), ("_rels/.rels", _PACKAGE_RELS.encode()),
                 ("docProps/core.xml", _core_xml(title).encode()), ("docProps/app.xml", _APP_XML.encode()),
                 ("word/document.xml", doc.encode()), ("word/_rels/document.xml.rels", rels.encode()),
                 ("word/styles.xml", _styles_xml().encode()), ("word/numbering.xml", numbering.encode()),
                 ("word/settings.xml", _SETTINGS_XML.encode())])


# --------------------------------------------------------------------------------------------- an existing file
def _flip():
    return lib.office_flip  # noqa: F821  (lib is the module's own, given when its lib/ is loaded)


def _main(zf) -> tuple[str, str]:
    of = _flip()
    part = of.main_part(zf, "word/document.xml")
    xml = of.xml_text(zf, part)
    if xml is None or not re.search(r"<w:body\b", xml):
        raise of.OfficeError("The file is not a Word document (it has no document body).")
    of.xml_root(zf, part)  # well-formed, or refused in words
    return part, xml


def _note_styles(zf) -> set[str]:
    """The style ids a note's paragraphs carry: Nova's own, and any style named Nova Note however it was renamed."""
    found = {NOTE_STYLE}
    styles = _flip().xml_text(zf, "word/styles.xml") or ""
    for m in re.finditer(r'<w:style\b[^>]*w:styleId="([^"]*)"[^>]*>(.*?)</w:style>', styles, re.S):
        name = re.search(r'<w:name\s+w:val="([^"]*)"', m.group(2))
        if name and re.sub(r"[\s_-]", "", name.group(1)).lower() == "novanote":
            found.add(m.group(1))
    return found


def _note_paragraphs(xml: str, pos: int, note_styles: set[str], first: bool = False) -> tuple[int, int] | None:
    """The run of paragraphs in a note style from ``pos`` (bookmarks between them skipped): (start, end), or None.
    ``first``: the paragraph at ``pos`` is taken whatever its style."""
    start = end = None
    while True:
        skip = re.match(r"\s*(?:<w:bookmark(?:Start|End)\b[^>]*/>\s*)*", xml[pos:])
        at = pos + skip.end()
        p = re.match(r"<w:p\b[^>]*>", xml[at:])
        if not p or p.group(0).endswith("/>"):
            break
        close = xml.find("</w:p>", at)
        if close < 0:
            break
        style = re.search(r'<w:pStyle\s+w:val="([^"]*)"', xml[at:close])
        if not (first and start is None) and (not style or style.group(1) not in note_styles):
            break
        start = at if start is None else start
        end = pos = close + len("</w:p>")
    return (start, end) if start is not None else None


def _find_note(xml: str, note_styles: set[str]) -> tuple[int, int, object] | None:
    """Where the note is: (start, end, control or None).

    The note as Nova writes it is a block control tagged nova_note. Collabora keeps the tag but writes the control
    inside the note's first paragraph, the other paragraphs after it in the Nova Note style; that paragraph and those
    after it are the note then. With no control, the leading paragraphs in a note style are the note; else None."""
    for c in lib.word_controls.scan(xml):  # noqa: F821
        if c.tag != NOTE_TAG or not c.end > c.open_end:
            continue
        if re.match(r"\s*(?:<w:p[\s>]|\Z)", xml[c.inner[0]:c.inner[1]]):
            return c.start, c.end, c
        para = max((m.start() for m in re.finditer(r"<w:p[\s>]", xml[:c.start])), default=-1)
        if para >= 0 and xml.find("</w:p>", para) > c.start:
            found = _note_paragraphs(xml, para, note_styles, first=True)
            if found:
                return found[0], found[1], None
    found = _note_paragraphs(xml, _body_start(xml), note_styles)
    return (found[0], found[1], None) if found else None


def _body_start(xml: str) -> int:
    return re.search(r"<w:body\b[^>]*>", xml).end()


def next_control_id(xml: str) -> int:
    ids = [int(x) for x in re.findall(r'<w:id\s+w:val="(-?\d+)"', xml)]
    return max([0] + ids) + 1


def main_xml(data: bytes) -> str:
    """The XML of the file's main part (the document's body); an :class:`OfficeError`, in words, when the file is not a
    Word document. To read: a change is made with :func:`edit`."""
    return _main(_flip().open_zip(data, "The Word file"))[1]


def note_text(data: bytes) -> str:
    """The words of the file's note, one line a paragraph; "" when it has none."""
    zf = _flip().open_zip(data, "The Word file")
    _, xml = _main(zf)
    found = _find_note(xml, _note_styles(zf))
    if not found:
        return ""
    inside = xml[found[0]:found[1]]
    lines = []
    for p in re.findall(r"<w:p\b[^>]*>(.*?)</w:p>", inside, re.S):
        lines.append("".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", p)))
    from html import unescape
    return "\n".join(unescape(x) for x in lines)


def _with_styles(zf, ctx: _Ctx, replace: dict, add: list, ct: list, rels_add: list) -> None:
    want = [s for s in STYLES if s in ctx.styles]
    if not want:
        return
    styles = _flip().xml_text(zf, "word/styles.xml")
    if styles is None:
        add.append(("word/styles.xml", _styles_xml().encode()))
        ct.append(("/word/styles.xml", STYLES_TYPE))
        rels_add.append(("styles", "styles.xml"))
        return
    missing = "".join(STYLES[s] for s in want if not re.search(rf'w:styleId="{re.escape(s)}"', styles))
    if missing:
        at = styles.rfind("</w:styles>")
        replace["word/styles.xml"] = (styles[:at] + missing + styles[at:]).encode("utf-8")


def _numbering_ids(zf) -> tuple[str | None, int, int]:
    text = _flip().xml_text(zf, "word/numbering.xml")
    if text is None:
        return None, 1, 0
    nums = [int(x) for x in re.findall(r'<w:num\b[^>]*\bw:numId="(\d+)"', text)]
    absn = [int(x) for x in re.findall(r'<w:abstractNum\b[^>]*\bw:abstractNumId="(\d+)"', text)]
    return text, max([0] + nums) + 1, max([-1] + absn) + 1


def _with_numbering(text: str | None, ctx: _Ctx, replace: dict, add: list, ct: list, rels_add: list) -> None:
    if not ctx.lists:
        return
    if text is None:
        add.append(("word/numbering.xml",
                    f'{DECL}<w:numbering xmlns:w="{NS_W}">{_abstracts(ctx)}{_nums(ctx)}</w:numbering>'.encode()))
        ct.append(("/word/numbering.xml", NUMBERING_TYPE))
        rels_add.append(("numbering", "numbering.xml"))
        return
    first_num = re.search(r"<w:num\b[\s>]", text)
    tail = re.search(r"<w:numIdMacAtCleanup\b", text)
    end = tail.start() if tail else text.rfind("</w:numbering>")
    at = first_num.start() if first_num else end
    text = text[:at] + _abstracts(ctx) + text[at:end] + _nums(ctx) + text[end:]
    replace["word/numbering.xml"] = text.encode("utf-8")


def edit(data: bytes, change, link=None) -> bytes:
    """The file with its main part changed by ``change(xml, ctx, note_styles) -> xml``, and what the change used
    (styles, lists, links) added to the package. ``ctx`` is handed to the writers of this module (:func:`body_xml`,
    :func:`house_table`, :func:`text_runs`), which note in it what they need; ``note_styles`` are the styles that mark
    Nova's note. ``link``: the address of a record link's key in markdown. An :class:`OfficeError` when the file cannot be
    read; nothing is changed when ``change`` raises."""
    import posixpath
    of = _flip()
    zf = of.open_zip(data, "The Word file")
    part, xml = _main(zf)
    num_text, first_num, first_abs = _numbering_ids(zf)
    folder, base = posixpath.split(part)
    rels_name = posixpath.join(folder, "_rels", base + ".rels")
    rels_text = of.xml_text(zf, rels_name)
    taken = set(re.findall(r'\bId="([^"]*)"', rels_text or ""))
    ctx = _Ctx(link=link, taken=taken, first_num=first_num, first_abstract=first_abs)
    new = change(xml, ctx, _note_styles(zf))
    if ctx.rels and not re.search(r'<w:document\b[^>]*\bxmlns:r="', new):
        new = re.sub(r"<w:document\b", f'<w:document xmlns:r="{NS_R}"', new, count=1)
    replace, add, ct, rels_add = {part: new.encode("utf-8")}, [], [], []
    _with_styles(zf, ctx, replace, add, ct, rels_add)
    _with_numbering(num_text, ctx, replace, add, ct, rels_add)
    if ctx.rels or rels_add:
        extra = _hyperlink_rels(ctx)
        for kind, target in rels_add:
            extra += f'<Relationship Id="{ctx.free_id()}" Type="{REL}/{kind}" Target="{target}"/>'
        if rels_text is None:
            add.append((rels_name, f'{DECL}<Relationships xmlns="{NS_REL}">{extra}</Relationships>'.encode()))
        else:
            at = rels_text.rfind("</Relationships>")
            replace[rels_name] = (rels_text[:at] + extra + rels_text[at:]).encode("utf-8")
    if ct:
        types = of.xml_text(zf, "[Content_Types].xml") or ""
        at = types.rfind("</Types>")
        more = "".join(f'<Override PartName="{p}" ContentType="{t}"/>' for p, t in ct if f'PartName="{p}"' not in types)
        replace["[Content_Types].xml"] = (types[:at] + more + types[at:]).encode("utf-8")
    return _zip(add, base=data, replace=replace)


def put_note(data: bytes, lines) -> bytes:
    """The file with its note's words replaced by ``lines`` (one paragraph each); nothing else in it changes. A file
    with no note gets one first."""
    def change(xml, ctx, styles):
        found = _find_note(xml, styles)
        if found and found[2] is not None:
            c = found[2]
            return xml[:c.inner[0]] + _note_paras(lines, ctx) + xml[c.inner[1]:]
        if found:
            return xml[:found[0]] + _note(lines, next_control_id(xml), ctx) + xml[found[1]:]
        at = _body_start(xml)
        return xml[:at] + _note(lines, next_control_id(xml), ctx) + xml[at:]
    return edit(data, change)


def insert_after_note(data: bytes, markdown: str, link=None) -> bytes:
    """The file with ``markdown`` written right after its note (at its start when it has none); the rest stays."""
    def change(xml, ctx, styles):
        found = _find_note(xml, styles)
        at = found[1] if found else _body_start(xml)
        return xml[:at] + body_xml(markdown, ctx) + xml[at:]
    return edit(data, change, link=link)


def fill_place(data: bytes, tag: str, markdown: str, link=None) -> bytes:
    """The file with the fill-in field tagged ``tag`` (a place for a body: a rich-text field on a line of its own, or one
    Collabora has handed back as plain text alone in its paragraph) holding ``markdown`` as a body of its own: headings,
    paragraphs, lists and tables, in the file's styles, with what it needs added as for ``insert_after_note``. The field stays,
    holding words, so it is found again by its tag; its placeholder's look is left off. An :class:`OfficeError`, in words, when
    the file has no such place or it cannot hold a body (it shares its paragraph, or holds other fields)."""
    wc = lib.word_controls  # noqa: F821

    def change(xml, ctx, styles):
        found = [c for c in wc.scan(xml) if c.tag == tag]
        if not found:
            raise _flip().OfficeError(f'The Word file has no place named "{tag}" to write the words in.')
        body = body_xml(markdown, ctx) or "<w:p/>"
        for c in sorted(found, key=lambda c: not c.block):   # a block-level place first
            new = wc.put_block(xml, c, body)
            if new is not None:
                return new
        raise _flip().OfficeError(f'The place "{tag}" in the Word file cannot hold paragraphs and tables: it shares its line with other words.')
    return edit(data, change, link=link)
