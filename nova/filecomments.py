"""The comments written inside an office file, and whom they mention.

A Word file (``.docx``) keeps its comments in ``word/comments.xml``, a link in one through ``word/_rels/comments.xml.rels``;
an OpenDocument text (``.odt``) keeps them as ``office:annotation`` in ``content.xml``. Collabora writes a mention as a
link on the text "@name" whose address is the page of the member in Nova (``/team/<member id>``): that link is what
says who was mentioned.

The file is untrusted, and is read as ``filetext`` reads one (the same limits, no entities, nothing followed): a file
declaring a DTD is not read, no more than :data:`filetext.MAX_XML` bytes of XML are inflated, and an archive of more
than :data:`MAX_PARTS` parts, or holding more than :data:`MAX_COMMENTS` comments, is read only as far as that.

A spreadsheet's and a presentation's comments are read too (``xlsx``, ``ods``, ``pptx``, ``odp``), but Collabora writes no
link in them, and no reply: a mention there is the plain words ``@<name>`` that the person typed, and :func:`named` reads
it against the members offered for the record. :data:`READ_KINDS` is the one list of the kinds whose comments Nova reads.
"""

from __future__ import annotations

import hashlib
import io
import posixpath
import re
import unicodedata
import urllib.parse
import zipfile
from xml.sax.saxutils import escape as xml_escape

from . import filetext

LINK_KINDS = ("docx", "odt")  # a mention in a comment is a link to the member's page
PLAIN_KINDS = ("xlsx", "ods", "pptx", "odp")  # a mention in a comment is the words "@<name>"
READ_KINDS = LINK_KINDS + PLAIN_KINDS  # the kinds of file whose comments Nova reads (``comments_in``, ``Wopi._tell_mentioned``)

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
_LOEXT = "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"
_FIELD_LINK = re.compile(r'^\s*HYPERLINK\s+"([^"]{1,2000})"', re.I)
_MEMBER_PAGE = re.compile(r"(?:^|/)team/([^/?#]+)/?$")
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]*[a-z0-9]")  # a member id as ``@id`` reads it


def reads(ext: str) -> bool:
    """Whether Nova reads the comments of a file of this kind."""
    return (ext or "").lower() in READ_KINDS


def comments_in(data: bytes, ext: str) -> list[dict]:
    """The comments of an office file (a Word or OpenDocument text, a spreadsheet, a presentation), in file order, each
    as ``{"key", "author", "date", "parent", "sent_key", "resolved", "text", "links"}``: the words and the addresses of
    the links in them, and where the comment sits in its thread. ``parent`` is the ``key`` of the comment it replies to
    ('' for the first of a thread). ``[]`` for any other kind of file, and for a file that is not read. A spreadsheet's
    and a presentation's comments have no ``links`` and no parent (Collabora writes neither); an Excel note's identity
    is its author and words (not its cell, which moves; two notes of one author with the same words are one). A Word file's comments come in the order of their references in
    the document (then by date), an OpenDocument text's in document order.

    Collabora renumbers a Word comment's ``w:id`` and ``w14:paraId`` on every save, and writes an OpenDocument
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
        r["sent_key"] = _hash(r["key"], r["text"])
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
    open_: dict[str, list[str]] = {}
    out: dict[str, str] = {}
    for kind, el in _walk(doc):
        if kind != "start":
            continue
        if el.tag == W + "commentRangeStart" and el.get(W + "id") is not None:
            open_[el.get(W + "id")] = []
        elif el.tag == W + "commentRangeEnd" and el.get(W + "id") in open_:
            out[el.get(W + "id")] = "".join(open_.pop(el.get(W + "id"))).strip()[:MAX_PASSAGE]
        elif el.tag == W + "t" and open_ and el.text:
            for words in open_.values():
                words.append(el.text)
    return out


def _odt_ranges(root) -> dict[str, str]:
    """The words each named annotation is attached to, by its ``office:name``: what lies between the annotation and its
    ``office:annotation-end``. An annotation with no name or no end (a point comment) has none. The words of the
    annotations themselves are not part of any range."""
    O = "{%s}" % _OFFICE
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
        if kind == "text" and not inside:
            for words in open_.values():
                words.append(el)
    return out


def _odt(zf: zipfile.ZipFile) -> list[dict]:
    root = filetext._xml(zf, "content.xml")
    if root is None:
        return []
    ranges = _odt_ranges(root)
    O, L = "{%s}" % _OFFICE, "{%s}" % _LOEXT
    out, names, wanted = [], [], []
    notes = {O + "annotation", "{%s}annotation" % _OOO}  # a text's and a sheet's, and a slide's (Impress writes its own)
    for a in (el for el in root.iter() if el.tag in notes):
        if len(out) >= MAX_COMMENTS:
            break
        paras = ["".join(p.itertext()) for p in a.iter("{%s}p" % _TEXT)]
        links = [x.get("{%s}href" % _XLINK) for x in a.iter("{%s}a" % _TEXT) if x.get("{%s}href" % _XLINK)]
        who, when = a.find("{%s}creator" % _DC), a.find("{%s}date" % _DC)
        names.append(a.get(O + "name") or "")
        wanted.append(a.get(L + "parent-name") or "")
        out.append(
            {
                "author": (who.text or "") if who is not None else "",
                "date": (when.text or "") if when is not None else "",
                "resolved": (a.get(L + "resolved") or "") == "true",
                "text": "\n".join(paras).strip()[:MAX_WORDS],
                "links": links[:MAX_LINKS],
                "passage": ranges.get(a.get(O + "name") or "", ""),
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
    for root, _name in _read_parts(budget, _comment_parts(budget, "xl/workbook.xml", pages)):
        authors = [(a.text or "") for a in root.iter(S + "author")]
        for c in root.iter(S + "comment"):
            if len(out) >= MAX_COMMENTS:
                return _keyed(out, [None] * len(out))
            who = c.get("authorId") or ""
            words = "".join(t.text or "" for t in c.iter(S + "t")).strip()[:MAX_WORDS]
            out.append({"author": authors[int(who)] if who.isdigit() and int(who) < len(authors) else "",
                        "date": _hash(words), "resolved": False, "text": words, "links": []})
    return _keyed(out, [None] * len(out))


def _pptx(zf: zipfile.ZipFile) -> list[dict]:
    """A slide's comments as Collabora writes them in ``ppt/comments/comment*.xml``: the author (by name, from
    ``commentAuthors.xml``), the time and the words. (It writes a second copy as ``modernComment_*.xml``, with ids that
    change on every save; that one is not read.)"""
    P = "{%s}" % _P
    root = filetext._xml(zf, "ppt/commentAuthors.xml")
    names = {a.get("id"): a.get("name") or "" for a in root.iter(P + "cmAuthor")} if root is not None else {}
    budget = _Inflate(zf)
    pres = budget.xml("ppt/presentation.xml")
    pages = [(i.get("{%s}id" % _R), "") for i in (pres.iter(P + "sldId") if pres is not None else ())][:filetext.MAX_SLIDES]
    out = []
    for cm, _name in _read_parts(budget, _comment_parts(budget, "ppt/presentation.xml", pages)):
        for c in cm.iter(P + "cm"):
            if len(out) >= MAX_COMMENTS:
                return _keyed(out, [None] * len(out))
            t = c.find(P + "text")
            out.append({"author": names.get(c.get("authorId") or "", ""), "date": c.get("dt") or "", "resolved": False,
                        "text": ("".join(t.itertext()) if t is not None else "").strip()[:MAX_WORDS], "links": []})
    return _keyed(out, [None] * len(out))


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

    It writes what Collabora writes for a reply (see ``docs/plans/file-comment-threads.md``) so that it shows threaded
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
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as nz:
            for info in zf.infolist():
                nz.writestr(info, changed.pop(info.filename, None) if info.filename in changed else zf.read(info))
            for name, blob in changed.items():
                nz.writestr(name, blob)
    return out.getvalue(), _hash(author, date + ("Z" if ext == "docx" else ""), parent_key)


def _esc(s: str) -> str:
    return xml_escape(s, {'"': "&quot;"})


def _part(zf: zipfile.ZipFile, name: str) -> str | None:
    try:
        return zf.read(name).decode("utf-8")
    except KeyError:
        return None


def _docx_reply(zf, parent, thread, author, initials, date, paras) -> dict:
    changed: dict = {}
    comments = _part(zf, "word/comments.xml")
    doc = _part(zf, "word/document.xml")
    if comments is None or doc is None or not parent.get("_para"):
        raise ValueError("the comment it answers cannot be found in the file")
    used = set(re.findall(r'w14:paraId="([0-9A-Fa-f]{8})"', comments + doc))
    n = max([int(i) for i in re.findall(r'<w:comment\b[^>]*?\bw:id="(\d+)"', comments)] + [-1]) + 1
    pid = 0x4E6F7600
    new_ids = []
    for _ in paras:
        while f"{pid:08X}" in used:
            pid += 1
        used.add(f"{pid:08X}")
        new_ids.append(f"{pid:08X}")
    body = "".join(
        f'<w:p w14:paraId="{new_ids[i]}">' + ("<w:r><w:annotationRef/></w:r>" if i == 0 else "")
        + f'<w:r><w:t xml:space="preserve">{_esc(p)}</w:t></w:r></w:p>' for i, p in enumerate(paras))
    mine = (f'<w:comment w:id="{n}" w:author="{_esc(author)}" w:date="{_esc(date)}Z" w:initials="{_esc(initials)}">'
            f'{body}</w:comment>')
    head = re.search(r"<w:comments\b[^>]*>", comments)
    if head is None or "</w:comments>" not in comments:
        raise ValueError("the file's comments could not be read")
    start = head.group(0)
    if "xmlns:w14=" not in start:
        start2 = start[:-1] + f' xmlns:w14="{_W14}">'
        comments = comments.replace(start, start2, 1)
    changed["word/comments.xml"] = comments.replace("</w:comments>", mine + "</w:comments>", 1).encode()
    last = new_ids[-1]
    # commentsExtended.xml: the link to the parent (created, with its type and its relationship, when the file has none)
    link = f'<w15:commentEx w15:paraId="{last}" w15:paraIdParent="{parent["_para"]}" w15:done="0"/>'
    ext_xml = _part(zf, "word/commentsExtended.xml")
    if ext_xml is None:
        changed["word/commentsExtended.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w15:commentsEx xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
            f'xmlns:w15="{_W15}" mc:Ignorable="w15">{link}</w15:commentsEx>').encode()
        ct = _part(zf, "[Content_Types].xml")
        rels = _part(zf, "word/_rels/document.xml.rels")
        if ct is None or rels is None:
            raise ValueError("the file could not be written")
        changed["[Content_Types].xml"] = ct.replace("</Types>", '<Override PartName="/word/commentsExtended.xml" ContentType='
                                                    '"application/vnd.openxmlformats-officedocument.wordprocessingml.'
                                                    'commentsExtended+xml"/></Types>', 1).encode()
        k = 1
        while f'Id="rId{k}"' in rels:
            k += 1
        changed["word/_rels/document.xml.rels"] = rels.replace(
            "</Relationships>", f'<Relationship Id="rId{k}" Type="http://schemas.microsoft.com/office/2011/relationships/'
            'commentsExtended" Target="commentsExtended.xml"/></Relationships>', 1).encode()
    else:
        close = re.search(r"</(\w+):commentsEx>", ext_xml)
        if close is None:
            raise ValueError("the file's comments could not be read")
        changed["word/commentsExtended.xml"] = ext_xml.replace(
            close.group(0), link.replace("w15:", close.group(1) + ":") + close.group(0), 1).encode()
    ids = _part(zf, "word/commentsIds.xml")
    if ids is not None and "</w16cid:commentsIds>" in ids:
        changed["word/commentsIds.xml"] = ids.replace(
            "</w16cid:commentsIds>", f'<w16cid:commentId w16cid:paraId="{last}" w16cid:durableId="{last}"/></w16cid:commentsIds>',
            1).encode()
    cex = _part(zf, "word/commentsExtensible.xml")
    if cex is not None and "</w16cex:commentsExtensible>" in cex:
        changed["word/commentsExtensible.xml"] = cex.replace(
            "</w16cex:commentsExtensible>", f'<w16cex:commentExtensible w16cex:durableId="{last}" '
            f'w16cex:dateUtc="{_esc(date)}Z"/></w16cex:commentsExtensible>', 1).encode()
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
