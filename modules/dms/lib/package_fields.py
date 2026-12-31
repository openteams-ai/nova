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
marked for a person. A package whose template holds none works as before. Filling may also leave comments at fields
(dms 74: :func:`fill_document` with ``notes``): a Word comment at the field, a note on a workbook's cell. It may also add rows to
a Word table that is a list of items (:func:`fill_document` with ``rows``; ``word_rows.py`` finds such a table by its shape and copies
its last row), so that a list is not cut to the rows its template drew. Standard library only."""

import json
import re
import zipfile
from html import unescape

from nova import clock, filecomments, keylinks, schema, visibility
from nova.store import ASC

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
    """The definition of the field ``key`` (a Word tag, or a workbook name with or without ``fill_``) in ``defs`` (:func:`definitions_of`).
    A field of a row that was added to a table has that of the field it was made from."""
    if not defs:
        return None
    return defs.get(_folded(key)) or defs.get(_folded(lib.word_rows.added_to(key)))   # noqa: F821 - lib/word_rows.py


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
    A Word field that can take a figure under it (``word_figures.room``) also has ``figure``: True.
    With ``guidance``, each whose guidance can be read also has ``guidance``: the words it shows while unfilled, on one line
    and at most :data:`GUIDANCE_CHARS` characters (see :func:`trimmed`). A Word field's guidance is its placeholder, which is
    in the file only while the field shows it (state ``guidance``): once a field is empty, holds an answer or is marked, the
    placeholder is gone from the file and the key is left out. A workbook name's guidance is the input message of the data
    validation over its cells, so it is read in any state, when the cells have one. A presentation's ``fill_`` shape is a field
    (its key the name without ``fill_``; ``guidance`` is its alt text, or the placeholder it shows in square brackets; its context
    is its slide). None when the file is neither, or cannot be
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
                        if part == _word_parts(zf)[0] and lib.word_figures.takes(xml, c):   # noqa: F821
                            got["figure"] = True
                        st = wc.state(c)
                        if rank[st] > rank[got["state"]]:
                            got["state"] = st
                        if guidance and st == "guidance" and "guidance" not in got and (words := trimmed(unescape(c.shown))):
                            got["guidance"] = words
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


def _file(hub, doc: dict) -> tuple[bytes, str] | None:
    att = doc.get("file") if isinstance(doc.get("file"), dict) else None
    if not att or not att.get("blob"):
        return None
    ext = _ext(att)
    if ext not in ("docx", "xlsx", "pptx"):
        return None
    got = hub.db.get_file(att["blob"])
    return (got[0], ext) if got is not None else None


def document_file(hub, doc: dict) -> tuple[bytes, str] | None:
    """``(a Document's own file as bytes, its extension)``, for a Word document, workbook or presentation it holds; None
    otherwise. It does not ask who reads: the caller has already answered that."""
    return _file(hub, doc)


def document_fields(hub, doc: dict) -> list[dict] | None:
    """:func:`file_fields` of a Document's own file; None when it has no Word document or workbook that can be read."""
    got = _file(hub, doc)
    return file_fields(*got) if got else None


def has_unfilled(hub, doc: dict) -> bool:
    """Whether a Document's own file (Word, workbook or presentation) has a field still to fill, read from the file as it is
    now, however it came to hold what it holds."""
    return any(f["state"] != "filled" for f in document_fields(hub, doc) or [])


def package_documents(hub, pkg: str) -> list[tuple[str, dict]]:
    """The documents a package holds, nearest first: ``(ref, record)``."""
    refs = [r for r in hub.package_contents(pkg) if hub.is_a(r.split("/", 1)[0], "Document")]
    return [(r, d) for r in refs if (d := hub.records.read(*r.split("/", 1))) is not None]


def counted_documents(hub, pkg: str) -> list[tuple[str, dict]]:
    """The documents a package is judged by: all it holds but those marked as intentionally left blank (dms 84), which have no
    field to fill, no limit to keep and no part in what is sent."""
    return [(r, d) for r, d in package_documents(hub, pkg) if not lib.left_blank.is_blank(d)]   # noqa: F821


def shared_documents(hub, pkg: str) -> list[tuple[str, dict]]:
    """The documents of a package that its own work reads, fills, counts and writes about: all it holds but those that fewer may see
    than the package itself, by a limit (``Hub.kept_closer``; dms 112). What an agent is given for a package, and what is written on it
    (a score, a comment, a count), is there for everybody who opens it. A document that is limited is for the people on its
    limit to fill in; the package is still judged by it (:func:`counted_documents`)."""
    every = package_documents(hub, pkg)
    closer = hub.kept_closer([r for r, _ in every], pkg)
    return [(r, d) for r, d in every if r not in closer]


def shared_counted(hub, pkg: str) -> list[tuple[str, dict]]:
    """Those of :func:`shared_documents` that are not intentionally left blank."""
    return [(r, d) for r, d in shared_documents(hub, pkg) if not lib.left_blank.is_blank(d)]   # noqa: F821


def still_to_fill(hub, pkg: str, required_only: bool = False, shared: bool = False) -> list[tuple[str, dict, list[dict]]]:
    """Each document in the package with a field still to fill, and those fields: ``(ref, record, [field])``; none of a document
    marked as intentionally left blank. With
    ``required_only``, a field its template defines as not required is left out (one with no definition, or no definitions at
    all, is still counted: it is required, as every field is without one). ``shared``: only of :func:`shared_documents`."""
    out = []
    defs = definitions_of(hub, pkg) if required_only else {}
    for ref, doc in (shared_counted if shared else counted_documents)(hub, pkg):
        left = [f for f in document_fields(hub, doc) or [] if f["state"] != "filled"
                and not (defs and (d := definition_of(defs, f["key"])) and not d["required"])]
        if left:
            out.append((ref, doc, left))
    return out


def _named(hub, ref: str, doc: dict) -> str:
    key, title = hub.key_of(ref), hub.short_title(doc)
    return f"{key} {title}" if key and key not in title else (title or key or ref)


def told_to(hub, member: dict | None):
    """Which records the words made for ``member`` may name, as a function of a reference: those they may be told of
    (``Hub.may_know_of``), as ``Hub.package_told`` asks of the package a record is in. No member, or automation, is none:
    whoever reads those words later is not known. What a package is refused or warned for is said through it: a document it
    does not answer yes for is not named, nor counted, nor is a field of it; :data:`UNNAMED` says that there is one."""
    if not (member and member.get("id")):
        return lambda ref: False
    reach = hub.reach(member)
    return lambda ref: hub.may_know_of(member, ref, reach)


UNNAMED = "documents it holds that are not named here, as they may not be open to you"


def said_too(hub, member: dict | None, pkg: str, refs, alone: bool = False) -> bool:
    """Whether words made for ``member`` say that there are others (:data:`UNNAMED`) among ``refs``, the documents of ``pkg`` they are not
    told of: not for those that a limit keeps from them, which are not there for them (``visibility.unsaid``). ``alone``: nothing else is wrong,
    and the package is refused for these: a refusal gives its reason, in the same words however many they are."""
    refs = list(refs)
    return bool(refs) and (alone or bool(set(refs) - visibility.unsaid(hub, member, refs, pkg)))


def package_called(hub, pkg: str, told) -> str:
    """What a package is called in the words that say what holds it back: its key, else its title, or "this package" to one
    who may not be told of it (``told``: :func:`told_to`)."""
    if not told(pkg):
        return "this package"
    return hub.key_of(pkg) or hub.short_title(hub.records.read(*pkg.split("/", 1)) or {}) or pkg


LISTED = 12   # unfilled fields a refusal names, one by one: past this it says how many more there are


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def refusal(hub, pkg: str, left: list, listed: int = LISTED, member: dict | None = None, alone: bool = True) -> str:
    """Why a package whose every field is required does not go on, as one sentence and a list: how many fields in how many
    documents are not filled in, then each document by its key and title with its unfilled fields by title (and how each is
    unfilled), one document after another. A list past ``listed`` fields ends "and N more", never cut mid-word. In words for
    ``member``: a document they may not be told of is not named or counted (:func:`told_to`). ``alone``: as :func:`said_too` has it; ""
    when that leaves nothing to say."""
    told = told_to(hub, member)
    must = f"Every field of every document in {package_called(hub, pkg, told)} must be filled before it goes on, and "
    then = "Write them in the office editor (Edit), or with Fill in its fields on each document's page, then try again."
    left, every = [row for row in left if told(row[0])], left
    if not left:
        return f"{must}some are not, in {UNNAMED}. {then}" if said_too(hub, member, pkg, {r for r, _, _ in every}, alone) else ""
    n = sum(len(fields) for _, _, fields in left)
    room, parts = listed, []
    for ref, doc, fields in left:
        shown = fields[:max(room, 0)]
        room -= len(shown)
        if shown:
            parts.append(_joined([f"{f['title']} ({HOW[f['state']]})" for f in shown]) + f" in {_named(hub, ref, doc)}")
    more = n - (listed - max(room, 0))
    docs = "; ".join(parts) + (f"; and {more} more field{'' if more == 1 else 's'}" if more > 0 else "")
    others = f"Others are not either, in {UNNAMED}. " if said_too(hub, member, pkg, {r for r, _, _ in every} - {r for r, _, _ in left}) else ""
    return (f"{must}{n} field{'' if n == 1 else 's'} in {len(left)} document{'' if len(left) == 1 else 's'} "
            f"{'is' if n == 1 else 'are'} not filled in: {docs}. {others}{then}")


def check_package_filled(record: dict, hub, record_type=None, member=None) -> list[str]:
    """dms.package-filled, on the moves that send a package for review, approve it and release it: a package that says every
    field is required (``every_field_required``) goes on only once no document in it has a field that is empty, still
    shows the template's guidance, or holds :data:`MARK`; a field its template defines as not required is not asked (dms 66). One
    that does not say so is not asked (dms-still-to-fill warns). ``member``: whom its words are for (:func:`told_to`)."""
    if not record.get("id"):
        return []
    rtype = getattr(record_type, "id", None) or record.get("resourceType") or "DocumentPackage"
    fields, limits, _ = refused_for(hub, {**record, "resourceType": rtype}, member)
    return [schema.Sentence(words) for words in (fields, limits) if words]   # dms 58: a package over its limits


def refused_for(hub, record: dict, member: dict | None = None) -> tuple[str, str, list[str]]:
    """``(the fields, the limits, notes)``: why a package does not go on, in words for ``member``: the fields it requires and has not
    (:func:`refusal`), and what is over one of its limits (:func:`limits_refusal`), each "" when it is not; ``notes`` as :func:`limit_problems`
    has them. What a limit on seeing keeps from the member is the reason only when there is no other."""
    pkg = f"{record.get('resourceType') or 'DocumentPackage'}/{record['id']}"
    left = still_to_fill(hub, pkg, required_only=True) if record.get("every_field_required") else []
    fields = limits = ""
    for alone in (False, True):
        problems, notes = limit_problems(hub, record, member, alone) if record.get("limits") else ([], [])
        fields = refusal(hub, pkg, left, member=member, alone=alone) if left else ""
        limits = limits_refusal(hub, pkg, problems, member) if problems else ""
        if fields or limits or not visibility.unsaid(hub, member, [r for r, _ in counted_documents(hub, pkg)], pkg):
            break
    return fields, limits, notes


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
            hit = asked.get(_folded(tag)) or asked.get(_folded(lib.word_rows.added_to(tag)))   # noqa: F821 - a row that was added is held to its column's
            if hit and (n := _word_count(words)) > hit[1]:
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
    from nova.integrations import convert
    if not convert.convert_url():
        return None
    pdf = convert.convert(data, ext, "pdf")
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
                         f"(the office editor may be busy, or not set up)")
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


def limit_problems(hub, record: dict, member: dict | None = None, alone: bool = False, shared: bool = False) -> tuple[list[str], list[str]]:
    """``(problems, notes)`` of a package against its ``limits``: ``problems`` are what is over a limit, each in words naming
    the document by its key and title and a field by its title (a field or a section with more words than its most, a
    document with more pages than its most, a Word document whose font, size or margins are not the ones asked for);
    ``notes`` are what could not be checked (the pages, when the office editor cannot make the PDF). Both are empty for a
    package with no limits. In words for ``member``: what is wrong in the documents they may not be told of is one line that names
    none of them (:func:`told_to`), and those a limit keeps from them have a line only when they are the one reason there is (``alone``).
    ``shared``: only of :func:`shared_documents`, for words that are kept on the package."""
    limits = record.get("limits") if isinstance(record.get("limits"), dict) else None
    if not limits or not record.get("id"):
        return [], []
    rtype = record.get("resourceType") or "DocumentPackage"
    pkg = f"{rtype}/{record['id']}"
    docs, told = (shared_counted if shared else counted_documents)(hub, pkg), told_to(hub, member)
    problems, notes = _limits_of(hub, [d for d in docs if told(d[0])], limits)
    apart = [d for d in docs if not told(d[0])]
    unsaid = visibility.unsaid(hub, member, [r for r, _ in apart], pkg)
    more, unchecked = _limits_of(hub, [d for d in apart if d[0] not in unsaid], limits)
    if alone and unsaid and not problems and not more:
        more = _limits_of(hub, [d for d in apart if d[0] in unsaid], limits)[0]
    return (problems + ([f"Something is over a limit in {UNNAMED}"] if more else []),
            notes + ([f"pages not checked in {UNNAMED}"] if unchecked else []))


def _limits_of(hub, docs: list, limits: dict) -> tuple[list[str], list[str]]:
    """:func:`limit_problems` of these documents, each named."""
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


def limits_refusal(hub, pkg: str, problems: list[str], member: dict | None = None) -> str:
    """Why a package over its limits does not go on, in words for ``member`` (``problems``: :func:`limit_problems` for them)."""
    name = schema.sentence(package_called(hub, pkg, told_to(hub, member)))
    n = len(problems)
    return (f"{name} is over its limits and does not go on: {n} thing{'' if n == 1 else 's'} to put right. "
            + "; ".join(problems) + ". Change the documents in the office editor (Edit), then try again.")


# ------------------------------------------------------------------------------------------------------------- filling
def _sheet_values(data: bytes, values: dict, states: list, over=()) -> tuple[dict, list[str]]:
    """The values a workbook can take, of those given for its unfilled fields (by the name without ``fill_``, or the full
    name; a value of the wrong kind is left out), and the fields still unfilled after."""
    xf = lib.xlsx_fill   # noqa: F821
    folded = {str(k).casefold(): v for k, v in (values or {}).items()}
    book = xf.Book(lib.office_flip.template_to_document(data, "xltx")[0])   # noqa: F821
    good, left = {}, []
    for f in states:
        if f["state"] == "filled" and f["key"] not in over:
            continue
        v = folded.get(f["key"].casefold(), folded.get(f"fill_{f['key']}".casefold()))
        if v not in (None, "", []) and v != MARK:
            try:
                xf.plan(book, {f["key"]: v})
                good[f["key"]] = v
                continue
            except ValueError:
                pass
        if f["state"] != "filled":
            left.append(f["key"])
    return good, left


def _slide_values(values: dict, states: list, over=()) -> tuple[dict, list[str]]:
    """The values a presentation can take, of those given for its unfilled fields (by the name without ``fill_``, or the full
    name) and for the filled ones ``over`` names, and the fields still unfilled after."""
    folded = {str(k).casefold(): v for k, v in (values or {}).items()}
    good, left = {}, []
    for f in states:
        if f["state"] == "filled" and f["key"] not in over:
            continue
        v = folded.get(f["key"].casefold(), folded.get(f"fill_{f['key']}".casefold()))
        if isinstance(v, str) and v.strip() and v.strip() != MARK:
            good[f["key"]] = v
        elif f["state"] != "filled":
            left.append(f["key"])
    return good, left


def _chosen(mark, key: str) -> bool:
    """Whether ``mark`` (True, or a set of tags) says the field ``key`` is marked when it is left unfilled (a workbook's
    name may be given with or without ``fill_``)."""
    if isinstance(mark, (set, frozenset, list, tuple)):
        wanted = {str(t).casefold() for t in mark}
        return key.casefold() in wanted or f"fill_{key}".casefold() in wanted
    return bool(mark)


def fill_file(data: bytes, ext: str, values: dict, mark=False, over=(), bold: bool = False) -> tuple[bytes, list[str], list[str]]:
    """``(file, filled, marked)``: the Word document or workbook with each unfilled field given a value in ``values`` (by tag,
    or by the ``fill_`` name) holding it, and, with ``mark``, each one still unfilled holding :data:`MARK` in red. ``mark``
    is True (every field left unfilled) or a set of tags (only those of them that are left unfilled after the write). What a
    field already holds is never written over, but for the keys in ``over`` (dms 85): a caller that knows whose words they
    are says so. A figure under such a field stays. ``filled`` and ``marked`` are field keys.

    ``bold`` says that ``values`` are what an agent or a person answered: their ``**words**`` are bold in a rich-text field of a
    Word document, and the marks are left off everywhere else (dms 122). Without it every value is written as it stands."""
    if bold and ext != "docx":
        values = {k: lib.word_controls.plain_words(v) if isinstance(v, str) else v for k, v in (values or {}).items()}   # noqa: F821
    flat = lib.office_flip   # noqa: F821
    if ext == "docx":
        wc = lib.word_controls   # noqa: F821
        zf = flat.open_zip(data)
        replace, filled, marked = {}, [], []
        lists = wc.list_styles(flat.xml_text(zf, "word/styles.xml") or "")
        for part in _word_parts(zf):
            xml = flat.xml_text(zf, part) or ""
            new, f, m = wc.write_fields(xml, values, mark=mark, over=over, bold=bold, lists=lists)
            if new != xml:
                replace[part] = new.encode("utf-8")
            filled += f
            marked += m
        out = flat.rewrite(data, replace) if replace else data
        wf = lib.word_figures   # noqa: F821
        out = wf.tidy(wf.strip(out, [k for k in filled if k not in over])) if replace else out   # a field given words loses its figures; a mark does not
        return out, list(dict.fromkeys(filled)), [k for k in dict.fromkeys(marked) if k not in filled]
    if ext == "xlsx":
        states = file_fields(data, "xlsx") or []
        good, left = _sheet_values(data, values, states, over)
        marks = [k for k in left if _chosen(mark, k) and next(f["state"] for f in states if f["key"] == k) != "marked"]
        if not good and not marks:
            return data, [], []
        return lib.xlsx_fill.fill(data, good, mark=marks), list(good), marks   # noqa: F821
    if ext == "pptx":
        states = file_fields(data, "pptx") or []
        good, left = _slide_values(values, states, over)
        marks = [k for k in left if _chosen(mark, k) and next(f["state"] for f in states if f["key"] == k) != "marked"]
        if not good and not marks:
            return data, [], []
        return lib.pptx_fill.fill(data, good, mark=marks), list(good), marks   # noqa: F821
    return data, [], []


def held_words(data: bytes, ext: str) -> dict[str, str]:
    """What each filled field of a file holds now (its words, a line for each paragraph, by key): a field that is empty, shows the
    template's guidance or is marked {REQUIRES INPUT} is left out."""
    try:
        if ext == "docx":
            return lib.templates._held_words(data)   # noqa: F821
        words = lib.xlsx_fill.field_words(data) if ext == "xlsx" else lib.pptx_fill.field_words(data, lines=True)   # noqa: F821
        filled = {f["key"] for f in file_fields(data, ext) or [] if f["state"] == "filled"}
        return {k: lib.word_controls.kept_lines(w) for k, w in words.items() if k in filled}   # noqa: F821
    except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):   # noqa: F821
        return {}


def nova_writes(hub, ref: str) -> dict[str, dict]:
    """The latest write by which Nova filled each field of a document from sources, by key: ``{"from", "by", "blob"}``,
    ``blob`` being the file that write made. Read from the document's history (the ``wrote`` of its ``record.updated``
    events): nothing of it is kept on the record."""
    out = {}
    for e in hub.db.events.find({"action": "record.updated", "subject": {"$in": hub.refs_of(ref)},
                                 "data.wrote": {"$exists": True}}, sort=[("seq", ASC)]):
        wrote = e["data"]["wrote"]
        for key, said in (wrote.get("fields") or {}).items():
            out[key] = {"from": said.get("from") or "", "by": said.get("by") or "", "blob": wrote.get("blob") or ""}
    return out


def still_filled(hub, ref: str, doc: dict) -> dict[str, dict]:
    """:func:`nova_writes`, less the fields that no longer hold the words that write put there (a person has changed
    them): what the fill-in form says "Filled from ..." of. Each is ``{"from", "by"}``."""
    got = _file(hub, doc)
    writes = nova_writes(hub, ref) if got else {}
    if not writes:
        return {}
    now = held_words(*got)
    then: dict[str, dict] = {}
    out = {}
    for key, said in writes.items():
        blob = said["blob"]
        if blob not in then:
            file = hub.db.get_file(blob)
            then[blob] = held_words(file[0], got[1]) if file else {}
        if key in now and then[blob].get(key) == now[key]:
            out[key] = {"from": said["from"], "by": said["by"]}
    return out


MAX_SOURCES = 12     # documents named for one field
SOURCE_CHARS = 80    # characters of one document's key or of a member's name


def _said(text, limit: int = SOURCE_CHARS) -> str:
    """One short line, with no tab and no ``[[`` or ``]]``, for a name kept in the history or said in a note."""
    return " ".join(str(text or "").replace("[", " ").replace("]", " ").split())[:limit].strip()


def _sources_of(value) -> list[str]:
    """The documents named for one field, as a list of short keys (a key, or a list of them), once each."""
    given = [value] if isinstance(value, str) else value if isinstance(value, (list, tuple)) else []
    return list(dict.fromkeys(k for k in (_said(x) for x in given) if k))[:MAX_SOURCES]


def _and(words: list[str]) -> str:
    """``DOC-12``, ``DOC-12 and DOC-31``, ``DOC-12, DOC-31 and DOC-40``."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


# ------------------------------------------------------------------------------------------------------------ comments
def _note_field(key, fields: dict, ext: str) -> str | None:
    """The field of ``fields`` a note names by ``key``: by its own key, else ignoring case, and a workbook's name or a
    presentation's shape with or without ``fill_``; None when the file has no such field."""
    key = str(key or "").strip()
    if key in fields:
        return key
    plain = (lambda t: t.casefold()) if ext == "docx" else _folded
    return next((k for k in fields if plain(k) == plain(key)), None)


def _comment_text(words: str, others: list[str]) -> str:
    """A comment's words, with a last line naming the other fields it is about (at most :data:`LISTED`, then how many
    more); the words are cut, never that line, when both do not fit one comment."""
    words = filecomments.clean(words)   # noqa: F821
    if not words or not others:
        return words
    more = len(others) - LISTED
    also = "Also: " + ", ".join(others[:LISTED]) + (f" and {more} more" if more > 0 else "")
    also = also[:filecomments.MAX_WORDS // 2]   # noqa: F821
    return words[:filecomments.MAX_WORDS - len(also) - 1].rstrip() + "\n" + also   # noqa: F821


def _asked(note, fields: dict, ext: str) -> tuple[list[str], str]:
    """The fields of the file a note names, once each and in its order, and its words."""
    if not isinstance(note, dict):
        return [], ""
    keys = note.get("keys")
    keys = [keys] if isinstance(keys, str) else keys if isinstance(keys, (list, tuple)) else []
    found = list(dict.fromkeys(k for k in (_note_field(x, fields, ext) for x in keys) if k))
    return found, filecomments.clean(note.get("text"))   # noqa: F821


def _word_notes(data: bytes, asked: list, by: str, when: str) -> tuple[bytes, int, list[int], list[dict]]:
    """``(file, comments added, the places in ``asked`` that could not be placed, the keys)`` of a Word document: each of
    ``asked`` (``(fields, words, titles by field)``) a comment at the first of its fields that can hold one. The keys are
    ``{"key": the comment's, "keys": [the note's fields]}`` of each comment added."""
    flat, wc = lib.office_flip, lib.word_controls   # noqa: F821
    zf = flat.open_zip(data)
    main = flat.main_part(zf, "word/document.xml")
    if main != "word/document.xml":
        return data, 0, list(range(len(asked))), []
    xml = flat.xml_text(zf, main) or ""
    controls = wc.scan(xml)
    placed, lost = [], []   # (control's place among the controls, words, the note's fields)
    for i, (keys, words, titles) in enumerate(asked):
        got = next(((c, k) for k in keys for c in controls
                    if wc.is_field(c) and c.tag == k and wc.add_comment(xml, c, 0) is not None), None)
        if got is None or not words:
            lost.append(i)
            continue
        c, key = got
        placed.append((c.index, _comment_text(words, [titles[k] for k in keys if k != key]), keys))
    if not placed:
        return data, 0, lost, []
    initials = "".join(w[0] for w in by.split()[:2]).upper()
    changed, ids = filecomments.docx_comments(zf, by, initials, when, [t for _, t, _ in placed])   # noqa: F821
    for (index, _, _), cid in zip(placed, ids):
        xml = wc.add_comment(xml, wc.scan(xml)[index], cid)   # a mark adds no control, so each keeps its place
    changed[main] = xml.encode("utf-8")
    made = filecomments.rewrite(data, changed)   # noqa: F821
    got = [{"key": key, "keys": keys} for key, (_, _, keys) in zip(filecomments.keys_of(made, ids), placed) if key]   # noqa: F821
    return made, len(placed), lost, got


def _sheet_notes(data: bytes, asked: list, by: str) -> tuple[bytes, int, list[int]]:
    """:func:`_word_notes` of a workbook: a note on the first cell of the first of a note's fields whose cell has none, or only Nova's
    mark: that note is written again by ``by``, the mark and then the words. Two of ``asked`` that fall on one cell are one note there."""
    xf, fc = lib.xlsx_fill, filecomments   # noqa: F821
    cells: dict[str, tuple[str, str]] = {}
    for fd in xf.Book(data).fields:
        if not fd.problem and fd.rect:
            cells.setdefault(fd.alias, (fd.part, xf.cell_ref(fd.rect[0], fd.rect[1])))
    held = fc.cell_notes(data, [part for part, _ in cells.values()])
    taken = {cell for cell, words in held.items() if not (words.startswith(MARK) and "\n" not in words.strip())}
    mine: dict[tuple[str, str], str] = {}
    at, lost = {}, []
    for i, (keys, words, titles) in enumerate(asked):
        for key in keys:
            cell = cells.get(key)
            if cell is None or cell in taken or not words:
                continue
            text = _comment_text(words, [titles[k] for k in keys if k != key])
            if cell in mine:
                text = f"{mine[cell]}\n\n{text}"
                if len(text) > fc.MAX_WORDS:
                    continue
            mine[cell], at[i] = text, cell
            break
        else:
            lost.append(i)
    if not mine:
        return data, 0, lost
    data = fc.reword_notes(data, {cell: "" for cell in mine if cell in held})
    made, skipped = fc.add_cell_notes(data, [(*cell, f"{held[cell].strip()}\n{text}" if cell in held else text) for cell, text in mine.items()], by)
    lost += [i for i, cell in at.items() if cell in skipped]
    return made, len(mine) - len(skipped), sorted(lost)


def _write_notes(data: bytes, ext: str, notes: list, fields: dict, by: str) -> tuple[bytes, int, list, list[dict]]:
    """``(file, comments added, the notes not placed, the Word comments' keys)``: ``notes`` (``{"keys": [...], "text": words}``) written into the
    file as comments by ``by``. ``fields``: the file's own, by key (:func:`file_fields`). A presentation takes none."""
    titles = {k: f["title"] for k, f in fields.items()}
    asked = [(*_asked(n, fields, ext), titles) for n in notes]
    flat = lib.office_flip   # noqa: F821
    keys: list[dict] = []   # a workbook's notes have no key a reply can go to
    try:
        if ext == "docx":
            made, added, lost, keys = _word_notes(data, asked, by, clock.real().strftime("%Y-%m-%dT%H:%M:%S"))
        elif ext == "xlsx":
            made, added, lost = _sheet_notes(data, asked, by)
        else:
            return data, 0, list(notes), []
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):
        return data, 0, list(notes), []
    return made, added, [notes[i] for i in lost], keys


def _person_note(keys: list[str]) -> dict:
    """The one comment on the fields the template says a person answers."""
    return {"keys": keys, "text": f"The template says a person answers {'this field' if len(keys) == 1 else 'these fields'}."}


# ------------------------------------------------------------------------------------------------------------ rows
MOST_ROWS = 20       # rows of items one table may be let grow to, when its fields' definitions give no number
HEADING_CHARS = 60   # characters of one column's heading


def _growing(data: bytes, ext: str, defs: dict) -> list[dict]:
    """The tables of a Word file that can take more rows (``word_rows.lists``): ``{"name", "columns", "rows", "more", "at", "width"}`` each.
    ``name`` is the tag of the first field in its last row, by which the table is called; ``columns`` the headings over the fields that
    are not a person's; ``rows`` the tags of those fields, a list for each row; ``more`` how many rows it may still take: up to the number
    a definition of one of its fields gives, else :data:`MOST_ROWS` in all; ``at`` the place of each of those fields among the row's, which has ``width`` of them.
    A table that has grown once is not one: its new rows are fields like any other, and a later answer never adds them again."""
    if ext != "docx":
        return []
    try:
        found = lib.word_rows.lists(lib.word_write.main_xml(data))   # noqa: F821
    except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):   # noqa: F821
        return []
    out = []
    for t in found:
        if any(lib.word_rows.added_to(tag) for row in t["rows"] for tag in row):   # noqa: F821
            continue
        its = [definition_of(defs, tag) or {} for tag in t["rows"][-1]]
        at = [i for i, d in enumerate(its) if d.get("by") != "person"]
        more = min([n for d in its if (n := (d.get("limit") or {}).get("rows"))] or [MOST_ROWS]) - len(t["rows"])
        if at and more > 0:
            out.append({"name": t["rows"][-1][at[0]], "columns": [trimmed(t["columns"][i], HEADING_CHARS) for i in at],
                        "rows": [[row[i] for i in at] for row in t["rows"]], "more": more, "at": at, "width": len(its)})
    return out


def _shown_growing(data: bytes, ext: str, defs: dict, todo, shown) -> list[dict]:
    """:func:`_growing`, those with a field in ``shown``, the fields of a chunk. One with a field among ``todo`` (all that are to fill in the
    document) that the chunk does not show has ``later``: True, for it takes its new rows with the chunk that shows the last of it."""
    out, todo, shown = [], set(todo), set(shown)
    for t in _growing(data, ext, defs):
        mine = {tag for row in t["rows"] for tag in row}
        if mine & shown:
            out.append({**t, **({"later": True} if mine & todo - shown else {})})
    return out


def tables_shown(hub, doc: dict, shown) -> list[dict]:
    """The tables of a draft document that can take more rows and have a field among ``shown``, the tags of a chunk: what
    :func:`next_to_fill` gives as the chunk's ``tables``, worked out again."""
    got = _file(hub, doc)
    if got is None:
        return []
    defs = definitions_of_document(hub, doc)
    todo = [f["key"] for f in file_fields(*got) or [] if f["state"] in ("empty", "guidance") and (definition_of(defs, f["key"]) or {}).get("by") != "person"]
    return _shown_growing(*got, defs, todo, shown)


def table_words(tables: list[dict]) -> list[str]:
    """What a model is told of ``tables`` (a chunk's), a line for each: ``task_2: Task | Months (2 rows; at most 18 more)``."""
    return [f"{t['name']}: {' | '.join(t['columns'])} ({len(t['rows'])} row{'' if len(t['rows']) == 1 else 's'}; "
            + ("the rest of it is shown later, and takes new rows then)" if t.get("later") else f"at most {t['more']} more)") for t in tables]


def sort_rows(hub, doc: dict, tables: list[dict], rows: list, values: dict) -> tuple[list[dict], list[tuple[dict, str]]]:
    """``(the rows that can be added, [(a row that is wrong, why)])`` of ``rows``, each ``{"table": its name, "cells": [words, ...]}`` with
    anything else the caller keeps on it. ``tables`` are the chunk's (:func:`next_to_fill`, :func:`tables_shown`) and ``values`` the answers
    given with the rows, by tag. A row is wrong when no such table takes rows now, when its cells are not as many as the table's columns,
    when none has words, when a cell does not fit its column's definition, when it says what another row of the table says, when the table
    has a row nobody has filled, and when it is one too many. ``why`` follows "the row". Nothing is written and nothing raised."""
    by_name = {t["name"].casefold(): t for t in tables}
    defs = definitions_of_document(hub, doc)
    got = _file(hub, doc)
    held = {**(held_words(*got) if got else {}), **{k: v for k, v in (values or {}).items() if str(v or "").strip()}}
    plain = lib.word_controls.plain_words   # noqa: F821
    alike = lambda cells: tuple(" ".join(plain(c or "").split()).casefold() for c in cells)   # noqa: E731
    have = {name: [alike(held.get(tag) for tag in row) for row in t["rows"]] for name, t in by_name.items()}
    good, bad, added = [], [], {}
    for row in rows:
        name, cells = str(row.get("table") or "").strip().casefold(), list(row.get("cells") or [])
        t = by_name.get(name)
        if t is None:
            bad.append((row, "is for no table that takes more rows here"))
            continue
        width = len(t["columns"])
        if len(cells) == width + 1 and not str(cells[-1] or "").strip():
            cells = cells[:-1]   # a bar at the end of the line
        misfit = next((p for c, tag, title in zip(cells, t["rows"][-1], t["columns"]) if (d := definition_of(defs, tag))
                       for p in lib.field_definitions.value_problems({**d, "tag": title}, c)), "")   # noqa: F821
        if t.get("later"):
            why = "is for a table whose other rows are shown later: give it then"
        elif len(cells) != width:
            why = f"has {len(cells)} cell{'' if len(cells) == 1 else 's'}, and the table has {width}: {' | '.join(t['columns'])}"
        elif not any(alike(cells)):
            why = "has no words"
        elif misfit:
            why = f"does not fit: {misfit}"
        elif alike(cells) in have[name]:
            why = "says what another row of the table says"
        elif any(not any(r) for r in have[name]):
            why = "is one more in a table that still has an empty row: fill that one first"
        elif added.get(name, 0) >= t["more"]:
            why = f"is one too many: the table takes at most {t['more']} more"
        else:
            added[name] = added.get(name, 0) + 1
            have[name].append(alike(cells))
            good.append({**row, "table": t["name"], "cells": cells})
            continue
        bad.append((row, why))
    return good, bad


def _add_rows(data: bytes, ext: str, defs: dict, rows: list, bold: bool = False) -> tuple[bytes, list[dict], list[tuple[dict, str]]]:
    """``(file, the rows added, [(a row not added, why)])``: ``rows`` (as :func:`sort_rows` answers them) added to the tables of a Word file,
    each table's after its last row, in the order given. A row added has ``tags``, its fields', and ``empty``, those of them that were given
    no words and are marked, a person's column among them."""
    tables = {t["name"]: t for t in _growing(data, ext, defs)}
    done, left, after = [], [], {}

    def change(xml, ctx, note_styles):
        for row in rows:
            t = tables.get(row["table"])
            if t is None or len(row["cells"]) != len(t["at"]) or sum(1 for d in done if d["table"] == t["name"]) >= t["more"]:
                left.append((row, "cannot be added: its table takes no such row"))
                continue
            cells = [""] * t["width"]
            for place, words in zip(t["at"], row["cells"]):
                cells[place] = str(words or "").strip()
            try:
                xml, tags = lib.word_rows.add_row(xml, after.get(t["name"], t["name"]), cells, bold)   # noqa: F821
            except lib.word_rows.RowError as e:   # noqa: F821
                left.append((row, f"cannot be added: the row above it {e}"))
                continue
            after[t["name"]] = tags[t["at"][0]]
            done.append({**row, "columns": t["columns"], "tags": tags, "empty": [tag for tag, words in zip(tags, cells) if not words]})
        return xml
    made = lib.word_write.edit(data, change) if rows and tables else data   # noqa: F821
    if rows and not tables:
        left = [(row, "cannot be added: its table takes no such row") for row in rows]
    return (made if done else data), done, left


def fill_document(hub, actor: dict, ref: str, doc: dict, values: dict, mark=False, run_id=None,
                  said: str = "Filled", source: str | dict = "", by: str = "", notes: list | None = None, over=(),
                  rows: list | None = None, bold: bool = False, held=()) -> dict | None:
    """Fill a draft Document's own file (:func:`fill_file`), keep the new file as a new version of it, and say on it what was
    filled and what is marked, by field title. None when the document
    is not a draft, is marked as intentionally left blank, has no Word document or workbook, or nothing changed. ``mark``: True, or a set of tags (see :func:`fill_file`).
    With ``mark``, a field the template's definitions say a person answers (dms 66) is never written from ``values`` and is marked
    like an unknown, and its title is named after the marks in the history and in ``person`` of the answer (only when there is one).

    ``source`` is where the words came from: one text for every field this call fills (the fill-in form says "Filled from
    ..." beside each), or a dict by tag, ``{tag: [key, ...]}``, the documents each field was written from. With a dict the
    write names ``by`` (the member who wrote it; the actor's name when none is given) and each field's documents, or none;
    the form says "Filled by <by> from DOC-12 and DOC-31" or "Written by <by>, no document named", and so does the
    document's history (``said`` is then not used). This is kept on the history event of the write (``nova_writes``), never
    on the record, and the form stops saying it once the field's words are changed.

    ``notes`` (dms 74): ``[{"keys": [field key, ...], "text": words}]``, comments to leave in the file after the values and
    marks are written, each ONE comment by ``by`` (the actor's name when none is given) at the first of its keys that is a
    field of the file and can hold one: a Word comment at a field of the document's body (not a header, a footer, a text
    box or table cells), a note on the first cell of a workbook's name (one that has no note yet; two notes of one call on
    one cell are one). A note about more than one field ends ``Also: <title>, ...``. With ``notes`` given (``[]`` too),
    the fields this call marks that a person answers get one comment saying so. It is all one new version, made also when
    only comments are added, and the history says how many. The answer then holds ``noted`` (the comments added, the
    person's included), ``unplaced`` (the notes given that could not be placed: all of them for a presentation) and
    ``note_keys``: for each comment added to a Word file (the person's too), ``{"key": the comment's key as
    ``filecomments.comments_in`` gives it, "keys": [the note's fields that are in the file]}``; empty for a workbook. When
    nothing changes but a note could not be placed, no version is written and the answer still says ``unplaced``; a
    document that is not filled at all (not a draft, no file) answers None, its notes placed nowhere. ``notes=None``
    writes no comment.

    ``over`` (dms 85) names fields that may be written again although they hold words: whoever calls has seen to whose words they are
    (``scores.change_fields``: an agent's, that no person changed).

    ``rows``: ``[{"table", "cells", "from"}]``, rows to add to the document's tables after the fields are filled, as :func:`sort_rows`
    answers them (which says of a row what is wrong with it; here one that cannot be added is only left out). Each is a copy of the
    table's last row, its cells ``cells``; ``from`` is the documents it was written from, with a ``source`` by tag. A cell with no words,
    and a column a person answers, is marked. The new cells are fields of the document from then on, ``<tag>.row3`` and so on, filled by
    whoever filled the rest. The answer then has ``rows``, how many were added, and ``rows_left``, ``[(row, why)]``.

    ``held``: fields a person answers that the caller was given words for and kept out (an agent's); a version that is written says so.

    ``bold``: ``values`` and the rows' cells are what an agent or a person answered (:func:`fill_file`). Leave it off for words from a
    fact, a record or a page."""
    if not hub.at_start(doc) or lib.left_blank.is_blank(doc):   # noqa: F821 - its file says only that it is left blank
        return None
    got = _file(hub, doc)
    if got is None:
        return None
    data, ext = got
    before = {f["key"]: f for f in file_fields(data, ext) or []}
    person = set()
    defs = definitions_of_document(hub, doc) if mark or rows else {}
    if mark:   # one that fills and marks what it cannot answer (a model): what the template says a person answers is not for it (dms 66)
        person = {k for k, f in before.items() if f["state"] != "filled" and (d := definition_of(defs, k)) and d["by"] == "person"}
        if person:
            left_to = {_folded(k) for k in person}
            values = {k: v for k, v in (values or {}).items() if _folded(k) not in left_to}
            mark = mark if mark is True else set(mark) | person   # marked as an unknown is: the same path
    made, filled, marked = fill_file(data, ext, values, mark=mark, over=over, bold=bold)
    made, grown, rows_left = _add_rows(made, ext, defs, rows, bold) if rows else (made, [], [])
    empty = [tag for r in grown for tag in r["empty"]]
    person |= {tag for tag in empty if (definition_of(defs, tag) or {}).get("by") == "person"}
    marked += empty
    who = _said(by) or _said((actor or {}).get("name") or (actor or {}).get("id")) or "Nova"
    noted, unplaced, note_keys = 0, [], []
    if notes is not None:
        fields = {f["key"]: f for f in file_fields(made, ext) or []}
        theirs = [k for k in marked if k in person]
        mine = [_person_note(theirs)] if theirs else []
        made, noted, lost, note_keys = _write_notes(made, ext, list(notes) + mine, fields, who)
        unplaced = [n for n in lost if not any(n is m for m in mine)]
    if made == data:
        if not unplaced and not rows_left:
            return None
        return {"reference": ref, "filled": [], "marked": [], **({"noted": 0, "unplaced": unplaced, "note_keys": []} if notes is not None else {}),
                **({"rows": 0, "rows_left": rows_left} if rows else {}),
                "left": sum(1 for f in before.values() if f["state"] != "filled")}
    att = doc["file"]
    new = hub.add_file(actor, "Document", made, att.get("name") or f"{hub.short_title(doc)}.{ext}",
                       {"docx": DOCX, "xlsx": XLSX, "pptx": PPTX}[ext])
    after = file_fields(made, ext) or []
    left = [f for f in after if f["state"] != "filled"]
    before = {**{f["key"]: f for f in after}, **before}   # the new rows' fields too

    def titles(keys) -> str:
        return ", ".join(before[k]["title"] if k in before else k for k in keys)
    words = []
    by_field = isinstance(source, dict)
    named = {k: _sources_of(source.get(k)) for k in filled} if by_field else {}
    if filled and by_field:   # fields written from the same documents are said together, in the order they were filled
        for keys in dict.fromkeys(tuple(named[k]) for k in filled):
            group = titles([k for k in filled if tuple(named[k]) == keys])
            words.append(keylinks.join([f"Filled by {who} from ", keylinks.keyed(list(keys)), f": {group}."], "") if keys
                         else f"Written by {who}, no document named: {group}.")   # the keys are the ones named for the fields, marked as such
    elif filled:
        words.append(f"{said}: {titles(filled)}.")
    for table in dict.fromkeys(r["table"] for r in grown):
        its = [r for r in grown if r["table"] == table]
        named_rows = list(dict.fromkeys(k for r in its for k in _sources_of(r.get("from")))) if by_field else []
        told = f"Added {len(its)} row{'' if len(its) == 1 else 's'} to the table of {_joined(its[0]['columns'])}"
        words.append(keylinks.join([f"{told}, from ", keylinks.keyed(named_rows), "."], "") if named_rows else f"{told}.")
    if marked:
        words.append(f"Marked {MARK} in red, for a person to write: {titles(marked)}.")
    for_person = [k for k in marked if k in person]   # of those, what the template says only a person answers
    if for_person:
        words.append(f"The template says a person answers: {titles(for_person)}.")
    if kept_out := [k for k in held if k not in for_person]:
        words.append(f"Left for a person, as the template says: {titles(kept_out)}.")
    if noted:
        words.append(f"Added {noted} comment{'' if noted == 1 else 's'} in the file.")
    wrote = None
    if (source or by_field) and (filled or grown):   # where the words Nova wrote came from, for the form that asks for the rest
        wrote = {"blob": new["blob"], "fields": {k: {"from": _and(named[k]) if by_field else source,
                                                     "by": who if by_field else ""} for k in filled}}
        wrote["fields"].update({tag: {"from": _and(_sources_of(r.get("from"))) if by_field else source, "by": who if by_field else ""}
                                for r in grown for tag in r["tags"] if tag not in r["empty"]})
    comment, comment_links = keylinks.join(words)
    hub.update_record(actor, ref, {"file": new}, run_id=run_id, comment=comment, comment_links=comment_links,
                      wrote=wrote)
    return {"reference": ref, "filled": [before[k]["title"] if k in before else k for k in filled],
            "marked": [before[k]["title"] if k in before else k for k in marked], "left": len(left),
            **({"person": [before[k]["title"] for k in for_person]} if for_person else {}),
            **({"noted": noted, "unplaced": unplaced, "note_keys": note_keys} if notes is not None else {}),
            **({"rows": len(grown), "rows_left": rows_left} if rows else {})}


def fill_package(hub, actor: dict, pkg: str, values: dict, mark=False, run_id=None,
                 said: str = "Filled", source: str = "", notes: list | None = None) -> dict:
    """Fill every draft document in the package (:func:`shared_documents`) from ``values`` (one map for all of them, by tag or ``fill_`` name), each as
    :func:`fill_document`. ``{documents: [what each said], filled: n, marked: n}``. ``notes`` go to every document as
    ``values`` do (each document that has a note's field gets it); given (``[]`` too), the answer also holds ``noted``
    (the comments added in all) and ``unplaced`` (the notes no document took)."""
    done, noted, placed = [], 0, set()
    for ref, doc in shared_counted(hub, pkg):
        got = fill_document(hub, actor, ref, doc, values, mark=mark, run_id=run_id, said=said, source=source, notes=notes)
        if not got:
            continue
        if notes is not None:
            lost = got.pop("unplaced")
            placed |= {i for i, n in enumerate(notes) if not any(n is m for m in lost)}
            noted += got["noted"]
            if not (got["filled"] or got["marked"] or got["noted"]):
                continue   # it took none of the notes and nothing else changed
        done.append({**got, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc)})
    return {"documents": done, "filled": sum(len(d["filled"]) for d in done),
            "marked": sum(len(d["marked"]) for d in done),
            **({"noted": noted, "unplaced": [n for i, n in enumerate(notes) if i not in placed]} if notes is not None else {})}


def check_workbooks(hub, refs) -> dict[str, tuple[dict | None, str]]:
    """``{document: (what its workbook shows once it is calculated, as a sentence)}`` (``xlsx_formulas.check`` and ``said``), for the result of
    a fill that has just written the documents ``refs``: ``(None, "")`` for one whose file is no workbook, or has no formula. They have one
    time limit together, so give all the documents of a fill in one call; one it does not reach could not be checked. It only reports."""
    fo, out = lib.xlsx_formulas, {}   # noqa: F821
    until = fo.time_limit()
    for ref in refs:
        doc = hub.records.read(*ref.split("/", 1)) or {}
        got = _file(hub, doc)
        found = fo.check(got[0], until) if got is not None and got[1] == "xlsx" else None
        out[ref] = found, fo.said(found, f"{hub.key_of(ref) or ref} {hub.short_title(doc)}")
    return out


def unfilled_fields(hub, pkg: str, required_only: bool = False) -> list[dict]:
    """What a person or a model is asked to fill in a package: each draft document with a field still to fill, by its key
    and title, with each such field's key, title and state. ``required_only``: as :func:`still_to_fill` has it."""
    return [{"document": hub.key_of(ref) or ref, "title": hub.short_title(doc),
             "fields": [{"key": f["key"], "title": f["title"], "state": f["state"]} for f in fields]}
            for ref, doc, fields in still_to_fill(hub, pkg, required_only, shared=True) if hub.at_start(doc)]


# ------------------------------------------------------------------------------------------------------------- a chunk at a time
CHUNK_FIELDS = 30        # fields in one chunk
CHUNK_CHARS = 24000      # characters of titles, context and guidance in one chunk
DIGEST_CHARS = 12000     # characters of the digest of what is filled
DIGEST_VALUE = 300       # characters of one value in the digest
DIGEST_OWN = 2000        # characters of one value of the document being filled, in the digest


def _to_fill(hub, pkg: str, defs: list[dict]):
    """Each draft document of a package in order: ``(its reference, the document, its file, the fields left to fill, how many a person answers)``."""
    for ref, doc in shared_counted(hub, pkg):
        if not hub.at_start(doc):
            continue
        got = _file(hub, doc)
        every = [f for f in (file_fields(*got, context=True, guidance=True) if got else None) or [] if f["state"] != "filled"]
        mine = {f["key"] for f in every if (d := definition_of(defs, f["key"])) and d["by"] == "person"}
        yield ref, doc, got, [f for f in every if f["state"] in ("empty", "guidance") and f["key"] not in mine], len(mine)


def _chunk_of(todo: list[dict], defs: list[dict], limit: int, max_chars: int) -> list[dict]:
    """The first fields of ``todo`` that make one chunk, as :func:`next_to_fill` gives them."""
    fields, used = [], 0
    for f in todo:
        said = described(d) if (d := definition_of(defs, f["key"])) else {}
        used += len(f["title"]) + len(f.get("context") or "") + len(f.get("guidance") or "") + sum(len(v) for v in said.values())
        if fields and (len(fields) >= limit or used > max_chars):
            break
        fields.append({"key": f["key"], "title": f["title"], "state": f["state"], "context": f.get("context") or "",
                       **({"guidance": f["guidance"]} if f.get("guidance") else {}), **({"definition": said} if said else {}),
                       **({"figure": True} if f.get("figure") else {})})
    return fields


def left_to_fill(hub, pkg: str, limit: int = CHUNK_FIELDS, max_chars: int = CHUNK_CHARS) -> list[str]:
    """Every chunk of a package that is left to fill, in the order :func:`next_to_fill` gives them, each as a title: its document's, then its
    first field's and its last's. A chunk keeps its title while the ones before it are filled."""
    out, defs = [], definitions_of(hub, pkg)
    for _, doc, _, todo, _ in _to_fill(hub, pkg, defs):
        while todo:
            part = _chunk_of(todo, defs, limit, max_chars)
            first, last = part[0]["title"], part[-1]["title"]
            out.append(f"{hub.short_title(doc)}: {first}" + (f" to {last}" if last != first else ""))
            todo = todo[len(part):]
    return out


def next_to_fill(hub, pkg: str, limit: int = CHUNK_FIELDS, max_chars: int = CHUNK_CHARS) -> dict | None:
    """The next chunk of a package to fill, for a person or a model that fills a long package a piece at a time; None when no
    field is left for it to fill. It comes from the first draft document of the package, in the order the package holds them, that
    has a field which is empty or still shows the template's guidance (a marked field is passed over, so each pass leaves
    fewer): its first fields, at most ``limit`` of them, while their titles, context, guidance and definition total at most
    ``max_chars`` (one field is always given). ``{document, key, title, fields: [{key, title, state, context, guidance,
    definition, figure}], left, documents_left}`` (``figure``: only on a field that can take one); ``context`` is the words around the field in the document; ``guidance`` is the
    text the field shows while unfilled, its placeholder (at most :data:`GUIDANCE_CHARS` characters, on one line), and is left
    out of a field that shows none, such as one that is empty (see :func:`file_fields`); ``left`` the fields to fill in the
    whole package and ``documents_left`` the documents that have any.

    **Definitions (dms 66).** When the template the package was made from holds a definitions workbook, a field it defines carries
    ``definition`` (:func:`described`: what goes in it, an example, its kind, limit, choices and source, each when given), which stays
    when the guidance is gone. A field it defines as answered by a person is left out of the chunk, ``left`` and
    ``documents_left``: ``person_left`` counts the fields of the whole package that a person answers and are not filled yet
    (marked ones too), and is in the answer only for a package that has definitions. A package whose template has no workbook
    gives what it always gave. The definitions are read from the template's own file: the caller has checked that the member it
    works for reaches the package.

    ``needed_when`` (dms 84) is in the answer only for a document its template says is needed only at times, while nobody has
    written in it: when it is needed, in the template's words. Whoever fills the package decides first whether it is, and
    :func:`left_blank.mark` marks one that is not.

    ``tables`` is in the answer when a field of the chunk is in a table that can take more rows: ``[{"name", "columns", "rows", "more"}]``
    (:func:`_growing`; :func:`table_words` says them), with ``later`` on one whose other fields come in a later chunk."""
    chunk, left, documents, person = None, 0, 0, 0
    defs = definitions_of(hub, pkg)
    for ref, doc, got, todo, persons in _to_fill(hub, pkg, defs):
        person += persons
        if not todo:
            continue
        left += len(todo)
        documents += 1
        if chunk is None:
            fields = _chunk_of(todo, defs, limit, max_chars)
            chunk = {"document": ref, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc), "fields": fields}
            if doc.get("needed_when") and not lib.left_blank.agent_refusal(hub, ref, doc):   # noqa: F821
                chunk["needed_when"] = " ".join(str(doc["needed_when"]).split())
            if (tables := _shown_growing(*got, defs, [f["key"] for f in todo], [f["key"] for f in fields])):
                chunk["tables"] = tables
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
    for ref, doc in shared_counted(hub, pkg):
        if hub.at_start(doc):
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
    for ref, doc in shared_counted(hub, pkg):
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
    each document's history says was filled ("Filled by the review agent"). A workbook that was written is calculated once
    (:func:`check_workbooks`): its entry in ``documents`` then has ``checked`` and ``errors``, and the summary names each error value."""
    hub = engine.hub
    pkg = _package(hub, run, params)
    got = fill_package(hub, actor, pkg, _values(params.get("values")), mark=params.get("mark") is True,
                       run_id=run.get("id"), said=str(params.get("said") or "Filled").strip()[:200] or "Filled")
    told, checked = [], check_workbooks(hub, [d["reference"] for d in got["documents"]])
    for d in got["documents"]:
        found, words = checked[d["reference"]]
        d.update(found or {})
        told += [words] if words else []
    return {"package": pkg, **got,
            "summary": " ".join([f"Filled {got['filled']} field(s) in {hub.key_of(pkg) or pkg}"
                                 + (f"; {got['marked']} marked {MARK}." if got["marked"] else "."), *told])}


ACTIONS = {"dms.package-fields": act_package_fields, "dms.fill-package": act_fill_package}
