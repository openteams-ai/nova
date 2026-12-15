"""The comments written inside an office file, and whom they mention.

A Word file (``.docx``) keeps its comments in ``word/comments.xml``, a link in one through ``word/_rels/comments.xml.rels``;
an OpenDocument text (``.odt``) keeps them as ``office:annotation`` in ``content.xml``. Collabora writes a mention as a
link on the text "@name" whose address is the page of the member in Nova (``/team/<member id>``): that link is what
says who was mentioned.

The file is untrusted, and is read as ``filetext`` reads one (the same limits, no entities, nothing followed): a file
declaring a DTD is not read, no more than :data:`filetext.MAX_XML` bytes of XML are inflated, and an archive of more
than :data:`MAX_PARTS` parts, or holding more than :data:`MAX_COMMENTS` comments, is read only as far as that. A
spreadsheet's and a presentation's comments cannot hold a link, so they name nobody here: :func:`comments_in` gives none
for them.
"""

from __future__ import annotations

import io
import re
import urllib.parse
import zipfile

from . import filetext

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
_FIELD_LINK = re.compile(r'^\s*HYPERLINK\s+"([^"]{1,2000})"', re.I)
_MEMBER_PAGE = re.compile(r"(?:^|/)team/([^/?#]+)/?$")
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]*[a-z0-9]")  # a member id as ``@id`` reads it


# Spreadsheets and presentations: their comments hold no link, so a mention can't be read from them (``comments_in`` gives
# none for these kinds).
NO_LINK_KINDS = {"ods", "xls", "xlsx", "xlsm", "xlsb", "xltx", "xltm", "csv", "odp", "ppt", "pptx", "pptm", "ppsx", "potx"}
NO_MENTION_NOTICE = ("Mentions work in text documents. To ask someone about this file, use the comments on the record page.")


def holds_no_links(ext: str) -> bool:
    """True for a spreadsheet or a presentation: an ``@`` in a comment written in it reaches no one."""
    return (ext or "").lower() in NO_LINK_KINDS


def comments_in(data: bytes, ext: str) -> list[dict]:
    """The comments of a Word or OpenDocument text file as ``[{"text", "links"}]``: the words of each and the addresses
    of the links in them, in file order. ``[]`` for any other kind of file, and for a file that is not read."""
    if ext not in ("docx", "odt") or not data:
        return []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if len(zf.infolist()) > MAX_PARTS:
                return []
            return _docx(zf) if ext == "docx" else _odt(zf)
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError):
        return []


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
    out = []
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
        out.append({"text": "\n".join(paras).strip()[:MAX_WORDS], "links": links[:MAX_LINKS]})
    return out


def _odt(zf: zipfile.ZipFile) -> list[dict]:
    root = filetext._xml(zf, "content.xml")
    if root is None:
        return []
    out = []
    for a in root.iter("{%s}annotation" % _OFFICE):
        if len(out) >= MAX_COMMENTS:
            break
        paras = ["".join(p.itertext()) for p in a.iter("{%s}p" % _TEXT)]
        links = [x.get("{%s}href" % _XLINK) for x in a.iter("{%s}a" % _TEXT) if x.get("{%s}href" % _XLINK)]
        out.append({"text": "\n".join(paras).strip()[:MAX_WORDS], "links": links[:MAX_LINKS]})
    return out


def member_of(link: str) -> str:
    """The member id a link to a member's page names (``…/team/<id>``, under whatever prefix and host), or ''."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(link or "").path)
    got = _MEMBER_PAGE.search(path)
    return got.group(1) if got and _ID.fullmatch(got.group(1)) else ""


def mentioned(comments: list[dict]) -> dict[str, str]:
    """Each member the comments link to, with the words of the first comment that does: ``{member id: comment}``."""
    out: dict[str, str] = {}
    for c in comments:
        for link in c["links"]:
            mid = member_of(link)
            if mid and mid not in out:
                out[mid] = c["text"]
    return out
