"""What an office editor loses of a Word file's fill-in fields when it saves, put back from the file it was opened from.

Word says nothing of the kind of a rich-text field: it is the one that names no other. The office editor writes every field it has read as a
plain-text one (``<w:text/>``), those nobody touched too, and a figure, a list or bold words can't be put into a plain one. So a field
that was rich-text in the file before is rich-text again in the file that was saved. The parts are edited as text: nothing else changes."""

import io
import re
import zipfile
from html import unescape

from . import filecomments, filetext

_PARTS = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes)\.xml")
_PROPERTIES = re.compile(r"<w:sdtPr(?:\s[^<>]*)?>.*?</w:sdtPr>", re.S)
_PLAIN = re.compile(r"<w:text(?:\s[^<>]*)?(?:/>|>\s*</w:text>)")
# the elements that say a kind; with none of them (or w:richText) it is a rich-text field
_KIND = re.compile(r"<(?:w:(?:text|date|dropDownList|comboBox|picture|docPartObj|docPartList|citation|bibliography|equation|group)"
                   r"|w14:checkbox|w15:repeatingSection(?:Item)?)(?=[\s/>])")
_SAYS = {k: re.compile(rf'<w:{k}\s[^<>]*?w:val="([^"]*)"') for k in ("id", "tag", "alias")}


def _said(properties: str) -> tuple[str, tuple[str, str]]:
    """``(its id, (its tag, its title))``, "" for what it does not say."""
    got = {k: (unescape(m.group(1)) if (m := rx.search(properties)) else "") for k, rx in _SAYS.items()}   # (an apostrophe is written in two ways)
    return got["id"], (got["tag"], got["alias"])


def _parts(data: bytes) -> dict[str, str]:
    """The parts that hold fields, as text; {} for what is no Word file or can't be read."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            read = {n: filetext.part(zf, n) for n in zf.namelist() if _PARTS.fullmatch(n)}
            return {n: raw.decode("utf-8") for n, raw in read.items() if raw is not None and b"<w:sdtPr" in raw}
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError):
        return {}


def keep_kinds(before: bytes, after: bytes) -> bytes:
    """``after``, the file an editor made of ``before``, with each field that was a rich-text one there a rich-text one again. A field is
    known by its id, or, where the editor gave it another, by its tag and title, if every field of that name was rich-text."""
    if not (saved := _parts(after)):
        return after
    rich, kinds = {}, {}   # by id; and by tag and title: the answers of every field of that name
    for xml in _parts(before).values():
        for m in _PROPERTIES.finditer(xml):
            fid, name = _said(m.group(0))
            is_rich = _KIND.search(m.group(0)) is None
            if fid:
                rich[fid] = (is_rich, name)
            if any(name):
                kinds.setdefault(name, set()).add(is_rich)

    def again(m) -> str:
        fid, name = _said(m.group(0))
        was = rich.get(fid)
        same = was[0] if was is not None and was[1] == name else kinds.get(name) == {True}
        return _PLAIN.sub("", m.group(0)) if same else m.group(0)

    changed = {n: new.encode("utf-8") for n, xml in saved.items() if rich or kinds if (new := _PROPERTIES.sub(again, xml)) != xml}
    return filecomments.rewrite(after, changed) if changed else after
