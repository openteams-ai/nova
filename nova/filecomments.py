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
import re
import urllib.parse
import zipfile

from . import filetext

LINK_KINDS = ("docx", "odt")  # a mention in a comment is a link to the member's page
PLAIN_KINDS = ("xlsx", "ods", "pptx", "odp")  # a mention in a comment is the words "@<name>"
READ_KINDS = LINK_KINDS + PLAIN_KINDS  # the kinds of file whose comments Nova reads (``comments_in``, ``Wopi._tell_mentioned``)

MAX_PARTS = 5000  # parts of one archive: more is not read
MAX_COMMENTS = 2000  # comments of one file read
MAX_LINKS = 50  # links of one comment read
MAX_WORDS = 5000  # characters of one comment kept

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
    """The comments of an office file (a Word or OpenDocument text, a spreadsheet, a presentation), in file order, each as ``{"key", "author", "date", "parent",
    "sent_key", "resolved", "text", "links"}``: the words and the addresses of the links in them, and where the comment
    sits in its thread. ``parent`` is the ``key`` of the comment it replies to ('' for the first of a thread). ``[]``
    for any other kind of file, and for a file that is not read. A spreadsheet's and a presentation's comments have no
    ``links`` and no parent (Collabora writes neither); an Excel note's identity is its sheet and cell. A Word file's comments come in the order of their
    references in the document (then by date), an OpenDocument text's in document order.

    Collabora renumbers a Word comment's ``w:id`` and ``w14:paraId`` on every save, and writes an OpenDocument
    annotation's name on only some comments, so neither can name a comment across saves. Two keys do, both hashes:

    - ``key``, the identity: the author, the date and the parent's ``key``, no words. It is the reply target and the
      anchor of a thread. Editing a comment's words, or resolving it, keeps it, so nothing below it moves.
    - ``sent_key``: the ``key`` and the comment's own words. Whether a mention or follow-up was already sent is told
      by it: editing a comment's words gives it a new one, and the same identity.

    Two comments by one author in the same second (a Word date has whole seconds) with the same parent share a
    ``key``."""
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
            }
        )
    at = {pid: i for i, pid in enumerate(para_ids) if pid}
    up = [at.get(extra[pid][0]) if pid in extra and extra[pid][0] else None for pid in para_ids]
    order = sorted(range(len(out)), key=lambda i: (placed[i], out[i]["date"], i))
    back = {old: new for new, old in enumerate(order)}
    return _keyed([out[i] for i in order], [None if up[i] is None else back.get(up[i]) for i in order])


def _odt(zf: zipfile.ZipFile) -> list[dict]:
    root = filetext._xml(zf, "content.xml")
    if root is None:
        return []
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
            }
        )
    at = {n: i for i, n in enumerate(names) if n}
    return _keyed(out, [at.get(w) if w else None for w in wanted])


def _xlsx(zf: zipfile.ZipFile) -> list[dict]:
    """An Excel note (``xl/comments*.xml``): its author, its words, and the cell it sits on. It has no date, so the
    sheet and cell stand in for it (a cell holds one note)."""
    S = "{%s}" % _SS
    sheets = {}  # comments part -> the name of its sheet
    wb = filetext._xml(zf, "xl/workbook.xml")
    rels = {}
    rr = filetext._xml(zf, "xl/_rels/workbook.xml.rels")
    for r in rr.iter("{%s}Relationship" % _PKG) if rr is not None else ():
        if r.get("Id") and r.get("Target"):
            rels[r.get("Id")] = r.get("Target")
    order = []
    for sh in wb.iter(S + "sheet") if wb is not None else ():
        target = rels.get(sh.get("{%s}id" % _R) or "") or ""
        part = "xl/" + target.lstrip("/").removeprefix("xl/") if target else ""
        order.append((part, sh.get("name") or ""))
    for part, name in order:
        sr = filetext._xml(zf, part.replace("worksheets/", "worksheets/_rels/") + ".rels") if part else None
        for r in sr.iter("{%s}Relationship" % _PKG) if sr is not None else ():
            if (r.get("Type") or "").endswith("/comments") and r.get("Target"):
                sheets["xl/" + (r.get("Target") or "").replace("../", "").lstrip("/").removeprefix("xl/")] = name
    parts = sorted((n for n in zf.namelist() if re.fullmatch(r"xl/comments\d*\.xml", n)),
                   key=lambda n: (list(sheets).index(n) if n in sheets else len(sheets), n))
    out = []
    for part in parts:
        root = filetext._xml(zf, part)
        if root is None:
            continue
        authors = [(a.text or "") for a in root.iter(S + "author")]
        for c in root.iter(S + "comment"):
            if len(out) >= MAX_COMMENTS:
                break
            who = c.get("authorId") or ""
            words = "".join(t.text or "" for t in c.iter(S + "t"))
            out.append({"author": authors[int(who)] if who.isdigit() and int(who) < len(authors) else "",
                        "date": f"{sheets.get(part, part)}!{c.get('ref') or ''}", "resolved": False,
                        "text": words.strip()[:MAX_WORDS], "links": []})
    return _keyed(out, [None] * len(out))


def _pptx(zf: zipfile.ZipFile) -> list[dict]:
    """A slide's comments as Collabora writes them in ``ppt/comments/comment*.xml``: the author (by name, from
    ``commentAuthors.xml``), the time and the words. (It writes a second copy as ``modernComment_*.xml``, with ids that
    change on every save; that one is not read.)"""
    P = "{%s}" % _P
    root = filetext._xml(zf, "ppt/commentAuthors.xml")
    names = {a.get("id"): a.get("name") or "" for a in root.iter(P + "cmAuthor")} if root is not None else {}
    parts = sorted((n for n in zf.namelist() if re.fullmatch(r"ppt/comments/comment\d+\.xml", n)),
                   key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[1]).group()))
    out = []
    for part in parts:
        cm = filetext._xml(zf, part)
        for c in cm.iter(P + "cm") if cm is not None else ():
            if len(out) >= MAX_COMMENTS:
                break
            t = c.find(P + "text")
            out.append({"author": names.get(c.get("authorId") or "", ""), "date": c.get("dt") or "", "resolved": False,
                        "text": ("".join(t.itertext()) if t is not None else "").strip()[:MAX_WORDS], "links": []})
    return _keyed(out, [None] * len(out))


def named(text: str, people: list[dict]) -> tuple[list[str], list[str]]:
    """The members the plain words ``@<name>`` in a comment name, given ``people`` (``[{"id", "name"}]``, the members
    offered for the record): ``(ids, unmatched)``. A name is read at an ``@`` that does not follow a letter or digit, up
    to a character that is not a letter or digit, ignoring case, the longest name first. ``unmatched`` is the reason
    for each ``@`` that named nobody ("none") or more than one ("several"); the words typed are not kept."""
    by_name: dict[str, list[str]] = {}
    for p in people:
        n = " ".join(str(p.get("name") or "").split()).casefold()
        if n and p["id"] not in by_name.setdefault(n, []):
            by_name[n].append(p["id"])
    longest = sorted(by_name, key=lambda n: (-len(n), n))
    flat = " ".join((text or "").split()).casefold()
    ids: list[str] = []
    unmatched: list[str] = []
    i = 0
    while True:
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
