"""PowerPoint templates: read the fill-in shapes of a presentation, check them, and fill them, with the standard library only.

A presentation is a **template** for Nova when it has text shapes whose name starts with ``fill_`` (the name is set in
PowerPoint's Selection Pane or Impress's Name dialog; it is ``p:cNvPr/@name`` in the slide). Each such shape is one field:
its key is the name without ``fill_``. Nova writes the value into the shape's text itself (Collabora has no way to fill a
presentation), in the formatting of the shape's own first run, and leaves every other part of the file as it was, byte for
byte, and every other shape of the slide as it was.

A field's **guidance** is the shape's alt text (``descr``) when it has one (CODE drops the alt text of a title or body
placeholder when it saves a .pptx, so there it is only in a file never saved there), else the words of its placeholder text.
A shape whose text is wrapped in square brackets (``[Project title]``) is showing its placeholder: it is still to fill, as a
Word field showing its placeholder is. A shape with no text is empty, one holding :data:`MARK` is marked, and any other text
is an answer. Tables, charts and pictures are not filled; a ``fill_`` shape that is not a text shape is refused by the check.

Parts are read as ``nova/filetext.py`` reads them (``office_flip``): a size bound, no DTD, no entity. A slide is edited as text
so its namespaces and every attribute stay as PowerPoint wrote them."""

import re
import zipfile
from html import unescape
from xml.sax.saxutils import escape

PREFIX = "fill_"
MARK = "{REQUIRES INPUT}"   # what a field nobody could answer holds, in a red font, until a person writes it
RED = "FF0000"
MAX_VALUE = 100000           # characters of one shape's text
PRESENTATION_NS = "purl.oclc.org/ooxml/presentationml"
_BAD_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_SHAPE = re.compile(r"<p:(sp|pic|graphicFrame|cxnSp)(?:\s[^>]*)?>.*?</p:\1>", re.S)
_NAME = re.compile(r"<p:cNvPr\b([^>]*?)/?>", re.S)
_PARA = re.compile(r"<a:p(?:\s[^>]*)?/>|<a:p(?:\s[^>]*)?>.*?</a:p>", re.S)
_RUN_PR = re.compile(r"<a:rPr(?=[\s>/])(?:[^>]*?/>|[^>]*?>.*?</a:rPr>)", re.S)
_END_PR = re.compile(r"<a:endParaRPr(?=[\s>/])(?:[^>]*?/>|[^>]*?>.*?</a:endParaRPr>)", re.S)
_P_PR = re.compile(r"<a:pPr(?=[\s>/])(?:[^>]*?/>|[^>]*?>.*?</a:pPr>)", re.S)
_TEXT = re.compile(r"<a:t(?=[\s>/])[^>]*?(?:/>|>(.*?)</a:t>)", re.S)
_RED_FILL = f'<a:solidFill><a:srgbClr val="{RED}"/></a:solidFill>'


def _f():
    return lib.office_flip   # noqa: F821 - the module's lib/office_flip.py, run first


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'(?<![\w:]){name}\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', attrs)
    return unescape(m.group(1) if m.group(1) is not None else m.group(2)) if m else None


class Shape:
    """One ``fill_`` shape of one slide: where it is and what it holds."""

    def __init__(self, name: str, slide: int, part: str, kind: str, span: tuple[int, int], xml: str):
        self.name, self.slide, self.part, self.kind, self.span, self.xml = name, slide, part, kind, span, xml
        self.key = name[len(PREFIX):]
        self.alt = ""
        m = _NAME.search(xml)
        if m:
            self.alt = " ".join((_attr(m.group(1), "descr") or "").split())
        self.has_text = kind == "sp" and "<p:txBody" in xml

    @property
    def text(self) -> str:
        """The shape's words, a paragraph on each line."""
        if not self.has_text:
            return ""
        lines = []
        for p in _PARA.findall(self.xml):
            lines.append("".join(unescape(t) for t in _TEXT.findall(p) if t is not None))
        return "\n".join(lines).strip()

    @property
    def state(self) -> str:
        words = self.text
        if MARK in words:
            return "marked"
        if not words:
            return "empty"
        if words.startswith("[") and words.endswith("]") and "\n" not in words:
            return "guidance"
        return "filled"

    @property
    def guidance(self) -> str:
        if self.alt:
            return self.alt
        return self.text[1:-1].strip() if self.state == "guidance" else ""


def _slide_parts(zf) -> list[str]:
    """The slides in the order the presentation shows them."""
    f = _f()
    main = f.main_part(zf, "ppt/presentation.xml")
    root = f.xml_root(zf, main)
    if root is None:
        raise f.OfficeError(f"The file has no {main}: it is not a PowerPoint presentation.")
    rels = f.rels(zf, main)
    out = []
    for el in root.iter():
        if el.tag.endswith("}sldId"):
            rid = next((v for k, v in el.attrib.items() if k.endswith("}id")), "")
            if rid in rels and rels[rid][1] in zf.namelist():
                out.append(rels[rid][1])
    return out


def shapes(data: bytes) -> list[Shape]:
    """Every ``fill_`` shape of every slide, in order. A package that cannot be read is an ``OfficeError`` in words."""
    f = _f()
    data, _ = f.template_to_document(data, "potx")
    zf = f.open_zip(data)
    out = []
    for n, part in enumerate(_slide_parts(zf), 1):
        f.xml_root(zf, part)   # a slide that is not well-formed is refused in words, never half read
        xml = f.xml_text(zf, part) or ""
        for m in _SHAPE.finditer(xml):
            nm = _NAME.search(m.group(0))
            name = (_attr(nm.group(1), "name") or "") if nm else ""
            if name.casefold().startswith(PREFIX) and len(name) > len(PREFIX):
                out.append(Shape(PREFIX + name[len(PREFIX):], n, part, m.group(1), m.span(), m.group(0)))
    return out


def fields(data: bytes) -> list[dict]:
    """Each ``fill_`` shape, in order: ``{name, key, slide, guidance, state}`` (``key`` is the name without ``fill_``, ``slide`` counts
    from 1, ``state`` is ``filled``, ``empty``, ``guidance`` or ``marked``). A template type is read as the presentation it makes."""
    return [{"name": s.name, "key": s.key, "slide": s.slide, "guidance": s.guidance, "state": s.state} for s in shapes(data)]


def field_states(data: bytes) -> list[tuple[dict, str]]:
    """Each field once (the first shape of a name; a shape that is not a text shape is not a field), with its state."""
    seen, out = set(), []
    for s in shapes(data):
        if s.has_text and s.key.casefold() not in seen:
            seen.add(s.key.casefold())
            out.append(({"name": s.name, "key": s.key, "slide": s.slide, "guidance": s.guidance, "state": s.state}, s.state))
    return out


def field_words(data: bytes, lines: bool = False) -> dict[str, str]:
    """What each field holds now, by key, on one line (``lines``: a line for each paragraph, as the shape holds them): only a field that holds an answer (not empty, not its placeholder, not
    marked)."""
    out = {}
    for s in shapes(data):
        if s.state == "filled":
            out.setdefault(s.key, "\n".join(" ".join(line.split()) for line in s.text.split("\n")) if lines else " ".join(s.text.split()))
    return out


def text_of(data: bytes) -> str:
    """The presentation's own words (for whoever fills it), or "" when they cannot be read."""
    try:
        from nova import filetext
        return (filetext.text_of(data, "x.pptx") or "").strip()
    except Exception:  # noqa: BLE001 - the words are a help to the doer, not the fields
        return ""


# ---------------------------------------------------------------------------------------------------------- checking
def name_problems(data: bytes, ext: str = "pptx") -> list[str]:
    """What is wrong with the ``fill_`` shapes: a name used twice, a shape with no text body (a picture, a table, a chart); for
    a ``potx``, none at all."""
    out = []
    found = shapes(data)
    seen: dict[str, list[Shape]] = {}
    for s in found:
        seen.setdefault(s.key.casefold(), []).append(s)
    for got in seen.values():
        if len(got) > 1:
            where = ", ".join(f"slide {s.slide}" for s in got)
            out.append(f'The name "{got[0].name}" is used by {len(got)} shapes ({where}): give each shape its own name '
                       f"in the Selection Pane.")
    for s in found:
        if not s.has_text:
            what = {"pic": "a picture", "graphicFrame": "a table, chart or other object", "cxnSp": "a line"}.get(s.kind, "not a text shape")
            out.append(f'"{s.name}" on slide {s.slide} is {what}, with no text in it ({s.part}): only a text shape is filled: '
                       f"rename it, or put it in a text box.")
    if ext == "potx" and not found:
        out.append("The template has no fill-in shapes (text shapes whose name starts with fill_, set in the Selection Pane): "
                   "upload it as a plain .pptx.")
    return out


def problems(data: bytes, ext: str = "pptx") -> list[str]:
    """Every problem of a presentation as a template, in words naming the part: macros, Strict Open XML, an encrypted or
    unreadable file, and the problems of its names (:func:`name_problems`). [] when it is as it should be."""
    f = _f()
    try:
        zf = f.open_zip(data)
        main = f.main_part(zf, "ppt/presentation.xml")
        out = lib.template_check.package_problems(zf, ext, main, PRESENTATION_NS)   # noqa: F821 - lib/template_check.py
        if any("Strict Open XML" in p for p in out):
            return out
        return out + name_problems(data, ext)
    except f.OfficeError as e:
        return [str(e)]


# ---------------------------------------------------------------------------------------------------------- filling
def _para(ppr: str, rpr: str, line: str) -> str:
    if not line:
        return f"<a:p>{ppr}</a:p>"
    return f"<a:p>{ppr}<a:r>{rpr}<a:t>{escape(line)}</a:t></a:r></a:p>"


_FILL = re.compile(r"<a:(solidFill|noFill|gradFill|blipFill|pattFill|grpFill)(?:\s[^>]*)?(?:/>|>.*?</a:\1>)", re.S)
_LINE = re.compile(r"<a:ln(?:\s[^>]*)?(?:/>|>.*?</a:ln>)", re.S)


def _red(rpr: str) -> str:
    """The run properties with a red fill (the mark's) in place of the text's own fill (its outline is kept). The text's own
    colour is not kept while it is marked: a shape written over goes back to the look its run has otherwise."""
    if not rpr:
        return f'<a:rPr lang="en-US">{_RED_FILL}</a:rPr>'
    rpr = _plain(rpr)
    if rpr.endswith("/>"):
        return rpr[:-2] + f">{_RED_FILL}</a:rPr>"
    open_end = rpr.index(">") + 1
    inner = rpr[open_end:-len("</a:rPr>")]
    ln = _LINE.match(inner)
    rest = _FILL.sub("", inner[ln.end():] if ln else inner)
    return rpr[:open_end] + (ln.group(0) if ln else "") + _RED_FILL + rest + "</a:rPr>"


def _plain(rpr: str) -> str:
    """The run properties without the red fill of a mark (a field a person writes into goes back to its own look)."""
    rpr = rpr.replace(_RED_FILL, "")
    return re.sub(r"<a:rPr([^>]*?)>\s*</a:rPr>", r"<a:rPr\1/>", rpr)


def _own_look(xml: str) -> tuple[str, str]:
    """``(paragraph properties, run properties)`` of the shape's first paragraph and first run: what a value is written in. With
    no run properties, the paragraph's end properties stand in; with none, no properties."""
    body = xml[xml.index("<p:txBody"):]
    paras = _PARA.findall(body)
    ppr = (m.group(0) if paras and (m := _P_PR.search(paras[0])) else "")
    rpr = ""
    for p in paras:
        run = re.search(r"<a:r(?:\s[^>]*)?>.*?</a:r>", p, re.S)
        if run and (m := _RUN_PR.search(run.group(0))):
            rpr = m.group(0)
            break
    if not rpr:
        for p in paras:
            if (m := _END_PR.search(p)):
                rpr = ("<a:rPr" + m.group(0)[len("<a:endParaRPr"):]).replace("</a:endParaRPr>", "</a:rPr>")
                break
    return ppr, _plain(rpr)


def _written(xml: str, text: str, red: bool) -> str:
    """The shape's XML with its paragraphs replaced by ``text`` (a paragraph on each line), in its own first run's formatting."""
    ppr, rpr = _own_look(xml)
    if red:
        rpr = _red(rpr)
    lines = _BAD_CHARS.sub("", text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    paras = "".join(_para(ppr, rpr, line) for line in lines) or "<a:p/>"
    got = list(_PARA.finditer(xml))
    if not got:   # a text body with no paragraph yet
        at = xml.index("</p:txBody>")
        return xml[:at] + paras + xml[at:]
    return xml[:got[0].start()] + paras + xml[got[-1].end():]


def fill(data: bytes, values: dict, mark=()) -> bytes:
    """The presentation with ``values`` (``{key: text}``, the key the shape's name without ``fill_``, or the full name) written
    into its ``fill_`` shapes: the shape's paragraphs become the text, one paragraph for each line, in the formatting of the
    shape's own first run. A blank value leaves its shape as it is. Nothing else changes: every other shape and every other
    part is copied as it was. A template (``.potx``) comes out as the presentation it makes. A ValueError in words, before
    anything is written, for a name that is not a field of the presentation.

    ``mark``: the keys (or names) of fields given no value that are to hold :data:`MARK` in red; a shape that held the mark and is
    given a value goes back to the look the mark was made from."""
    f = _f()
    data, _ = f.template_to_document(data, "potx")
    found = shapes(data)
    have = {s.key.casefold() for s in found}

    def key(k) -> str:
        k = str(k)
        return (k[len(PREFIX):] if k.casefold().startswith(PREFIX) else k).casefold()
    folded = {key(k): v for k, v in (values or {}).items()}
    unknown = [str(k) for k in (values or {}) if key(k) not in have]
    if unknown:
        raise ValueError(f"These are not fill-in shapes of the presentation: {', '.join(unknown)} "
                         f"(its fields are {', '.join(sorted({s.key for s in found})) or 'none'}).")
    marks = {key(k) for k in mark or ()}
    todo: dict[str, dict[tuple[int, int], str]] = {}   # part: {span: new xml}
    for s in found:
        k = s.key.casefold()
        v = folded.get(k)
        text = "" if v is None else str(v)
        if len(text) > MAX_VALUE:
            raise ValueError(f"{s.name} takes up to {MAX_VALUE} characters; {len(text)} were given. Nothing was written.")
        if text.strip():
            if not s.has_text:
                raise ValueError(f"{s.name} on slide {s.slide} is not a text shape, so it cannot be filled.")
            new = _written(s.xml, text.strip("\n"), False)
        elif k in marks and s.state in ("empty", "guidance") and s.has_text:
            new = _written(s.xml, MARK, True)
        else:
            continue
        todo.setdefault(s.part, {})[s.span] = new
    if not todo:
        return data
    zf = f.open_zip(data)
    replace = {}
    for part, edits in todo.items():
        xml = f.xml_text(zf, part) or ""
        for (a, b), new in sorted(edits.items(), reverse=True):
            xml = xml[:a] + new + xml[b:]
        replace[part] = xml.encode("utf-8")
    return f.rewrite(data, replace)
