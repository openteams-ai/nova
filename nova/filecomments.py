"""The comments written inside an office file, and whom they mention.

A Word file (``.docx``) keeps its comments in ``word/comments.xml``, a link in one through ``word/_rels/comments.xml.rels``;
an OpenDocument text (``.odt``) keeps them as ``office:annotation`` in ``content.xml``. The office editor writes a mention as a
link on the text "@name" whose address is the page of the member in Nova (``/team/<member id>``): that link is what
says who was mentioned.

The file is untrusted, and is read as ``filetext`` reads one (the same limits, no entities, nothing followed): a file
declaring a DTD is not read, no more than :data:`filetext.MAX_XML` bytes of XML are inflated, and an archive of more
than :data:`MAX_PARTS` parts, or holding more than :data:`MAX_COMMENTS` comments, is read only as far as that.

A spreadsheet's and a presentation's comments are read too (``xlsx``, ``ods``, ``pptx``, ``odp``), but the office editor writes no
link in them, and no reply: a mention there is the plain words ``@<name>`` that the person typed, and :func:`named` reads
it against the members offered for the record. :data:`READ_KINDS` is the one list of the kinds whose comments Nova reads.

Nova also writes comments: a reply in a thread (:func:`add_reply`), new comments in a Word file (:func:`docx_comments`,
whose places in the document the caller marks) and notes on the cells of a workbook (:func:`add_cell_notes`). The words
given to the last two may be a model's: they are escaped, their control characters are taken out and each is cut at
:data:`MAX_WORDS` characters.
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import html
import io
import itertools
import posixpath
import re
import unicodedata
import urllib.parse
import zipfile
from xml.sax.saxutils import escape as xml_escape

from . import filetext

LINK_KINDS = ("docx", "odt")  # a mention in a comment is a link to the member's page
PLAIN_KINDS = ("xlsx", "ods", "pptx", "odp")  # a mention in a comment is the words "@<name>"
READ_KINDS = LINK_KINDS + PLAIN_KINDS  # the kinds of file whose comments Nova reads (``comments_in``)

MAX_PARTS = 5000  # parts of one archive: more is not read
MAX_COMMENTS = 2000  # comments of one file read
MAX_LINKS = 50  # links of one comment read
MAX_WORDS = 5000  # characters of one comment kept
MAX_PASSAGE = 1000  # characters of the words one comment is attached to kept

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_XLINK = "http://www.w3.org/1999/xlink"
_DC = "http://purl.org/dc/elements/1.1/"
_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
_W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
_OOO = "http://openoffice.org/2009/office"
_SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_P188 = "http://schemas.microsoft.com/office/powerpoint/2018/8/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_LOEXT = "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"
_FIELD_LINK = re.compile(r'^\s*HYPERLINK\s+"([^"]{1,2000})"', re.I)
_MEMBER_PAGE = re.compile(r"(?:^|/)team/([^/?#]+)/?$")
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]*[a-z0-9]")  # a member id as ``@id`` reads it


def reads(ext: str) -> bool:
    """Whether Nova reads the comments of a file of this kind."""
    return (ext or "").lower() in READ_KINDS


def comments_in(data: bytes, ext: str) -> list[dict]:
    """The comments of an office file (a Word or OpenDocument text, a spreadsheet, a presentation), in file order, each
    as ``{"key", "author", "date", "parent", "sent_key", "resolved", "text", "links", "passage"}``: the words and the
    addresses of the links in them, and where the comment sits in its thread. ``passage`` is what the comment is attached
    to: the words of the document in its range ('' for a comment at a point, and for a reply), a workbook's cell
    (``sheet \u201cRates\u201d, cell B2``) or a deck's slide (``slide 3``), named as ``filetext`` names them in the file's
    text. ``parent`` is the ``key`` of the comment it replies to ('' for the first of a thread). ``[]`` for any other kind of file, and for a file that is not read. A spreadsheet's
    and a presentation's comments have no ``links`` and no parent (the office editor writes neither); an Excel note's identity
    is its author and words (not its cell, which moves; two notes of one author with the same words are one). A Word file's comments come in the order of their references in
    the document (then by date), an OpenDocument text's in document order.

    The office editor renumbers a Word comment's ``w:id`` and ``w14:paraId`` on every save, and writes an OpenDocument
    annotation's name on only some comments, so neither can name a comment across saves. Two keys do, both hashes:

    - ``key``, the identity: the author, the date and the parent's ``key``, no words. It is the reply target and the
      anchor of a thread. Editing a comment's words, or resolving it, keeps it, so nothing below it moves.
    - ``sent_key``: the ``key`` and the comment's own words. Whether a mention or follow-up was already sent is told
      by it: editing a comment's words gives it a new one, and the same identity.

    Two comments by one author in the same second (a Word date has whole seconds) with the same parent share a
    ``key``."""
    ext = (ext or "").lower()
    if ext not in READ_KINDS or not data:
        return []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if len(zf.infolist()) > MAX_PARTS:
                return []
            if ext == "docx":
                return _docx(zf)
            return {"xlsx": _xlsx, "pptx": _pptx}.get(ext, _odt)(zf)
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError):
        return []


def _keyed(rows: list[dict], parents: list[int | None]) -> list[dict]:
    """Give each row its ``key``, ``sent_key`` and ``parent`` (a key), given the index of each row's parent in the file.
    A parent that is missing, or that loops back, makes a first comment. Parents are walked up without recursion: a
    file may chain thousands of replies."""
    keys: dict[int, str] = {}
    for start in range(len(rows)):
        path = []  # from this row up to the first one already keyed, or to where the chain ends or loops
        i: int | None = start
        while i is not None and i not in keys and i not in path:
            path.append(i)
            i = parents[i]
        above = keys.get(i, "") if i is not None else ""  # the key of the parent of the last row in the path
        for j in reversed(path):
            r = rows[j]
            r["parent"] = above
            keys[j] = above = _hash(r["author"], r["date"], above)
    for i, r in enumerate(rows):
        r.setdefault("passage", "")
        r["key"] = keys[i]
        r["sent_key"] = _hash(r["key"], r.pop("_told", r["text"]))
    return rows


def _hash(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


def threads(comments: list[dict]) -> list[dict]:
    """The comments grouped by thread, in file order: ``[{"key", "resolved", "comments"}]``, ``key`` that of the first
    comment, ``comments`` the first comment and every reply to it (to a reply too), in file order, and ``resolved`` as
    the first comment's. A comment whose parent is not among ``comments`` starts a thread of its own."""
    parent_of = {c["key"]: c.get("parent") or "" for c in comments}

    def root(key: str) -> str:
        while parent_of.get(key) in parent_of:
            key = parent_of[key]
        return key

    out: dict[str, dict] = {}
    for c in comments:
        top = root(c["key"])
        t = out.setdefault(top, {"key": top, "resolved": False, "comments": []})
        t["comments"].append(c)
        if c["key"] == top:
            t["resolved"] = bool(c.get("resolved"))
    return list(out.values())


def _docx(zf: zipfile.ZipFile) -> list[dict]:
    root = filetext._xml(zf, "word/comments.xml")
    if root is None:
        return []
    rels = {}
    rr = filetext._xml(zf, "word/_rels/comments.xml.rels")
    for r in rr.iter("{%s}Relationship" % _PKG) if rr is not None else ():
        if r.get("Id") and r.get("Target"):
            rels[r.get("Id")] = r.get("Target")
    W = "{%s}" % _W
    W14, W15 = "{%s}" % _W14, "{%s}" % _W15
    extra = {}  # paraId -> (parent paraId, done), from commentsExtended.xml
    ex = filetext._xml(zf, "word/commentsExtended.xml")
    for e in ex.iter(W15 + "commentEx") if ex is not None else ():
        if e.get(W15 + "paraId"):
            extra[e.get(W15 + "paraId")] = (e.get(W15 + "paraIdParent") or "", (e.get(W15 + "done") or "") in ("1", "true"))
    doc = filetext._xml(zf, "word/document.xml")
    refs = {}  # w:id -> place of its reference in the document
    for el in doc.iter(W + "commentReference") if doc is not None else ():
        refs.setdefault(el.get(W + "id"), len(refs))
    ranges = _docx_ranges(doc) if doc is not None else {}
    out, para_ids, placed = [], [], []
    for c in root.iter(W + "comment"):
        if len(out) >= MAX_COMMENTS:
            break
        links, paras = [], []
        for p in c.iter(W + "p"):
            words = []
            for el in p.iter():
                if el.tag == W + "t":
                    words.append(el.text or "")
                elif el.tag == W + "tab":
                    words.append("\t")
                elif el.tag == W + "hyperlink":
                    target = rels.get(el.get("{%s}id" % _R) or "")
                    if target:
                        links.append(target)
                elif el.tag == W + "instrText":
                    got = _FIELD_LINK.match(el.text or "")
                    if got:
                        links.append(got.group(1))
                elif el.tag == W + "fldSimple":
                    got = _FIELD_LINK.match(el.get(W + "instr") or "")
                    if got:
                        links.append(got.group(1))
            paras.append("".join(words))
        pid = next((p.get(W14 + "paraId") for p in reversed(list(c.iter(W + "p"))) if p.get(W14 + "paraId")), "")
        para_ids.append(pid)
        placed.append(refs.get(c.get(W + "id"), len(refs)))
        out.append(
            {
                "author": c.get(W + "author") or "",
                "date": c.get(W + "date") or "",
                "resolved": extra.get(pid, ("", False))[1],
                "text": "\n".join(paras).strip()[:MAX_WORDS],
                "links": links[:MAX_LINKS],
                "passage": ranges.get(c.get(W + "id") or "", ""),
                "_id": c.get(W + "id") or "",  # where the comment sits in the file, for ``add_reply``
                "_para": pid,
            }
        )
    at = {pid: i for i, pid in enumerate(para_ids) if pid}
    up = [at.get(extra[pid][0]) if pid in extra and extra[pid][0] else None for pid in para_ids]
    order = sorted(range(len(out)), key=lambda i: (placed[i], out[i]["date"], i))
    back = {old: new for new, old in enumerate(order)}
    return _keyed([out[i] for i in order], [None if up[i] is None else back.get(up[i]) for i in order])


def _walk(root):
    """``root``'s tree in document order, without recursion: ``("start", el)``, ``("text", words)`` and ``("end", el)``."""
    stack = [(root, False)]
    while stack:
        el, done = stack.pop()
        if done:
            yield "end", el
            if el.tail:
                yield "text", el.tail
            continue
        yield "start", el
        stack.append((el, True))
        if el.text:
            yield "text", el.text
        for child in reversed(list(el)):
            stack.append((child, False))
    # (the root's own tail is read as any other's, and is empty)


def _docx_ranges(doc) -> dict[str, str]:
    """The words each comment is attached to, by its ``w:id``: what lies between its ``commentRangeStart`` and its
    ``commentRangeEnd`` in ``word/document.xml``. A point comment (a reference only) has none."""
    W = "{%s}" % _W
    # as ``filetext._docx_text`` reads the document: its words, tabs and breaks, and a line for each paragraph
    said = {W + "t": None, W + "tab": "\t", W + "br": "\n", W + "cr": "\n", W + "p": "\n"}
    open_: dict[str, list[str]] = {}
    out: dict[str, str] = {}
    styling = 0  # depth within a paragraph's properties, whose ``w:tab`` is a tab stop and not a tab
    for kind, el in _walk(doc):
        if kind != "text" and el.tag == W + "pPr":
            styling += 1 if kind == "start" else -1
        if kind != "start" or styling:
            continue
        if el.tag == W + "commentRangeStart" and el.get(W + "id") is not None:
            open_[el.get(W + "id")] = []
        elif el.tag == W + "commentRangeEnd" and el.get(W + "id") in open_:
            out[el.get(W + "id")] = "".join(open_.pop(el.get(W + "id"))).strip()[:MAX_PASSAGE]
        elif open_ and el.tag in said:
            for words in open_.values():
                words.append(el.text or "" if said[el.tag] is None else said[el.tag])
    return out


def _odt_ranges(root) -> dict[str, str]:
    """The words each named annotation is attached to, by its ``office:name``: what lies between the annotation and its
    ``office:annotation-end``. An annotation with no name or no end (a point comment) has none. The words of the
    annotations themselves are not part of any range."""
    O, T = "{%s}" % _OFFICE, "{%s}" % _TEXT
    open_: dict[str, list[str]] = {}
    out: dict[str, str] = {}
    inside = 0  # depth within an annotation, whose own words are not the document's
    for kind, el in _walk(root):
        if kind == "start" and el.tag == O + "annotation":
            inside += 1
            if el.get(O + "name"):
                open_[el.get(O + "name")] = []
        elif kind == "end" and el.tag == O + "annotation":
            inside -= 1
        elif kind == "start" and el.tag == O + "annotation-end" and el.get(O + "name") in open_:
            out[el.get(O + "name")] = "".join(open_.pop(el.get(O + "name"))).strip()[:MAX_PASSAGE]
        if inside or not open_ or kind == "end":
            continue
        if kind == "text":
            said = el
        elif el.tag in (T + "p", T + "h", T + "line-break"):
            said = "\n"
        elif el.tag in (T + "s", T + "tab"):
            said = _odt_space(el)
        else:
            continue
        for words in open_.values():
            words.append(said)
    return out


def _odt_space(el) -> str:
    """The blanks an OpenDocument ``text:s`` (its count is the file's: bounded) or ``text:tab`` stands for."""
    if el.tag == "{%s}tab" % _TEXT:
        return "\t"
    n = el.get("{%s}c" % _TEXT) or "1"
    return " " * (min(int(n), 100) if n.isdecimal() and len(n) < 9 else 1)


def _odt_words(p) -> str:
    """The words of one paragraph of an annotation, the blanks written as elements (``text:s``, as the office editor writes the
    one after a mention) among them."""
    T = "{%s}" % _TEXT
    out = []
    for kind, el in _walk(p):
        if kind == "end" and el is p:
            break  # what follows is the paragraph's tail
        if kind == "text":
            out.append(el)
        elif kind == "start" and el.tag in (T + "s", T + "tab"):
            out.append(_odt_space(el))
        elif kind == "start" and el.tag == T + "line-break":
            out.append("\n")
    return "".join(out)


def _cell_place(sheet: str, cell: str) -> str:
    """Where a workbook's comment is, in words, as ``filetext`` names the sheets, rows and columns of its text."""
    return f"sheet \u201c{sheet[:100]}\u201d, cell {cell[:12]}" if sheet else f"cell {cell[:12]}"


def _odf_places(root) -> dict:
    """Where each annotation of an OpenDocument spreadsheet or presentation is, by its element: its cell, or its slide."""
    O, D, T = "{%s}" % _OFFICE, "{%s}" % filetext._ODF_DRAW, "{%s}" % filetext._ODF_TABLE
    out: dict = {}

    def times(el, what: str) -> int:
        n = el.get(T + what) or "1"
        return max(int(n), 1) if n.isdecimal() and len(n) < 9 else 1
    for table in root.iterfind(f"{O}body/{O}spreadsheet/{T}table"):
        row_no = 1
        for row in filetext._odf_rows(table):
            col = 0
            for cell in row:
                if cell.tag not in (T + "table-cell", T + "covered-table-cell"):
                    continue
                for a in cell.iterfind(O + "annotation"):
                    out[a] = _cell_place(table.get(T + "name") or "", f"{filetext._col_letters(col)}{row_no}")
                col += times(cell, "number-columns-repeated")
            row_no += times(row, "number-rows-repeated")
    for n, page in enumerate(root.iterfind(f"{O}body/{O}presentation/{D}page"), 1):
        for tag in (O + "annotation", "{%s}annotation" % _OOO):
            out.update({a: f"slide {n}" for a in page.iterfind(tag)})
    return out


def _odt(zf: zipfile.ZipFile) -> list[dict]:
    root = filetext._xml(zf, "content.xml")
    if root is None:
        return []
    ranges = _odt_ranges(root)
    places = _odf_places(root)
    O, L = "{%s}" % _OFFICE, "{%s}" % _LOEXT
    out, names, wanted = [], [], []
    notes = {O + "annotation", "{%s}annotation" % _OOO}  # a text's and a sheet's, and a slide's (Impress writes its own)
    for a in (el for el in root.iter() if el.tag in notes):
        if len(out) >= MAX_COMMENTS:
            break
        paras = list(a.iter("{%s}p" % _TEXT))
        links = [x.get("{%s}href" % _XLINK) for x in a.iter("{%s}a" % _TEXT) if x.get("{%s}href" % _XLINK)]
        who, when = a.find("{%s}creator" % _DC), a.find("{%s}date" % _DC)
        names.append(a.get(O + "name") or "")
        wanted.append(a.get(L + "parent-name") or "")
        out.append(
            {
                "author": (who.text or "") if who is not None else "",
                "date": (when.text or "") if when is not None else "",
                "resolved": (a.get(L + "resolved") or "") == "true",
                "text": "\n".join(map(_odt_words, paras)).strip()[:MAX_WORDS],
                # the words the sent key is made of: without the blanks written as elements, as they were read when the
                # comments already told were noted (else each would be told again)
                "_told": "\n".join("".join(p.itertext()) for p in paras).strip()[:MAX_WORDS],
                "links": links[:MAX_LINKS],
                "passage": places.get(a) or ranges.get(a.get(O + "name") or "", ""),
                "_n": len(out),  # which annotation it is, for ``add_reply``
                "_name": a.get(O + "name") or "",
            }
        )
    at = {n: i for i, n in enumerate(names) if n}
    return _keyed(out, [at.get(w) if w else None for w in wanted])


class _Inflate:
    """The XML one file's readers may inflate in all (:data:`filetext.MAX_XML` bytes): each part's declared size is spent
    before it is read (the relationship files and the workbook or deck too, not only the comments), and once it is
    spent nothing more is read."""

    def __init__(self, zf: zipfile.ZipFile) -> None:
        self.zf = zf
        self.spent = 0

    def xml(self, member: str):
        """The parsed part, or None when it is absent, unreadable or would pass the budget."""
        try:
            self.spent += self.zf.getinfo(member).file_size
        except KeyError:
            return None
        return None if self.spent > filetext.MAX_XML else filetext._xml(self.zf, member)

    def rels(self, part: str) -> dict[str, tuple[str, str]]:
        """``filetext._rels`` of ``part``, its relationships file spent from the budget first."""
        folder, name = posixpath.split(part)
        member = posixpath.join(folder, "_rels", name + ".rels")
        try:
            size = self.zf.getinfo(member).file_size
        except KeyError:
            return {}
        self.spent += size
        return {} if self.spent_out else filetext._rels(self.zf, part)

    @property
    def spent_out(self) -> bool:
        return self.spent > filetext.MAX_XML


def _comment_parts(budget: _Inflate, root_part: str, pages_of) -> list[tuple[str, str]]:
    """The comment parts of a workbook or a deck, in the order of its sheets or slides: ``[(part, name of its page)]``.
    The relationships are those ``filetext`` reads (``_rels``); no more than ``MAX_SHEETS`` sheets or ``MAX_SLIDES``
    slides are looked at, each part once, and no more is read than the budget allows."""
    rels = budget.rels(root_part)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for rid, name in pages_of:
        target = rels.get(rid or "")
        if not target or budget.spent_out:
            continue
        for t, part in budget.rels(target[1]).values():
            if t.endswith("/comments") and part not in seen:
                seen.add(part)
                out.append((part, name))
    return out


def _read_parts(budget: _Inflate, parts: list[tuple[str, str]]):
    """Each comment part as ``(root, name of its page)``, until the budget is spent: the rest are not read."""
    for part, name in parts:
        root = budget.xml(part)
        if budget.spent_out:
            return
        if root is not None:
            yield root, name


def _xlsx(zf: zipfile.ZipFile) -> list[dict]:
    """An Excel note (``xl/comments*.xml``): its author and its words. It has no date, and where it sits (its sheet and
    cell) changes when a row is inserted, the cells are sorted or the sheet is renamed, so the author and the words are
    its identity: a note moved is not told again, an edited one is. Two notes of one author with the same words are
    one."""
    S = "{%s}" % _SS
    budget = _Inflate(zf)
    wb = budget.xml("xl/workbook.xml")
    pages = [(sh.get("{%s}id" % _R), sh.get("name") or "")
             for sh in (wb.iter(S + "sheet") if wb is not None else ())][:filetext.MAX_SHEETS]
    out = []
    for root, name in _read_parts(budget, _comment_parts(budget, "xl/workbook.xml", pages)):
        authors = [(a.text or "") for a in root.iter(S + "author")]
        for c in root.iter(S + "comment"):
            if len(out) >= MAX_COMMENTS:
                return _keyed(out, [None] * len(out))
            who = c.get("authorId") or ""
            words = "".join(t.text or "" for t in c.iter(S + "t")).strip()[:MAX_WORDS]
            out.append({"author": authors[int(who)] if who.isdigit() and int(who) < len(authors) else "",
                        "date": _hash(words), "resolved": False, "text": words, "links": [],
                        "passage": _cell_place(name, c.get("ref") or "") if c.get("ref") else ""})
    return _keyed(out, [None] * len(out))


def _pptx(zf: zipfile.ZipFile) -> list[dict]:
    """A slide's comments: the author (by name), the time and the words. the office editor writes them in PowerPoint's own form
    (``ppt/comments/modernComment_*.xml``, authors in ``authors.xml``), whose ids change on every save and are not read;
    before CODE 26.04.7 it wrote the older ``comment*.xml`` (authors in ``commentAuthors.xml``) as well. A slide that has
    both is read from the older one, and a comment has the same key from either, so none is told again after the change."""
    P, N, A = "{%s}" % _P, "{%s}" % _P188, "{%s}" % _A
    root = filetext._xml(zf, "ppt/commentAuthors.xml")
    names = {a.get("id"): a.get("name") or "" for a in root.iter(P + "cmAuthor")} if root is not None else {}
    budget = _Inflate(zf)
    pres = budget.xml("ppt/presentation.xml")
    pages = [(i.get("{%s}id" % _R), f"slide {n}")
             for n, i in enumerate(pres.iter(P + "sldId") if pres is not None else (), 1)][:filetext.MAX_SLIDES]
    root = budget.xml("ppt/authors.xml")
    names |= {a.get("id"): a.get("name") or "" for a in root.iter(N + "author")} if root is not None else {}
    out: list[dict] = []
    parents: list[int | None] = []
    for name, parts in itertools.groupby(_comment_parts(budget, "ppt/presentation.xml", pages), key=lambda p: p[1]):
        if budget.spent_out or len(out) >= MAX_COMMENTS:
            break
        roots = [root for root, _ in _read_parts(budget, list(parts))]
        older = [(c, None) for root in roots for c in root.iter(P + "cm")]
        newer = [(c, above) for root in roots for cm in root.iter(N + "cm") for c, above in ((cm, None), *((r, cm) for r in cm.iter(N + "reply")))]
        at: dict = {}
        for c, above in (older or newer)[:MAX_COMMENTS - len(out)]:
            if older:
                when, words = c.get("dt") or "", "".join(t for x in c.findall(P + "text")[:1] for t in x.itertext())
            else:
                when = _ninths(c.get("created") or "")
                words = "\n".join("".join(t.text or "" for t in p.iter(A + "t")) for x in c.findall(N + "txBody")[:1] for p in x.iter(A + "p"))
            at[c] = len(out)
            parents.append(at.get(above))
            out.append({"author": names.get(c.get("authorId") or "", ""), "date": when, "resolved": False,
                        "text": words.strip()[:MAX_WORDS], "links": [], "passage": name})
    return _keyed(out, parents)


def _ninths(when: str) -> str:
    """A time of PowerPoint's newer comments ("2026-12-15T20:12:59Z") as the older ones have it ("…59.000000000")."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9})\d*)?Z?", when)
    return f"{m[1]}.{(m[2] or '').ljust(9, '0')}" if m else when


def _fold(text: str) -> str:
    """Words as a name is compared: composed (NFC), typographic apostrophes straight, spaces single, case folded."""
    text = (text or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u02bc", "'")
    return unicodedata.normalize("NFC", " ".join(text.split()).casefold())


def named(text: str, people: list[dict]) -> tuple[list[str], list[str]]:
    """The members the plain words ``@<name>`` in a comment name, given ``people`` (``[{"id", "name"}]``, the members
    offered for the record): ``(ids, unmatched)``. A name is read at an ``@`` that does not follow a letter or digit, up
    to a character that is not a letter or digit, ignoring case, the longest name first. Names and words are compared
    composed (NFC) and with the typographic apostrophe read as the straight one.

    The name ends at the first character that is not a letter or digit, so ``-`` and ``'`` end it: ``@Sarah Martin-Smith``
    names Sarah Martin when no one is called Sarah Martin-Smith, as ``@Sarah Martinez`` names Sarah (a prefix of the words
    that is a whole name is taken). ``unmatched`` is the reason for each ``@`` that named nobody ("none") or more than
    one ("several"); the words typed are not kept. No more than :data:`MAX_LINKS` ``@`` are read in one comment."""
    by_name: dict[str, list[str]] = {}
    for p in people:
        n = _fold(str(p.get("name") or ""))
        if n and p["id"] not in by_name.setdefault(n, []):
            by_name[n].append(p["id"])
    longest = sorted(by_name, key=lambda n: (-len(n), n))
    flat = _fold(text)
    ids: list[str] = []
    unmatched: list[str] = []
    i = 0
    for _ in range(MAX_LINKS):
        i = flat.find("@", i)
        if i < 0:
            break
        i += 1
        if (i >= 2 and flat[i - 2].isalnum()) or i >= len(flat) or not flat[i].isalnum():
            continue  # an address (tom@host), or an @ that begins no name
        for n in longest:
            if flat.startswith(n, i) and not (len(flat) > i + len(n) and flat[i + len(n)].isalnum()):
                if len(by_name[n]) == 1:
                    ids.extend(m for m in by_name[n] if m not in ids)
                else:
                    unmatched.append("several")
                i += len(n)
                break
        else:
            unmatched.append("none")
    return ids, unmatched


def member_of(link: str) -> str:
    """The member id a link to a member's page names (``…/team/<id>``, under whatever prefix and host), or ''."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(link or "").path)
    got = _MEMBER_PAGE.search(path)
    return got.group(1) if got and _ID.fullmatch(got.group(1)) else ""


def linked(comment: dict) -> list[str]:
    """The member ids one comment links to, in order, once each."""
    return list(dict.fromkeys(m for m in (member_of(x) for x in comment["links"]) if m))


def mentioned(comments: list[dict]) -> dict[str, str]:
    """Each member the comments link to, with the words of the first comment that does: ``{member id: comment}``."""
    out: dict[str, str] = {}
    for c in comments:
        for link in c["links"]:
            mid = member_of(link)
            if mid and mid not in out:
                out[mid] = c["text"]
    return out


# ---------------------------------------------------------------------------------------------- writing a reply
def add_reply(data: bytes, ext: str, parent_key: str, author: str, initials: str, date: str, text: str) -> tuple[bytes, str]:
    """The file with one more comment: ``text`` by ``author`` (a reply to the comment whose ``key`` is ``parent_key``), at
    ``date`` (``YYYY-MM-DDTHH:MM:SS``, UTC). Returns ``(the new file, the reply's key)``. No word of the document changes.

    It writes what the office editor writes for a reply (see ``docs/plans/file-comment-threads.md``) so that it shows threaded
    under its parent, by the given author: a Word file gets the comment, its entry in ``commentsExtended.xml`` (created
    when missing), ``commentsIds.xml`` and ``commentsExtensible.xml`` when the file has them, and a reference after
    the last of its thread's; a text document gets an annotation with ``loext:parent-name`` after its thread's last (the
    parent given a name when it has none). ``ValueError`` when the file is not read, or no comment in it has that key
    (the parent was deleted or changed): nothing is written then."""
    ext = (ext or "").lower()
    if ext not in LINK_KINDS or not data:
        raise ValueError("replies are written into Word and text documents only")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("the file could not be read") from None
    with zf:
        if len(zf.infolist()) > MAX_PARTS:
            raise ValueError("the file could not be read")
        rows = _docx(zf) if ext == "docx" else _odt(zf)
        parent = next((r for r in rows if r["key"] == parent_key), None)
        if parent is None:
            raise ValueError("the comment it answers is no longer in the file")
        thread = next(t for t in threads(rows) if any(c["key"] == parent_key for c in t["comments"]))["comments"]
        paras = [p.strip() for p in str(text).splitlines() if p.strip()] or [str(text).strip() or "."]
        date = date[:19]
        changed = (_docx_reply if ext == "docx" else _odt_reply)(zf, parent, thread, author, initials, date, paras)
    return rewrite(data, changed), _hash(author, date + ("Z" if ext == "docx" else ""), parent_key)


def rewrite(data: bytes, changed: dict[str, bytes]) -> bytes:
    """The package with the parts in ``changed`` (name: bytes) swapped, or added when it has none of that name; every
    other part is copied as it is, in its place."""
    new = dict(changed)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as zf, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as nz:
        for info in zf.infolist():
            nz.writestr(copy.copy(info), new.pop(info.filename) if info.filename in new else zf.read(info))
        for name, blob in new.items():
            nz.writestr(name, blob)
    return out.getvalue()


def _esc(s: str) -> str:
    return xml_escape(s, {'"': "&quot;"})


_CONTROLS = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f\\ud800-\\udfff\\ufffe\\uffff]")


def clean(text) -> str:
    """Words as a comment may hold them: no control character (tabs and line breaks stay), at most :data:`MAX_WORDS`
    characters."""
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROLS.sub("", s).strip()[:MAX_WORDS].rstrip()


def _part(zf: zipfile.ZipFile, name: str) -> str | None:
    try:
        return zf.read(name).decode("utf-8-sig")
    except KeyError:
        return None


def _into(xml: str, local: str, child) -> str | None:
    """``xml`` with ``child(prefix)`` as the last child of its element ``local`` (under whatever prefix; one that closes
    itself is opened); None when it has no such element."""
    found = list(re.finditer(rf"</((?:[A-Za-z_][\w.-]*:)?){local}\s*>", xml))
    if found:
        m = found[-1]
        return xml[:m.start()] + child(m.group(1)) + xml[m.start():]
    m = re.search(rf"<((?:[A-Za-z_][\w.-]*:)?){local}(?=[\s/>])([^<>]*?)/>", xml)
    if m is None:
        return None
    p = m.group(1)
    return xml[:m.start()] + f"<{p}{local}{m.group(2)}>{child(p)}</{p}{local}>" + xml[m.end():]


def _new_id(rels: str) -> str:
    taken = set(re.findall(r"""\bId\s*=\s*["']([^"']*)["']""", rels))
    k = 1
    while f"rId{k}" in taken:
        k += 1
    return f"rId{k}"


_OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_MS_REL = "http://schemas.microsoft.com/office/2011/relationships/"
_WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml."


def _declare(zf, changed: dict, part: str, content_type: str, rel_type: str) -> None:
    """A new part of a Word document put in the content types and in the document's relationships, each once."""
    def held(name):
        return changed[name].decode() if name in changed else _part(zf, name)
    ct, rels = held("[Content_Types].xml"), held("word/_rels/document.xml.rels")
    if ct is None:
        raise ValueError("the file could not be written")
    if rels is None:  # a document that related to nothing until now
        rels = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_PKG}"></Relationships>'
    if f'PartName="/{part}"' not in ct:
        ct = _into(ct, "Types", lambda p: f'<{p}Override PartName="/{part}" ContentType="{content_type}"/>')
    if not re.search(rf'Type="{re.escape(rel_type)}"', rels):
        rid = _new_id(rels)
        rels = _into(rels, "Relationships",
                     lambda p: f'<{p}Relationship Id="{rid}" Type="{rel_type}" Target="{posixpath.basename(part)}"/>')
    if ct is None or rels is None:
        raise ValueError("the file could not be written")
    changed["[Content_Types].xml"] = ct.encode()
    changed["word/_rels/document.xml.rels"] = rels.encode()


def _with_w14(comments: str) -> str:
    """The comments part with the ``w14`` namespace (of a paragraph's id) declared, and said to be one a reader may
    ignore."""
    head = re.search(r"<w:comments(?=[\s/>])[^<>]*?(?=/?>)", comments)
    if head is None:
        raise ValueError("the file's comments could not be read")
    start = head.group(0)
    if "xmlns:w14=" in start:
        return comments
    start += f' xmlns:w14="{_W14}"'
    if "mc:Ignorable=" in start:
        start = re.sub(r'mc:Ignorable="([^"]*)"', lambda m: f'mc:Ignorable="{(m.group(1) + " w14").strip()}"', start)
    else:
        if "xmlns:mc=" not in start:
            start += ' xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
        start += ' mc:Ignorable="w14"'
    return comments[:head.start()] + start + comments[head.end():]


def _docx_add(zf, author: str, initials: str, items: list[tuple[list[str], str, str]]) -> tuple[dict, list[tuple[int, str]]]:
    """One more comment for each of ``items`` (``(paragraphs, the paraId of the comment it replies to or '', its date)``),
    in the comment parts: ``(changed parts, [(w:id, paraId)])``. The comments part, and ``commentsExtended.xml``, are created
    with their type and relationship when the file has none; ``commentsIds.xml`` and ``commentsExtensible.xml`` are
    added to when it has them. ``word/document.xml`` is not touched: the places are the caller's."""
    doc = _part(zf, "word/document.xml")
    if doc is None:
        raise ValueError("the file could not be read")
    elsewhere = [path for t, path in filetext._rels(zf, "word/document.xml").values()
                 if t == _OFFICE_REL + "comments" and path != "word/comments.xml"]
    if elsewhere:
        raise ValueError("the file's comments could not be read")
    changed: dict = {}
    comments = _part(zf, "word/comments.xml")
    if comments is None:
        comments = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<w:comments xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
                    f'xmlns:w="{_W}" xmlns:w14="{_W14}" mc:Ignorable="w14"></w:comments>')
        _declare(zf, changed, "word/comments.xml", _WORD_TYPE + "comments+xml", _OFFICE_REL + "comments")
    used = set(re.findall(r'w14:paraId="([0-9A-Fa-f]{8})"', comments + doc))
    taken = re.findall(r'<w:comment\b[^<>]*?\bw:id="(\d+)"', comments)
    taken += re.findall(r'<w:comment(?:RangeStart|RangeEnd|Reference)\b[^<>]*?\bw:id="(\d+)"', doc)
    n = max([int(i) for i in taken] + [-1]) + 1
    pid = 0x4E6F7600
    made: list[tuple[int, str]] = []
    body, links, ids, extensible = [], [], [], []
    for paras, parent, date in items:
        new_ids = []
        for _ in paras:
            while f"{pid:08X}" in used:
                pid += 1
            used.add(f"{pid:08X}")
            new_ids.append(f"{pid:08X}")
        words = "".join(
            f'<w:p w14:paraId="{new_ids[i]}">' + ("<w:r><w:annotationRef/></w:r>" if i == 0 else "")
            + f'<w:r><w:t xml:space="preserve">{_esc(p)}</w:t></w:r></w:p>' for i, p in enumerate(paras))
        body.append(f'<w:comment w:id="{n}" w:author="{_esc(author)}" w:date="{_esc(date)}Z" w:initials="{_esc(initials)}">'
                    f'{words}</w:comment>')
        last = new_ids[-1]
        up = f' w15:paraIdParent="{parent}"' if parent else ""
        links.append(f'<w15:commentEx w15:paraId="{last}"{up} w15:done="0"/>')
        ids.append(f'<w16cid:commentId w16cid:paraId="{last}" w16cid:durableId="{last}"/>')
        extensible.append(f'<w16cex:commentExtensible w16cex:durableId="{last}" w16cex:dateUtc="{_esc(date)}Z"/>')
        made.append((n, last))
        n += 1
    comments = _into(_with_w14(comments), "comments", lambda p: "".join(body))
    if comments is None:
        raise ValueError("the file's comments could not be read")
    changed["word/comments.xml"] = comments.encode()
    # commentsExtended.xml: whether each is resolved, and the link to a parent
    ext_xml = _part(zf, "word/commentsExtended.xml")
    if ext_xml is None:
        changed["word/commentsExtended.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w15:commentsEx xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
            f'xmlns:w15="{_W15}" mc:Ignorable="w15">{"".join(links)}</w15:commentsEx>').encode()
        _declare(zf, changed, "word/commentsExtended.xml", _WORD_TYPE + "commentsExtended+xml", _MS_REL + "commentsExtended")
    else:
        ext_xml = _into(ext_xml, "commentsEx", lambda p: "".join(links).replace("w15:", p or "w15:"))
        if ext_xml is None:
            raise ValueError("the file's comments could not be read")
        changed["word/commentsExtended.xml"] = ext_xml.encode()
    for name, close, more in (("word/commentsIds.xml", "</w16cid:commentsIds>", ids),
                              ("word/commentsExtensible.xml", "</w16cex:commentsExtensible>", extensible)):
        held = _part(zf, name)
        if held is not None and close in held:
            changed[name] = held.replace(close, "".join(more) + close, 1).encode()
    return changed, made


def docx_comments(zf: zipfile.ZipFile, author: str, initials: str, date: str, texts: list[str]) -> tuple[dict[str, bytes], list[int]]:
    """New comments by ``author`` from ``date`` (``YYYY-MM-DDTHH:MM:SS``, UTC) for a Word file, one for each of ``texts``,
    none a reply and none resolved. A comment's key is its author, its date to the second and its parent
    (:func:`comments_in`), so each gets a second of its own: ``date`` for the first and on from there, past every second
    a comment of ``author`` already in the file has: ``(changed, ids)``, ``changed`` the parts to write (:func:`rewrite`) and ``ids`` the
    ``w:id`` of each, in order. ``word/document.xml`` is not touched: the caller marks in it where each one is
    (``commentRangeStart``, ``commentRangeEnd`` and a reference), or Word does not show it. A line of a text is a
    paragraph of its comment; see :func:`clean`. ``ValueError`` when the file cannot be written."""
    if not texts:
        return {}, []
    if len(zf.infolist()) > MAX_PARTS:
        raise ValueError("the file could not be read")
    author = clean(author)
    there = filetext._xml(zf, "word/comments.xml")
    if there is None and "word/comments.xml" in zf.namelist():
        raise ValueError("the file's comments could not be read")
    used = {(c.get("{%s}date" % _W) or "")[:19] for c in (there.iter("{%s}comment" % _W) if there is not None else ())
            if c.get("{%s}author" % _W) == author}
    when = datetime.datetime.strptime(str(date)[:19], "%Y-%m-%dT%H:%M:%S")
    items = []
    for t in texts:
        while when.isoformat() in used:
            when += datetime.timedelta(seconds=1)
        used.add(when.isoformat())
        items.append(([p.strip() for p in clean(t).splitlines() if p.strip()] or ["."], "", when.isoformat()))
    changed, made = _docx_add(zf, author, clean(initials), items)
    return changed, [n for n, _ in made]


def keys_of(data: bytes, ids: list[int]) -> list[str]:
    """The key :func:`comments_in` gives each comment of a Word file, by its ``w:id``; '' for one it does not read."""
    keys = {c["_id"]: c["key"] for c in comments_in(data, "docx")}
    return [keys.get(str(i), "") for i in ids]


def _docx_reply(zf, parent, thread, author, initials, date, paras) -> dict:
    doc = _part(zf, "word/document.xml")
    if _part(zf, "word/comments.xml") is None or doc is None or not parent.get("_para"):
        raise ValueError("the comment it answers cannot be found in the file")
    paras = [_CONTROLS.sub("", p) for p in paras]
    changed, [(n, _)] = _docx_add(zf, _CONTROLS.sub("", author), _CONTROLS.sub("", initials), [(paras, parent["_para"], date)])
    # the reference, after the last of its thread's
    best = -1
    for c in thread:
        for m in re.finditer(r'<w:r\b[^>]*>(?:<w:rPr>.*?</w:rPr>|<w:rPr/>)?<w:commentReference w:id="%s"/></w:r>'
                             % re.escape(c.get("_id", "")), doc):
            best = max(best, m.end())
    if best < 0:
        raise ValueError("the comment it answers has no place in the document")
    ref = f'<w:r><w:commentReference w:id="{n}"/></w:r>'
    changed["word/document.xml"] = (doc[:best] + ref + doc[best:]).encode()
    return changed


def _odt_reply(zf, parent, thread, author, initials, date, paras) -> dict:
    content = _part(zf, "content.xml")
    if content is None:
        raise ValueError("the file could not be read")
    tags = [m for m in re.finditer(r"<office:annotation(?=[\s>])[^>]*>", content)]
    if parent["_n"] >= len(tags):
        raise ValueError("the comment it answers cannot be found in the file")
    names = set(re.findall(r'(?:office:name|loext:parent-name)="([^"]*)"', content))
    edits: list[tuple[int, int, str]] = []  # (start, end, replacement), applied from the end
    name = parent["_name"]
    if not name:
        k = 1
        while f"__Annotation__nova_{k}" in names:
            k += 1
        name = f"__Annotation__nova_{k}"
        tag = tags[parent["_n"]]
        edits.append((tag.end() - 1, tag.end() - 1, f' office:name="{name}"'))
    where = 0
    for c in thread:
        t = tags[c["_n"]]
        close = content.find("</office:annotation>", t.end())
        if close < 0:
            raise ValueError("the file could not be read")
        where = max(where, close + len("</office:annotation>"))
        if c["_name"]:
            m = re.search(r'<office:annotation-end\b[^>]*office:name="%s"[^>]*/>' % re.escape(c["_name"]), content)
            if m:
                where = max(where, m.end())
    coext = ' coext:date-utc="%sZ"' % _esc(date) if "xmlns:coext=" in content[:4000] else ""
    note = (f'<office:annotation loext:parent-name="{name}"{coext}><dc:creator>{_esc(author)}</dc:creator>'
            f'<dc:date>{_esc(date)}</dc:date>' + "".join(f"<text:p>{_esc(p)}</text:p>" for p in paras) + "</office:annotation>")
    edits.append((where, where, note))
    root = re.search(r"<office:document-content\b[^>]*>", content)
    if root is None:
        raise ValueError("the file could not be read")
    for prefix, uri in (("loext", _LOEXT), ("dc", _DC), ("text", _TEXT)):
        if f"xmlns:{prefix}=" not in root.group(0):
            edits.append((root.end() - 1, root.end() - 1, f' xmlns:{prefix}="{uri}"'))
    for start, end, new in sorted(edits, key=lambda e: -e[0]):
        content = content[:start] + new + content[end:]
    return {"content.xml": content.encode()}


# ---------------------------------------------------------------------------------------- writing notes on cells
_SHEET_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml"
_VML_TYPE = "application/vnd.openxmlformats-officedocument.vmlDrawing"
_CELL = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}")
_XML_TAGS = re.compile(r"""<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<(/?)([^\s/>!?]+)((?:[^>"']|"[^"]*"|'[^']*')*?)(/?)>""", re.S)
# the children of a worksheet that come after its ``legacyDrawing``
_AFTER_LEGACY = {"legacyDrawingHF", "drawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst"}
_VML_NS = (("v", "urn:schemas-microsoft-com:vml"), ("o", "urn:schemas-microsoft-com:office:office"),
           ("x", "urn:schemas-microsoft-com:office:excel"))
_NOTE_SHAPE_TYPE = ('<v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202" path="m,l,21600r21600,l21600,xe">'
                    '<v:stroke joinstyle="miter"/><v:path gradientshapeok="t" o:connecttype="rect"/></v:shapetype>')


def _cell_of(ref: str) -> tuple[int, int]:
    """``(column, row)`` of ``B7``, each from 1."""
    letters = ref.rstrip("0123456789")
    col = 0
    for ch in letters:
        col = col * 26 + ord(ch) - 64
    return col, int(ref[len(letters):])


def _notes_part(zf, sheet: str) -> str | None:
    return next((path for t, path in filetext._rels(zf, sheet).values() if t.endswith("/comments")), None)


def notes_on(zf, sheet: str) -> dict[str, str]:
    """The words of the notes of one sheet part, by cell (``"B7"``). ``ValueError`` for notes that cannot be read, which cannot be added to."""
    part = _notes_part(zf, sheet)
    if part is None or part not in zf.namelist():
        return {}
    root = filetext._xml(zf, part)
    if root is None:
        raise ValueError(f"{part} could not be read")
    return {(c.get("ref") or "").upper(): "".join(t.text or "" for t in c.iter("{%s}t" % _SS)) for c in root.iter("{%s}comment" % _SS)}


def cell_notes(data: bytes, sheets) -> dict[tuple[str, str], str]:
    """The words of the notes the cells of the sheet parts ``sheets`` have: ``{(sheet part, "B7"): words}``."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return {(s, ref): words for s in set(sheets) for ref, words in notes_on(zf, s).items()}
    except zipfile.BadZipFile:
        raise ValueError("the file could not be read") from None


def place_in_sheet(xml: str, after: set[str]) -> tuple[int, str, re.Match]:
    """``(where, prefix, the worksheet's own tag)``: where a new child of the worksheet goes in the sheet's XML so that it stands before
    the first of those the schema puts after it (``after``), and the prefix of the worksheet's tags."""
    depth, at, prefix, root, held = 0, None, "", None, None
    for m in _XML_TAGS.finditer(xml):
        if m.group(2) is None:
            continue
        closing, name, closed = m.group(1), m.group(2).rsplit(":", 1)[-1], m.group(4)
        if closing:
            depth -= 1
            if depth == 0:
                at = m.start()
                break
            continue
        if depth == 0:
            root, prefix = m, m.group(2)[:-len(name)]
        elif depth == 1:
            if name in after:
                at = m.start()
                break
            held = m.start() if name == "AlternateContent" else None
        elif held is not None and name not in ("Choice", "Fallback"):
            if name in after:
                at = held
                break
            held = None
        if not closed:
            depth += 1
    if root is None or at is None:
        raise ValueError("a sheet is not well-formed")
    return at, prefix, root


def _with_legacy_drawing(xml: str, rid: str) -> str:
    """The sheet's XML with its ``legacyDrawing`` in the place the schema gives it among the worksheet's children."""
    at, prefix, root = place_in_sheet(xml, _AFTER_LEGACY)
    xml = xml[:at] + f'<{prefix}legacyDrawing r:id="{rid}"/>' + xml[at:]
    if "xmlns:r=" not in root.group(0):
        end = root.end() - 1
        xml = xml[:end] + f' xmlns:r="{_R}"' + xml[end:]
    return xml


def _new_part(names: set[str], make) -> str:
    n = 1
    while make(n).lower() in names:
        n += 1
    names.add(make(n).lower())
    return make(n)


class _Shapes:
    """The shape numbers a workbook's VML drawings use: each drawing owns blocks of 1024 (``o:idmap``), and no number is
    used twice in the workbook."""

    def __init__(self, zf: zipfile.ZipFile):
        texts = [zf.read(n).decode("utf-8", "replace") for n in zf.namelist() if n.lower().endswith(".vml")]
        self.blocks = {int(i) for t in texts for i in _Shapes.blocks_of(t)}
        self.blocks |= {int(i) // 1024 for t in texts for i in re.findall(r"_x0000_s(\d+)", t)}

    @staticmethod
    def blocks_of(vml: str) -> list[int]:
        return [int(i) for data in re.findall(r'<o:idmap\b[^<>]*?\bdata="([^"]*)"', vml)
                for i in data.split(",") if i.strip().isdigit()]

    def block(self) -> int:
        n = max(self.blocks | {0}) + 1
        self.blocks.add(n)
        return n

    def take(self, vml: str, count: int) -> tuple[str, list[int]]:
        """``count`` new numbers for the drawing ``vml`` (and the drawing with any new block said in it)."""
        own = _Shapes.blocks_of(vml)
        mine = {int(i) for i in re.findall(r"_x0000_s(\d+)", vml)}
        block = max(own) if own else None
        last = max([i for i in mine if i // 1024 == block] + [block * 1024]) if block is not None else None
        out = []
        for _ in range(count):
            if last is None or (last + 1) // 1024 != block:
                block = self.block()
                last = block * 1024
                if re.search(r'<o:idmap\b[^<>]*?\bdata="', vml):
                    vml = re.sub(r'(<o:idmap\b[^<>]*?\bdata=")([^"]*)"', lambda m: f'{m.group(1)}{m.group(2)},{block}"', vml, count=1)
                else:
                    layout = f'<o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="{block}"/></o:shapelayout>'
                    vml = re.sub(r"<xml\b[^<>]*>", lambda m: m.group(0) + layout, vml, count=1)
            last += 1
            out.append(last)
        return vml, out


def _note_shape(number: int, ref: str) -> str:
    col, row = _cell_of(ref)
    col, row = col - 1, row - 1
    anchor = f"{col + 1}, 15, {max(row - 1, 0)}, 10, {col + 3}, 15, {row + 3}, 4"
    return (f'<v:shape id="_x0000_s{number}" type="#_x0000_t202" style="position:absolute;margin-left:80pt;margin-top:2pt;'
            'width:160pt;height:80pt;z-index:1;visibility:hidden" fillcolor="#ffffe1" o:insetmode="auto">'
            '<v:fill color2="#ffffe1"/><v:shadow on="t" color="black" obscured="t"/><v:path o:connecttype="none"/>'
            '<v:textbox style="mso-direction-alt:auto"><div style="text-align:left"></div></v:textbox>'
            f'<x:ClientData ObjectType="Note"><x:MoveWithCells/><x:SizeWithCells/><x:Anchor>{anchor}</x:Anchor>'
            f'<x:AutoFill>False</x:AutoFill><x:Row>{row}</x:Row><x:Column>{col}</x:Column></x:ClientData></v:shape>')


def _with_notes(comments: str | None, author: str, notes: list[tuple[str, str]]) -> str:
    """A sheet's notes part (a new one when ``comments`` is None) with ``notes`` (``[(ref, words)]``) by ``author``."""
    if comments is None:
        comments = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<comments xmlns="{_SS}"><authors/><commentList/></comments>')
    block = re.search(r"<((?:[A-Za-z_][\w.-]*:)?)authors(?=[\s/>])[^<>]*?(?:/>|>(.*?)</\1authors>)", comments, re.S)
    if block is None:
        raise ValueError("the workbook's notes could not be read")
    p = block.group(1)
    names = [html.unescape(m.group(1) or "") for m in
             re.finditer(rf"<{p}author(?=[\s/>])[^<>]*?(?:/>|>(.*?)</{p}author>)", block.group(2) or "", re.S)]
    who = names.index(author) if author in names else len(names)
    if who == len(names):
        comments = _into(comments, "authors", lambda p: f"<{p}author>{xml_escape(author)}</{p}author>")
    comments = _into(comments or "", "commentList", lambda p: "".join(
        f'<{p}comment ref="{ref}" authorId="{who}"><{p}text><{p}t xml:space="preserve">{xml_escape(words)}</{p}t></{p}text></{p}comment>'
        for ref, words in notes))
    if comments is None:
        raise ValueError("the workbook's notes could not be read")
    return comments


def add_cell_notes(data: bytes, notes: list[tuple[str, str, str]], author: str) -> tuple[bytes, list[tuple[str, str]]]:
    """The workbook with a note by ``author`` on each cell of ``notes`` (``[(sheet part, "B7", words)]``): Excel's classic
    note (``xl/comments*.xml``, the VML drawing Excel needs to show it, the sheet's relationships, its
    ``legacyDrawing`` and the content types). A sheet that has notes gets these added to them. Returns ``(file, not
    written)``, ``not written`` being the ``(sheet part, ref)`` of each note left out: its cell has a note already (a
    cell has one; a second note here for a cell is left out too), it has no words, or it names no sheet or cell of the
    file. Every ``@`` is taken out of the words: in a workbook a typed ``@name`` mentions that person. ``ValueError``
    when the file cannot be read or written: nothing is written then."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("the file could not be read") from None
    author = clean(author).replace("\n", " ") or "Nova"
    changed: dict[str, bytes] = {}
    skipped: list[tuple[str, str]] = []
    with zf:
        if len(zf.infolist()) > MAX_PARTS:
            raise ValueError("the file could not be read")

        def held(name):
            return changed[name].decode() if name in changed else _part(zf, name)

        types = held("[Content_Types].xml")
        if types is None:
            raise ValueError("the file could not be read")
        names = {n.lower() for n in zf.namelist()}
        shapes = _Shapes(zf)
        by_sheet: dict[str, list[tuple[str, str]]] = {}
        for sheet, ref, words in notes:
            by_sheet.setdefault(sheet, []).append((str(ref).upper(), clean(str(words or "").replace("@", ""))))
        for sheet, wanted in by_sheet.items():
            xml = held(sheet) if sheet.lower() in names else None
            if xml is None or not re.search(r"<(?:[A-Za-z_][\w.-]*:)?worksheet(?=[\s>])", xml):
                skipped += [(sheet, ref) for ref, _ in wanted]
                continue
            part = _notes_part(zf, sheet)
            taken = set(notes_on(zf, sheet))
            fresh: list[tuple[str, str]] = []
            for ref, words in wanted:
                if not words or not _CELL.fullmatch(ref) or ref in taken:
                    skipped.append((sheet, ref))
                else:
                    taken.add(ref)
                    fresh.append((ref, words))
            if not fresh:
                continue
            folder = posixpath.dirname(sheet)
            rels_name = posixpath.join(folder, "_rels", posixpath.basename(sheet) + ".rels")
            rels = held(rels_name) or ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                       f'<Relationships xmlns="{_PKG}"></Relationships>')

            def related(kind, path):
                nonlocal rels
                rid = _new_id(rels)
                rels = _into(rels, "Relationships", lambda p: f'<{p}Relationship Id="{rid}" Type="{_OFFICE_REL}{kind}" '
                             f'Target="{posixpath.relpath(path, folder or ".")}"/>')
                if rels is None:
                    raise ValueError("the file could not be written")
                return rid

            if part is None or part.lower() not in names:
                if part is not None:
                    raise ValueError("the workbook's notes could not be read")
                part = _new_part(names, lambda n: f"xl/comments{n}.xml")
                related("comments", part)
                changed[part] = _with_notes(None, author, fresh).encode()
            else:
                changed[part] = _with_notes(held(part), author, fresh).encode()
            if f'PartName="/{part}"' not in types:
                types = _into(types, "Types", lambda p: f'<{p}Override PartName="/{part}" ContentType="{_SHEET_TYPE}"/>')
            legacy = re.search(r"<(?:[A-Za-z_][\w.-]*:)?legacyDrawing\s[^<>]*?\br:id=\"([^\"]*)\"", xml)
            if legacy:
                got = filetext._rels(zf, sheet).get(legacy.group(1))
                vml = held(got[1]) if got else None
                if vml is None or "</xml>" not in vml:
                    raise ValueError("the workbook's notes could not be read")
                drawing = got[1]
            else:
                drawing = _new_part(names, lambda n: f"xl/drawings/vmlDrawing{n}.vml")
                vml = ('<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
                       'xmlns:x="urn:schemas-microsoft-com:office:excel"></xml>')
                changed[sheet] = _with_legacy_drawing(xml, related("vmlDrawing", drawing)).encode()
            root = re.search(r"<xml\b[^<>]*>", vml)
            if root is None:
                raise ValueError("the workbook's notes could not be read")
            missing = "".join(f' xmlns:{p}="{uri}"' for p, uri in _VML_NS if f"xmlns:{p}=" not in root.group(0))
            vml = vml[:root.end() - 1] + missing + vml[root.end() - 1:]
            vml, numbers = shapes.take(vml, len(fresh))
            added = "" if re.search(r"""id=["']_x0000_t202["']""", vml) else _NOTE_SHAPE_TYPE
            added += "".join(_note_shape(i, ref) for i, (ref, _) in zip(numbers, fresh))
            end = vml.rfind("</xml>")
            changed[drawing] = (vml[:end] + added + vml[end:]).encode()
            changed[rels_name] = rels.encode()
        if types is None:
            raise ValueError("the file could not be written")
        if not changed:
            return data, skipped
        if not re.search(r"""<(?:\w+:)?Default\b[^<>]*\bExtension=["']vml["']""", types, re.I):
            types = _into(types, "Types", lambda p: f'<{p}Default Extension="vml" ContentType="{_VML_TYPE}"/>')
        changed["[Content_Types].xml"] = types.encode()
    return rewrite(data, changed), skipped


def reword_notes(data: bytes, words: dict[tuple[str, str], str]) -> bytes:
    """The workbook with the note on each cell of ``words`` (``{(sheet part, "B7"): words}``, a cell that has one) saying those words, by the
    author it had and as plain text; one given no words is gone, with the shape Excel shows it in."""
    changed: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for sheet in dict.fromkeys(s for s, _ in words):
            mine = {ref: clean(w) for (s, ref), w in words.items() if s == sheet}
            part = _notes_part(zf, sheet)
            xml = _part(zf, part) if part else None
            if xml is None:
                raise ValueError("the workbook's notes could not be read")

            def one(m):
                ref = re.search(r"""\sref=["']([^"']*)["']""", m.group(3))
                said = mine.get(ref.group(1).upper()) if ref else None
                if said is None:
                    return m.group(0)
                p = m.group(2)
                text = f'<{p}text><{p}t xml:space="preserve">{xml_escape(said)}</{p}t></{p}text>'
                return m.group(1) + re.sub(rf"<{p}text(?=[\s/>])[^<>]*?(?:/>|>.*?</{p}text>)", lambda _: text, m.group(4), count=1, flags=re.S) \
                    + f"</{p}comment>" if said else ""
            changed[part] = re.sub(r"(<((?:[A-Za-z_][\w.-]*:)?)comment(\s[^<>]*)>)(.*?)</\2comment>", one, xml, flags=re.S).encode()
            gone = {_cell_of(ref) for ref, said in mine.items() if not said}
            drawing = next((path for t, path in filetext._rels(zf, sheet).values() if t.endswith("/vmlDrawing")), None)
            vml = _part(zf, drawing) if gone and drawing else None
            if vml is None:
                continue

            def shape(m):
                row, col = (re.search(rf"<x:{n}>\s*(\d+)\s*</x:{n}>", m.group(0)) for n in ("Row", "Column"))
                is_note = 'ObjectType="Note"' in m.group(0) and row and col
                return "" if is_note and (int(col.group(1)) + 1, int(row.group(1)) + 1) in gone else m.group(0)
            changed[drawing] = re.sub(r"<v:shape\b.*?</v:shape>", shape, vml, flags=re.S).encode()
    return rewrite(data, changed) if changed else data


def mark_notes(data: bytes, lines: dict[tuple[str, str], str], done, mark: str) -> tuple[bytes, set[tuple[str, str]]]:
    """The workbook with a line that starts with ``mark`` in the note on each cell of ``lines`` (``{(sheet part, "B7"): line}``): a new note by
    Nova, or the first line of the note the cell has. The cells ``done`` lose such a line from theirs; a note with nothing else in it is gone.
    Returns ``(file, the cells whose note holds the mark)``; a workbook whose notes cannot be read or written comes back as it was, with none."""
    try:
        held = cell_notes(data, {s for s, _ in [*lines, *done]})
        words = {c: "\n".join(t for t in held[c].split("\n") if not t.startswith(mark)) for c in done if mark in held.get(c, "")}
        words |= {c: f"{line}\n{held[c]}" for c, line in lines.items() if c in held and mark not in held[c]}
        made = reword_notes(data, words) if words else data
        made, skipped = add_cell_notes(made, [(*c, line) for c, line in lines.items() if c not in held], "Nova")
    except ValueError:
        return data, set()
    return made, set(lines) - set(skipped)
