"""Collabora Online, the organization's own office suite (optional): open and edit documents in the browser, together.

Collabora is a separate, self-hosted service; the hub is its **WOPI host** (``wopi.py``). This file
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

* **Conversion** (``convert``, ``convert_target``, ``extension``, ``mime_of``) is the core's (``nova/integrations/convert.py``),
  which reads office files for people and agents whether or not this connector is installed; the names are imported here for
  the editor's callers.

* **Blank documents**: minimal valid OpenDocument files (text, spreadsheet, presentation), made with ``zipfile``.
"""

# ruff: noqa: F821 - ``lib`` is this module's own code, put here when it is loaded
from __future__ import annotations

import base64
import io
import os
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from nova import office_write
from nova.integrations import convert as _convert
from nova.integrations.convert import (OFFICE_EXTENSIONS, convert, convert_target, convert_url, extension,   # noqa: F401 (the
                                       mime_of, reset_conversion)                                       # editor's callers read them here)
from nova.integrations.rsa import PublicKey as ProofKey
from nova.integrations.rsa import rsa_verify

# ---------------------------------------------------------------------------------------------------- discovery
class Discovery:
    """What Collabora says of itself. A plain class: a module's lib/ code is not an importable module, which dataclasses need."""

    def __init__(self):
        self.actions: dict[str, dict[str, str]] = {}   # ext -> {"view"|"edit"|...: urlsrc}
        self.proof: ProofKey | None = None
        self.proof_old: ProofKey | None = None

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
    def from_env(cls, given: dict | None = None) -> "Collabora | None":
        """As the server's environment sets it, which wins, else as ``given`` (the settings ``server`` and ``discovery``)."""
        given = given or {}
        url = os.environ.get("NOVA_COLLABORA_URL", "").strip() or str(given.get("server") or "").strip()
        if not url:
            return None
        if not url.startswith(("http://", "https://")):
            raise SystemExit("NOVA_COLLABORA_URL is an http(s) URL")
        base = os.environ.get("NOVA_WOPI_BASE", "").strip() or "http://127.0.0.1:8200"
        return cls(url, base, os.environ.get("NOVA_COLLABORA_DISCOVERY_URL", "").strip() or given.get("discovery") or None)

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
BLANK_KINDS = {"docx": "Word document", "xlsx": "Spreadsheet", "pptx": "PowerPoint presentation", "odt": "Text document", "ods": "Spreadsheet",
               "odp": "Presentation (OpenDocument)"}
# which of them an organization offers is its setting (``Hub.blank_kinds``); every kind is always taken by name


def blank_words(kind: str) -> str:
    """What a kind of blank file is called in the middle of a sentence: Word and PowerPoint are names and keep their capitals."""
    label = BLANK_KINDS[kind]
    return label if label.startswith(("Word", "PowerPoint")) else label[:1].lower() + label[1:]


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
    entry comes first, uncompressed, as the OpenDocument package format requires), an Excel workbook (``xlsx``) or a PowerPoint presentation (``pptx``)."""
    if kind == "xlsx":
        return office_write.blank("xlsx")
    if kind == "pptx":
        return lib.pptx_blank.blank()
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
