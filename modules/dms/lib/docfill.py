"""A Word file's fill-in fields (content controls), read and written by the document converter.

``structure`` reads them with ``/cool/extract-document-structure`` and ``fill`` writes them with
``/cool/transform-document-structure``, by the control's index (a tag may appear several times in one template, and every
occurrence gets its tag's value). They ask the converter the core reads office files with (``nova/integrations/convert.py``:
``NOVA_COLLABORA_CONVERT_URL``, else the server ``NOVA_COLLABORA_URL`` names), with its limits and pause, wait as conversion
does while it is busy, and say what went wrong in words (:class:`CollaboraError`). Nothing here edits a file in the browser:
that is whatever editor the organization has installed.
"""

from __future__ import annotations

import io
import json
import logging
import re
import socket
import time
import urllib.error
import urllib.request
import zipfile

from nova.integrations import convert as _convert
from nova.integrations.convert import convert, convert_url, extension   # noqa: F401 (templates.py asks here)


# ------------------------------------------------------------------------------------------------ document templates
class CollaboraError(ValueError):
    """What went wrong asking Collabora about a template, in a sentence a person can act on."""


NOT_CONFIGURED = ("Collabora is not set up here, so a template cannot be filled: set NOVA_COLLABORA_URL (or "
                  "NOVA_COLLABORA_CONVERT_URL) to the Collabora Online the hub can reach.")
FILLABLE = {"plain-text", "rich-text", "drop-down-list", "combo-box", "date"}  # the controls whose words are written
SKIPPED = {"picture": "a picture", "checkbox": "a check box"}  # said by name; any other type is "of a kind Collabora's fill does not write"
log = logging.getLogger("nova.collabora")
MAX_PART = 20 * 1024 * 1024  # bytes of one XML part of the filled file read to clean it


def _ask(path: str, data: bytes, ext: str, fields: dict | None = None, timeout: float | None = None) -> bytes:
    """POST the file (and ``fields``) to ``path`` on Collabora and return its answer, or raise :class:`CollaboraError`."""
    url = convert_url()
    if not url:
        raise CollaboraError(NOT_CONFIGURED)
    if not data:
        raise CollaboraError("The template file is empty.")
    if len(data) > _convert.MAX_UPLOAD:
        raise CollaboraError(f"The template is larger than {_convert.MAX_UPLOAD // (1024 * 1024)} MB, which Collabora is not asked to read.")
    if _convert.is_down():
        raise CollaboraError("Collabora could not be reached a moment ago: try again in half a minute.")
    ext = re.sub(r"[^a-z0-9]", "", (ext or "").lower())[:8] or "bin"
    body, ctype = _convert._multipart(data, f"file.{ext}", fields)
    req = urllib.request.Request(f"{url}{path}", data=body, method="POST",
                                 headers={"Content-Type": ctype, "Accept": "*/*"})
    why = ""
    try:
        out = _convert.send(req, timeout)
        if len(out) > _convert.MAX_CONVERTED:
            why = f"Collabora's answer was larger than {_convert.MAX_CONVERTED // (1024 * 1024)} MB."
        elif not out:
            why = "Collabora answered with nothing."
        else:
            return out
    except _convert.Busy:
        why = "Collabora is busy: it is doing as many conversions as it does at one time. Try again in a minute."
    except urllib.error.HTTPError as e:
        why = (f"Collabora refused the file (HTTP {e.code})." if e.code != 404 else
               "This Collabora does not read a template's fields (HTTP 404): it needs a version that has "
               "extract-document-structure and transform-document-structure.")
    except (TimeoutError, socket.timeout):
        why = f"Collabora did not answer within {int(timeout or _convert.CONVERT_TIMEOUT)} seconds."
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            why = f"Collabora did not answer within {int(timeout or _convert.CONVERT_TIMEOUT)} seconds."
        else:
            why = "Collabora could not be reached."
            _convert.note_down()
    except Exception as e:  # noqa: BLE001 - a dropped connection, a short read
        why = f"Collabora's answer was cut short ({type(e).__name__})."
    log.warning("Collabora template call %s failed for a .%s file", path.rsplit("/", 1)[-1], ext)
    raise CollaboraError(why)


TEMPLATE_TYPES = {"dotx": "docx", "xltx": "xlsx", "potx": "pptx"}  # Collabora answers 500 for a template type: it is asked about the document it makes


def _not_a_template_type(ext: str) -> None:
    if (ext or "").lower() in TEMPLATE_TYPES:
        raise CollaboraError(f"Collabora is asked about documents, not template files: a .{ext.lower()} is changed to "
                             f"a .{TEMPLATE_TYPES[ext.lower()]} first.")


def structure(data: bytes, ext: str = "docx", timeout: float | None = None) -> list[dict]:
    """The fill-in fields (content controls) of a document, in the order Collabora numbers them: a list of
    ``{index, tag, alias, type, content}`` (``type`` as Collabora says it: ``plain-text``, ``rich-text``, ``picture``,
    ``drop-down-list``, ``combo-box``, ``date``, ``checkbox``). Raises :class:`CollaboraError` in words."""
    _not_a_template_type(ext)
    raw = _ask("/cool/extract-document-structure", data, ext, {"filter": "contentcontrol"}, timeout)
    try:
        found = (json.loads(raw.decode("utf-8", "replace")) or {}).get("DocStructure") or {}
    except (ValueError, AttributeError):
        raise CollaboraError("Collabora's list of the template's fields could not be read.") from None
    out = []
    for key, c in found.items():
        m = re.fullmatch(r"ContentControls\.ByIndex\.(\d+)", key)
        if m and isinstance(c, dict):
            out.append({"index": int(m.group(1)), "tag": str(c.get("tag") or ""), "alias": str(c.get("alias") or ""),
                        "type": str(c.get("type") or ""), "content": str(c.get("content") or "")})
    return sorted(out, key=lambda c: c["index"])


def _transform(data: bytes, ext: str, values: dict, timeout: float | None) -> bytes:
    sent = json.dumps({"Transforms": {f"ContentControls.ByIndex.{i}": {"content": v} for i, v in values.items()}})
    return _ask("/cool/transform-document-structure", data, ext, {"transform": sent, "format": ext}, timeout)


def fill(data: bytes, ext: str, values_by_index: dict, timeout: float | None = None) -> bytes:
    """The document with its fields filled: ``values_by_index`` is ``{index: text}`` (the indexes ``structure`` gave; an
    empty text leaves that field as it is). Written by Collabora; for a ``.docx`` the placeholder look of every field
    that now has words is then taken off (:func:`clear_placeholders`). Raises :class:`CollaboraError` in words,
    including when Collabora took the file but wrote none of the words.

    A Word file whose properties lack the page and word counts is read by Collabora but its fields are not written
    (it answers with the file as it was); then the file is converted once, which writes them, and filled again."""
    _not_a_template_type(ext)
    values = {int(i): str(v) for i, v in values_by_index.items() if str(v).strip()}
    if not values:
        raise CollaboraError("There is nothing to put in the template: every field was left empty.")
    ext = (ext or "docx").lower()

    tags = {}  # the tag each written control has, by index

    def written(doc: bytes) -> bool:
        got = structure(doc, ext, timeout)
        have = {c["index"]: c["content"] for c in got}
        tags.update({c["index"]: c["tag"] for c in got if c["index"] in values})
        return all(have.get(i, "").strip() for i in values)

    out = _transform(data, ext, values, timeout)
    if not written(out):
        out = _transform(_ask(f"/cool/convert-to/{ext}", data, ext, None, timeout), ext, values, timeout)
        if not written(out):
            raise CollaboraError("Collabora took the template but did not write the fields: it may not be a Word "
                                 "file with fill-in fields it can fill.")
    return _drop_added(data, clear_placeholders(out, tags)) if ext == "docx" else out


# a paragraph with nothing in it (one that ends a section is not: its sectPr is in its properties)
_NOTHING = (r"<w:p(?=[\s/>])[^<>]*?(?:/>|>\s*(?:<w:pPr\s*/>|<w:pPr>(?:(?!<w:p[\s>]|</w:p>|<w:sectPr)[\s\S])*?</w:pPr>)?"
            r"(?:\s*(?:<w:proofErr[^<>]*/>|<w:r(?=[\s>])[^<>]*?(?:/>|>\s*(?:<w:rPr\s*/>|<w:rPr>(?:(?!</w:r>)[\s\S])*?</w:rPr>)?\s*</w:r>)))*"
            r"\s*</w:p>)")
_FIRST = re.compile(r"\s*" + _NOTHING)
_LAST = re.compile(_NOTHING + r"\s*\Z")
_BODY_END = re.compile(r"(?:<w:sectPr(?:(?!</w:p>|<w:sectPr)[\s\S])*?(?:</w:sectPr>)?\s*)?</w:body>")


def _end_paragraphs(xml: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Where the empty paragraphs that open and that close the body of ``xml`` are, each list from the edge inwards."""
    start, end = re.search(r"<w:body[^<>]*>", xml), _BODY_END.search(xml)
    first, last = [], []
    if start and end:
        at = start.end()
        while m := _FIRST.match(xml, at, end.start()):
            first.append(m.span())
            at = m.end()
        stop = end.start()
        while m := _LAST.search(xml, at, stop):
            last.append(m.span())
            stop = m.start()
    return first, last


def _drop_added(before: bytes, after: bytes) -> bytes:
    """``after`` (what Collabora wrote from ``before``) without the empty paragraphs it added: its fill puts one at the
    start and one at the end of the body (an empty bullet, after a list). As many as ``before`` had stay."""
    flat = lib.office_flip   # noqa: F821
    was, zf = flat.open_zip(before), flat.open_zip(after)
    main = flat.main_part(zf, "word/document.xml")
    xml = flat.xml_text(zf, main) or ""
    had = _end_paragraphs(flat.xml_text(was, flat.main_part(was, "word/document.xml")) or "")
    extra = [span for now, then in zip(_end_paragraphs(xml), had) for span in now[:max(0, len(now) - len(then))]]
    if not extra:
        return after
    for start, end in sorted(extra, reverse=True):
        xml = xml[:start] + xml[end:]
    return flat.rewrite(after, {main: xml.encode("utf-8")})


_SDT = re.compile(r"<(/?)w:sdt(?=[\s>/])[^>]*?(/?)>")
_PLACEHOLDER = re.compile(r'<w:rStyle\s+w:val="(?:ContentControlPlaceholder|PlaceholderText)"\s*/>')
_EMPTY_RPR = re.compile(r"<w:rPr>\s*</w:rPr>")
_SHOWING = re.compile(r"<w:showingPlcHdr\s*(?:/>|></w:showingPlcHdr>)")
_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")
_TAG = re.compile(r'<w:tag\s+w:val="([^"]*)"')


def _clear_part(xml: str, filled: dict | None = None) -> str:
    """The word/document.xml with the placeholder look taken off the content controls that now have text: the
    ``<w:showingPlcHdr/>`` of each and the placeholder character style of its own runs. Controls inside controls are
    each judged on their own: an outer control's words never clear an inner control that is still empty.

    ``filled``: ``{index: tag}`` of the controls that were written (Collabora's numbering: the order their opening tags
    come in). Only those are cleared, and only where the tag at that place is the tag expected (a control nobody
    wrote, such as a picture still showing "Click to insert", keeps its look). Without it, every control with text."""
    top, order, stack = [], [], []  # a control is [start of its open tag, end of it, end of its close tag, inner controls]
    for m in _SDT.finditer(xml):
        if m.group(2):  # <w:sdt/>: no content
            continue
        if not m.group(1):
            stack.append([m.start(), m.end(), None, []])
            order.append(stack[-1])
        elif stack:
            node = stack.pop()
            node[2] = m.end()
            (stack[-1][3] if stack else top).append(node)
    wanted = None if filled is None else {id(order[i]) for i, tag in filled.items()
                                          if i < len(order) and order[i][2] and _tag_of(xml, order[i]) == tag}
    changes = []  # (start, end, new text), in document order

    def walk(node) -> None:
        _, opened, closed, kids = node
        if (wanted is None or id(node) in wanted) and "".join(_TEXT.findall(xml[opened:closed])).strip():
            at = opened
            for stop, nxt in [(k[0], k[2]) for k in kids] + [(closed, closed)]:
                own = xml[at:stop]  # this control's own markup, none of an inner control's
                new = _SHOWING.sub("", own)
                if _PLACEHOLDER.search(new):
                    new = _EMPTY_RPR.sub("", _PLACEHOLDER.sub("", new))
                if new != own:
                    changes.append((at, stop, new))
                at = nxt
        for k in kids:
            walk(k)

    for n in top:
        walk(n)
    out, at = [], 0
    for start, end, new in sorted(changes):
        out += [xml[at:start], new]
        at = end
    out.append(xml[at:])
    return "".join(out)


def _tag_of(xml: str, node) -> str:
    """The tag of a control: the one in its own properties (before its content)."""
    own = xml[node[1]:node[2]]
    own = own[:own.find("<w:sdtContent")] if "<w:sdtContent" in own else own
    m = _TAG.search(own)
    return m.group(1) if m else ""


def clear_placeholders(docx: bytes, filled: dict | None = None) -> bytes:
    """A Word file with the placeholder look taken off the filled content controls of its body (see :func:`fill` and
    :func:`_clear_part` for ``filled``). Read with the guards ``filetext`` uses: a part over ``MAX_PART`` bytes, or one that
    declares a DTD or an entity, is left as it is. Anything that is not a readable zip is returned as it came."""
    try:
        src = zipfile.ZipFile(io.BytesIO(docx))
        infos = src.infolist()
    except (zipfile.BadZipFile, OSError):
        return docx
    if not any(i.filename == "word/document.xml" for i in infos):
        return docx
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in infos:
            raw = src.read(info)
            if (info.filename == "word/document.xml" and info.file_size <= MAX_PART
                    and b"<!DOCTYPE" not in raw[:4096] and b"<!ENTITY" not in raw):
                try:
                    raw = _clear_part(raw.decode("utf-8"), filled).encode("utf-8")
                except UnicodeDecodeError:
                    pass
            dst.writestr(info, raw)
    return out.getvalue()
