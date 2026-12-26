"""Figures drawn under a Word document's text fields (dms 81): a drawn figure (``lib.figures``) goes just after a rich-text
field of the body, the picture in a paragraph of its own and under it the caption ``Figure N. words``, where N is a Word
``SEQ Figure`` field, so Word and Collabora number the figures again whenever one is added or taken out. The field itself is
not touched: it holds its words alone. (A save in the office editor keeps only the first paragraph inside a field, so a
figure put inside one would end up after it anyway.) :func:`room` says which fields can take one.

The source each figure was drawn from is kept in the file itself, in a custom XML part (:data:`PART`), never on a record::

    <figures xmlns="urn:nova:figures:1">
      <figure id="3" name="nova-figure-1f0c9a7e2b41" tag="approach" kind="dot">
        <caption>The data flow</caption>
        <source>digraph { a -> b }</source>
      </figure>
    </figures>

``id`` is the picture's ``wp:docPr`` id and ``name`` its ``wp:docPr`` name: an office program numbers the ids again when it
saves, so a picture is found by its name and the id is brought up to date. An entry whose picture is no longer in the
document is dropped (:func:`tidy`). An office program may also give the part another name, so it is found by its namespace.
Only the standard library; the Word part is edited as text, as ``word_controls`` does."""

import io
import posixpath
import re
import struct
import uuid
import xml.etree.ElementTree as ET
import zipfile
from xml.sax.saxutils import escape, quoteattr

NS = "urn:nova:figures:1"
PART = "customXml/item_nova_figures.xml"
PROPS = "customXml/itemProps_nova_figures.xml"
NAME = "nova-figure-"                       # how the pictures Nova drew are named (wp:docPr name)
MEDIA = "word/media/nova_figure_"           # and their files, so that one no longer shown is taken out
_DOC = "word/document.xml"
_RELS = "word/_rels/document.xml.rels"
_TYPES = "[Content_Types].xml"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PROPS_TYPE = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
_EMU_PER_TWIP = 635
_PAGE = (12240, 15840, 1440, 1440, 1440, 1440)   # a letter page with one-inch margins, when the document says none
_PARAGRAPH = re.compile(r"<w:p(?:\s[^>]*)?/>|<w:p(?:\s[^>]*)?>.*?</w:p>", re.S)
_DRAWING = re.compile(r"<w:drawing\b.*?</w:drawing>", re.S)
_DOCPR = re.compile(r"<wp:docPr\b[^>]*>")
_SEQ = re.compile(r"(?:<w:instrText[^>]*>|w:instr=\")\s*SEQ\s+Figure\b")
_SIMPLE = r'<w:fldSimple\b[^>]*w:instr="\s*SEQ\s+Figure\b[^"]*"[^>]*>'
_COMPLEX = r'<w:instrText[^>]*>\s*SEQ\s+Figure\b[^<]*</w:instrText>.*?w:fldCharType="separate"'
_NUMBER = re.compile(rf"((?:{_SIMPLE}|{_COMPLEX})(?:(?!</w:p>).)*?<w:t(?:\s[^>]*)?>)\d+(</w:t>)", re.S)
_BAD_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
# what a paragraph may not be taken out with: another picture or object, a field, the end of a section, a page break
_HELD_APART = r'<w:(?:drawing|object|pict|sdt|sectPr)(?=[\s/>])|<w:br\b[^>]*w:type="page"'
# the caption's field and its runs of words, in a paragraph that holds something else as well
_CAPTION_WORDS = re.compile(r"<w:fldSimple\b.*?</w:fldSimple>|<w:r(?:\s[^>]*)?>(?:(?!</w:r>|<w:drawing|<w:object|<w:pict).)*?"
                            r"<w:(?:t|instrText|fldChar)(?=[\s/>])(?:(?!</w:r>).)*</w:r>", re.S)
_WORDS = re.compile(r"<w:t(?=[\s>])")
_NARROWEST = 0.8                            # of the page's text width: a figure in a narrower column would not be read
_BOUNDARY = re.compile(r"</?w:(?:body|tbl|tr|tc|sdt|sdtContent|txbxContent)(?=[\s/>])")   # paragraphs past one are elsewhere
_MARKS = re.compile(r"<w:(?:commentRange|bookmark|perm)(?:Start|End)\b[^>]*/>|<w:proofErr\b[^>]*/>")
_EMPTY_RUN = re.compile(r"<w:r(?:\s[^<>]*)?(?<!/)>\s*(?:<w:rPr\s*/>|<w:rPr>(?:(?!</w:rPr>).)*</w:rPr>)?\s*</w:r>|<w:r(?:\s[^<>]*)?/>", re.S)
_TABLE = re.compile(r"<(/?)w:(tbl|tr|tc|gridCol|gridSpan|gridBefore|tcW|trHeight)(?=[\s/>])([^<>]*?)(/?)>")
_CHANGED = re.compile(r"<w:(\w+Change)\b[^<>]*?(?<!/)>.*?</w:\1>", re.S)   # how a table was before a tracked change


class PlaceError(ValueError):
    """A figure that cannot be put in: the reason is in its words."""


# ----------------------------------------------------------------------------------------------------------- the package
def _parts(data: bytes) -> dict[str, bytes]:
    try:
        with lib.office_flip.open_zip(data) as zf:   # noqa: F821 - bounded
            return {n: zf.read(n) for n in zf.namelist()}
    except (zipfile.BadZipFile, lib.office_flip.OfficeError) as e:   # noqa: F821
        raise PlaceError("the file is not a Word document") from e


def _write(data: bytes, parts: dict[str, bytes]) -> bytes:
    """The package ``data`` as ``parts`` says it is now: parts changed, added or left out."""
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        had = set(src.namelist())
    out = lib.office_flip.rewrite(data, {n: b for n, b in parts.items() if n in had}, had - set(parts))   # noqa: F821
    buf = io.BytesIO(out)
    with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as z:
        for name in parts:
            if name not in had:
                z.writestr(name, parts[name])
    return buf.getvalue()


def _text(parts: dict, name: str, default: str = "") -> str:
    return parts[name].decode("utf-8-sig") if name in parts else default


def _relationship(parts: dict, rid: str, kind: str, target: str) -> None:
    rels = _text(parts, _RELS, f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_REL_NS}"></Relationships>')
    rels = re.sub(r"<Relationships\b([^>]*?)/>", r"<Relationships\1></Relationships>", rels)
    parts[_RELS] = rels.replace("</Relationships>", f'<Relationship Id="{rid}" Type="{_OFFICE_RELS}/{kind}" Target="{target}"/>'
                                "</Relationships>").encode("utf-8")


def _free(taken: set, make) -> str:
    n = 1
    while make(n) in taken:
        n += 1
    taken.add(make(n))
    return make(n)


def _rel_ids(parts: dict) -> set:
    return set(re.findall(r'\bId="([^"]*)"', _text(parts, _RELS)))


def _used(parts: dict) -> set:
    """The relationship ids the body uses."""
    return set(re.findall(r'\br:(?:embed|link|id)="([^"]*)"', _text(parts, _DOC)))


def _targets(parts: dict, name: str) -> list[tuple[str, str, str]]:
    """``(the relationship as written, its id, the file of the package it names)`` for each one in ``name`` (a ``.rels``)."""
    folder, out = name.split("_rels/")[0], []
    for rel in re.findall(r"<Relationship\b[^>]*/>", _text(parts, name)):
        rid, target = re.search(r'\bId="([^"]*)"', rel), re.search(r'\bTarget="([^"]*)"', rel)
        if rid and target:
            out.append((rel, rid.group(1), posixpath.normpath(posixpath.join("/", folder, target.group(1))).lstrip("/")))
    return out


def _let_go(parts: dict, unwanted) -> None:
    """Take out the body's relationships for which ``unwanted(id, file)`` holds, and each one's file when nothing else in the
    package names it: an office program that saves the document keeps one file for pictures that look the same, whether two
    figures or a copy in a header show it."""
    rels, files = _text(parts, _RELS), set()
    for rel, rid, file in _targets(parts, _RELS):
        if unwanted(rid, file):
            rels = rels.replace(rel, "")
            files.add(file)
    if not files:
        return
    parts[_RELS] = rels.encode("utf-8")
    for name in [n for n in parts if n.endswith(".rels")]:
        files -= {file for _, _, file in _targets(parts, name)}
    for file in files:
        parts.pop(file, None)


# ----------------------------------------------------------------------------------------------- the sources in the file
def _source_part(parts: dict) -> tuple[str, list[dict]]:
    """``(the part's name, its entries)``; ``("", [])`` when the file keeps no figure sources."""
    for name, body in parts.items():
        if not re.fullmatch(r"customXml/item(?!Props)[^/]*\.xml", name) or NS.encode() not in body or b"<!DOCTYPE" in body:
            continue
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            continue
        if root.tag != f"{{{NS}}}figures":
            continue
        return name, [{**{k: f.get(k, "") for k in ("id", "name", "tag", "kind")},
                       "caption": f.findtext(f"{{{NS}}}caption") or "", "source": f.findtext(f"{{{NS}}}source") or ""}
                      for f in root.findall(f"{{{NS}}}figure")]
    return "", []


def _words(s: str) -> str:
    return escape(_BAD_CHARS.sub("", str(s)), {"\r": "&#13;"})


def _keep(parts: dict, entries: list[dict]) -> None:
    """The file's source part holding ``entries``; with none, the part and what names it are taken out."""
    name, _ = _source_part(parts)
    if not entries:
        if not name:
            return
        base = name.rsplit("/", 1)[1]
        linked = f"customXml/_rels/{base}.rels"
        props = [f"customXml/{t}" for t in re.findall(r'Target="(?:/customXml/)?([^"/]+)"', _text(parts, linked))]
        for n in (name, linked, *props):
            parts.pop(n, None)
        parts[_RELS] = re.sub(rf'<Relationship\b[^>]*Target="[^"]*customXml/{re.escape(base)}"[^>]*/>', "", _text(parts, _RELS)).encode("utf-8")
        types = _text(parts, _TYPES)
        for n in props:
            types = re.sub(rf'<Override\b[^>]*PartName="/{re.escape(n)}"[^>]*/>', "", types)
        parts[_TYPES] = types.encode("utf-8")
        return
    body = "".join(
        f'<figure id={quoteattr(e["id"])} name={quoteattr(e["name"])} tag={quoteattr(_BAD_CHARS.sub("", e["tag"]))} kind={quoteattr(e["kind"])}>'
        f'<caption>{_words(e["caption"])}</caption><source>{_words(e["source"])}</source></figure>' for e in entries)
    xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><figures xmlns="{NS}">{body}</figures>'
    if name:
        parts[name] = xml.encode("utf-8")
        return
    parts[PART] = xml.encode("utf-8")
    parts[PROPS] = ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>'
                    f'<ds:datastoreItem ds:itemID="{{{str(uuid.uuid4()).upper()}}}" xmlns:ds="{_OFFICE_RELS}/customXml">'
                    f'<ds:schemaRefs><ds:schemaRef ds:uri="{NS}"/></ds:schemaRefs></ds:datastoreItem>').encode("utf-8")
    parts[f"customXml/_rels/{PART.rsplit('/', 1)[1]}.rels"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_REL_NS}"><Relationship Id="rId1" '
        f'Type="{_OFFICE_RELS}/customXmlProps" Target="{PROPS.rsplit("/", 1)[1]}"/></Relationships>').encode("utf-8")
    _relationship(parts, _free(_rel_ids(parts), lambda n: f"rIdNova{n}"), "customXml", f"../{PART}")
    types = _text(parts, _TYPES)
    if not re.search(r'<Default\b[^>]*\bExtension="xml"', types, re.I):
        types = types.replace("</Types>", '<Default Extension="xml" ContentType="application/xml"/></Types>')
    parts[_TYPES] = types.replace("</Types>", f'<Override PartName="/{PROPS}" ContentType="{_PROPS_TYPE}"/></Types>').encode("utf-8")


def _shown(parts: dict) -> dict[str, str]:
    """``{name: id}`` of every picture Nova drew that the document still shows."""
    out = {}
    for tag in _DOCPR.findall(_text(parts, _DOC)):
        name, number = re.search(r'\bname="([^"]*)"', tag), re.search(r'\bid="(\d+)"', tag)
        if name and number and name.group(1).startswith(NAME):
            out[name.group(1)] = number.group(1)
    return out


def _renumber(parts: dict) -> None:
    """The numbers the figure captions show until a program works the fields out again: 1, 2, 3 in the document's order."""
    count = iter(range(1, 10_000))
    parts[_DOC] = _NUMBER.sub(lambda m: f"{m.group(1)}{next(count)}{m.group(2)}", _text(parts, _DOC)).encode("utf-8")


def _tidy(parts: dict) -> None:
    """Drop the source of each picture that is no longer in the document (and bring the others' ids up to date), and the
    picture files Nova added that nothing shows any more."""
    name, entries = _source_part(parts)
    if name:
        shown = _shown(parts)
        now = [{**e, "id": shown[e["name"]]} for e in entries if e["name"] in shown]
        if now != entries:
            _keep(parts, now)
            if len(now) < len(entries):
                _renumber(parts)
    used = _used(parts)
    _let_go(parts, lambda rid, file: file.startswith(MEDIA) and rid not in used)


def shows(xml: str) -> bool:
    """Whether the body ``xml`` (``word/document.xml``) shows a figure Nova drew. Such a document is filled by Nova alone:
    Collabora, writing a file, draws the figure's print PNG again at a third of its size."""
    return f'name="{NAME}' in xml


def sources(data: bytes) -> list[dict]:
    """The figure sources the file keeps: ``[{id, name, tag, kind, caption, source}]``."""
    return _source_part(_parts(data))[1]


def drawn(data: bytes) -> list[dict]:
    """The figures Nova drew that the document shows, in its order: ``[{name, tag, kind, title, caption}]``: ``title`` that of
    the field it was drawn for, ``caption`` the words under the picture now, its number first (``""`` when it has none)."""
    parts = _parts(data)
    xml, wc = _text(parts, _DOC), lib.word_controls   # noqa: F821
    kept = {e["name"]: e for e in _source_part(parts)[1]}
    titles = {c.tag: (c.alias or c.tag).strip() for c in reversed(wc.scan(xml)) if c.tag}
    out, after = [], -1
    for m in _PARAGRAPH.finditer(xml):
        para = m.group(0)
        found = re.findall(rf'<wp:docPr\b[^>]*\bname="({NAME}[^"]*)"', para)
        if not found and after >= 0 and _SEQ.search(para) and not _MARKS.sub("", xml[after:m.start()]).strip():
            out[-1]["caption"] = wc._plain(para)
        for name in found:
            e = kept.get(name, {})
            out.append({"name": name, "tag": e.get("tag", ""), "kind": e.get("kind", ""),
                        "title": titles.get(e.get("tag"), ""), "caption": ""})
        after = m.end() if found else -1
    return out


def tidy(data: bytes) -> bytes:
    """``data`` without the sources and picture files of figures no longer in the document; ``data`` itself when there is
    nothing to drop (or the file keeps no figure of Nova's)."""
    try:
        parts = _parts(data)
    except PlaceError:
        return data
    before = dict(parts)
    if not _source_part(parts)[0]:
        return data
    _tidy(parts)
    return _write(data, parts) if parts != before else data


# ----------------------------------------------------------------------------------------------------------- the pictures
def _png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise PlaceError("the picture is not a PNG file")
    w, h = struct.unpack(">II", data[16:24])
    if not w or not h:
        raise PlaceError("the PNG has no size")
    return w, h


def _svg_size(data: bytes) -> tuple[float, float]:
    head = data[:4096].decode("utf-8", "replace")
    tag = re.search(r"<svg\b[^>]*>", head)
    if not tag:
        raise PlaceError("the picture is not an SVG file")
    attrs = tag.group(0)

    def num(name):
        m = re.search(rf'\b{name}="\s*([0-9.]+)\s*(?:px|pt)?\s*"', attrs)
        return float(m.group(1)) if m else 0.0
    w, h = num("width"), num("height")
    if not (w and h):
        vb = re.search(r'\bviewBox="\s*[-0-9.]+[ ,]+[-0-9.]+[ ,]+([0-9.]+)[ ,]+([0-9.]+)\s*"', attrs)
        w, h = (float(vb.group(1)), float(vb.group(2))) if vb else (0.0, 0.0)
    if not (w and h):
        raise PlaceError("the SVG has no width and height, and no viewBox, so its shape is not known")
    return w, h


def _attr(text: str, name: str) -> str:
    m = re.search(rf'\bw:{name}="([^"]*)"', text)
    return m.group(1) if m else ""


def _number(text: str) -> int:
    return int(text) if text.isdigit() else 0


def _page(xml: str, at: int) -> tuple[int, int, int]:
    """``(text width, column width, height)`` (twips) of the section ``at`` is in: the page inside its margins, and one
    column of it, which is the whole width when the section has one."""
    start = xml.find("<w:sectPr", at)
    end = xml.find("</w:sectPr>", start) if start >= 0 else -1
    sect = xml[start:end] if end > 0 else ""

    def of(element, name, default):
        m = re.search(rf'<w:{element}\b[^>]*\bw:{name}="(\d+)"', sect)
        return int(m.group(1)) if m else default
    w, h, left, right, top, bottom = _PAGE
    width = of("pgSz", "w", w) - of("pgMar", "left", left) - of("pgMar", "right", right)
    height = of("pgSz", "h", h) - of("pgMar", "top", top) - of("pgMar", "bottom", bottom)
    width = width if width > 0 else w - left - right
    columns = max(1, of("cols", "num", 1))
    column = (width - of("cols", "space", 720) * (columns - 1)) // columns
    return width, column, height if height > 0 else h - top - bottom


def _cell(before: str):
    """The table cell the end of ``before`` is in, the innermost one, or None when it is in no table: ``{width, fixed}``.
    ``width`` (twips) is what the cell says in ``w:tcW``, else the grid columns it spans, else None; ``fixed`` when its row
    has a height nothing can grow."""
    tables = []
    for m in _TABLE.finditer(_CHANGED.sub("", before)):
        closing, name, attrs, _ = m.groups()
        if name == "tbl":
            if closing:
                tables = tables[:-1]
            else:
                tables.append({"grid": [], "at": 0, "cell": None, "fixed": False})
            continue
        if not tables:
            continue
        t = tables[-1]
        cell = t["cell"]
        if name == "gridCol":
            t["grid"].append(_number(_attr(attrs, "w")))
        elif name == "tr" and not closing:
            t["at"], t["fixed"] = 0, False
        elif name == "gridBefore":
            t["at"] += _number(_attr(attrs, "val"))
        elif name == "trHeight":
            t["fixed"] = _attr(attrs, "hRule") == "exact"
        elif name == "tc":
            if not closing:
                t["cell"] = {"span": 1, "dxa": 0}
            elif cell:
                t["at"] += cell["span"]
                t["cell"] = None
        elif cell and name == "gridSpan":
            cell["span"] = _number(_attr(attrs, "val")) or 1
        elif cell and name == "tcW" and _attr(attrs, "type") in ("", "dxa"):
            cell["dxa"] = _number(_attr(attrs, "w"))
    if not tables or not tables[-1]["cell"]:
        return None
    t, cell = tables[-1], tables[-1]["cell"]
    spanned = t["grid"][t["at"]:t["at"] + cell["span"]]
    grid = sum(spanned) if len(spanned) == cell["span"] and all(spanned) else 0
    return {"width": cell["dxa"] or grid or None, "fixed": t["fixed"]}


def _paragraph_around(xml: str, c):
    """``(start, end)`` of the paragraph the control ``c`` sits in, or None when it sits in none."""
    opened = []
    for m, kind in lib.word_controls._paragraph_marks(xml):   # noqa: F821
        if kind == "open":
            opened.append(m.start())
        elif kind == "close" and opened:
            start = opened.pop()
            if start < c.start and m.end() >= c.end:
                return start, m.end()
    return None


def _alone(xml: str, c, start: int, end: int) -> bool:
    """The control ``c`` is all the paragraph from ``start`` to ``end`` holds, marks of comments and bookmarks aside."""
    wc = lib.word_controls   # noqa: F821
    opening = xml.index(">", start) + 1
    rest = xml[wc._after_ppr(xml, opening):c.start] + xml[c.end:end - len("</w:p>")]
    return not _EMPTY_RUN.sub("", _MARKS.sub("", wc._without_marks(rest)[0])).strip()


def room(xml: str, c) -> tuple[int, int, int]:
    """Where a figure of the control ``c`` of the body ``xml`` (``word_controls.scan`` of this same text) goes and how big
    it may be: ``(place, width, height)``, ``place`` where its paragraphs go and the two sizes in EMU. It goes after a
    rich-text field with no field inside it that holds paragraphs of its own, or is all its paragraph holds; after that
    paragraph, in the same table cell when it is in one. There must be room: at least :data:`_NARROWEST` of the page's text
    width. Anything else is a :class:`PlaceError` that says what the field is or where it is."""
    if c.kids:
        raise PlaceError("a field that holds other fields")
    if c.kind != "rich-text":
        raise PlaceError(f"a {c.kind} control")
    before = xml[:c.start]
    if len(re.findall(r"<w:txbxContent[\s>]", before)) > before.count("</w:txbxContent>"):
        raise PlaceError("in a text box")
    if c.block:
        at, around = c.end, xml[c.start:c.end]
    else:
        got = _paragraph_around(xml, c)
        if got is None:
            raise PlaceError("a field that holds no paragraph of words")
        if not _alone(xml, c, *got):
            raise PlaceError("a rich-text field inside a line of words")
        at, around = got[1], xml[got[0]:got[1]]
    if re.search(r"<w:sectPr[\s/>]", around):
        raise PlaceError("in the last paragraph of a section, so what follows it is in the next one")
    page, width, height = _page(xml, c.end)
    cell = _cell(before)
    if cell:
        if cell["width"] is None:
            raise PlaceError("in a table cell whose width the file does not say")
        if cell["fixed"]:
            raise PlaceError("in a table row of a fixed height")
        width = min(width, cell["width"] - 216)   # the cell's own margins
    if width < page * _NARROWEST:
        raise PlaceError("in a column too narrow for a figure to be read")
    return at, width * _EMU_PER_TWIP, (height - 720) * _EMU_PER_TWIP   # half an inch left for the caption


def takes(xml: str, c) -> bool:
    """Whether the fill-in field ``c`` of the body can have a figure (:func:`room`)."""
    if not (c.tag and lib.word_controls.is_field(c)):   # noqa: F821
        return False
    try:
        room(xml, c)
    except PlaceError:
        return False
    return True


# ------------------------------------------------------------------------------------------------------------ the caption
def _style_chain(styles: str, style: str):
    """The run properties of the style ``style`` and of those it is based on, the nearest first."""
    seen = set()
    while style and style not in seen:
        seen.add(style)
        m = re.search(rf'<w:style\b[^>]*\bw:styleId="{re.escape(style)}"[^>]*?(?<!/)>(.*?)</w:style>', styles, re.S)
        if not m:
            return
        body = re.sub(r"<w:pPr>.*?</w:pPr>", "", m.group(1), flags=re.S)
        yield from re.findall(r"<w:rPr>.*?</w:rPr>", body, re.S)
        based = re.search(r'<w:basedOn\s+w:val="([^"]*)"', body)
        style = based.group(1) if based else ""


def _caption_look(styles: str, paragraph: str, run: str, guidance: bool) -> tuple[str, str, str]:
    """``(font, colour, size)``, the run properties of a caption under the field whose paragraph is ``paragraph`` and whose
    words are in ``run`` (run properties): its font and size (a page with a smallest type size holds captions to it too), and its colour
    unless the field only shows guidance."""
    style = re.search(r'<w:pStyle\s+w:val="([^"]*)"', paragraph)
    default = next((m for m in re.findall(r"<w:style\b[^>]*>", styles)
                    if _attr(m, "type") == "paragraph" and _attr(m, "default") in ("1", "true", "on")), "")
    own = re.search(r'<w:rStyle\s+w:val="([^"]*)"', run)
    defaults = re.search(r"<w:rPrDefault>(.*?)</w:rPrDefault>", styles, re.S)
    chain = [run, *_style_chain(styles, own.group(1) if own else ""),
             *_style_chain(styles, style.group(1) if style else _attr(default, "styleId")),
             defaults.group(1) if defaults else ""]

    def first(pattern, among):
        return next((m for m in (re.search(pattern, x) for x in among) if m), None)
    fonts = first(r"<w:rFonts\b[^<>]*/>", chain[:-1])
    size = first(r'<w:sz\s+w:val="(\d+)"', chain)
    half = max(12, int(size.group(1)) if size else 20)
    colour = None if guidance else first(r"<w:color\b[^<>]*/>", [run])
    if colour and lib.word_controls._RED_COLOR.fullmatch(colour.group(0)):   # noqa: F821 - the mark's red
        colour = None
    return ((fonts.group(0) if fonts else ""), (colour.group(0) if colour else ""), f'<w:sz w:val="{half}"/><w:szCs w:val="{half}"/>')


def _drawing(rid: str, svg_rid: str | None, doc_id: int, name: str, descr: str, cx: int, cy: int) -> str:
    descr = quoteattr(_BAD_CHARS.sub("", descr))
    ext = ""
    if svg_rid:
        ext = ('<a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
               '<asvg:svgBlip xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main" '
               f'r:embed="{svg_rid}"/></a:ext></a:extLst>')
    return (
        '<w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
        f'xmlns:r="{_OFFICE_RELS}">'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{doc_id}" name="{name}" descr={descr}/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rid}">{ext}</a:blip><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
        "</wp:inline></w:drawing>")


def _without_figures(xml: str, names: set) -> tuple[str, set]:
    """``(xml, the relationship ids of the pictures taken out)``: the XML without the pictures named in ``names``: each
    one's paragraph (only the picture, when words, a field or another picture are in it too) and the caption paragraph after
    it (only the caption's words, when a picture or a section's end is in that one). A field or a table cell left with no
    paragraph keeps an empty one, and the marks of comments that sat in a paragraph taken out stay, in the paragraph before
    it (else the one after it)."""
    ours = lambda d: any(f'name="{n}"' in d for n in names)   # noqa: E731
    items, at, after, gone = [], 0, -1, set()   # (what comes before a paragraph, the paragraph or None, what it was)
    for m in _PARAGRAPH.finditer(xml):
        para = m.group(0)
        taken = [d for d in _DRAWING.findall(para) if ours(d)]
        keep = para
        if taken:
            for d in taken:
                gone |= set(re.findall(r'\br:embed="([^"]*)"', d))
            left = _DRAWING.sub(lambda d: "" if ours(d.group(0)) else d.group(0), para)
            keep = left if _WORDS.search(left) or re.search(_HELD_APART, left) else None
        elif after >= 0 and _SEQ.search(para) and not _MARKS.sub("", xml[after:m.start()]).strip():
            if not re.search(_HELD_APART, para):
                keep = None
            elif "<w:sdt" not in para:   # a picture or a section's end put in the caption's paragraph: the words go, it stays
                keep = _CAPTION_WORDS.sub("", para)
        after = m.end() if taken else -1
        items.append((xml[at:m.start()], keep, para))
        at = m.end()
    pieces, host, lost, spot = [], None, "", 0   # host: the last paragraph kept beside; lost: marks with none before them
    for gap, keep, para in items:
        if _BOUNDARY.search(gap):
            if lost:
                pieces[spot], lost = f"<w:p>{lost}</w:p>", ""
            host = None
        pieces.append(gap)
        if keep is None:
            marks = "".join(lib.word_controls._without_marks(para)[1:])   # noqa: F821
            if marks and host is not None:
                pieces[host] = _with_at_end(pieces[host], marks)
            elif marks:
                if not lost:
                    spot = len(pieces)
                    pieces.append("")
                lost += marks
            pieces.append("\x00")
            continue
        if lost:
            keep, lost = _with_at_start(keep, lost), ""
        host = len(pieces)
        pieces.append(keep)
    if lost:
        pieces[spot] = f"<w:p>{lost}</w:p>"
    pieces.append(xml[at:])
    new = re.sub(r"(<w:sdtContent>|</w:tcPr>|<w:tc>)\x00+(</w:sdtContent>|</w:tc>)", r"\1<w:p></w:p>\2", "".join(pieces))
    return new.replace("\x00", ""), gone


def _opened(paragraph: str) -> str:
    """``<w:p/>`` as a paragraph that has an inside."""
    return paragraph[:-2].rstrip() + "></w:p>" if re.fullmatch(r"<w:p(?:\s[^<>]*)?/>", paragraph) else paragraph


def _with_at_end(paragraph: str, marks: str) -> str:
    paragraph = _opened(paragraph)
    return paragraph[:-len("</w:p>")] + marks + "</w:p>"


def _with_at_start(paragraph: str, marks: str) -> str:
    paragraph = _opened(paragraph)
    at = lib.word_controls._after_ppr(paragraph, paragraph.index(">") + 1)   # noqa: F821
    return paragraph[:at] + marks + paragraph[at:]


def _drop_pictures(parts: dict, gone: set) -> None:
    """The pictures just taken out, and their files, when nothing else shows them."""
    used = _used(parts)
    _let_go(parts, lambda rid, file: rid in gone - used)


def _take(parts: dict, tags: set) -> bool:
    """Take out the figures drawn for the fields ``tags``, wherever they sit now (an office program that saves the file
    leaves them just after their field); True when there were any."""
    names = {e["name"] for e in _source_part(parts)[1] if e["tag"] in tags}
    if not names:
        return False
    xml, gone = _without_figures(_text(parts, _DOC), names)
    changed = xml != _text(parts, _DOC)
    if changed:
        parts[_DOC] = xml.encode("utf-8")
        _drop_pictures(parts, gone)
        _renumber(parts)
    return changed


def strip(data: bytes, tags) -> bytes:
    """``data`` without the figures drawn for the fields ``tags`` and their sources (a field that is written again holds
    its new words alone); ``data`` itself when there is nothing to take out."""
    try:
        parts = _parts(data)
    except PlaceError:
        return data
    if not _take(parts, set(tags)):
        return data
    _tidy(parts)
    return _write(data, parts)


def _field(xml: str, tag: str):
    """``(field, place, width, height)`` for a figure of the field ``tag``: the first field with that tag that can take one
    (:func:`room`)."""
    found = [c for c in lib.word_controls.scan(xml) if c.tag == tag]   # noqa: F821
    if not found:
        raise PlaceError(f"the document has no field tagged {tag!r}")
    refused = []
    for c in found:
        try:
            return (c, *room(xml, c))
        except PlaceError as e:
            refused.append(str(e))
    raise PlaceError(f"the field tagged {tag!r} is {refused[0]}: a figure goes under a rich-text field of the body that is on "
                     f"lines of its own, where there is room for it")


def place(data: bytes, figures: list[dict]) -> bytes:
    """``data`` (a ``.docx``) with each drawn figure (``{tag, kind, source, caption, svg, png}``) just after the field with
    its tag, in place of the figures drawn for that field before, and its source kept in the file. The field is not touched.
    A tag with no field that can take a figure is a :class:`PlaceError` that names it, and nothing is placed."""
    parts = _parts(data)
    _take(parts, {f["tag"] for f in figures})
    xml = _text(parts, _DOC)
    for f in figures:
        try:
            _field(xml, f["tag"])
        except PlaceError as e:
            raise PlaceError(f"Figure {f['tag']}: {e}.") from e
    name, kept = _source_part(parts)
    rel_ids, media = _rel_ids(parts), {n for n in parts if n.startswith("word/media/")}
    number = max((int(i) for n, b in parts.items() if n.startswith("word/") and n.endswith(".xml")
                  for i in re.findall(r'<wp:docPr\b[^>]*\bid="(\d+)"', b.decode("utf-8", "replace"))), default=0)
    types, entries, styles = _text(parts, _TYPES), [], _text(parts, "word/styles.xml")
    for f in figures:
        c, at, width, height = _field(xml, f["tag"])
        w, h = _svg_size(f["svg"])
        if f["png"]:
            _png_size(f["png"])
        cx, cy = width, max(1, round(width * h / w))
        if cy > height:
            cx, cy = max(1, round(height * w / h)), height
        rids = {}
        for ext, body in (("png", f["png"]), ("svg", f["svg"])):
            if body is None:
                continue
            path = _free(media, lambda n: f"{MEDIA}{n}.{ext}")
            rids[ext] = _free(rel_ids, lambda n: f"rIdNova{n}")
            parts[path] = body
            _relationship(parts, rids[ext], "image", path[len("word/"):])
            if not re.search(rf'<Default\b[^>]*\bExtension="{ext}"', types, re.I):
                mime = "image/svg+xml" if ext == "svg" else "image/png"
                types = types.replace("</Types>", f'<Default Extension="{ext}" ContentType="{mime}"/></Types>')
        number += 1
        picture_name = NAME + uuid.uuid4().hex[:12]
        # the PNG is the picture Word falls back to; the SVG rides in the extension
        picture = _drawing(rids.get("png", rids["svg"]), rids["svg"] if "png" in rids else None, number, picture_name,
                           f["caption"] or f["tag"], cx, cy)
        inside = xml[c.inner[0]:c.inner[1]]
        around = xml[c.start:c.end] if c.block else xml[slice(*_paragraph_around(xml, c))]
        run = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>(?:(?!</w:rPr>).)*</w:rPr>)\s*(?:(?!</w:r>).)*<w:t[\s>]", inside, re.S)
        fonts, colour, size = _caption_look(styles, around, run.group(1) if run else "",
                                            re.search(r"<w:showingPlcHdr\b", c.props) is not None)
        caption = " ".join(_BAD_CHARS.sub("", f["caption"]).split())

        def run(what, bold="<w:b/><w:bCs/>"):
            return f"<w:r><w:rPr>{fonts}{bold}{colour}{size}</w:rPr>{what}</w:r>"

        def words(text, **how):
            return run(f'<w:t xml:space="preserve">{escape(text)}</w:t>', **how)
        # the number is a field written in its long form, each run in the caption's look: the short form (w:fldSimple) loses
        # the look of its number when Collabora saves the file
        number_field = "".join((run('<w:fldChar w:fldCharType="begin"/>'),
                                run('<w:instrText xml:space="preserve"> SEQ Figure \\* ARABIC </w:instrText>'),
                                run('<w:fldChar w:fldCharType="separate"/>'), words("1"), run('<w:fldChar w:fldCharType="end"/>')))
        centred = '<w:ind w:left="0" w:right="0" w:firstLine="0"/><w:jc w:val="center"/>'
        # no paragraph style: a list's style would number them, a heading's would list them among the headings
        added = (f'<w:p><w:pPr><w:keepNext/><w:spacing w:before="120" w:after="40" w:line="240" w:lineRule="auto"/>{centred}</w:pPr>'
                 f"<w:r>{picture}</w:r></w:p>"
                 f'<w:p><w:pPr><w:keepLines/><w:spacing w:before="0" w:after="160"/>{centred}</w:pPr>{words("Figure ")}'
                 f'{number_field}{words(".")}{words(" " + caption, bold="") if caption else ""}</w:p>')
        xml = xml[:at] + added + xml[at:]
        entries.append({"id": str(number), "name": picture_name, "tag": f["tag"], "kind": f["kind"], "source": f["source"],
                        "caption": f["caption"]})
    parts[_DOC] = xml.encode("utf-8")
    _renumber(parts)
    parts[_TYPES] = types.encode("utf-8")
    _keep(parts, kept + entries)
    _tidy(parts)
    return _write(data, parts)
