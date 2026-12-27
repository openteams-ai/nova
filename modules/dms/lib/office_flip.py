"""Office files as zip packages, read and rewritten with the standard library only: the guarded reading every part goes
through, the rewrite that copies the parts it does not change byte for byte, and the flip of a template to the document
it makes (``.dotx`` to ``.docx``, ``.xltx`` to ``.xlsx``, ``.potx`` to ``.pptx``).

Collabora is never asked to read or fill a template type (its fill answers 500 for ``dotx``), so Nova changes the type
of the main part in ``[Content_Types].xml`` first and asks Collabora about the document that results.

Every part is read the way ``nova/filetext.py`` reads one: a part over :data:`MAX_PART` bytes is refused, and so is one
that declares a DTD or an entity, or that is not written in UTF-8 (a part in UTF-16 would hide both from a byte check)."""

import copy
import io
import xml.etree.ElementTree as ET
import zipfile
import zlib

MAX_PART = 20 * 1024 * 1024   # bytes of one part read (the same bound the template reader in ``collabora.py`` keeps)
MAX_PARTS = 5000              # parts in one package
MAX_TOTAL = 400 * 1024 * 1024  # bytes of every part together once unpacked
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # the first bytes of an encrypted package, and of a pre-2007 binary file

WORD_TEMPLATE = "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"
WORD_DOCUMENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
SHEET_TEMPLATE = "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml"
SHEET_DOCUMENT = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
SLIDES_TEMPLATE = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
SLIDES_DOCUMENT = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
FLIPS = {"dotx": ("docx", WORD_TEMPLATE, WORD_DOCUMENT), "xltx": ("xlsx", SHEET_TEMPLATE, SHEET_DOCUMENT),
         "potx": ("pptx", SLIDES_TEMPLATE, SLIDES_DOCUMENT)}


class OfficeError(ValueError):
    """What is wrong with an Office file, in a sentence that names the part it was found in."""


def open_zip(data: bytes, what: str = "The file") -> zipfile.ZipFile:
    """The package as a zip, or an :class:`OfficeError` in words: an encrypted package is not a zip (it is a compound
    file that holds the encrypted bytes), and neither is a pre-2007 binary file."""
    if data[:8] == OLE:
        raise OfficeError(f"{what} is password-protected, or in an old binary format: save it again without a password, "
                          f"in the Open XML format.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError):
        raise OfficeError(f"{what} is not an Office file (it is not a zip package).") from None
    infos = zf.infolist()
    if len(infos) > MAX_PARTS:
        raise OfficeError(f"{what} holds more than {MAX_PARTS} parts.")
    if sum(i.file_size for i in infos) > MAX_TOTAL:
        raise OfficeError(f"{what} is larger than {MAX_TOTAL // (1024 * 1024)} MB once unpacked.")
    return zf


def part_bytes(zf: zipfile.ZipFile, name: str) -> bytes | None:
    """One part's bytes, None when there is no such part. Refused, in words naming the part: encrypted, too large, or
    unreadable."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.flag_bits & 0x1:
        raise OfficeError(f"{name} is encrypted: save the file again without a password.")
    if info.file_size > MAX_PART:
        raise OfficeError(f"{name} is larger than {MAX_PART // (1024 * 1024)} MB, which is not read.")
    try:
        with zf.open(info) as fh:
            raw = fh.read(MAX_PART + 1)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, zlib.error, OSError):
        raise OfficeError(f"{name} cannot be read (the file is damaged).") from None
    if len(raw) > MAX_PART:
        raise OfficeError(f"{name} is larger than {MAX_PART // (1024 * 1024)} MB, which is not read.")
    return raw


def guarded(raw: bytes, name: str) -> bytes:
    """``raw`` (XML) as it is, or an :class:`OfficeError`: no DTD, no entity, written in UTF-8."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or raw[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff") or b"\x00" in raw[:8]:
        raise OfficeError(f"{name} is not written in UTF-8, which is all that is read.")
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise OfficeError(f"{name} declares a DTD or an entity, which is never read.")
    return raw


def xml_text(zf: zipfile.ZipFile, name: str) -> str | None:
    """A part's XML as text (guarded), None when there is no such part."""
    raw = part_bytes(zf, name)
    if raw is None:
        return None
    try:
        return guarded(raw, name).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise OfficeError(f"{name} is not written in UTF-8, which is all that is read.") from None


def xml_root(zf: zipfile.ZipFile, name: str) -> ET.Element | None:
    """A part parsed (guarded), None when there is no such part; an :class:`OfficeError` when it is not XML."""
    text = xml_text(zf, name)
    if text is None:
        return None
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        raise OfficeError(f"{name} is not well-formed XML (the file is damaged).") from None


def rels(zf: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """The relationships of a part: ``{id: (type, target part's path in the package)}``; none when it has none."""
    import posixpath
    folder, base = posixpath.split(part)
    root = xml_root(zf, posixpath.join(folder, "_rels", base + ".rels"))
    out = {}
    for r in (root if root is not None else []):
        if r.get("TargetMode") == "External":
            continue
        target = r.get("Target") or ""
        path = posixpath.normpath(target[1:] if target.startswith("/") else posixpath.join(folder, target))
        out[r.get("Id") or ""] = (r.get("Type") or "", path)
    return out


def main_part(zf: zipfile.ZipFile, default: str) -> str:
    """The package's main part (``officeDocument``), else ``default``."""
    root = xml_root(zf, "_rels/.rels")
    for r in (root if root is not None else []):
        if (r.get("Type") or "").endswith("/officeDocument") and r.get("Target"):
            t = r.get("Target")
            return t[1:] if t.startswith("/") else t
    return default


def rewrite(data: bytes, replace: dict[str, bytes] | None = None, remove: tuple | list | set = ()) -> bytes:
    """The package with the parts in ``replace`` swapped (name: new bytes) and those in ``remove`` left out. Every other
    part is copied byte for byte, in its place, with its own date and compression."""
    replace = replace or {}
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if info.filename in remove:
                continue
            dst.writestr(copy.copy(info), replace[info.filename] if info.filename in replace else src.read(info))
    return out.getvalue()


def template_to_document(data: bytes, ext: str) -> tuple[bytes, str]:
    """``(bytes, extension)`` of the document a template makes: for ``dotx`` the package with its main part's content
    type changed from the template's to the document's (so it is a ``.docx``), for ``xltx`` the same for a workbook
    (``.xlsx``) and for ``potx`` for a presentation (``.pptx``). Any other extension is returned as it came. The other parts are copied byte for byte. A package that
    cannot be read, or whose main part is already a document's, is returned unchanged (with the new extension), for
    whoever reads it next to say what is wrong. The caller gives the result to Collabora, which is never asked to
    structure or fill a template type."""
    ext = (ext or "").lower().lstrip(".")
    if ext not in FLIPS:
        return data, ext
    new_ext, was, now = FLIPS[ext]
    try:
        with open_zip(data) as zf:   # bounded: the rewrite below unpacks every part
            types = xml_text(zf, "[Content_Types].xml")
    except (zipfile.BadZipFile, OSError, ValueError, OfficeError):
        return data, new_ext
    if types is None or was not in types:
        return data, new_ext
    return rewrite(data, {"[Content_Types].xml": types.replace(was, now).encode("utf-8")}), new_ext


def is_template_type(data: bytes) -> bool:
    """Whether the package's main part still has a template's content type (Word's, Excel's or PowerPoint's)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            types = xml_text(zf, "[Content_Types].xml") or ""
    except (zipfile.BadZipFile, OSError, ValueError, OfficeError):
        return False
    return WORD_TEMPLATE in types or SHEET_TEMPLATE in types or SLIDES_TEMPLATE in types
