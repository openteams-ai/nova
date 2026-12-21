"""Every field of a document package filled (dms 26): what each document in a package still has to fill, filling it from a
map of values, the mark a field nobody could answer holds, and the check that holds a package back until every field is
filled.

A field is a Word document's fill-in field (a content control with a tag, of a kind whose words are written) or a workbook's
``fill_`` name. It is unfilled while it is empty, still shows the template's guidance (its placeholder), or holds
:data:`MARK` (``{REQUIRES INPUT}``, written in red where a person or a model gave no value). A package whose
``every_field_required`` is set is not sent for review, approved or released while any document in it has an unfilled field:
the refusal names each document by its key and title and each field by its title. A package without it keeps the warning of
dms 22 (the provider dms-still-to-fill). From dms 66 a package made from a template that holds a definitions workbook
(``field_definitions.py``) reads each field's definition in filling: a field defined as not required does not hold the package
back, a chunk carries each field's definition, and a field defined as answered by a person is not asked of a model and is
marked for a person. A package whose template holds none works as before. Standard library only."""

import hashlib
import json
import re
import zipfile
from html import unescape

from nova import keylinks, schema

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
MARK = "{REQUIRES INPUT}"
HOW = {"empty": "empty", "guidance": "still shows the template's guidance", "marked": f"marked {MARK}"}


def _ext(att: dict) -> str:
    return lib.templates._ext(att)   # noqa: F821 - lib/templates.py


def _word_parts(zf) -> list[str]:
    """The parts of a Word document that hold its words: the document, then its headers and footers."""
    flat = lib.office_flip   # noqa: F821
    main = flat.main_part(zf, "word/document.xml")
    out = [main]
    for kind, part in flat.rels(zf, main).values():
        if kind.endswith(("/header", "/footer")) and part not in out:
            out.append(part)
    return out


GUIDANCE_CHARS = 400   # characters of one field's guidance a chunk carries: a longer one is cut at a word, ending in an ellipsis


def trimmed(words, limit: int = GUIDANCE_CHARS) -> str:
    """``words`` on one line, at most ``limit`` characters: a longer text is cut at the last whole word that fits and ends in an
    ellipsis (a cut that would leave no word is made mid-word)."""
    text = " ".join(str(words or "").split())
    if len(text) <= limit:
        return text
    cut = text[:max(limit - 1, 0)]
    if text[len(cut)] != " " and " " in cut:
        cut = cut[:cut.rindex(" ")]
    return cut.rstrip() + "…"


# ------------------------------------------------------------------------------------------------------- definitions
KIND_NAMES = {"text": "short text", "narrative": "narrative", "number": "number", "date": "date", "choice": "choice"}


def _folded(tag) -> str:
    """A field's tag as compared with a definition's: case ignored, a workbook name's ``fill_`` left off."""
    return str(tag or "").strip().casefold().removeprefix("fill_")


def definitions_of(hub, pkg: str) -> dict[str, dict]:
    """The definitions of a package's fields, by tag as :func:`definition_of` finds them: those of the template it was made from, at
    the revision it was made from (:func:`lib.field_definitions.of_package`); ``{}`` for a package with none. A bad row of the
    workbook is left out: the template's own check names it. This reads the template's workbook as it is stored, whoever asks: a
    caller has already checked that the member it works for reaches the package."""
    got, _ = lib.field_definitions.of_package(hub, pkg)   # noqa: F821 - lib/field_definitions.py
    return {_folded(t): d for t, d in got.items()}


def definition_of(defs: dict, key) -> dict | None:
    """The definition of the field ``key`` (a Word tag, or a workbook name with or without ``fill_``) in ``defs`` (:func:`definitions_of`)."""
    return defs.get(_folded(key)) if defs else None


def definitions_of_document(hub, doc: dict) -> dict[str, dict]:
    """:func:`definitions_of` the package a Document is in; ``{}`` when it is in none."""
    pk = hub.package_of(doc)
    return definitions_of(hub, pk.ref) if pk is not None else {}


def limit_words(limit: dict | None) -> str:
    """A definition's limit in words: ``120 words``, ``500 characters``, ``0 to 100``, ``at least 5``, ``at most 9``; empty for none."""
    limit = limit or {}
    if "words" in limit:
        return f"{limit['words']} words"
    if "characters" in limit:
        return f"{limit['characters']} characters"
    low, high = limit.get("min"), limit.get("max")
    plain = lambda v: str(int(v)) if float(v).is_integer() else str(v)   # noqa: E731
    if low is not None and high is not None:
        return f"{plain(low)} to {plain(high)}"
    if low is not None:
        return f"at least {plain(low)}"
    if high is not None:
        return f"at most {plain(high)}"
    return ""


def described(definition: dict) -> dict:
    """What a model is told of a field's definition: ``what`` (what goes in it), ``example``, ``kind`` (in words), ``limit``
    (in words), ``choices`` (a choice's) and ``source``, each only when the definition says it, each on one line and at most
    :data:`GUIDANCE_CHARS` characters."""
    got = {"what": trimmed(definition.get("what")), "example": trimmed(definition.get("example")),
           "kind": KIND_NAMES.get(definition.get("kind") or "", ""), "limit": limit_words(definition.get("limit")),
           "choices": trimmed("; ".join(definition.get("choices") or [])), "source": trimmed(definition.get("source"))}
    return {k: v for k, v in got.items() if v}


def file_fields(data: bytes, ext: str, context: bool = False, guidance: bool = False) -> list[dict] | None:
    """Each field of a Word document (``docx``), a workbook (``xlsx``) or a presentation (``pptx``) once, in order: ``{key, title, state}``, ``key``
    the tag (or the ``fill_`` name without ``fill_``), ``state`` filled, empty, guidance or marked (a field that is in more
    than one place is unfilled when any of them is). With ``context``, each also has ``context``: the words around its first
    place (a Word field's label or the paragraph above it; the label cell beside a workbook name, else the one above it).
    With ``guidance``, each whose guidance can be read also has ``guidance``: the words it shows while unfilled, on one line
    and at most :data:`GUIDANCE_CHARS` characters (see :func:`trimmed`). A Word field's guidance is its placeholder, which is
    in the file only while the field shows it (state ``guidance``): once a field is empty, holds an answer or is marked, the
    placeholder is gone from the file and the key is left out. A workbook name's guidance is the input message of the data
    validation over its cells, so it is read in any state, when the cells have one. A presentation's ``fill_`` shape is a field
    (its key the name without ``fill_``; ``guidance`` is its alt text, or the placeholder it shows in square brackets; its context
    is its slide). A Word document's picture field for a drawn figure (a tag beginning ``fig_``, :func:`file_figures`) is one too,
    after the others, with ``"figure": True``: it is unfilled while it shows its placeholder or holds no picture, and marked
    when it holds {REQUIRES INPUT}. None when the file is neither, or cannot be
    read."""
    flat = lib.office_flip   # noqa: F821
    rank = {"filled": 0, "empty": 1, "marked": 2, "guidance": 3}
    out: dict[str, dict] = {}
    try:
        if ext == "docx":
            wc = lib.word_controls   # noqa: F821
            zf = flat.open_zip(data)
            for part in _word_parts(zf):
                xml = flat.xml_text(zf, part) or ""
                for c in wc.scan(xml):
                    if wc.is_field(c):
                        if c.tag not in out:
                            out[c.tag] = {"key": c.tag, "title": (c.alias or c.tag).strip(), "state": "filled",
                                          **({"context": wc.context_before(xml, c)} if context else {})}
                        got = out[c.tag]
                        st = wc.state(c)
                        if rank[st] > rank[got["state"]]:
                            got["state"] = st
                        if guidance and st == "guidance" and "guidance" not in got and (words := trimmed(unescape(c.shown))):
                            got["guidance"] = words
            for f in file_figures(data, ext, context, guidance):   # a picture field for a figure is a field too ("figure": True)
                out.setdefault(f["key"], {**f, "figure": True})
        elif ext == "xlsx":
            for fd, st in lib.xlsx_fill.field_states(data):   # noqa: F821
                out.setdefault(fd.alias, {"key": fd.alias, "title": fd.title, "state": st,
                                          **({"context": fd.labels.get("left") or fd.labels.get("above") or ""} if context else {}),
                                          **({"guidance": words} if guidance and (words := trimmed(fd.guidance)) else {})})
        elif ext == "pptx":
            for fd, st in lib.pptx_fill.field_states(data):   # noqa: F821
                out.setdefault(fd["key"], {"key": fd["key"], "title": fd["key"].replace("_", " ").strip() or fd["key"], "state": st,
                                           **({"context": f"Slide {fd['slide']}"} if context else {}),
                                           **({"guidance": words} if guidance and (words := trimmed(fd["guidance"])) else {})})
        else:
            return None
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):
        return None
    return list(out.values())


def file_figures(data: bytes, ext: str, context: bool = False, guidance: bool = False) -> list[dict]:
    """Each picture field for a drawn figure of a Word document (a tagged picture control whose tag begins ``fig_``) once, in order:
    ``{key, title, state}``, ``state`` filled (a picture is in it), empty, guidance (it shows its placeholder) or marked; ``context``
    and ``guidance`` as :func:`file_fields` has them. Empty for any other file, or one that cannot be read. They are kept apart
    from :func:`file_fields`, whose fields are answered in words."""
    if ext != "docx":
        return []
    flat, wc = lib.office_flip, lib.word_controls   # noqa: F821
    rank = {"filled": 0, "empty": 1, "marked": 2, "guidance": 3}
    out: dict[str, dict] = {}
    try:
        zf = flat.open_zip(data)
        for part in _word_parts(zf):
            xml = flat.xml_text(zf, part) or ""
            for c in wc.scan(xml):
                if wc.is_figure_field(c):
                    st = wc.picture_state(xml, c)
                    got = out.setdefault(c.tag, {"key": c.tag, "title": (c.alias or c.tag).strip(), "state": st,
                                                 **({"context": wc.context_before(xml, c)} if context else {})})
                    if rank[st] > rank[got["state"]]:
                        got["state"] = st
                    if guidance and st == "guidance" and "guidance" not in got and (words := trimmed(unescape(c.shown))):
                        got["guidance"] = words
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):
        return []
    return list(out.values())


def _file(hub, doc: dict) -> tuple[bytes, str] | None:
    att = doc.get("file") if isinstance(doc.get("file"), dict) else None
    if not att or not att.get("blob"):
        return None
    ext = _ext(att)
    if ext not in ("docx", "xlsx", "pptx"):
        return None
    got = hub.db.get_file(att["blob"])
    return (got[0], ext) if got is not None else None


def document_fields(hub, doc: dict) -> list[dict] | None:
    """:func:`file_fields` of a Document's own file; None when it has no Word document or workbook that can be read."""
    got = _file(hub, doc)
    return file_fields(*got) if got else None


def has_unfilled(hub, doc: dict) -> bool:
    """Whether a Document's own file (Word or workbook) has a field still to fill, read from the file itself: what a person
    attached after the document was made says so though its ``to_fill`` flag was never set."""
    return any(f["state"] != "filled" for f in document_fields(hub, doc) or [])


def package_documents(hub, pkg: str) -> list[tuple[str, dict]]:
    """The documents a package holds, nearest first: ``(ref, record)``."""
    refs = [r for r in hub.package_contents(pkg) if hub.is_a(r.split("/", 1)[0], "Document")]
    return [(r, d) for r in refs if (d := hub.records.read(*r.split("/", 1))) is not None]


def still_to_fill(hub, pkg: str, required_only: bool = False) -> list[tuple[str, dict, list[dict]]]:
    """Each document in the package with a field still to fill, and those fields: ``(ref, record, [field])``. With
    ``required_only``, a field its template defines as not required is left out (one with no definition, or no definitions at
    all, is still counted: it is required, as every field is without one)."""
    out = []
    defs = definitions_of(hub, pkg) if required_only else {}
    for ref, doc in package_documents(hub, pkg):
        left = [f for f in document_fields(hub, doc) or [] if f["state"] != "filled"
                and not (defs and (d := definition_of(defs, f["key"])) and not d["required"])]
        if left:
            out.append((ref, doc, left))
    return out


def _named(hub, ref: str, doc: dict) -> str:
    key, title = hub.key_of(ref), hub.short_title(doc)
    return f"{key} {title}" if key and key not in title else (title or key or ref)


LISTED = 12   # unfilled fields a refusal names, one by one: past this it says how many more there are


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def refusal(hub, pkg: str, left: list, listed: int = LISTED) -> str:
    """Why a package whose every field is required does not go on, as one sentence and a list: how many fields in how many
    documents are not filled in, then each document by its key and title with its unfilled fields by title (and how each is
    unfilled), one document after another. A list past ``listed`` fields ends "and N more", never cut mid-word."""
    name = hub.key_of(pkg) or hub.short_title(hub.records.read(*pkg.split("/", 1)) or {}) or pkg
    n = sum(len(fields) for _, _, fields in left)
    room, parts = listed, []
    for ref, doc, fields in left:
        shown = fields[:max(room, 0)]
        room -= len(shown)
        if shown:
            parts.append(_joined([f"{f['title']} ({HOW[f['state']]})" for f in shown]) + f" in {_named(hub, ref, doc)}")
    more = n - (listed - max(room, 0))
    docs = "; ".join(parts) + (f"; and {more} more field{'' if more == 1 else 's'}" if more > 0 else "")
    return (f"Every field of every document in {name} must be filled before it goes on, and {n} field"
            f"{'' if n == 1 else 's'} in {len(left)} document{'' if len(left) == 1 else 's'} {'is' if n == 1 else 'are'} "
            f"not filled in: {docs}. Write them in the office editor (Edit), or with Fill in its fields on each document's "
            f"page, then try again.")


def check_package_filled(record: dict, hub, record_type=None) -> list[str]:
    """dms.package-filled, on the moves that send a package for review, approve it and release it: a package that says every
    field is required (``every_field_required``) goes on only once no document in it has a field that is empty, still
    shows the template's guidance, or holds :data:`MARK`; a field its template defines as not required is not asked (dms 66). One
    that does not say so is not asked (dms-still-to-fill warns)."""
    if not record.get("id"):
        return []
    rtype = getattr(record_type, "id", None) or record.get("resourceType") or "DocumentPackage"
    pkg = f"{rtype}/{record['id']}"
    out = []
    if record.get("every_field_required") and (left := still_to_fill(hub, pkg, required_only=True)):
        out.append(schema.Sentence(refusal(hub, pkg, left)))
    if record.get("limits") and (problems := limit_problems(hub, {**record, "resourceType": rtype})[0]):
        out.append(schema.Sentence(limits_refusal(hub, pkg, problems)))   # dms 58: a package over its limits
    return out


# ------------------------------------------------------------------------------------------------------------- limits
LIMIT_KEYS = ("fields", "sections", "pages", "format")
LISTED_PER_DOCUMENT = 3   # what is wrong in one document that a refusal names, one by one: past this it says how many more


def check_limits(raw) -> dict:
    """The ``limits`` a package is made with, as an object (an object, or its JSON text; blank is none): ``{"fields": {tag:
    most words}, "sections": {heading: most words}, "pages": {document title: most pages}, "format": {"font": name, "size":
    points, the smallest, "size_max": points, the largest, "margins_in": inches}}``, each part optional. Raises ValueError, in words, for anything else."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise ValueError("limits is a JSON object with fields, sections, pages and format.") from None
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("limits is an object with fields, sections, pages and format.")
    odd = [k for k in raw if k not in LIMIT_KEYS]
    if odd:
        raise ValueError(f"limits has no part called {odd[0]}: its parts are fields, sections, pages and format.")

    def count(v) -> bool:
        return isinstance(v, int) and not isinstance(v, bool) and v > 0

    keyed = {"fields": ("words", "a field's tag"), "sections": ("words", "a heading"), "pages": ("pages", "a document title")}
    out: dict = {}
    for part, (what, by) in keyed.items():
        got = raw.get(part)
        if got in (None, {}):
            continue
        if not isinstance(got, dict):
            raise ValueError(f"limits.{part} is an object keyed by {by}, each with the most {what} it may have.")
        for k, v in got.items():
            if not str(k).strip() or not count(v):
                raise ValueError(f"limits.{part}: {k!r} needs a whole number of {what} above zero, not {v!r}.")
        out[part] = {str(k): int(v) for k, v in got.items()}
    fmt = raw.get("format")
    if fmt not in (None, {}):
        if not isinstance(fmt, dict) or [k for k in fmt if k not in ("font", "size", "size_max", "margins_in")]:
            raise ValueError("limits.format is an object with font, size, size_max and margins_in, each optional.")
        font, size, margins = fmt.get("font"), fmt.get("size"), fmt.get("margins_in")
        size_max = fmt.get("size_max")
        if font is not None and not (isinstance(font, str) and font.strip()):
            raise ValueError("limits.format.font is the name of a font, such as Times New Roman.")
        for name, v in (("size", size), ("size_max", size_max), ("margins_in", margins)):
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0):
                raise ValueError(f"limits.format.{name} is a number above zero ({'inches' if name == 'margins_in' else 'points'}).")
        if size is not None and size_max is not None and round(size_max * 2) < round(size * 2):
            raise ValueError(f"limits.format.size_max ({size_max:g} points) is below size ({size:g} points), the smallest.")
        out["format"] = {k: v for k, v in fmt.items() if v is not None}
    return out


def _word_count(text: str) -> int:
    return len(str(text or "").split())


def _field_texts(data: bytes, ext: str) -> dict[str, tuple[str, str]]:
    """``{tag: (title, words)}`` of each field that holds an answer (not empty, not guidance, not marked) in a Word document
    or a workbook; a tag that is in more than one place counts its first."""
    flat = lib.office_flip   # noqa: F821
    out: dict[str, tuple[str, str]] = {}
    try:
        if ext == "docx":
            wc = lib.word_controls   # noqa: F821
            zf = flat.open_zip(data)
            for part in _word_parts(zf):
                xml = flat.xml_text(zf, part) or ""
                for c in wc.scan(xml):
                    if wc.is_field(c) and c.tag not in out and wc.state(c) == "filled":
                        out[c.tag] = ((c.alias or c.tag).strip(), unescape(c.shown))
        elif ext == "xlsx":
            titles = {fd.alias: fd.title for fd, st in lib.xlsx_fill.field_states(data) if st == "filled"}   # noqa: F821
            for alias, words in lib.xlsx_fill.field_words(data).items():   # noqa: F821
                out[alias] = (titles.get(alias, alias), words)
        elif ext == "pptx":
            for key, words in lib.pptx_fill.field_words(data).items():   # noqa: F821
                out[key] = (key.replace("_", " ").strip() or key, words)
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):
        return {}
    return out


def _word_problems(hub, pkg_docs: list, fields: dict) -> list[str]:
    asked = {str(k).casefold().removeprefix("fill_"): (k, int(v)) for k, v in fields.items()}
    out = []
    for ref, doc in pkg_docs:
        got = _file(hub, doc)
        if not got:
            continue
        for tag, (title, words) in _field_texts(*got).items():
            if (hit := asked.get(tag.casefold().removeprefix("fill_"))) and (n := _word_count(words)) > hit[1]:
                out.append(f"{title} in {_named(hub, ref, doc)} has {n} words, {n - hit[1]} more than the {hit[1]} it may have")
    return out


_PARA = re.compile(r"<w:p(?:\s[^>]*)?>(.*?)</w:p>", re.S)
_PLACEHOLDER_RUN = re.compile(r'<w:r(?:\s[^>]*)?>(?:(?!</w:r>).)*?<w:rStyle\s+w:val="(?:ContentControlPlaceholder|PlaceholderText)"\s*/>.*?</w:r>', re.S)
_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")
_LEVEL_STYLE = re.compile(r'<w:pStyle\s+w:val="Heading\s*(\d)"', re.I)
_LEVEL_OUTLINE = re.compile(r'<w:outlineLvl\s+w:val="(\d)"')
_NUMBERING = re.compile(r"^(?:\(?(?:[ivxlcdm]+|[a-z])[.)]\s+|\d+(?:\.\d+)*[.)]?\s+)", re.I)


def _heading_key(text: str) -> str:
    """A heading as compared: spaces and case ignored, a leading number (``I.``, ``2)``, ``1.2``) left off."""
    t = " ".join(str(text or "").split())
    return _NUMBERING.sub("", t, count=1).strip().casefold()


def section_words(data: bytes) -> dict[str, tuple[str, int]]:
    """The words under each heading of a Word document's body, by the heading as compared (:func:`_heading_key`):
    ``{key: (heading as written, words)}``, the words of every paragraph (fields and tables included, a field's placeholder
    not) after it up to the next heading of the same or a higher level (a lower one belongs to it). A heading that comes
    twice counts both."""
    flat = lib.office_flip   # noqa: F821
    try:
        zf = flat.open_zip(data)
        xml = flat.xml_text(zf, flat.main_part(zf, "word/document.xml")) or ""
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):
        return {}
    out: dict[str, tuple[str, int]] = {}
    open_: list[tuple[int, str]] = []   # (level, key) of the headings the paragraphs now belong to
    for m in _PARA.finditer(xml):
        body = m.group(1)
        lvl = _LEVEL_STYLE.search(body)
        lvl = int(lvl.group(1)) if lvl else (int(o.group(1)) + 1 if (o := _LEVEL_OUTLINE.search(body)) else 0)
        text = unescape("".join(_TEXT.findall(_PLACEHOLDER_RUN.sub("", body))))
        if lvl:
            open_ = [h for h in open_ if h[0] < lvl]
            key = _heading_key(text)
            if key:
                open_.append((lvl, key))
                out.setdefault(key, (" ".join(text.split()), 0))
            continue
        n = _word_count(text)
        for _, key in open_:
            out[key] = (out[key][0], out[key][1] + n)
    return out


def _section_problems(hub, pkg_docs: list, sections: dict) -> list[str]:
    asked = {_heading_key(k): (k, int(v)) for k, v in sections.items()}
    out = []
    for ref, doc in pkg_docs:
        att = doc.get("file") if isinstance(doc.get("file"), dict) else None
        got = hub.db.get_file(att["blob"]) if att and att.get("blob") and _ext(att) == "docx" else None
        if got is None:
            continue
        for key, (heading, n) in section_words(got[0]).items():
            if (hit := asked.get(key)) and n > hit[1]:
                out.append(f"The section {heading} in {_named(hub, ref, doc)} has {n} words, {n - hit[1]} more than the {hit[1]} it may have")
    return out


def pdf_pages(data: bytes, ext: str) -> int | None:
    """How many pages a Word document comes to, by having Collabora make it a PDF and counting its pages; None when
    Collabora is not set up or the conversion fails. A test puts its own in place of this."""
    from nova.integrations import collabora
    if not collabora.convert_url():
        return None
    pdf = collabora.convert(data, ext, "pdf")
    if not pdf:
        return None
    from nova import filetext
    return filetext.pdf_page_count(pdf)


def _page_problems(hub, pkg_docs: list, pages: dict) -> tuple[list[str], list[str]]:
    asked = {str(k).strip().casefold(): (k, int(v)) for k, v in pages.items()}
    problems, notes = [], []
    for ref, doc in pkg_docs:
        hit = asked.get(str(doc.get("title") or "").strip().casefold()) or asked.get(hub.short_title(doc).strip().casefold())
        att = doc.get("file") if isinstance(doc.get("file"), dict) else None
        if not hit or not att or not att.get("blob") or _ext(att) != "docx":
            continue
        got = hub.db.get_file(att["blob"])
        n = pdf_pages(got[0], "docx") if got is not None else None
        if n is None:
            notes.append(f"pages not checked: {_named(hub, ref, doc)} could not be made into a PDF to count its pages "
                         f"(the office editor may not be set up)")
        elif n > hit[1]:
            problems.append(f"{_named(hub, ref, doc)} is {n} pages, {n - hit[1]} more than the {hit[1]} it may have")
    return problems, notes


_FONT = re.compile(r'<w:rFonts\b[^>]*?\bw:ascii="([^"]*)"')
_SIZE = re.compile(r'<w:sz\s+w:val="(\d+)"')
_RUN = re.compile(r"<w:r(?:\s[^>]*)?>(.*?)</w:r>", re.S)
_RPR = re.compile(r"<w:rPr>(.*?)</w:rPr>", re.S)
_PGMAR = re.compile(r"<w:pgMar\b([^>]*)/?>")
_SIDES = ("top", "right", "bottom", "left")


def _pts(half) -> str:
    v = int(half) / 2
    return str(int(v)) if v == int(v) else str(v)


def _format_of(data: bytes, fmt: dict, name: str) -> list[str]:
    """What is wrong with one Word document against ``fmt`` (``font``, ``size`` the smallest, ``size_max`` the largest, ``margins_in``), each in
    words: its default font, its default size and runs set below the smallest or above the largest, runs in another font, sections with a narrower margin. The document is read as it is saved, not laid out."""
    flat = lib.office_flip   # noqa: F821
    font, size, margin = fmt.get("font"), fmt.get("size"), fmt.get("margins_in")
    low = round(size * 2) if size else None                       # sizes are compared in half-points, as Word keeps them
    high = round(fmt["size_max"] * 2) if fmt.get("size_max") else None

    def wrong(half) -> str | None:
        half = int(half)
        if low is not None and half < low:
            return f"smaller than the {_pts(low)} point minimum"
        if high is not None and half > high:
            return f"larger than the {_pts(high)} point most"
        return None
    try:
        zf = flat.open_zip(data)
        styles = flat.xml_text(zf, "word/styles.xml") or ""
        parts = [(part, flat.xml_text(zf, part) or "") for part in _word_parts(zf)]
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):
        return []
    out: list[str] = []
    default_font = default_size = None
    dd = re.search(r"<w:docDefaults>.*?</w:docDefaults>", styles, re.S)
    normal = re.search(r'<w:style\b[^>]*w:styleId="Normal"[^>]*>.*?</w:style>', styles, re.S)
    for block in (dd.group(0) if dd else "", normal.group(0) if normal else ""):
        if (m := _FONT.search(block)):
            default_font = m.group(1)
        if (m := _SIZE.search(block)):
            default_size = m.group(1)
    if font and default_font and default_font.casefold() != font.casefold():
        out.append(f"{name} is set in {default_font}, not {font}")
    if default_size and (why := wrong(default_size)):
        out.append(f"{name} is set at {_pts(default_size)} point, {why}")
    bad_font, bad_size = {}, {}
    for part, xml in parts:
        for run in _RUN.finditer(xml):
            if "<w:t" not in run.group(1) or not (rpr := _RPR.search(run.group(1))):
                continue
            f, z = _FONT.search(rpr.group(1)), _SIZE.search(rpr.group(1))
            if font and f and f.group(1).casefold() != font.casefold():
                bad_font[f.group(1)] = bad_font.get(f.group(1), 0) + 1
            if z and wrong(z.group(1)):
                bad_size[z.group(1)] = bad_size.get(z.group(1), 0) + 1
    out += [f"{name} has {n} run{'' if n == 1 else 's'} of text in {f}, not {font}" for f, n in bad_font.items()]
    out += [f"{name} has {n} run{'' if n == 1 else 's'} of text at {_pts(z)} point, {wrong(z)}"
            for z, n in bad_size.items()]
    if margin:
        for part, xml in parts:
            for m in _PGMAR.finditer(xml):
                narrow = []
                for side in _SIDES:
                    v = re.search(rf'w:{side}="(-?\d+)"', m.group(1))
                    if v is not None and int(v.group(1)) < margin * 1440 - 1:
                        narrow.append(f"{side} {int(v.group(1)) / 1440:.2f} inch")
                if narrow:
                    out.append(f"{name} has margins narrower than {margin:g} inch ({', '.join(narrow)})")
    return out


def _format_problems(hub, pkg_docs: list, fmt: dict) -> list[str]:
    out = []
    for ref, doc in pkg_docs:
        att = doc.get("file") if isinstance(doc.get("file"), dict) else None
        if not att or not att.get("blob") or _ext(att) != "docx":
            continue
        got = hub.db.get_file(att["blob"])
        said = _format_of(got[0], fmt, _named(hub, ref, doc)) if got is not None else []
        out += said[:LISTED_PER_DOCUMENT]
        if len(said) > LISTED_PER_DOCUMENT:
            out.append(f"{_named(hub, ref, doc)} has {len(said) - LISTED_PER_DOCUMENT} more things wrong with its format")
    return out


def limit_problems(hub, record: dict) -> tuple[list[str], list[str]]:
    """``(problems, notes)`` of a package against its ``limits``: ``problems`` are what is over a limit, each in words naming
    the document by its key and title and a field by its title (a field or a section with more words than its most, a
    document with more pages than its most, a Word document whose font, size or margins are not the ones asked for);
    ``notes`` are what could not be checked (the pages, when the office editor cannot make the PDF). Both are empty for a
    package with no limits."""
    limits = record.get("limits") if isinstance(record.get("limits"), dict) else None
    if not limits or not record.get("id"):
        return [], []
    rtype = record.get("resourceType") or "DocumentPackage"
    docs = package_documents(hub, f"{rtype}/{record['id']}")
    problems, notes = [], []
    if limits.get("fields"):
        problems += _word_problems(hub, docs, limits["fields"])
    if limits.get("sections"):
        problems += _section_problems(hub, docs, limits["sections"])
    if limits.get("format"):
        problems += _format_problems(hub, docs, limits["format"])
    if limits.get("pages"):
        more, said = _page_problems(hub, docs, limits["pages"])
        problems += more
        notes += said
    return problems, notes


def limits_refusal(hub, pkg: str, problems: list[str]) -> str:
    name = hub.key_of(pkg) or hub.short_title(hub.records.read(*pkg.split("/", 1)) or {}) or pkg
    n = len(problems)
    return (f"{name} is over its limits and does not go on: {n} thing{'' if n == 1 else 's'} to put right. "
            + "; ".join(problems) + ". Change the documents in the office editor (Edit), then try again.")


# ------------------------------------------------------------------------------------------------------------- filling
def _sheet_values(data: bytes, values: dict, states: list) -> tuple[dict, list[str]]:
    """The values a workbook can take, of those given for its unfilled fields (by the name without ``fill_``, or the full
    name; a value of the wrong kind is left out), and the fields still unfilled after."""
    xf = lib.xlsx_fill   # noqa: F821
    folded = {str(k).casefold(): v for k, v in (values or {}).items()}
    book = xf.Book(lib.office_flip.template_to_document(data, "xltx")[0])   # noqa: F821
    good, left = {}, []
    for f in states:
        if f["state"] == "filled":
            continue
        v = folded.get(f["key"].casefold(), folded.get(f"fill_{f['key']}".casefold()))
        if v not in (None, "", []) and v != MARK:
            try:
                xf.plan(book, {f["key"]: v})
                good[f["key"]] = v
                continue
            except ValueError:
                pass
        left.append(f["key"])
    return good, left


def _slide_values(values: dict, states: list) -> tuple[dict, list[str]]:
    """The values a presentation can take, of those given for its unfilled fields (by the name without ``fill_``, or the full
    name), and the fields still unfilled after."""
    folded = {str(k).casefold(): v for k, v in (values or {}).items()}
    good, left = {}, []
    for f in states:
        if f["state"] == "filled":
            continue
        v = folded.get(f["key"].casefold(), folded.get(f"fill_{f['key']}".casefold()))
        if isinstance(v, str) and v.strip() and v.strip() != MARK:
            good[f["key"]] = v
        else:
            left.append(f["key"])
    return good, left


def _chosen(mark, key: str) -> bool:
    """Whether ``mark`` (True, or a set of tags) says the field ``key`` is marked when it is left unfilled (a workbook's
    name may be given with or without ``fill_``)."""
    if isinstance(mark, (set, frozenset, list, tuple)):
        wanted = {str(t).casefold() for t in mark}
        return key.casefold() in wanted or f"fill_{key}".casefold() in wanted
    return bool(mark)


def fill_file(data: bytes, ext: str, values: dict, mark=False) -> tuple[bytes, list[str], list[str]]:
    """``(file, filled, marked)``: the Word document or workbook with each unfilled field given a value in ``values`` (by tag,
    or by the ``fill_`` name) holding it, and, with ``mark``, each one still unfilled holding :data:`MARK` in red. ``mark``
    is True (every field left unfilled) or a set of tags (only those of them that are left unfilled after the write). What a
    field already holds is never written over. ``filled`` and ``marked`` are field keys."""
    flat = lib.office_flip   # noqa: F821
    if ext == "docx":
        wc = lib.word_controls   # noqa: F821
        zf = flat.open_zip(data)
        replace, filled, marked = {}, [], []
        for part in _word_parts(zf):
            xml = flat.xml_text(zf, part) or ""
            new, f, m = wc.write_fields(xml, values, mark=mark)
            if new != xml:
                replace[part] = new.encode("utf-8")
            filled += f
            marked += m
        out = flat.rewrite(data, replace) if replace else data
        return out, list(dict.fromkeys(filled)), [k for k in dict.fromkeys(marked) if k not in filled]
    if ext == "xlsx":
        states = file_fields(data, "xlsx") or []
        good, left = _sheet_values(data, values, states)
        marks = [k for k in left if _chosen(mark, k) and next(f["state"] for f in states if f["key"] == k) != "marked"]
        if not good and not marks:
            return data, [], []
        return lib.xlsx_fill.fill(data, good, mark=marks), list(good), marks   # noqa: F821
    if ext == "pptx":
        states = file_fields(data, "pptx") or []
        good, left = _slide_values(values, states)
        marks = [k for k in left if _chosen(mark, k) and next(f["state"] for f in states if f["key"] == k) != "marked"]
        if not good and not marks:
            return data, [], []
        return lib.pptx_fill.fill(data, good, mark=marks), list(good), marks   # noqa: F821
    return data, [], []


def _digest(words) -> str:
    return hashlib.sha1(" ".join(str(words or "").split()).encode("utf-8")).hexdigest()[:12]


def _prefilled_lines(doc: dict) -> dict[str, tuple[str, str, str]]:
    """``prefilled`` as ``{key: (source, digest, who)}``: a line is ``key<TAB>source`` and, for a Word field, ``<TAB>digest`` of the
    words Nova wrote (a line from before has none); a field a member filled from what it read has a fourth column, ``<TAB>who``,
    the member's own name (``source`` is then the documents it came from, or empty when it named none)."""
    out = {}
    for line in str((doc or {}).get("prefilled") or "").splitlines():
        key, _, rest = line.partition("\t")
        src, _, rest = rest.partition("\t")
        digest, _, who = rest.partition("\t")
        if key.strip():
            out[key.strip()] = (src.strip(), digest.strip(), who.strip())
    return out


def _prefilled_text(held: dict[str, tuple[str, str, str]]) -> str:
    return "\n".join(f"{k}\t{src}" + (f"\t{dg}" if dg or who else "") + (f"\t{who}" if who else "") for k, (src, dg, who) in held.items())


def prefilled_of(doc: dict) -> dict[str, str]:
    """The fields Nova filled when the document was made, by key, each with where its words came from (``prefilled``: a line
    ``key<TAB>source`` for each)."""
    return {k: src for k, (src, _, _) in _prefilled_lines(doc).items()}


def prefilled_by(doc: dict) -> dict[str, str]:
    """The fields a member filled from what it read, by key, each with the member's name (the fourth column of a ``prefilled``
    line). A field filled when the document was made, and one from before, are not in it."""
    return {k: who for k, (_, _, who) in _prefilled_lines(doc).items() if who}


def still_prefilled(doc: dict, data: bytes) -> dict[str, str]:
    """:func:`prefilled_of`, less the fields a person has changed since Nova filled them (a Word field holding other words than
    the ones Nova wrote, by the digest kept with the line): the fill-in form says "Filled from ..." only of what is still
    Nova's. A line with no digest (from before, or a workbook's) is kept."""
    now = lib.templates._held_words(data)   # noqa: F821
    return {k: src for k, (src, dg, _) in _prefilled_lines(doc).items() if not dg or _digest(now.get(k)) == dg}


def unmark_written(doc: dict, data: bytes, values: dict) -> str | None:
    """``prefilled`` once a person has written ``values`` (a fill-in, by tag): each field they gave words different from what the
    field held (what Nova filled) loses its mark. None when no mark is lost."""
    held = _prefilled_lines(doc)
    now = lib.templates._held_words(data)   # noqa: F821
    lost = [k for k in held if k in values and " ".join(str(values[k] or "").split())
            and " ".join(str(values[k]).split()) != now.get(k)]
    if not lost:
        return None
    return _prefilled_text({k: v for k, v in held.items() if k not in lost})


MAX_SOURCES = 12     # documents named for one field
SOURCE_CHARS = 80    # characters of one document's key or of a member's name


def _said(text, limit: int = SOURCE_CHARS) -> str:
    """One short line, with no tab and no ``[[`` or ``]]``, for a name kept in a ``prefilled`` line or said in a note."""
    return " ".join(str(text or "").replace("[", " ").replace("]", " ").split())[:limit].strip()


def _sources_of(value) -> list[str]:
    """The documents named for one field, as a list of short keys (a key, or a list of them), once each."""
    given = [value] if isinstance(value, str) else value if isinstance(value, (list, tuple)) else []
    return list(dict.fromkeys(k for k in (_said(x) for x in given) if k))[:MAX_SOURCES]


def _and(words: list[str]) -> str:
    """``DOC-12``, ``DOC-12 and DOC-31``, ``DOC-12, DOC-31 and DOC-40``."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def fill_document(hub, actor: dict, ref: str, doc: dict, values: dict, mark=False, run_id=None,
                  said: str = "Filled", source: str | dict = "", by: str = "") -> dict | None:
    """Fill a draft Document's own file (:func:`fill_file`), keep the new file as a new version of it, and say on it what was
    filled and what is marked, by field title. ``to_fill`` says whether any field is still unfilled. None when the document
    is not a draft, has no Word document or workbook, or nothing changed. ``mark``: True, or a set of tags (see :func:`fill_file`).
    With ``mark``, a field the template's definitions say a person answers (dms 66) is never written from ``values`` and is marked
    like an unknown, and its title is named after the marks in the history and in ``person`` of the answer (only when there is one).

    ``source`` is where the words came from: one text for every field this call fills (the fill-in form says "Filled from
    ..." beside each), or a dict by tag, ``{tag: [key, ...]}``, the documents each field was written from. With a dict, every
    field this call fills keeps a ``prefilled`` line naming ``by`` (the member who wrote it; the actor's name when none is
    given) and its documents, or none; the form says "Filled by <by> from DOC-12 and DOC-31" or "Written by <by>, no document
    named", and so does the document's history (``said`` is then not used). A line goes when a person changes the field's words."""
    if doc.get("status") != "draft":
        return None
    got = _file(hub, doc)
    if got is None:
        return None
    data, ext = got
    before = {f["key"]: f for f in file_fields(data, ext) or []}
    person = set()
    if mark:   # one that fills and marks what it cannot answer (a model): what the template says a person answers is not for it (dms 66)
        defs = definitions_of_document(hub, doc)
        person = {k for k, f in before.items() if f["state"] != "filled" and (d := definition_of(defs, k)) and d["by"] == "person"}
        if person:
            left_to = {_folded(k) for k in person}
            values = {k: v for k, v in (values or {}).items() if _folded(k) not in left_to}
            mark = mark if mark is True else set(mark) | person   # marked as an unknown is: the same path
    made, filled, marked = fill_file(data, ext, values, mark=mark)
    if made == data:
        return None
    att = doc["file"]
    new = hub.add_file(actor, "Document", made, att.get("name") or f"{hub.short_title(doc)}.{ext}",
                       {"docx": DOCX, "xlsx": XLSX, "pptx": PPTX}[ext])
    left = [f for f in file_fields(made, ext) or [] if f["state"] != "filled"]

    def titles(keys) -> str:
        return ", ".join(before[k]["title"] if k in before else k for k in keys)
    words = []
    by_field = isinstance(source, dict)
    who = _said(by) or _said((actor or {}).get("name") or (actor or {}).get("id")) or "Nova"
    named = {k: _sources_of(source.get(k)) for k in filled} if by_field else {}
    if filled and by_field:   # fields written from the same documents are said together, in the order they were filled
        for keys in dict.fromkeys(tuple(named[k]) for k in filled):
            group = titles([k for k in filled if tuple(named[k]) == keys])
            words.append(keylinks.join([f"Filled by {who} from ", keylinks.keyed(list(keys)), f": {group}."], "") if keys
                         else f"Written by {who}, no document named: {group}.")   # the keys are the ones named for the fields, marked as such
    elif filled:
        words.append(f"{said}: {titles(filled)}.")
    if marked:
        words.append(f"Marked {MARK} in red, for a person to write: {titles(marked)}.")
    for_person = [k for k in marked if k in person]   # of those, what the template says only a person answers
    if for_person:
        words.append(f"The template says a person answers: {titles(for_person)}.")
    more = {}
    if (source or by_field) and filled:   # where the words Nova wrote came from, for the form that asks for the rest
        held = _prefilled_lines(doc)
        written = lib.templates._held_words(made) if ext == "docx" else {}   # noqa: F821 - what Nova wrote, to tell a person's change
        held.update({k: ((_and(named[k]) if by_field else source), _digest(written[k]) if k in written else "", who if by_field else "")
                     for k in filled})
        more = {"prefilled": _prefilled_text(held)}
    comment, comment_links = keylinks.join(words)
    hub.update_record(actor, ref, {"file": new, "to_fill": bool(left), **more}, run_id=run_id, comment=comment,
                      comment_links=comment_links)
    return {"reference": ref, "filled": [before[k]["title"] if k in before else k for k in filled],
            "marked": [before[k]["title"] if k in before else k for k in marked], "left": len(left),
            **({"person": [before[k]["title"] for k in for_person]} if for_person else {})}


def fill_package(hub, actor: dict, pkg: str, values: dict, mark=False, run_id=None,
                 said: str = "Filled", source: str = "") -> dict:
    """Fill every draft document in the package from ``values`` (one map for all of them, by tag or ``fill_`` name), each as
    :func:`fill_document`. ``{documents: [what each said], filled: n, marked: n}``."""
    done = []
    for ref, doc in package_documents(hub, pkg):
        got = fill_document(hub, actor, ref, doc, values, mark=mark, run_id=run_id, said=said, source=source)
        if got:
            done.append({**got, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc)})
    return {"documents": done, "filled": sum(len(d["filled"]) for d in done),
            "marked": sum(len(d["marked"]) for d in done)}


def unfilled_fields(hub, pkg: str, required_only: bool = False) -> list[dict]:
    """What a person or a model is asked to fill in a package: each draft document with a field still to fill, by its key
    and title, with each such field's key, title and state. ``required_only``: as :func:`still_to_fill` has it."""
    return [{"document": hub.key_of(ref) or ref, "title": hub.short_title(doc),
             "fields": [{"key": f["key"], "title": f["title"], "state": f["state"]} for f in fields]}
            for ref, doc, fields in still_to_fill(hub, pkg, required_only) if doc.get("status") == "draft"]


# ------------------------------------------------------------------------------------------------------------- a chunk at a time
CHUNK_FIELDS = 30        # fields in one chunk
CHUNK_FIGURES = 12       # picture fields (for figures) in one chunk
CHUNK_CHARS = 24000      # characters of titles, context and guidance in one chunk
DIGEST_CHARS = 12000     # characters of the digest of what is filled
DIGEST_VALUE = 300       # characters of one value in the digest
DIGEST_OWN = 2000        # characters of one value of the document being filled, in the digest


def next_to_fill(hub, pkg: str, limit: int = CHUNK_FIELDS, max_chars: int = CHUNK_CHARS) -> dict | None:
    """The next chunk of a package to fill, for a person or a model that fills a long package a piece at a time; None when no
    field is left for it to fill. It comes from the first draft document of the package, in the order the package holds them, that
    has a field which is empty or still shows the template's guidance (a marked field is passed over, so each pass leaves
    fewer): its first fields, at most ``limit`` of them, while their titles, context, guidance and definition total at most
    ``max_chars`` (one field is always given). ``{document, key, title, fields: [{key, title, state, context, guidance,
    definition}], left, documents_left}``; ``context`` is the words around the field in the document; ``guidance`` is the
    text the field shows while unfilled, its placeholder (at most :data:`GUIDANCE_CHARS` characters, on one line), and is left
    out of a field that shows none, such as one that is empty (see :func:`file_fields`); ``left`` the fields to fill in the
    whole package and ``documents_left`` the documents that have any. The chunk's document also gives ``figures`` (at most
    :data:`CHUNK_FIGURES`), its picture fields for drawn figures that are empty or show their placeholder (:func:`file_figures`:
    ``{key, title, state, context, guidance}``), only when it has any. They are not among ``fields``: a figure is answered in a
    figure, not in words. They count in ``left`` and ``documents_left``, and a document with a figure still to answer and no field of
    words is given for its figures alone (``fields`` empty). A figure left unanswered is to be marked ``{REQUIRES INPUT}`` by
    whoever answers the chunk (:func:`fill_document` with the figures' keys in ``mark``), and a marked one is passed over, so a
    figure is never offered twice.

    **Definitions (dms 66).** When the template the package was made from holds a definitions workbook, a field it defines carries
    ``definition`` (:func:`described`: what goes in it, an example, its kind, limit, choices and source, each when given), which stays
    when the guidance is gone. A field it defines as answered by a person is left out of the chunk, ``left`` and
    ``documents_left``: ``person_left`` counts the fields of the whole package that a person answers and are not filled yet
    (marked ones too), and is in the answer only for a package that has definitions. A package whose template has no workbook
    gives what it always gave. The definitions are read from the template's own file: the caller has checked that the member it
    works for reaches the package."""
    chunk, left, documents, person = None, 0, 0, 0
    defs = definitions_of(hub, pkg)
    for ref, doc in package_documents(hub, pkg):
        if doc.get("status") != "draft":
            continue
        got = _file(hub, doc)
        every = [f for f in (file_fields(*got, context=True, guidance=True) if got else None) or [] if f["state"] != "filled"]
        figs = [f for f in every if f.get("figure")]   # picture fields for figures: answered in a figure, never in words
        every = [f for f in every if not f.get("figure")]
        mine = {f["key"]: d for f in every if (d := definition_of(defs, f["key"])) and d["by"] == "person"}
        person += len(mine)
        todo = [f for f in every if f["state"] in ("empty", "guidance") and f["key"] not in mine]
        figs = [f for f in figs if f["state"] in ("empty", "guidance")]   # one marked is passed over, as a field of words is
        if not todo and not figs:
            continue
        left += len(todo) + len(figs)
        documents += 1
        if chunk is None:
            fields, used = [], 0
            for f in todo:
                said = described(d) if (d := definition_of(defs, f["key"])) else {}
                used += len(f["title"]) + len(f.get("context") or "") + len(f.get("guidance") or "") + sum(len(v) for v in said.values())
                if fields and (len(fields) >= limit or used > max_chars):
                    break
                fields.append({"key": f["key"], "title": f["title"], "state": f["state"], "context": f.get("context") or "",
                               **({"guidance": f["guidance"]} if f.get("guidance") else {}), **({"definition": said} if said else {})})
            chunk = {"document": ref, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc), "fields": fields}
            if figs:
                chunk["figures"] = [{k: v for k, v in f.items() if k != "figure"} for f in figs[:CHUNK_FIGURES]]
    if chunk is None:
        return None
    return {**chunk, "left": left, "documents_left": documents, **({"person_left": person} if defs else {})}


def person_left(hub, pkg: str) -> int:
    """How many fields of the package's draft documents the template's definitions say a person answers and are not filled yet
    (empty, showing guidance or marked); 0 for a package with no definitions. :func:`next_to_fill` counts the same as
    ``person_left``, but gives nothing when no field is left for a model, so a caller that is told so asks this."""
    defs = definitions_of(hub, pkg)
    if not defs:
        return 0
    n = 0
    for ref, doc in package_documents(hub, pkg):
        if doc.get("status") == "draft":
            n += sum(1 for f in document_fields(hub, doc) or []
                     if f["state"] != "filled" and (d := definition_of(defs, f["key"])) and d["by"] == "person")
    return n


def _held(data: bytes, ext: str) -> dict[str, str]:
    """What each field of a Word document, workbook or presentation holds now, by key: only what has words of its own."""
    if ext == "docx":
        return lib.templates._held_words(data)   # noqa: F821
    if ext == "pptx":
        return lib.pptx_fill.field_words(data)   # noqa: F821
    return lib.xlsx_fill.field_words(data)   # noqa: F821


def _held_by_document(hub, pkg: str) -> list[tuple[str, dict, dict[str, str]]]:
    """Each document of a package that holds a filled field, in the package's order: ``(ref, record, {tag: its words on one line})``."""
    out = []
    for ref, doc in package_documents(hub, pkg):
        got = _file(hub, doc)
        try:
            held = _held(*got) if got else {}
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            held = {}
        held = {key: " ".join(str(words).split()) for key, words in held.items()}
        if held:
            out.append((ref, doc, held))
    return out


def _short(words: str, limit: int) -> str:
    return words[:limit] + ("…" if len(words) > limit else "")


def _digest_entries(hub, pkg: str, current: str | None, own_limit: int = DIGEST_OWN) -> tuple[list[tuple[int, str | None, str, str]], dict[str, str]]:
    """The lines of the package's digest in order, each ``(part, heading, line, ref of the document it is counted under)`` (part 0
    is the document being filled, 1 what the documents say alike, 2 the other documents; a heading is given once, before the
    first of its lines that is kept), and the key of each document that holds a filled field. A value of the document being
    filled is cut at ``own_limit`` characters."""
    docs = _held_by_document(hub, pkg)
    key = {ref: hub.key_of(ref) or ref for ref, _, _ in docs}
    holders: dict[str, list[tuple[str, str]]] = {}
    for ref, _, held in docs:
        for tag, words in held.items():
            holders.setdefault(tag, []).append((ref, words))
    alike = {tag for tag, got in holders.items() if len(got) > 1 and len({w for _, w in got}) == 1}

    def line(ref: str, tag: str, words: str, limit: int) -> str:
        other = next((r for r, w in holders[tag] if r != ref and w != words), None)
        return f"{tag}: {_short(words, limit)}" + (f" (differs from {key[other]})" if other else "")

    out, mine = [], set()
    for ref, doc, held in docs:
        if ref == current:
            mine = set(held)
            heading = f"## {_named(hub, ref, doc)} (the document being filled)"
            out += [(0, heading, line(ref, t, w, own_limit), ref) for t, w in held.items()]
    out += [(1, "## Said the same in more than one document", f"{t}: {_short(got[0][1], DIGEST_VALUE)}", got[0][0])
            for t, got in holders.items() if t in alike and t not in mine]
    for ref, doc, held in docs:
        if ref != current:
            out += [(2, f"## {_named(hub, ref, doc)}", line(ref, t, w, DIGEST_VALUE), ref) for t, w in held.items() if t not in alike]
    return out, key


def _digest_pick(entries: list, budget: int) -> list[bool]:
    """Which entries fit in ``budget`` characters: the document being filled in up to half of it; then, in order, the rest until
    a line does not fit (nothing after that line is kept; what the first part leaves of its half goes on to the rest)."""
    kept, size, own, shown, halted, own_full = [], 0, 0, set(), False, False
    for part, heading, text, _ in entries:
        add = text if heading in shown else f"{heading}\n{text}"
        cost = len(add) + (1 if size else 0)
        if part == 0:
            fits = not own_full and size + cost <= budget and own + cost <= budget // 2
            own_full = own_full or not fits
        else:
            fits = not halted and size + cost <= budget
            halted = halted or not fits
        kept.append(fits)
        if fits:
            shown.add(heading)
            size += cost
            own += cost if part == 0 else 0
    return kept


def package_digest(hub, pkg: str, cap: int = DIGEST_CHARS, current: str | None = None) -> str:
    """What the documents of a package say so far, so that what is written next agrees with it. A field that is empty, shows
    guidance or is marked is left out. In this order, as far as ``cap`` characters allow (cut at the end of a line):

    1. the document being filled, ``current`` (a document's ref): a line ``tag: value`` for each field it holds, each value up
       to :data:`DIGEST_OWN` characters (at most a quarter of ``cap``, and never under :data:`DIGEST_VALUE`, so that a small
       ``cap`` still holds some), in up to half of ``cap``;
    2. what the documents say alike: a tag that every document holding it gives the same words, said once (a tag that
       ``current`` holds is said in its own part);
    3. each other document that holds a filled field, in the package's order: a line with its key and title, then a line
       ``tag: value`` for each of its fields not said above, each value cut at :data:`DIGEST_VALUE` characters.

    A tag whose words differ between documents is given under each of them, with ``(differs from DOC-n)`` after it, naming the
    first other document that holds other words. When the digest is cut, its last line says what was left out: ``(left out: N
    fields of DOC-a, M fields of DOC-b)``. With no ``current`` the first part is empty. The same package gives the same digest."""
    entries, key = _digest_entries(hub, pkg, current, min(DIGEST_OWN, max(DIGEST_VALUE, cap // 4)))
    reserve = 0
    while True:
        kept = _digest_pick(entries, cap - reserve)
        left: dict[str, int] = {}
        for (_, _, _, ref), keep in zip(entries, kept):
            if not keep:
                left[ref] = left.get(ref, 0) + 1
        note = ("(left out: " + ", ".join(f"{n} field{'' if n == 1 else 's'} of {key[r]}" for r, n in left.items()) + ")") if left else ""
        if len(note) + 1 <= reserve or not left:
            break
        reserve = len(note) + 1
    if not any(kept):
        first = entries[0] if entries else None
        return (first[1] or first[2])[:cap] if first else ""
    out, shown = [], set()
    for (_, heading, text, _), keep in zip(entries, kept):
        if keep:
            out += [text] if heading in shown else [heading, text]
            shown.add(heading)
    return "\n".join(out + ([note] if note else []))


# ------------------------------------------------------------------------------------------------------------- actions
def _package(hub, run, params) -> str:
    ref = schema.ref_text(params.get("package")) or str(run.get("record") or "").strip()
    if "/" not in ref or not hub.is_a(ref.split("/", 1)[0], "DocumentPackage") or hub.records.read(*ref.split("/", 1)) is None:
        raise ValueError("Name the document package: DocumentPackage/<id>.")
    return ref


def _values(raw) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise ValueError("values is a JSON object keyed by each field's tag (or fill_ name).") from None
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("values is an object keyed by each field's tag (or fill_ name).")
    return {str(k): v for k, v in raw.items()}


def act_package_fields(engine, run, step, params, actor):
    """``dms.package-fields``: what is still to fill in a package (``package``, the run's record when not given): each draft
    document with a field still to fill, by its key and title, and each such field's key (its tag, or its ``fill_`` name
    without ``fill_``), title and state (empty, guidance, marked). ``next`` is true while a chunk is left to fill
    (:func:`next_to_fill`: a field that is empty or shows guidance; a marked one is not)."""
    hub = engine.hub
    pkg = _package(hub, run, params)
    docs = unfilled_fields(hub, pkg)
    n = sum(len(d["fields"]) for d in docs)
    return {"package": pkg, "documents": docs, "next": next_to_fill(hub, pkg) is not None,
            "summary": (f"{n} field(s) in {len(docs)} document(s) of {hub.key_of(pkg) or pkg} are still to fill."
                        if n else f"Every field of {hub.key_of(pkg) or pkg} is filled.")}


def act_fill_package(engine, run, step, params, actor):
    """``dms.fill-package``: fill the draft documents of a package (``package``, the run's record when not given) from
    ``values`` (one object for all of them, keyed by each field's tag or ``fill_`` name); with ``mark``, every field still
    unfilled after holds ``{REQUIRES INPUT}`` in red. What a field already holds is never written over. ``said`` leads what
    each document's history says was filled ("Filled by the review agent")."""
    hub = engine.hub
    pkg = _package(hub, run, params)
    got = fill_package(hub, actor, pkg, _values(params.get("values")), mark=params.get("mark") is True,
                       run_id=run.get("id"), said=str(params.get("said") or "Filled").strip()[:200] or "Filled")
    return {"package": pkg, **got,
            "summary": f"Filled {got['filled']} field(s) in {hub.key_of(pkg) or pkg}"
                       + (f"; {got['marked']} marked {MARK}." if got["marked"] else ".")}


ACTIONS = {"dms.package-fields": act_package_fields, "dms.fill-package": act_fill_package}
