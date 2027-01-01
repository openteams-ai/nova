"""Words an agent wrote, held to the pages it really opened (#770): an address it did not open is taken out, and so are a picture and raw HTML.

Text in, text out: nothing here reads or writes a record. ``opened`` is what :func:`known` gives."""

from __future__ import annotations

import re
import unicodedata

from . import web_access

UNCONFIRMED = "(a source could not be confirmed)"
ADDRESS = re.compile(r"""\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s<>"'\[\]`]+""")
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
PICTURE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)|!(?=\[)")
AUTOLINK = re.compile(r"<\s*((?:https?://|mailto:)[^\s<>]+)\s*>", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>|<!--|-->")
RECORD_LINK = re.compile(r"\[\[+([^\[\]]*)\]\]+")
LINK = re.compile(r"\[([^\[\]\n]*)\]\(\s*<?([^()\s>]*(?:\([^()\s>]*\)[^()\s>]*)*)>?[^()\n]*\)")
HELD = re.compile("\ue100(\\d+)\ue101")
ESCAPE = re.compile(r"([\\`*_\[\]()#+\-.!|~>{}])")
ESCAPED = re.compile(r"\\([\\`*_\[\]()#+\-.!|~>{}])")
MARKS = str.maketrans({"(": "%28", ")": "%29", "[": "%5B", "]": "%5D", "|": "%7C", "*": "%2A", "`": "%60"})   # in an address, the marks markdown would read
PRIVATE = re.compile("[\ue000-\uf8ff]")   # characters nobody writes: they are used here (and by the Word writer) to hold places


def lines(text, cap: int) -> str:
    """A text that keeps its lines: no control or format characters but a new line and a tab, none of :data:`PRIVATE`, cut at ``cap``."""
    text = str(text if text is not None else "").replace("\r\n", "\n").replace("\r", "\n")
    return PRIVATE.sub("", "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf"))[:cap])


def trim(address: str) -> str:
    """An address without the punctuation that ends the sentence it stands in."""
    a = address
    while a:
        if a[-1] in ".,;:!?*’”":
            a = a[:-1]
        elif a[-1] == ")" and a.count(")") > a.count("("):
            a = a[:-1]
        else:
            break
    return a


def known(addresses) -> dict[str, str]:
    """Addresses, each by the ways it may be written again, and the address itself."""
    out: dict[str, str] = {}
    for a in addresses:
        for key in web_access.known_addresses(str(a or "")):
            out.setdefault(key, str(a).translate(MARKS))
    return out


def opened_addresses(engine, run: dict, step: str) -> list[str]:
    """The addresses the agent working ``step`` of this run opened: what was asked for and where it led."""
    return list(dict.fromkeys(a for got in engine.web_opened(run, step) for a in (got.get("url"), got.get("final")) if a))


def _found(address: str, opened: dict[str, str]) -> str | None:
    """The opened page an address names, or None."""
    keys = web_access.known_addresses(address)
    return opened.get(next(iter(keys))) if len(keys) == 1 else None


def _names_a_page(word: str) -> bool:
    """Whether a word with no ``https://`` names a page all the same (``www.x.org``, ``x.org/page``, a mail address, a number): a plain
    host name ("Example.org refused to be read") is a name, not a citation."""
    return any(re.search(r"[/?:@\[]", k) or re.fullmatch(r"[\d.]+", k) or "www." in word.casefold() for k in web_access.known_addresses(word))


def tidied(text: str, record_links, first=()) -> str:
    """The words with what only looks like formatting undone (backslash escapes), without what ``first`` matches, pictures and raw HTML, and
    with ``record_links`` (a function of the text) done to its ``[[...]]``."""
    before = None
    while text != before:   # taking one thing out may put another together
        before = text
        text = ESCAPED.sub(r"\1", text)
        for unwanted in first:
            text = unwanted.sub("", text)
        text = record_links(HTML.sub("", AUTOLINK.sub(r"\1", PICTURE.sub("", text))))
    return text


def cited(text: str, opened: dict[str, str], bare_names: bool = True, links=DOC_LINK) -> tuple[str, list[str]]:
    """Words with only the addresses in ``opened`` in them, and the addresses taken out: ``(words, [address])``. One that is there stays, as it
    was opened; any other is replaced by :data:`UNCONFIRMED`, a link to one by its words and that. ``bare_names``: a page named with no
    ``https://`` or ``www.`` (``x.org/page``) is held to it too. What ``links`` matches (a ``[[key]]``) is left as it is."""
    held: list[str] = []
    gone: list[str] = []

    def hold(words: str) -> str:
        held.append(words)
        return f"\ue100{len(held) - 1}\ue101"

    def bare(m) -> str:
        a = trim(m.group(0))
        at, rest = _found(a, opened), m.group(0)[len(a):]
        if at:
            return hold(at) + rest
        gone.append(a)
        return UNCONFIRMED + rest

    def words_of(t: str) -> str:
        def one(m):
            word = m.group(0)
            core = trim(word.strip("()\"'“”‘’<>,;"))
            if not core or "\ue100" in word or not _names_a_page(core) or not (bare_names or "www." in core.casefold()):
                return word
            at = _found(core, opened)
            if not at:
                gone.append(core)
            return word.replace(core, hold(at) if at else UNCONFIRMED, 1)
        return re.sub(r"\S+", one, ADDRESS.sub(bare, t))

    def link(m) -> str:
        if m.group(2).startswith("#"):
            return m.group(1)
        at = _found(m.group(2), opened)
        label = words_of(m.group(1)).strip()
        if at:
            said = HELD.sub(lambda h: held[int(h.group(1))], label)
            return hold(at if said in ("", at) or UNCONFIRMED in said else f"[{said}]({at})")
        gone.append(m.group(2))
        return f"{label} {UNCONFIRMED}".strip() if UNCONFIRMED not in label else label
    text = links.sub(lambda m: hold(m.group(0)), text)
    text = words_of(LINK.sub(link, text))
    while HELD.search(text):
        text = HELD.sub(lambda h: held[int(h.group(1))], text)
    return text.strip(), list(dict.fromkeys(gone))


def without_addresses(text: str, opened: dict[str, str]) -> str:
    """The words with the addresses in ``opened`` taken out: what is left holds an address only when one is there that is not."""
    return ADDRESS.sub(lambda m: m.group(0)[len(trim(m.group(0))):] if _found(trim(m.group(0)), opened) else m.group(0), text)


def escaped(text: str) -> str:
    """Words as markdown that reads as exactly those words."""
    return ESCAPE.sub(r"\\\1", text)


def for_word(text: str) -> str:
    """Words :func:`cited` gave as the markdown the Word writer reads, each address a link that shows the address itself (its own marks escaped,
    so no part of it reads as emphasis): on paper, and to whoever reads only the file's words, a source still says where it is."""
    def one(m):
        a = m.group("to") or trim(m.group(0))
        link = f"[{escaped(a)}]({escaped(a)})"
        return f"{m.group('words')} ({link})" if m.group("to") else link + m.group(0)[len(a):]
    return re.sub(r"\[(?P<words>[^\[\]\n]*)\]\((?P<to>https?://[^()\s]+)\)|https?://[^\s<>\"'\[\]`]+", one, text)
