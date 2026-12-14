"""Collabora Online, the organization's own office suite (optional): open and edit documents in the browser, together.

Collabora is a separate, self-hosted service; the hub is its **WOPI host** (``integrations/wopi.py``). This module
holds what the hub knows about Collabora:

* **Configuration**, by environment. Without ``NOVA_COLLABORA_URL`` there is no Collabora, and nothing on any
  page mentions it.

  - ``NOVA_COLLABORA_URL``: Collabora as the browser reaches it (``https://office.example.ca``).
  - ``NOVA_COLLABORA_DISCOVERY_URL``: Collabora as the hub reaches it, if that differs (``http://collabora:9980``
    inside compose). Default: the URL above.
  - ``NOVA_COLLABORA_CONVERT_URL``: Collabora as the hub reaches it, for conversion only (below); it does not turn
    the office buttons on. Default, when ``NOVA_COLLABORA_URL`` is set: the discovery URL.
  - ``NOVA_WOPI_BASE``: the hub as Collabora reaches it (``http://hub:8200``). Inside a container 127.0.0.1 is
    the container, not the hub. Collabora's ``aliasgroup1`` must name this.

* **Discovery**: ``/hosting/discovery`` is fetched (stdlib ``urllib`` and ``xml.etree``) and kept for an hour; a failed
  fetch is retried after a minute, and until then the office buttons are simply not shown. It maps each file
  extension to its view and edit action URLs, and carries Collabora's proof keys.

* **Proof keys**: every WOPI call Collabora makes is signed (``X-WOPI-Proof``, ``X-WOPI-ProofOld``: RSA PKCS#1 v1.5
  over SHA-256). RSA verification is modular exponentiation, so it is done here with ``pow`` and ``hashlib``, no
  crypto library. When discovery has a proof key, a WOPI call without a valid proof is refused.

* **Conversion** (``convert``, ``convert_target``): Collabora's ``/cool/convert-to/<format>`` turns a file Nova has no
  reader of its own for (a spreadsheet, a deck, ``.doc``, ``.rtf``, Visio) into OpenDocument (or a PDF), which
  ``filetext`` then reads. It is separate from the office buttons: ``NOVA_COLLABORA_CONVERT_URL`` (Collabora as the hub
  reaches it) turns on conversion alone, which is all that works where Collabora cannot reach the hub (Nova as a Tapas
  app). Without it, ``NOVA_COLLABORA_URL`` turns it on too, at the discovery URL. With neither, nothing is converted.

* **Document templates** (``structure``, ``fill``): a Word file with fill-in fields (content controls) is read with
  ``/cool/extract-document-structure`` and filled with ``/cool/transform-document-structure``, by the control's index
  (a tag may appear several times in one template, and every occurrence gets its tag's value). It uses the same
  address, limits and pause as conversion, and says what went wrong in words (:class:`CollaboraError`).

* **Blank documents**: minimal valid OpenDocument files (text, spreadsheet, presentation), made with ``zipfile``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field

from .rsa import PublicKey as ProofKey
from .rsa import rsa_verify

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


# ---------------------------------------------------------------------------------------------------- discovery
@dataclass
class Discovery:
    actions: dict[str, dict[str, str]] = field(default_factory=dict)  # ext -> {"view"|"edit"|...: urlsrc}
    proof: ProofKey | None = None
    proof_old: ProofKey | None = None

    def action(self, ext: str, want: str = "edit") -> str | None:
        acts = self.actions.get(ext.lower()) or {}
        if want == "view":
            return acts.get("view") or acts.get("edit") or acts.get("embedview")
        return acts.get("edit")


def _rebase(urlsrc: str, public: str) -> str:
    """An action URL on the origin the browser uses: Collabora names itself as the hub reached it."""
    src, pub = urllib.parse.urlsplit(urlsrc), urllib.parse.urlsplit(public)
    out = urllib.parse.urlunsplit((pub.scheme or src.scheme, pub.netloc or src.netloc, src.path, src.query, ""))
    return out + urlsrc[len(urlsrc.rstrip("?&")):] if not out.endswith(("?", "&")) else out  # urlunsplit drops "?"


def _strip_placeholders(urlsrc: str) -> str:
    """``urlsrc`` may hold optional parameters as ``<name=PLACEHOLDER&>``; the hub fills in none of them."""
    out, depth = [], 0
    for ch in urlsrc:
        if ch == "<":
            depth += 1
        elif ch == ">" and depth:
            depth -= 1
        elif not depth:
            out.append(ch)
    s = "".join(out)
    return s if s.endswith(("?", "&")) else s + ("&" if "?" in s else "?")


def _key(el, prefix: str = "") -> ProofKey | None:
    m, e = el.get(prefix + "modulus"), el.get(prefix + "exponent")
    if not m or not e:
        return None
    try:
        return ProofKey(int.from_bytes(base64.b64decode(m), "big"), int.from_bytes(base64.b64decode(e), "big"))
    except (ValueError, TypeError):
        return None


def parse_discovery(xml: bytes, public_url: str) -> Discovery:
    root = ET.fromstring(xml)
    d = Discovery()
    for action in root.iter("action"):
        ext, name, src = (action.get("ext") or "").lower(), action.get("name") or "", action.get("urlsrc") or ""
        if ext and name and src:
            d.actions.setdefault(ext, {})[name] = _rebase(_strip_placeholders(src), public_url)
    pk = root.find("proof-key")
    if pk is not None:
        d.proof, d.proof_old = _key(pk), _key(pk, "old")
    return d


class Collabora:
    """Collabora as configured, with its discovery cached."""

    TTL, RETRY = 3600.0, 60.0

    def __init__(self, url: str, wopi_base: str, discovery_url: str | None = None, timeout: float = 3.0):
        self.url = url.rstrip("/")
        self.wopi_base = wopi_base.rstrip("/")
        self.discovery_url = (discovery_url or url).rstrip("/") + "/hosting/discovery"
        self.timeout = timeout
        self._lock = threading.Lock()
        self._cached: tuple[float, Discovery | None] | None = None

    @classmethod
    def from_env(cls) -> "Collabora | None":
        url = os.environ.get("NOVA_COLLABORA_URL", "").strip()
        if not url:
            return None
        if not url.startswith(("http://", "https://")):
            raise SystemExit("NOVA_COLLABORA_URL is an http(s) URL")
        base = os.environ.get("NOVA_WOPI_BASE", "").strip() or "http://127.0.0.1:8200"
        return cls(url, base, os.environ.get("NOVA_COLLABORA_DISCOVERY_URL", "").strip() or None)

    @property
    def origin(self) -> str:
        u = urllib.parse.urlsplit(self.url)
        return f"{u.scheme}://{u.netloc}"

    def discovery(self) -> Discovery | None:
        """Collabora's discovery, or None while it cannot be had (the office buttons are then not shown)."""
        now = time.monotonic()
        with self._lock:
            if self._cached and now - self._cached[0] < (self.TTL if self._cached[1] else self.RETRY):
                return self._cached[1]
        try:
            with urllib.request.urlopen(self.discovery_url, timeout=self.timeout) as resp:
                got = parse_discovery(resp.read(), self.url)
            got = got if got.actions else None
        except Exception:  # noqa: BLE001 - unreachable, refused, not XML: no office today, and nothing broken
            got = None
        with self._lock:
            self._cached = (now, got)
        return got

    def forget(self) -> None:
        """Fetch discovery again on next use: proof keys rotate, and a failed proof may mean they did."""
        with self._lock:
            self._cached = None

    def action(self, ext: str, want: str = "edit") -> str | None:
        d = self.discovery()
        return d.action(ext, want) if d else None


# ---------------------------------------------------------------------------------------------------- conversion
log = logging.getLogger("nova.collabora")
MAX_UPLOAD = 25 * 1024 * 1024  # bytes of a file sent to Collabora to be converted; a larger one is not
MAX_CONVERTED = 50 * 1024 * 1024  # bytes of the converted file taken back
CONVERT_TIMEOUT = 60.0  # seconds for one conversion
DOWN_FOR = 30.0  # seconds without trying again after Collabora could not be reached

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
    """Forget that Collabora could not be reached (for a test, or a person who has just started it)."""
    global _down_until
    _down_until = 0.0


def convert(data: bytes, ext: str, to: str, url: str | None = None, timeout: float | None = None) -> bytes | None:
    """The file as ``to`` (``ods``, ``odp``, ``odt``, ``pdf``), converted by Collabora; None when there is no Collabora
    configured, the file is over :data:`MAX_UPLOAD`, or the conversion fails in any way (unreachable, a timeout, an
    error, a result over :data:`MAX_CONVERTED`). A failure is one log line naming the extension and the kind of
    failure, never the file's name or content. The file is sent under a made-up name."""
    global _down_until
    url = url or convert_url()
    if not url or not data or len(data) > MAX_UPLOAD:
        return None
    if time.monotonic() < _down_until:
        return None
    ext = re.sub(r"[^a-z0-9]", "", (ext or "").lower())[:8] or "bin"
    body, ctype = _multipart(data, f"file.{ext}")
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
    log.warning("Collabora could not convert a .%s file (%s)", ext, why)
    return None


# ------------------------------------------------------------------------------------------------ document templates
class CollaboraError(ValueError):
    """What went wrong asking Collabora about a template, in a sentence a person can act on."""


NOT_CONFIGURED = ("Collabora is not set up here, so a template cannot be filled: set NOVA_COLLABORA_URL (or "
                  "NOVA_COLLABORA_CONVERT_URL) to the Collabora Online the hub can reach.")
FILLABLE = {"plain-text", "rich-text", "drop-down-list", "combo-box", "date"}  # the controls whose words are written
SKIPPED = {"picture": "a picture", "checkbox": "a check box"}  # said by name; any other type is "of a kind Collabora's fill does not write"
MAX_PART = 20 * 1024 * 1024  # bytes of one XML part of the filled file read to clean it


def _ask(path: str, data: bytes, ext: str, fields: dict | None = None, timeout: float | None = None) -> bytes:
    """POST the file (and ``fields``) to ``path`` on Collabora and return its answer, or raise :class:`CollaboraError`."""
    global _down_until
    url = convert_url()
    if not url:
        raise CollaboraError(NOT_CONFIGURED)
    if not data:
        raise CollaboraError("The template file is empty.")
    if len(data) > MAX_UPLOAD:
        raise CollaboraError(f"The template is larger than {MAX_UPLOAD // (1024 * 1024)} MB, which Collabora is not asked to read.")
    if time.monotonic() < _down_until:
        raise CollaboraError("Collabora could not be reached a moment ago: try again in half a minute.")
    ext = re.sub(r"[^a-z0-9]", "", (ext or "").lower())[:8] or "bin"
    body, ctype = _multipart(data, f"file.{ext}", fields)
    req = urllib.request.Request(f"{url}{path}", data=body, method="POST",
                                 headers={"Content-Type": ctype, "Accept": "*/*"})
    why = ""
    try:
        with urllib.request.urlopen(req, timeout=timeout or CONVERT_TIMEOUT) as resp:
            out = resp.read(MAX_CONVERTED + 1)
        if len(out) > MAX_CONVERTED:
            why = f"Collabora's answer was larger than {MAX_CONVERTED // (1024 * 1024)} MB."
        elif not out:
            why = "Collabora answered with nothing."
        else:
            return out
    except urllib.error.HTTPError as e:
        why = (f"Collabora refused the file (HTTP {e.code})." if e.code != 404 else
               "This Collabora does not read a template's fields (HTTP 404): it needs a version that has "
               "extract-document-structure and transform-document-structure.")
    except (TimeoutError, socket.timeout):
        why = f"Collabora did not answer within {int(timeout or CONVERT_TIMEOUT)} seconds."
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            why = f"Collabora did not answer within {int(timeout or CONVERT_TIMEOUT)} seconds."
        else:
            why = "Collabora could not be reached."
            _down_until = time.monotonic() + DOWN_FOR
    except Exception as e:  # noqa: BLE001 - a dropped connection, a short read
        why = f"Collabora's answer was cut short ({type(e).__name__})."
    log.warning("Collabora template call %s failed for a .%s file", path.rsplit("/", 1)[-1], ext)
    raise CollaboraError(why)


TEMPLATE_TYPES = {"dotx": "docx", "xltx": "xlsx"}  # Collabora answers 500 for a template type: it is asked about the document it makes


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
    return clear_placeholders(out, tags) if ext == "docx" else out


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


# ---------------------------------------------------------------------------------------------------- proof keys
_EPOCH_TICKS = 621355968000000000  # .NET ticks (100 ns since 0001-01-01) at the Unix epoch
PROOF_WINDOW = 20 * 60  # seconds: a proof older (or newer) than this is a replay


def proof_message(access_token: str, url: str, ticks: int) -> bytes:
    tok, u = access_token.encode(), url.upper().encode()
    return (len(tok).to_bytes(4, "big") + tok + len(u).to_bytes(4, "big") + u
            + (8).to_bytes(4, "big") + int(ticks).to_bytes(8, "big", signed=True))


def ticks_now() -> int:
    return _EPOCH_TICKS + int(time.time() * 10_000_000)


def check_proof(d: Discovery, access_token: str, url: str, headers: dict) -> bool:
    """A WOPI call's proof (headers lower-cased), as the WOPI spec checks it: the current proof with the current key,
    the old proof with the current key, or the current proof with the old key; and its timestamp is fresh."""
    try:
        ticks = int(headers.get("x-wopi-timestamp", ""))
    except ValueError:
        return False
    if abs((ticks - _EPOCH_TICKS) / 10_000_000 - time.time()) > PROOF_WINDOW:
        return False
    msg = proof_message(access_token, url, ticks)
    proof, old = headers.get("x-wopi-proof", ""), headers.get("x-wopi-proofold", "")
    return bool(d.proof and (rsa_verify(d.proof, msg, proof) or (old and rsa_verify(d.proof, msg, old)))
                or d.proof_old and rsa_verify(d.proof_old, msg, proof))


# ---------------------------------------------------------------------------------------------------- blank documents
_NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
       'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
       'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
       'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
       'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
       'xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0" '
       'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
       'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
       'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" office:version="1.3"')
_BODIES = {
    "odt": "<office:text><text:p/></office:text>",
    "ods": ('<office:spreadsheet><table:table table:name="Sheet1"><table:table-column/>'
            "<table:table-row><table:table-cell/></table:table-row></table:table></office:spreadsheet>"),
    "odp": '<office:presentation><draw:page draw:name="Slide 1" draw:master-page-name="Default"/></office:presentation>',
}
_STYLES = {
    "odp": ('<office:automatic-styles><style:page-layout style:name="PM1"><style:page-layout-properties '
            'fo:page-width="28cm" fo:page-height="15.75cm" style:print-orientation="landscape"/></style:page-layout>'
            '</office:automatic-styles><office:master-styles><style:master-page style:name="Default" '
            'style:page-layout-name="PM1"/></office:master-styles>'),
}
BLANK_KINDS = {"docx": "Word document", "xlsx": "Spreadsheet", "odt": "Text document", "ods": "Spreadsheet",
               "odp": "Presentation"}
# which of them New document offers, by the organization's choice of office files (``Hub.office_format``): Word and Excel,
# or OpenDocument; a presentation is OpenDocument either way (no blank .pptx is made here). Both are always taken by name.
BLANK_OFFERED = {"word": ("docx", "xlsx", "odp"), "opendocument": ("odt", "ods", "odp")}

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_DOCX = {
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.document.main+xml"/></Types>',
    "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>',
    "word/document.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<w:document xmlns:w="{_W}"><w:body><w:p/><w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>'
        '</w:sectPr></w:body></w:document>',
}


def blank_document(kind: str) -> bytes:
    """An empty office file: a Word file (``docx``), or an OpenDocument file (``odt``, ``ods`` or ``odp``: its ``mimetype``
    entry comes first, uncompressed, as the OpenDocument package format requires), or an Excel workbook (``xlsx``)."""
    if kind == "xlsx":
        from .. import office_write
        return office_write.blank("xlsx")
    if kind == "docx":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in _DOCX.items():
                z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), text, compress_type=zipfile.ZIP_DEFLATED)
        return buf.getvalue()
    if kind not in _BODIES:
        raise ValueError(f"no blank {kind!r} document")
    mime = mime_of(kind)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype", (1980, 1, 1, 0, 0, 0)), mime, compress_type=zipfile.ZIP_STORED)
        deflate = lambda name, text: z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), text,
                                                compress_type=zipfile.ZIP_DEFLATED)
        head = '<?xml version="1.0" encoding="UTF-8"?>\n'
        deflate("content.xml", f"{head}<office:document-content {_NS}><office:body>{_BODIES[kind]}</office:body>"
                               f"</office:document-content>")
        deflate("styles.xml", f"{head}<office:document-styles {_NS}>{_STYLES.get(kind, '')}</office:document-styles>")
        deflate("META-INF/manifest.xml",
                f'{head}<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
                f'manifest:version="1.3"><manifest:file-entry manifest:full-path="/" manifest:version="1.3" '
                f'manifest:media-type="{mime}"/><manifest:file-entry manifest:full-path="content.xml" '
                f'manifest:media-type="text/xml"/><manifest:file-entry manifest:full-path="styles.xml" '
                f'manifest:media-type="text/xml"/></manifest:manifest>')
    return buf.getvalue()
