"""Formatted text (a ``markdown`` field): a small, safe subset of Markdown, rendered to HTML.

What it knows:

    # Heading  ## Heading  ### Heading
    **bold**  *italic*  `code`  ~~struck~~
    - a list item          1. a numbered item
      - a nested item      (indented under its item by any spaces or a tab, in either kind, to a depth of 12; an item
                           may hold more paragraphs, a quotation, a table or code, indented the same)
    > a quotation
    ```                    a block of code, shown as written
    | a | table |          (a row of dashes under the first row makes it the header)
    ---                    a rule
    [words](https://...)   a link: http, https, mailto, or a path in this hub (/records/...)
    [[Type/id]]            a link to a record; [[Type/id|words]] names it
    [[Its title]]          a link to the record of the same type with that title
    [[DOC-7]]              a link to the record people name so: its key, its own number or an identifier field's
                           value (``Hub.mention_ref``); [[DOC-7|words]] names it
    [[work:<run id>]]      a link to a piece of work

Raw HTML is never passed through: every character of the text is escaped, and only the tags made here are emitted.
A link to anything but http(s), mailto or a path is shown as text. The renderer does not look anything up: whoever
calls it passes ``resolve(target) -> (href, words, exists) | None``, so that it shows only what the reader may see. A
resolver may also carry ``member(id, plain) -> html | None``: each ``@id`` of a member in the text is then drawn as that
member (the stored text is not changed).
"""

from __future__ import annotations

import html
import re

MENTION = re.compile(r"\[\[([^\[\]\n|]{1,200})(?:\|([^\[\]\n]{1,200}))?\]\]")
_SAFE_URL = re.compile(r"(https?://|mailto:|/(?![/\\]))[^\s\"'<>\\]*", re.I)  # "/\\host" is "//host" to a browser
_INLINE = re.compile(
    r"(?P<code>`[^`\n]+`)"
    r"|(?P<mention>\[\[[^\[\]\n]{1,400}\]\])"
    r"|(?P<link>\[(?P<lt>[^\[\]\n]{1,300})\]\((?P<lu>[^()\s]{1,2000})\))"
    r"|(?P<bold>\*\*(?P<bt>[^*\n]+?)\*\*)"
    r"|(?P<strike>~~(?P<st>[^~\n]+?)~~)"
    r"|(?P<em>(?<![\w*])\*(?P<et>[^*\s][^*\n]*?)\*(?![\w*]))"
)


AT_MENTION = re.compile(r"(?<![\w@/])@([a-z0-9][a-z0-9_.-]*[a-z0-9])")  # "@id" of a member, as ``Mentions`` reads it


def _words(s: str, resolve, in_link: bool = False) -> str:
    """Plain text as HTML. A resolver that carries ``member`` (``resolve.member(id) -> html | None``, with plain words
    when ``in_link``) has each ``@id`` of a member drawn as that member; an ``@`` of nobody stays as typed."""
    at = getattr(resolve, "member", None)
    if at is None or "@" not in s:
        return _esc(s)
    out, pos = [], 0
    for m in AT_MENTION.finditer(s):
        got = at(m.group(1), in_link)
        if got is None:
            continue
        out += [_esc(s[pos:m.start()]), got]
        pos = m.end()
    out.append(_esc(s[pos:]))
    return "".join(out)


def mentions(text: str) -> list[tuple[str, str | None]]:
    """Every ``[[target]]`` or ``[[target|words]]`` in the text, outside code: (target, words)."""
    out = []
    for line in _outside_code(text or ""):
        line = re.sub(r"`[^`\n]+`", "", line)
        out += [(m.group(1).strip(), (m.group(2) or "").strip() or None) for m in MENTION.finditer(line)]
    return out


def _outside_code(text: str):
    fenced = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            yield line


def plain(text: str, limit: int = 200) -> str:
    """The words of formatted text, without its marks: for a list, a search result or a summary."""
    s = MENTION.sub(lambda m: m.group(2) or m.group(1), text or "")
    s = re.sub(r"\[([^\]\n]{1,300})\]\([^)\s]{1,2000}\)", r"\1", s)
    s = re.sub(r"\[(?: |x|X|![A-Za-z]+)\]", " ", s)  # checklist boxes, callout kinds
    s = re.sub(r"[#>*`~|]|^\s*[-+]\s+|^\s*\d+\.\s+", " ", s, flags=re.M)
    s = " ".join(s.split())
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


def inline(text: str, limit: int = 300) -> str:
    """Formatted text as one line of HTML, for a cell of a table or a row of a list: its links, bold, italic and code are
    shown as such, and nothing else of the page's layout (a record link is shown as its words). Longer than ``limit``
    characters, it is cut to its plain words instead, so a mark is never cut in half."""
    one = " ".join(str(text or "").split())
    return _inline(one, None) if len(one) <= limit else _esc(plain(one, limit))


def _inline(s: str, resolve, in_link: bool = False) -> str:
    out, pos = [], 0
    for m in _INLINE.finditer(s):
        out.append(_words(s[pos:m.start()], resolve, in_link))
        pos = m.end()
        if m.group("code"):
            out.append(f"<code>{_esc(m.group('code')[1:-1])}</code>")
        elif m.group("mention"):
            mm = MENTION.fullmatch(m.group("mention"))
            if not mm:
                out.append(_esc(m.group("mention")))
                continue
            target, words = mm.group(1).strip(), (mm.group(2) or "").strip() or None
            source = _esc(target + (f"|{words}" if words else ""))  # what an editor writes back
            found = resolve(target) if resolve else None
            shown = words or (found[1] if found else target)
            if in_link:  # inside a link's words: only the words
                out.append(_esc(shown))
            elif found and found[2]:
                out.append(f'<a class="mention" data-mention="{source}" href="{_esc(found[0])}">{_esc(shown)}</a>')
            else:  # nothing there, or nothing this reader may see: the words, marked as a missing link
                out.append(f'<span class="mention missing" data-mention="{source}">{_esc(shown)}'
                           f'<span class="visually-hidden"> (no page or record found)</span></span>')
        elif m.group("link"):
            url = m.group("lu")
            if _SAFE_URL.fullmatch(url) and not in_link:
                ext = ' rel="noopener noreferrer"' if url.lower().startswith("http") else ""
                out.append(f'<a href="{_esc(url)}"{ext}>{_inline(m.group("lt"), resolve, True)}</a>')
            else:
                out.append(_inline(m.group("lt"), resolve, in_link))
        elif m.group("bold"):
            out.append(f"<strong>{_inline(m.group('bt'), resolve, in_link)}</strong>")
        elif m.group("strike"):
            out.append(f"<del>{_inline(m.group('st'), resolve, in_link)}</del>")
        else:
            out.append(f"<em>{_inline(m.group('et'), resolve, in_link)}</em>")
    out.append(_words(s[pos:], resolve, in_link))
    return "".join(out)


CELL_BREAK = re.compile(r"\|(?![^\[\]\n]*\]\])")  # a "|" that is not the alias bar of a link: [[ABC-1|words]] stays in its cell


def _cells(line: str) -> list[str]:
    return [c.strip() for c in CELL_BREAK.split(line.strip().strip("|"))]


_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-_./:][A-Za-z0-9]+)+")      # ABC-1, CALL-C01-01, 2027-01-25: one short run with no space
_ADDRESS = re.compile(r"https?://\S+")
_LINK_ALIAS = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]+)\]\]")


def cell_class(text: str) -> str:
    """The class a table cell takes from what its whole text is: ``tok`` for one short token (a record key, an id, a date),
    which stays on one line (a hyphen is a place to break, and it broke ``CALL-`` from ``C01-01``), ``url`` for a web
    address, which has no spaces and may break anywhere; empty for any other text, which wraps between words as before."""
    t = _LINK_ALIAS.sub(r"\1", text.strip())                         # a link to a record reads as its words: [[ABC-1|ABC-1]]
    if len(t) <= 32 and _TOKEN.fullmatch(t):
        return "tok"
    return "url" if _ADDRESS.fullmatch(t) else ""


def _td(c: str, resolve) -> str:
    kind = cell_class(c)
    return f"<td class='{kind}'>{_inline(c, resolve)}</td>" if kind else f"<td>{_inline(c, resolve)}</td>"


def slug(words: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-")[:60] or "section"


_HEADING = re.compile(r"\s*(#{1,4})\s+(.*)")
MAX_QUOTE_DEPTH = 4


def _heading(line: str) -> tuple[int, str] | None:
    """(marks, words) for a heading line; linear in the line's length."""
    h = _HEADING.match(line)
    words = h.group(2).rstrip().rstrip("#").rstrip() if h else ""
    return (len(h.group(1)), words) if words else None


def _anchor(words: str, seen: dict) -> str:
    """A heading's id: its words, made unique on the page, and never one of the page's own ids."""
    base = "s-" + slug(words)
    seen[base] = seen.get(base, 0) + 1
    return base if seen[base] == 1 else f"{base}-{seen[base]}"


CALLOUTS = {"note": "Note", "tip": "Tip", "warning": "Warning", "important": "Important"}
_CALLOUT = re.compile(r"\[!(note|tip|warning|important)\]", re.I)
_TASK = re.compile(r"\[( |x|X)\]\s+(.*)")


def _item(x: str, resolve, more: str = "") -> str:
    """A list item; ``[ ] words`` and ``[x] words`` are the items of a checklist, ticked or not. ``more``: the item's
    own blocks after its first words (a nested list, a further paragraph, a block of code), as HTML."""
    t = _TASK.fullmatch(x)
    if not t:
        return f"<li>{_inline(x, resolve)}{more}</li>"
    done = t.group(1) != " "
    box = (f'<span class="box{" done" if done else ""}" aria-hidden="true">{"✓" if done else ""}</span>'
           f'<span class="visually-hidden">{"done: " if done else "to do: "}</span>')
    return f'<li class="task{" done" if done else ""}">{box}{_inline(t.group(2), resolve)}{more}</li>'


# A list: items are told by their marker; a line indented more than its item's marker belongs to that item, so an item
# holds what a page holds (words that wrap, a nested list of either kind, more paragraphs, a block of code) to
# MAX_LIST_DEPTH levels. Indentation is any number of spaces (a tab is four); a blank line between items is
# allowed, between an item and a line that is not indented is the end of the list.
_ITEM = re.compile(r"[ \t]*([-*+]|\d{1,3}\.)[ \t]+(.*)")
MAX_LIST_DEPTH = 12


def _indent(line: str) -> int:
    n = 0
    for ch in line:
        if ch == " ":
            n += 1
        elif ch == "\t":
            n += 4
        else:
            break
    return n


def _expand(line: str) -> str:
    """The line with the tabs of its indentation as four spaces each."""
    body = line.lstrip(" \t")
    return " " * _indent(line) + body


def _cut(line: str, n: int) -> str:
    """The line without the first ``n`` columns of its indentation."""
    return line[min(n, len(line) - len(line.lstrip(" "))):] if line.strip() else ""


def _list(lines: list[str], i: int, resolve, depth: int, nest: int) -> tuple[str, int]:
    """The list that starts at ``lines[i]`` as HTML, and the index of the first line after it."""
    base = _indent(lines[i])
    ordered = _ITEM.match(lines[i]).group(1)[0].isdigit()
    items: list[list] = []  # [first words, the item's other lines]
    n = len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            j = i
            while j < n and not lines[j].strip():
                j += 1
            nxt = _ITEM.match(lines[j]) if j < n else None
            if j < n and items and (_indent(lines[j]) > base
                                    or (nxt and _indent(lines[j]) <= base and nxt.group(1)[0].isdigit() == ordered)):
                items[-1][1].extend([""] * (j - i))  # more of the item, or the next item of a loose list
                i = j
                continue
            break
        m = _ITEM.match(line)
        if _indent(line) <= base:
            if m and m.group(1)[0].isdigit() == ordered:
                items.append([m.group(2), []])
                i += 1
                continue
            break
        items[-1][1].append(_expand(line))
        i += 1
    tag = "ol" if ordered else "ul"
    return f"<{tag}>" + "".join(_list_item(w, rest, resolve, depth, nest) for w, rest in items) + f"</{tag}>", i


def _list_item(words: str, rest: list[str], resolve, depth: int, nest: int) -> str:
    first = [words]
    k = 0
    while k < len(rest) and rest[k].strip() and not _ITEM.match(rest[k]) and not rest[k].lstrip().startswith("```"):
        first.append(rest[k].strip())  # a wrapped line continues the item's words
        k += 1
    head = " ".join(first)
    rest = rest[k:]
    while rest and not rest[-1].strip():
        rest.pop()
    if not rest:
        return _item(head, resolve)
    if nest >= MAX_LIST_DEPTH:  # no deeper: the rest is words of this item
        return _item(" ".join([head] + [r.strip() for r in rest if r.strip()]), resolve)
    d = min(_indent(r) for r in rest if r.strip())
    return _item(head, resolve, render("\n".join(_cut(r, d) for r in rest), resolve, depth + 1, nest + 1))


def render(text: str, resolve=None, _depth: int = 0, _nest: int = 0) -> str:
    """Formatted text as HTML. ``resolve(target)``: (href, words, exists) for a ``[[target]]``, or None."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    seen: dict = {}
    out: list[str] = []
    para: list[str] = []
    i = 0

    def flush():
        if para:
            out.append("<p>" + "<br>".join(_inline(p, resolve) for p in para) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append(f"<pre><code>{_esc(chr(10).join(code))}</code></pre>")
            i += 1
            continue
        if not s:
            flush()
            i += 1
            continue
        h = _heading(s)
        if h:
            flush()
            n = max(2, h[0])  # a page's own title is its h1: # and ## are both its top headings
            anchor = f' id="{_anchor(h[1], seen)}"' if _depth == 0 else ""  # a quoted heading is not in the contents
            out.append(f'<h{n}{anchor}>{_inline(h[1], resolve)}</h{n}>')
            i += 1
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if s.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].lstrip())
                i += 1
            call = _CALLOUT.fullmatch(quote[0].strip()) if quote else None
            if call:  # > [!note] ...: a callout, headed by its kind
                quote = quote[1:]
            inner = (render(chr(10).join(quote), resolve, _depth + 1, _nest) if _depth < MAX_QUOTE_DEPTH
                     else "<p>" + "<br>".join(_inline(q, resolve) for q in quote if q) + "</p>")
            if call:
                kind = call.group(1).lower()
                out.append(f'<aside class="callout {kind}" role="note"><p class="callout-title">'
                           f'{_esc(CALLOUTS[kind])}</p>{inner}</aside>')
            else:
                out.append(f"<blockquote>{inner}</blockquote>")
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?",
                                                                     lines[i + 1].strip()):
            flush()
            head = _cells(s)
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            out.append("<div class='tablewrap'><table><thead><tr>" + "".join(
                f"<th scope='col'>{_inline(c, resolve)}</th>" for c in head) + "</tr></thead><tbody>" + "".join(
                "<tr>" + "".join(_td(c, resolve) for c in r) + "</tr>" for r in rows)
                + "</tbody></table></div>")
            continue
        if _ITEM.fullmatch(s):
            flush()
            html_, i = _list(lines, i, resolve, _depth, _nest)
            out.append(html_)
            continue
        para.append(s)
        i += 1
    flush()
    return "".join(out)


def headings(text: str) -> list[tuple[int, str, str]]:
    """(level, words, anchor) for each heading outside code: a page's contents."""
    out, seen = [], {}
    for line in _outside_code(text or ""):
        h = _heading(line)
        if h:
            out.append((h[0], plain(h[1], 200), _anchor(h[1], seen)))
    return out
