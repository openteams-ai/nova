"""What Nova asks of a document converter at a URL, and what it knows of an office file's kind.

A converter is any service with Collabora's ``POST <url>/cool/convert-to/<format>`` (Collabora Online's own, today). It
turns a file Nova has no reader of its own for (a spreadsheet, a deck, ``.doc``, ``.rtf``, Visio) into OpenDocument (or a PDF),
which ``filetext`` then reads, so agents can read those files on any type, whether or not anything edits them.

Configuration is by environment (the names are Collabora's, and stay):

* ``NOVA_COLLABORA_CONVERT_URL``: the converter as the hub reaches it. It turns conversion on alone, which is all that
  works where the editor cannot reach the hub (Nova as a Tapas app).
* Without it, ``NOVA_COLLABORA_URL`` turns it on too, at ``NOVA_COLLABORA_DISCOVERY_URL`` (default: that URL).
  With neither, nothing is converted.

``extension`` and ``mime_of`` say what kind of office file a name or content type is. The limits and the pause after the
converter could not be reached are module values (``MAX_UPLOAD``, ``MAX_CONVERTED``, ``CONVERT_TIMEOUT``, ``DOWN_FOR``), and
the editor's template calls share them and the pause.

A file whose conversion ran out of time is not sent again for ``STALLED_FOR`` seconds: a stuck conversion goes on in the
converter after Nova has stopped waiting, and holds up the files behind it. ``failed`` says why a file's last conversion gave
nothing; ``hold`` and ``forget`` start and end that pause (``Hub.file_words``, which keeps it on the file for every process).
A Word file that ends in a table, which Word never writes, is sent with the empty paragraph Word would have put after it
(``with_last_paragraph``): without one Collabora's conversion to text never ends (seen in CODE 26.04.5 and 26.04.7)."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import socket
import time
import urllib.error
import urllib.request
import zipfile
from xml.parsers import expat

# Formats the record page offers to open, when discovery has an action for them.
OFFICE_EXTENSIONS = {"odt", "ods", "odp", "odg", "docx", "xlsx", "pptx", "doc", "xls", "ppt", "rtf", "csv", "txt",
                     "dotx", "xltx", "potx", "ott", "ots", "otp"}
_MIME = {
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "odg": "application/vnd.oasis.opendocument.graphics",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
    "xltx": "application/vnd.openxmlformats-officedocument.spreadsheetml.template",
    "ppt": "application/vnd.ms-powerpoint",
    "potx": "application/vnd.openxmlformats-officedocument.presentationml.template",
    "ott": "application/vnd.oasis.opendocument.text-template",
    "ots": "application/vnd.oasis.opendocument.spreadsheet-template",
    "otp": "application/vnd.oasis.opendocument.presentation-template",
    "csv": "text/csv", "txt": "text/plain",
}
_BY_MIME = {v: k for k, v in _MIME.items()}


def extension(name: str, content_type: str = "") -> str:
    """A file's office extension, from its name, else its content type; "" when it is not an office file."""
    ext = (name or "").rsplit(".", 1)[-1].lower() if "." in (name or "") else ""
    if ext in OFFICE_EXTENSIONS:
        return ext
    return _BY_MIME.get((content_type or "").split(";", 1)[0].strip().lower(), "")


def mime_of(ext: str) -> str:
    return _MIME.get(ext, "application/octet-stream")


log = logging.getLogger("nova.collabora")  # one logger for the converter and the editor's template calls
MAX_UPLOAD = 25 * 1024 * 1024  # bytes of a file sent to Collabora to be converted; a larger one is not
MAX_CONVERTED = 50 * 1024 * 1024  # bytes of the converted file taken back
CONVERT_TIMEOUT = 60.0  # seconds for one conversion
DOWN_FOR = 30.0  # seconds without trying again after Collabora could not be reached
STALLED_FOR = 3600.0  # seconds without sending a file again after its conversion ran out of time
MAX_FAILED = 500  # files whose last failure is remembered here (the oldest is forgotten first)

# What each kind of file is converted to: a spreadsheet to .ods, a deck to .odp, a text document to .odt, and a
# drawing (or anything else the OpenDocument reader has no use for) to a PDF. Formats Nova reads itself (.docx,
# OpenDocument, PDF, plain text) are not here.
_TO = {}
for _to, _exts in {
    "ods": "xls xlsx xlsm xltx xltm xlsb xlt sxc fods",
    "odp": "ppt pptx pptm potx potm ppsx ppsm pps pot sxi fodp",
    "odt": "doc docm dot dotx dotm rtf wpd wps sxw fodt",
    "pdf": "vsd vsdx vsdm vss vst vsx pub cdr wmf emf sxd fodg",
}.items():
    _TO.update({e: _to for e in _exts.split()})
_TO_BY_TYPE = {
    "application/vnd.ms-excel": ("ods", "xls"), "application/msword": ("odt", "doc"),
    "application/vnd.ms-powerpoint": ("odp", "ppt"), "application/rtf": ("odt", "rtf"), "text/rtf": ("odt", "rtf"),
    "application/vnd.visio": ("pdf", "vsd"), "application/vnd.ms-visio.drawing": ("pdf", "vsdx"),
    "application/x-mspublisher": ("pdf", "pub"),
}
_TO_BY_FRAGMENT = (("spreadsheetml", "ods", "xlsx"), ("presentationml", "odp", "pptx"),
                   ("wordprocessingml.template", "odt", "dotx"), ("ms-excel.", "ods", "xlsm"),
                   ("ms-powerpoint.", "odp", "pptx"), ("ms-word.", "odt", "docm"))
_down_until = 0.0
_WORD = {"docx", "docm", "dotx", "dotm"}  # Word's zipped kinds: ``with_last_paragraph`` looks at how they end
# (a file's SHA-256, the format asked for): why its last conversion gave nothing, and until when it is not sent again
_failed: dict[tuple[str, str], tuple[str, float]] = {}


def convert_url() -> str | None:
    """Collabora as the hub reaches it for conversion, or None when there is none to ask."""
    env = os.environ.get
    url = (env("NOVA_COLLABORA_CONVERT_URL") or "").strip()
    if not url and (env("NOVA_COLLABORA_URL") or "").strip():
        url = (env("NOVA_COLLABORA_DISCOVERY_URL") or "").strip() or env("NOVA_COLLABORA_URL").strip()
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        raise SystemExit("NOVA_COLLABORA_CONVERT_URL is an http(s) URL")
    return url.rstrip("/")


def convert_target(ext: str, content_type: str = "") -> tuple[str, str] | None:
    """``(format to convert to, extension to send it as)`` for a file Collabora can read and Nova cannot, by its
    extension or else its content type; None for any other."""
    ext = (ext or "").lower()
    if ext in _TO:
        return _TO[ext], ext
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype in _TO_BY_TYPE:
        return _TO_BY_TYPE[ctype]
    for fragment, to, send in _TO_BY_FRAGMENT:
        if fragment in ctype:
            return to, send
    return None


def _multipart(data: bytes, filename: str, fields: dict | None = None) -> tuple[bytes, str]:
    """The request body: the file as ``data``, then any ``fields`` (name: text) after it."""
    seed = data[:4096] + str(len(data)).encode() + json.dumps(fields or {}, sort_keys=True).encode()
    boundary = "novaconvert" + hashlib.sha256(seed).hexdigest()[:24]
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="data"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n").encode()
    more = b"".join(f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}'.encode()
                    for k, v in (fields or {}).items())
    return head + data + more + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def reset_conversion() -> None:
    """Forget that Collabora could not be reached (for a test, or a person who has just started it), and what failed."""
    global _down_until
    _down_until = 0.0
    _failed.clear()


def failed(sha: str, to: str) -> str:
    """Why the last conversion of this file (its SHA-256) to ``to`` gave nothing: "timeout", "unreachable", "HTTP 500"; ""
    when it gave a file, or none was asked for."""
    return _failed.get((sha, to), ("", 0.0))[0]


def hold(sha: str, to: str, seconds: float, why: str = "timeout") -> None:
    """Don't send this file to be made ``to`` for ``seconds`` (0: only remember why it failed)."""
    _failed.pop((sha, to), None)
    while len(_failed) >= MAX_FAILED:
        _failed.pop(next(iter(_failed)), None)
    _failed[(sha, to)] = (why, time.monotonic() + seconds)


def forget(sha: str) -> None:
    """Send this file again the next time it is asked for, whatever became of it before."""
    for key in [k for k in list(_failed) if k[0] == sha]:
        _failed.pop(key, None)


def with_last_paragraph(data: bytes) -> bytes:
    """The Word file (a zipped one) with an empty paragraph after its last table when no other follows that table in the
    body, every other byte of its document as it was; the file itself when it ends as Word ends one, or can't be read here. A
    mark after the table (a bookmark's end) is no paragraph, and a content control around the table makes no difference."""
    from nova import filetext
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as src:
            raw = filetext.part(src, "word/document.xml")
            at = _after_last_table(raw) if raw else None
            if at is None:
                return data
            pos, ns = at
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
                for info in src.infolist():
                    dst.writestr(info, raw[:pos] + f'<p xmlns="{ns}"/>'.encode() + raw[pos:]
                                 if info.filename == "word/document.xml" else src.read(info))
            return out.getvalue()
    except (zipfile.BadZipFile, ValueError, OSError, RuntimeError, NotImplementedError, expat.ExpatError):
        return data


def _after_last_table(raw: bytes) -> tuple[int, str] | None:
    """Where in a ``word/document.xml`` a paragraph goes when the last block of its body is a table, and the namespace it is
    in; None when that block is a paragraph, there is none, or the part is not UTF-8 (the place is counted in bytes)."""
    declared = re.match(rb"\s*<\?xml[^>]*?encoding=[\"']([\w.-]+)", raw.removeprefix(b"\xef\xbb\xbf"))
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or (declared and declared[1].lower() not in (b"utf-8", b"us-ascii")):
        return None
    p = expat.ParserCreate(namespace_separator=" ")
    path: list[str] = []
    last, end, ns = "", None, ""

    def start(name, _attrs):
        nonlocal last, end, ns
        space, _, tag = name.rpartition(" ")
        if path[:2] == ["document", "body"]:
            if len(path) == 2:
                end = p.CurrentByteIndex if tag == "sectPr" else None    # the section settings stay last
            if tag in ("p", "tbl") and not {"p", "tbl"} & set(path):      # a block of the body's own, not a cell's
                last, ns = tag, space
        path.append(tag)

    def close(_name):
        nonlocal end
        path.pop()
        if path == ["document"] and end is None:
            end = p.CurrentByteIndex                                      # no section settings: at the end of the body

    p.StartElementHandler, p.EndElementHandler = start, close
    p.Parse(raw, True)
    return (end, ns) if last == "tbl" and end is not None else None


def convert(data: bytes, ext: str, to: str, url: str | None = None, timeout: float | None = None) -> bytes | None:
    """The file as ``to`` (``ods``, ``odp``, ``odt``, ``pdf``), converted by Collabora; None when there is no Collabora
    configured, the file is over :data:`MAX_UPLOAD`, its last conversion ran out of time a while ago (:data:`STALLED_FOR`),
    or the conversion fails in any way (unreachable, a timeout, an error, a result over :data:`MAX_CONVERTED`). A failure is
    one log line naming the extension and the kind of failure, never the file's name or content, and :func:`failed` says it.
    The file is sent under a made-up name; one that ends in a table is sent as :func:`with_last_paragraph` makes it."""
    global _down_until
    url = url or convert_url()
    if not url or not data or len(data) > MAX_UPLOAD:
        return None
    sha = hashlib.sha256(data).hexdigest()
    if time.monotonic() < _failed.get((sha, to), ("", 0.0))[1]:
        return None
    if is_down():
        hold(sha, to, 0, "unreachable")
        return None
    ext = re.sub(r"[^a-z0-9]", "", (ext or "").lower())[:8] or "bin"
    body, ctype = _multipart(with_last_paragraph(data) if ext in _WORD else data, f"file.{ext}")
    req = urllib.request.Request(f"{url}/cool/convert-to/{to}", data=body, method="POST",
                                 headers={"Content-Type": ctype, "Accept": "*/*"})
    why = ""
    try:
        with urllib.request.urlopen(req, timeout=timeout or CONVERT_TIMEOUT) as resp:
            out = resp.read(MAX_CONVERTED + 1)
        if len(out) > MAX_CONVERTED:
            why = "result too large"
        elif not out:
            why = "empty result"
        else:
            _failed.pop((sha, to), None)
            return out
    except urllib.error.HTTPError as e:
        why = f"HTTP {e.code}"
    except (TimeoutError, socket.timeout):
        why = "timeout"
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            why = "timeout"
        else:
            why = "unreachable"
            _down_until = time.monotonic() + DOWN_FOR
    except Exception as e:  # noqa: BLE001 - a dropped connection, a short read: no text from Collabora, nothing broken
        why = type(e).__name__
    hold(sha, to, STALLED_FOR if why == "timeout" else 0, why)
    log.warning("Collabora could not convert a .%s file (%s)", ext, why)
    return None


def is_down() -> bool:
    """Whether the converter could not be reached a moment ago (:data:`DOWN_FOR` seconds)."""
    return time.monotonic() < _down_until


def note_down() -> None:
    """Remember that the converter could not be reached, so nothing asks it again at once."""
    global _down_until
    _down_until = time.monotonic() + DOWN_FOR
