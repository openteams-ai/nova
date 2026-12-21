"""The fill-in fields (content controls) of a Word document part, found and rewritten as text, with the standard library.

A part is edited as text, never parsed and written back, so its namespaces, ``mc:Ignorable`` and every attribute stay as
Word wrote them. The text is checked first (``office_flip.xml_root``): it is well-formed, declares no DTD or entity, and
is within the size bound, so the scan here sees real markup. What this file does that Collabora does not: it tells a
**block-level** rich-text field (its content is paragraphs of its own) from an inline one, and it fills one with one
paragraph for each line given, or with paragraphs and tables of its own (``put_block``)."""

import io
import re
import struct
import zipfile
from html import unescape
from xml.sax.saxutils import escape

_SDT = re.compile(r"<(/?)w:sdt(?=[\s>/])[^>]*?(/?)>")
_CONTENT = re.compile(r"<w:sdtContent\b[^>]*?(/?)>")
_TAG = re.compile(r'<w:tag\s+w:val="([^"]*)"')
_ALIAS = re.compile(r'<w:alias\s+w:val="([^"]*)"')
_TEXTS = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")
_KINDS = (("plain-text", r"<w:text\b"), ("date", r"<w:date\b"), ("drop-down-list", r"<w:dropDownList\b"),
          ("combo-box", r"<w:comboBox\b"), ("picture", r"<w:picture\b"), ("checkbox", r"<w14:checkbox\b"),
          ("other", r"<w:(?:docPartObj|citation|bibliography|equation|group)\b"))
FILL_IN = {"plain-text", "rich-text", "date", "drop-down-list", "combo-box"}  # the kinds whose words are written
_PLACEHOLDER_STYLE = re.compile(r'<w:rStyle\s+w:val="(?:ContentControlPlaceholder|PlaceholderText)"\s*/>')
_EMPTY_RPR = re.compile(r"<w:rPr>\s*</w:rPr>")
_BAD_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


class Control:
    """One control. (A plain class: a module's lib/ code is not an importable module, which dataclasses need.)
    ``index`` is its place among the part's controls in the order their opening tags come; ``start``, ``open_end`` and
    ``end`` where its tags are; ``props`` its own properties; ``kind`` as Collabora names them ("other" is a built-in block,
    a table of contents or a citation); ``inner`` the inside of its sdtContent; ``kids`` the controls inside it; ``block`` a
    rich-text field whose content is paragraphs of its own; ``shown`` the words it holds now (a placeholder, in a template)."""

    def __init__(self, index: int, start: int, open_end: int, end: int):
        self.index, self.start, self.open_end, self.end = index, start, open_end, end
        self.props, self.tag, self.alias, self.kind, self.shown = "", "", "", "rich-text", ""
        self.inner: tuple[int, int] = (0, 0)
        self.kids: list = []
        self.block = False


def scan(xml: str) -> list[Control]:
    """Every control of ``xml``, in document order. A tag opening is matched with its closing by nesting."""
    found, stack = [], []
    for m in _SDT.finditer(xml):
        if m.group(2):  # <w:sdt/>: no content
            continue
        if not m.group(1):
            c = Control(len(found), m.start(), m.end(), m.end())
            if stack:
                stack[-1].kids.append(c)
            found.append(c)
            stack.append(c)
        elif stack:
            stack.pop().end = m.end()
    for c in found:
        if not c.end > c.open_end:
            continue
        body = xml[c.open_end:c.end]
        content = _CONTENT.search(body)
        pr_end = content.start() if content else len(body)
        c.props = body[:pr_end]
        c.kind = next((k for k, rx in _KINDS if re.search(rx, c.props)), "rich-text")
        t, a = _TAG.search(c.props), _ALIAS.search(c.props)
        c.tag, c.alias = unescape(t.group(1)) if t else "", unescape(a.group(1)) if a else ""
        if content:
            a0 = c.open_end + content.end()
            c.inner = (a0, a0) if content.group(1) else (a0, max(a0, xml.rfind("</w:sdtContent>", a0, c.end)))
            inside = xml[c.inner[0]:c.inner[1]]
            c.block = c.kind == "rich-text" and not c.kids and bool(re.match(r"\s*<w:p[\s>]", inside))
            c.shown = " ".join("".join(_TEXTS.findall(inside)).split())
    return found


def lines_of(value: str) -> list[str]:
    """The paragraphs a text makes: one for each line, blank lines being the space between them."""
    return [l for l in re.split(r"\r\n|\r|\n", str(value)) if l.strip()]


def _paragraph(text: str, ppr: str, rpr: str) -> str:
    runs = []
    for i, piece in enumerate(_BAD_CHARS.sub("", text).split("\t")):
        if i:
            runs.append("<w:tab/>")
        if piece:
            runs.append(f'<w:t xml:space="preserve">{escape(piece)}</w:t>')
    return f"<w:p>{ppr}<w:r>{rpr}{''.join(runs)}</w:r></w:p>"


def fill_paragraphs(xml: str, values: dict[int, str], controls: list[Control] | None = None) -> str:
    """``xml`` with each block-level rich-text control in ``values`` (``{index: text}``) holding one paragraph for each
    line of its text, in the paragraph properties and the run properties of the paragraph it held (a placeholder's
    look is left off). A control that is not block-level, or has another control inside it, is left alone."""
    controls = scan(xml) if controls is None else controls
    changes = []
    for c in controls:
        text = values.get(c.index)
        lines = lines_of(text) if text is not None else []
        if not lines or not c.block:
            continue
        inside = xml[c.inner[0]:c.inner[1]]
        first = re.match(r"\s*<w:p(?:\s[^>]*)?>(.*?)</w:p>", inside, re.S)
        body = first.group(1) if first else ""
        pm = re.match(r"\s*<w:pPr>.*?</w:pPr>", body, re.S)
        ppr = pm.group(0).strip() if pm else ""
        run = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>.*?</w:rPr>)", body[pm.end() if pm else 0:], re.S)
        rpr = _EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", run.group(1))) if run else ""
        paragraphs = "".join(_paragraph(l, ppr, rpr) for l in lines)
        props = xml[c.open_end:c.open_end + len(c.props)]
        props = _EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", props.replace("<w:showingPlcHdr/>", "")))
        changes.append((c.open_end, c.inner[1], props + xml[c.open_end + len(c.props):c.inner[0]] + paragraphs))
    out, at = [], 0
    for start, end, new in sorted(changes):
        out += [xml[at:start], new]
        at = end
    out.append(xml[at:])
    return "".join(out)


def fill_one(xml: str, c: Control, text: str) -> str | None:
    """``xml`` with the control ``c`` (found by :func:`scan` of this same text) holding one paragraph for each line of
    ``text``, or None when that cannot be done to it. A block-level control is rewritten in place. A control that Collabora
    has written as a plain-text field, alone in a paragraph (which is how it hands back a rich-text field on a line of its
    own), is made a block-level rich-text field again, holding the paragraphs, in the paragraph's properties; one that
    shares its paragraph with other words is left as it is (its lines are line breaks)."""
    if c.block:
        return fill_paragraphs(xml, {c.index: text}, [c])
    if c.kids or not lines_of(text):
        return None
    opens = [m for m in re.finditer(r"<w:p[\s>]", xml[:c.start])]
    if not opens:
        return None
    ps = opens[-1].start()
    pe = xml.find("</w:p>", c.end)
    if pe < 0 or "</w:p>" in xml[ps:c.start] or re.search(r"<w:p[\s>]", xml[c.end:pe]):
        return None
    para = xml[ps:pe + 6]
    ppr = re.search(r"<w:pPr>.*?</w:pPr>", para, re.S)
    ppr_text = ppr.group(0) if ppr else ""
    rest = para[:c.start - ps] + para[c.end - ps:]
    rest = re.sub(r"^<w:p(?:\s[^>]*)?>|</w:p>$", "", rest.strip())
    if rest.replace(ppr_text, "", 1).strip():
        return None
    inner = xml[c.inner[0]:c.inner[1]]
    rprs = [_EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", r)) for r in re.findall(r"<w:rPr>.*?</w:rPr>", inner, re.S)]
    rpr = next((r for r in rprs if r.strip()), "")
    props = _EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", re.sub(r"<w:text(?:\s[^>]*)?/>", "", c.props.replace("<w:showingPlcHdr/>", ""))))
    body = "".join(_paragraph(l, ppr_text, rpr) for l in lines_of(text))
    new = f"{xml[c.start:c.open_end]}{props}<w:sdtContent>{body}</w:sdtContent></w:sdt>"
    return xml[:ps] + new + xml[pe + 6:]


def put_block(xml: str, c: Control, content: str) -> str | None:
    """``xml`` with the control ``c`` (found by :func:`scan` of this same text) holding ``content`` (block-level XML: paragraphs,
    tables) in place of what it held, its placeholder's look left off; None when it cannot be done to it. A block-level rich-text
    field is rewritten in place. A control that Collabora has written as a plain-text field alone in its paragraph (which is how
    it hands back a rich-text field on a line of its own) is made a block-level rich-text field again, in that paragraph's place.
    One that shares its paragraph with other words, holds other fields or holds table cells is left as it is."""
    if c.kids or not content.strip() or c.inner[1] < c.inner[0] or xml[:c.inner[0]].endswith("/>"):
        return None
    if c.block:
        props = _EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", xml[c.open_end:c.open_end + len(c.props)].replace("<w:showingPlcHdr/>", "")))
        return xml[:c.open_end] + props + xml[c.open_end + len(c.props):c.inner[0]] + content + xml[c.inner[1]:]
    opens = [m for m in re.finditer(r"<w:p[\s>]", xml[:c.start])]
    if not opens:
        return None
    ps = opens[-1].start()
    pe = xml.find("</w:p>", c.end)
    if pe < 0 or "</w:p>" in xml[ps:c.start] or re.search(r"<w:p[\s>]", xml[c.end:pe]):
        return None
    para = xml[ps:pe + 6]
    ppr = re.search(r"<w:pPr>.*?</w:pPr>", para, re.S)
    rest = para[:c.start - ps] + para[c.end - ps:]
    rest = re.sub(r"^<w:p(?:\s[^>]*)?>|</w:p>$", "", rest.strip())
    if rest.replace(ppr.group(0) if ppr else "", "", 1).strip():
        return None
    props = _EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", re.sub(r"<w:text(?:\s[^>]*)?/>", "", c.props.replace("<w:showingPlcHdr/>", ""))))
    new = f"{xml[c.start:c.open_end]}{props}<w:sdtContent>{content}</w:sdtContent></w:sdt>"
    return xml[:ps] + new + xml[pe + 6:]


# ------------------------------------------------------------------------------------- what a field holds, and the mark
MARK = "{REQUIRES INPUT}"   # what a field nobody could answer holds, in red, until a person writes it
RED = "FF0000"
_RED_COLOR = re.compile(r'<w:color\s+w:val="FF0000"\s*/>', re.I)
_COLOR = re.compile(r"<w:color\b[^>]*/>")
# the run properties that come after w:color, in the order Word keeps them: the colour is put before the first of them
_AFTER_COLOR = re.compile(r"<w:(?:spacing|w|kern|position|sz|szCs|highlight|u|effect|bdr|shd|fitText|vertAlign|rtl|cs|em|lang|"
                          r"eastAsianLayout|specVanish|oMath)(?=[\s/>])")


def is_field(c: Control) -> bool:
    """A fill-in field a person answers: a tagged control of a kind whose words are written, with no field inside it (one that
    holds others is answered through them)."""
    return bool(c.tag) and c.kind in FILL_IN and not c.kids


def unfilled(c: Control) -> bool:
    """The field still asks for words: it shows its placeholder (the template's guidance), holds none, or holds :data:`MARK`."""
    words = unescape(c.shown).strip()
    return re.search(r"<w:showingPlcHdr\b", c.props) is not None or not words or MARK in words


def state(c: Control) -> str:
    """``guidance`` (it shows its placeholder), ``marked`` (it holds :data:`MARK`), ``empty`` or ``filled``."""
    words = unescape(c.shown).strip()
    if re.search(r"<w:showingPlcHdr\b", c.props):
        return "guidance"
    if MARK in words:
        return "marked"
    return "filled" if words else "empty"


def _coloured(rpr: str, red: bool) -> str:
    """Run properties without the mark's red, or with it (``red``): the colour Word keeps, in its place among them."""
    inner = re.sub(r"^\s*<w:rPr>|</w:rPr>\s*$", "", rpr or "")
    inner = _RED_COLOR.sub("", inner)
    if red:
        inner = _COLOR.sub("", inner)
        m = _AFTER_COLOR.search(inner)
        at = m.start() if m else len(inner)
        inner = inner[:at] + f'<w:color w:val="{RED}"/>' + inner[at:]
    return f"<w:rPr>{inner}</w:rPr>" if inner.strip() else ""


def _runs(text: str, rpr: str) -> str:
    """One run for each line of ``text`` (a line break between them), tabs kept, in ``rpr``."""
    out = []
    for n, line in enumerate(re.split(r"\r\n|\r|\n", _BAD_CHARS.sub("", str(text)))):
        parts = ["<w:br/>"] if n else []
        for i, piece in enumerate(line.split("\t")):
            if i:
                parts.append("<w:tab/>")
            if piece:
                parts.append(f'<w:t xml:space="preserve">{escape(piece)}</w:t>')
        out.append(f"<w:r>{rpr}{''.join(parts)}</w:r>")
    return "".join(out)


def set_text(xml: str, c: Control, text: str, red: bool = False) -> str | None:
    """``xml`` with the field ``c`` (found by :func:`scan` of this same text) holding ``text`` in the look of the words it held
    (its placeholder's look left off), in red when ``red``; None when it cannot be written so (a field that holds table cells or
    rows, or other fields). A field that holds paragraphs holds one for each line; an inline one holds the words in one run for
    each line. A date field given an ISO date (2026-12-31) has that date set too."""
    value = str(text if text is not None else "").strip()
    if not value or c.kids or c.inner[1] < c.inner[0]:
        return None
    if xml[:c.inner[0]].endswith("/>"):   # <w:sdtContent/>: nowhere to write
        return None
    inside = xml[c.inner[0]:c.inner[1]]
    if re.match(r"\s*<w:(?:tc|tr)[\s>]", inside):
        return None
    props = xml[c.open_end:c.open_end + len(c.props)]
    props = _EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", props.replace("<w:showingPlcHdr/>", "")))
    if c.kind == "date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        stamp = f'{value}T00:00:00Z'
        props = (re.sub(r'w:fullDate="[^"]*"', f'w:fullDate="{stamp}"', props) if "w:fullDate=" in props
                 else re.sub(r"<w:date(?=[\s/>])", f'<w:date w:fullDate="{stamp}"', props, count=1))
    if re.match(r"\s*<w:p[\s>]", inside):
        first = re.match(r"\s*<w:p(?:\s[^>]*)?>(.*?)</w:p>", inside, re.S)
        body = first.group(1) if first else ""
        pm = re.match(r"\s*<w:pPr>.*?</w:pPr>", body, re.S)
        ppr = pm.group(0).strip() if pm else ""
        run = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>.*?</w:rPr>)", body[pm.end() if pm else 0:], re.S)
        rpr = _coloured(_EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", run.group(1))) if run else "", red)
        if c.kind == "rich-text":
            content = "".join(f"<w:p>{ppr}{_runs(line, rpr)}</w:p>" for line in (lines_of(value) or [value]))
        else:   # a plain-text field keeps its one paragraph: its lines are line breaks
            content = f"<w:p>{ppr}{_runs(value, rpr)}</w:p>"
    else:
        run = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>.*?</w:rPr>)", inside, re.S)
        rpr = _coloured(_EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", run.group(1))) if run else "", red)
        content = _runs(value, rpr)
        before = xml[:c.start]
        opened = max(before.rfind("<w:p>"), before.rfind("<w:p "))
        if "<w:r" not in inside and opened <= before.rfind("</w:p>"):   # an empty field between paragraphs: a paragraph of its own
            content = f"<w:p>{content}</w:p>"
    return xml[:c.open_end] + props + xml[c.open_end + len(c.props):c.inner[0]] + content + xml[c.inner[1]:]


_SDT_CONTENT = re.compile(r"<w:sdtContent\b[^>]*?(?:/>|>.*?</w:sdtContent>)", re.S)
CONTEXT_CHARS = 300


def _plain(xml: str) -> str:
    return " ".join(unescape("".join(_TEXTS.findall(xml))).split())


def context_before(xml: str, c: Control, limit: int = CONTEXT_CHARS) -> str:
    """The words a person reads just before the field ``c`` (found by :func:`scan` of this same text): the words before it in
    its own paragraph (a label such as ``Client:``) or, when it is the first thing in its paragraph, the nearest paragraph
    above it that has words (a heading, a question, a table cell's label). What other fields hold is left out. Cut to its last
    ``limit`` characters, a cut one starting with an ellipsis. Empty when nothing comes before it."""
    before = _SDT_CONTENT.sub("", xml[:c.start])
    for para in reversed(before.split("</w:p>")):
        words = _plain(para)
        if words:
            return words if len(words) <= limit else "…" + words[-limit:].lstrip()
    return ""


def _chosen(mark, tag: str) -> bool:
    """Whether ``mark`` (True, or a set of tags) says the field ``tag`` is marked when it is left unfilled."""
    if isinstance(mark, (set, frozenset, list, tuple)):
        return tag.casefold() in {str(t).casefold() for t in mark}
    return bool(mark)


def write_fields(xml: str, values: dict, mark=False) -> tuple[str, list[str], list[str]]:
    """``(xml, filled, marked)``: each field of ``xml`` that is still unfilled (:func:`unfilled`) given a value in ``values``
    (keyed by its tag; a blank value is no value) holds it; with ``mark``, each one still unfilled that was given none holds
    :data:`MARK` in red. ``mark`` is True (every such field) or a set of tags (only those of them). A field that holds words a
    person or an earlier fill wrote is left as it is. ``filled`` and ``marked`` are the tags, each once, in document order."""
    by_tag = {str(k): v for k, v in (values or {}).items()}
    folded = {str(k).casefold(): v for k, v in (values or {}).items()}
    filled, marked = [], []
    for c in sorted(scan(xml), key=lambda c: c.start, reverse=True):   # the last first: what comes before stays where it is
        if not is_field(c) or not unfilled(c):
            continue
        v = by_tag.get(c.tag, folded.get(c.tag.casefold()))
        v = "" if v is None else (v if isinstance(v, str) else str(v)).strip()
        if v and v != MARK:
            new = set_text(xml, c, v)
            if new is not None:
                xml = new
                filled.append(c.tag)
                continue
        if _chosen(mark, c.tag) and state(c) != "marked":
            new = set_text(xml, c, MARK, red=True)
            if new is not None:
                xml = new
                marked.append(c.tag)
    return xml, list(dict.fromkeys(reversed(filled))), list(dict.fromkeys(reversed(marked)))


def unmark(xml: str, tags) -> str:
    """``xml`` with the mark's red taken off the words of each field of ``tags`` that holds words of its own now (a person
    wrote over :data:`MARK`, through the fill-in, which keeps the look of the words it replaces)."""
    want = {str(t) for t in tags or ()}
    for c in sorted(scan(xml), key=lambda c: c.start, reverse=True):
        if c.tag in want and is_field(c) and state(c) == "filled" and c.inner[1] > c.inner[0]:
            inside = xml[c.inner[0]:c.inner[1]]
            new = _EMPTY_RPR.sub("", _RED_COLOR.sub("", inside))
            if new != inside:
                xml = xml[:c.inner[0]] + new + xml[c.inner[1]:]
    return xml


# ------------------------------------------------------------------------------------------------------- drop-down lists
_ITEM = re.compile(r"<w:listItem\b([^>]*?)/?>")
_LIST_TAG = re.compile(r"<w:dropDownList\b[^>]*>")
_ATTR_SHOWN = re.compile(r'\bw:displayText="([^"]*)"')
_ATTR_VALUE = re.compile(r'\bw:value="([^"]*)"')
_ATTR_LAST = re.compile(r'\bw:lastValue="([^"]*)"')


def list_items(c: Control) -> list[tuple[str, str]]:
    """The choices of a drop-down list, ``(the words it shows, its value)`` in order; an item with no words of its own shows its value."""
    out = []
    for m in _ITEM.finditer(c.props):
        shown, value = _ATTR_SHOWN.search(m.group(1)), _ATTR_VALUE.search(m.group(1))
        v = unescape(value.group(1)) if value else ""
        out.append((unescape(shown.group(1)) if shown else v, v))
    return out


def dropdown(c: Control) -> dict:
    """What a drop-down list control holds: ``{tag, alias, items, shown, value}``. ``value`` is the value of the choice whose words it
    shows (two choices that show the same words are told apart by the ``lastValue`` Word keeps); ``None`` when it cannot be told."""
    items = list_items(c)
    shown = " ".join(unescape(c.shown).split())
    head = _LIST_TAG.search(c.props)
    last = _ATTR_LAST.search(head.group(0)) if head else None
    last = unescape(last.group(1)) if last else None
    same = [v for words, v in items if " ".join(words.split()) == shown]
    if len(same) == 1:
        value = same[0]
    elif same:
        value = last if last in same else None
    else:
        value = last if last is not None and last in [v for _, v in items] and not shown else None
    return {"tag": c.tag, "alias": c.alias, "items": items, "shown": shown, "value": value}


def dropdowns(xml: str) -> list[dict]:
    """Every tagged drop-down list of ``xml``, in order (:func:`dropdown` of each)."""
    return [dropdown(c) for c in scan(xml) if c.kind == "drop-down-list" and c.tag]


def choose(xml: str, c: Control, value: str) -> str | None:
    """``xml`` with the drop-down list ``c`` (found by :func:`scan` of this same text) showing the choice whose value is ``value``
    (its words, and Word's ``lastValue``), the look of the words it held kept and its placeholder's left off; None when it has
    no such choice or holds paragraphs of its own."""
    words = next((w for w, v in list_items(c) if v == value), None)
    if words is None or c.kind != "drop-down-list" or c.inner[1] < c.inner[0] or xml[:c.inner[0]].endswith("/>"):
        return None
    inside = xml[c.inner[0]:c.inner[1]]
    if re.search(r"<w:p[\s>]", inside):
        return None
    run = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>.*?</w:rPr>)", inside, re.S)
    rpr = _EMPTY_RPR.sub("", _PLACEHOLDER_STYLE.sub("", run.group(1))) if run else ""
    props = xml[c.open_end:c.open_end + len(c.props)].replace("<w:showingPlcHdr/>", "")
    head = _LIST_TAG.search(props)
    if head:
        tag = head.group(0)
        tag = (_ATTR_LAST.sub(lambda m: f'w:lastValue="{escape(value, {chr(34): "&quot;"})}"', tag) if _ATTR_LAST.search(tag)
               else tag[:-1].rstrip("/") + f' w:lastValue="{escape(value, {chr(34): "&quot;"})}">')
        props = props[:head.start()] + tag + props[head.end():]
    content = f'<w:r>{rpr}<w:t xml:space="preserve">{escape(_BAD_CHARS.sub("", words))}</w:t></w:r>' if words else f"<w:r>{rpr}</w:r>"
    return xml[:c.open_end] + props + xml[c.open_end + len(c.props):c.inner[0]] + content + xml[c.inner[1]:]


# ------------------------------------------------------------------------------------------------------ picture controls
_EMU_PER_TWIP = 635
_TEXT_WIDTH_TWIPS = 12240 - 2 * 1440      # a letter page with one-inch margins, when the document says none
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_IMAGE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_IMAGES = {"image/png": "png", "image/svg+xml": "svg"}
_PART_PATH = re.compile(r"word/(?:document|header\d*|footer\d*)\.xml")
_DRAWING = re.compile(r"<w:drawing\b.*?</w:drawing>", re.S)
_EXTENT = re.compile(r'<wp:extent\s+cx="(\d+)"\s+cy="(\d+)"')
_REL_ID = re.compile(r'\bId="([^"]*)"')
_REL_TAG = re.compile(r"<Relationship\b[^>]*?/>")
_REL_ATTR = re.compile(r'\b(Id|Type|Target|TargetMode)="([^"]*)"')
_USES_REL = r'\br:(?:embed|link|id|pict|href)="{}"'


class PictureError(ValueError):
    """A picture that cannot be put in: the reason is in its words."""


def _png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise PictureError("the picture is not a PNG file")
    w, h = struct.unpack(">II", data[16:24])
    if not w or not h:
        raise PictureError("the PNG has no size")
    return w, h


def _svg_size(data: bytes) -> tuple[float, float]:
    head = data[:4096].decode("utf-8", "replace")
    tag = re.search(r"<svg\b[^>]*>", head)
    if not tag:
        raise PictureError("the picture is not an SVG file")
    attrs = tag.group(0)

    def num(name):
        m = re.search(rf'\b{name}="\s*([0-9.]+)\s*(?:px|pt)?\s*"', attrs)
        return float(m.group(1)) if m else 0.0
    w, h = num("width"), num("height")
    if not (w and h):
        vb = re.search(r'\bviewBox="\s*[-0-9.]+[ ,]+[-0-9.]+[ ,]+([0-9.]+)[ ,]+([0-9.]+)\s*"', attrs)
        w, h = (float(vb.group(1)), float(vb.group(2))) if vb else (0.0, 0.0)
    if not (w and h):
        raise PictureError("the SVG has no width and height, and no viewBox, so its shape is not known")
    return w, h


def _text_width_emu(xml: str) -> int:
    sz = re.findall(r"<w:pgSz\b[^>]*\bw:w=\"(\d+)\"", xml)
    mar = re.findall(r"<w:pgMar\b([^>]*)/?>", xml)
    if sz and mar:
        left, right = re.search(r'w:left="(\d+)"', mar[-1]), re.search(r'w:right="(\d+)"', mar[-1])
        width = int(sz[-1]) - int(left.group(1) if left else 0) - int(right.group(1) if right else 0)
        if width > 0:
            return width * _EMU_PER_TWIP
    return _TEXT_WIDTH_TWIPS * _EMU_PER_TWIP


def _rel_attrs(tag: str) -> dict:
    return dict(_REL_ATTR.findall(tag))


def _target_path(rels_name: str, target: str) -> str:
    """The part a relationship in ``rels_name`` points at (``word/media/image1.png``), for an internal ``target``."""
    if target.startswith("/"):
        return target[1:]
    base = rels_name.rsplit("/_rels/", 1)[0] if "/_rels/" in rels_name else ""
    parts = ([base] if base else []) + target.split("/")
    out: list[str] = []
    for seg in "/".join(parts).split("/"):
        if seg == "..":
            if out:
                out.pop()
        elif seg and seg != ".":
            out.append(seg)
    return "/".join(out)


def _unique(taken: set[str], make) -> str:
    n = 1
    while make(n) in taken:
        n += 1
    return make(n)


def _drawing(rid: str, svg_rid: str | None, doc_id: int, name: str, cx: int, cy: int) -> str:
    name = escape(_BAD_CHARS.sub("", name), {'"': "&quot;"})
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
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{doc_id}" name="{name}" descr="{name}"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rid}">{ext}</a:blip><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
        "</wp:inline></w:drawing>")


def set_picture(docx: bytes, tag: str, image: bytes, content_type: str = "image/png", fallback_png: bytes | None = None) -> bytes:
    """``docx`` with the picture control tagged ``tag`` holding ``image`` (``content_type`` ``image/png``, or ``image/svg+xml``
    with ``fallback_png``, the PNG Word before 2016 shows) in place of its placeholder; the new docx bytes. The picture is
    added as ``word/media/imageN.*`` with its relationship in the part's ``.rels`` and its content type (each once); it is
    drawn at the placeholder's size, or, where the control holds no picture, at the image's shape across the page's text
    width. Anything else the control sits in (a caption paragraph after it) is left as it is. A tag that is not a picture
    control, or an image that is not what ``content_type`` says, is refused with a :class:`PictureError` that says why."""
    ext = _IMAGES.get(content_type)
    if ext is None:
        raise PictureError(f"a picture of type {content_type!r} cannot be put in a Word picture control (PNG, or SVG with a PNG)")
    if ext == "svg":
        w, h = _svg_size(image)
        if fallback_png is not None:
            _png_size(fallback_png)
    else:
        w, h = _png_size(image)
    try:
        zin = zipfile.ZipFile(io.BytesIO(docx))
    except zipfile.BadZipFile as e:
        raise PictureError("the file is not a Word document") from e
    with zin:
        names = zin.namelist()
        found, seen = None, []
        for part in [n for n in names if _PART_PATH.fullmatch(n)]:
            xml = zin.read(part).decode("utf-8")
            for c in scan(xml):
                if c.tag == tag:
                    seen.append(c.kind)
                    if c.kind == "picture" and found is None:
                        found = (part, xml, c)
        if found is None:
            if seen:
                raise PictureError(f"the control tagged {tag!r} is a {seen[0]} control, not a picture control")
            raise PictureError(f"the document has no control tagged {tag!r}")
        part, xml, c = found
        if c.kids or c.inner[1] < c.inner[0] or xml[:c.inner[0]].endswith("/>"):
            raise PictureError(f"the picture control {tag!r} has no content to put a picture in")
        inside = xml[c.inner[0]:c.inner[1]]
        old = _DRAWING.search(inside)
        ext_m = _EXTENT.search(old.group(0)) if old else None
        if ext_m and int(ext_m.group(1)) and int(ext_m.group(2)):
            cx, cy = int(ext_m.group(1)), int(ext_m.group(2))
        else:
            cx = _text_width_emu(xml)
            cy = max(1, round(cx * h / w))
        rels_name = f"word/_rels/{part.rsplit('/', 1)[1]}.rels"
        rels = zin.read(rels_name).decode("utf-8") if rels_name in names else f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_REL_NS}"></Relationships>'
        taken_ids = set(_REL_ID.findall(rels))
        media = {n.lower() for n in names}
        files = []
        for kind, data, e in (("main", image, ext), ("png", fallback_png, "png")) if ext == "svg" else (("main", image, ext),):
            if data is None:
                continue
            path = _unique(media, lambda n: f"word/media/image{n}.{e}")
            media.add(path)
            rid = _unique(taken_ids, lambda n: f"rId{n}")
            taken_ids.add(rid)
            files.append((kind, path, data, rid, e))
        rid_of = {k: rid for k, _, _, rid, _ in files}
        if ext == "svg" and "png" in rid_of:      # the PNG is the picture Word falls back to; the SVG rides in the extension
            blip, svg_rid = rid_of["png"], rid_of["main"]
        else:
            blip, svg_rid = rid_of["main"], None
        all_ids = [int(i) for m in zin.namelist() if m.endswith(".xml") and m.startswith("word/")
                   for i in re.findall(r'<wp:docPr\b[^>]*\bid="(\d+)"', zin.read(m).decode("utf-8", "replace"))]
        drawing = _drawing(blip, svg_rid, max(all_ids, default=0) + 1, c.alias or tag, cx, cy)
        if old:
            content = inside[:old.start()] + drawing + inside[old.end():]
        else:       # a control in a paragraph holds a run; one between paragraphs holds a paragraph
            before = xml[:c.start]
            in_paragraph = max(before.rfind("<w:p>"), before.rfind("<w:p ")) > before.rfind("</w:p>")
            content = f"<w:r>{drawing}</w:r>" if in_paragraph else f"<w:p><w:r>{drawing}</w:r></w:p>"
        props = xml[c.open_end:c.open_end + len(c.props)].replace("<w:showingPlcHdr/>", "")
        new_xml = xml[:c.open_end] + props + xml[c.open_end + len(c.props):c.inner[0]] + content + xml[c.inner[1]:]
        gone: set[str] = set()      # the picture the control held, when nothing else in the part uses it any more: its relationship and part go
        if old:
            for rid in set(re.findall(r'\br:(?:embed|link)="([^"]+)"', old.group(0))):
                if re.search(_USES_REL.format(re.escape(rid)), new_xml):
                    continue
                for tag in _REL_TAG.findall(rels):
                    at = _rel_attrs(tag)
                    if at.get("Id") == rid and at.get("Type") == _IMAGE_REL and at.get("TargetMode") != "External":
                        rels = rels.replace(tag, "", 1)
                        gone.add(_target_path(rels_name, at.get("Target", "")))
        for other in (n for n in names if n.endswith(".rels") and n != rels_name):       # a picture another part still uses stays
            for tag in _REL_TAG.findall(zin.read(other).decode("utf-8", "replace")):
                at = _rel_attrs(tag)
                if at.get("TargetMode") != "External":
                    gone.discard(_target_path(other, at.get("Target", "")))
        for tag in _REL_TAG.findall(rels):      # and one this part's other relationships point at
            at = _rel_attrs(tag)
            if at.get("TargetMode") != "External":
                gone.discard(_target_path(rels_name, at.get("Target", "")))
        rels = rels.replace("</Relationships>", "".join(
            f'<Relationship Id="{rid}" Type="{_IMAGE_REL}" Target="{path[len("word/"):]}"/>' for _, path, _, rid, _ in files) + "</Relationships>")
        types = zin.read("[Content_Types].xml").decode("utf-8")
        for e in {f[4] for f in files}:
            mime = "image/svg+xml" if e == "svg" else "image/png"
            if not re.search(rf'<Default\b[^>]*\bExtension="{e}"', types, re.I):
                types = types.replace("</Types>", f'<Default Extension="{e}" ContentType="{mime}"/></Types>')
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in gone:
                    continue
                data = zin.read(item.filename)
                if item.filename == part:
                    data = new_xml.encode("utf-8")
                elif item.filename == rels_name:
                    data = rels.encode("utf-8")
                elif item.filename == "[Content_Types].xml":
                    data = types.encode("utf-8")
                zout.writestr(item, data)
            if rels_name not in names:
                zout.writestr(rels_name, rels)
            for _, path, data, _, _ in files:
                zout.writestr(path, data)
        return out.getvalue()
